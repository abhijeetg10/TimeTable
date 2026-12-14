import os
import sys
import openpyxl
from datetime import time
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.abspath('backend'))
from app.core.database import Base
from app.models import (
    Department, AcademicYear, Faculty, FacultyType, StudentGroup, GroupType, StudentGroupMembership,
    Course, CourseOffering, CourseComponent, SessionPattern, ComponentType,
    TeachingAllocation, SchedulingRequirement, TimetableProject, VerificationFlag,
    CentralSlot, Room, TimetablePeriod, TimetableSession
)
from app.models.academic_review import (
    AcademicRequirementItem, RequirementStatus, AcademicSessionType, AcademicRequirementSnapshot
)
from app.solver.cpsat_scheduler import CPSATScheduler
from app.validator.independent_validator import IndependentValidator
from app.solver.faculty_workload_calculator import compute_all_faculty_workloads

def run_solver_test():
    excel_path = 'sample_data/2026-27_SEM-II_lOADSHEET.xlsx'
    engine = create_engine('sqlite:///:memory:', echo=False)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()

    wb = openpyxl.load_workbook(excel_path, data_only=True)
    ws = wb['lOADSHEET']

    # 1. Base Department and Academic Year
    dept = Department(dept_code="IT", dept_name="Department of Information Technology", hod_name="Dr. A. C. Adamuthe")
    db.add(dept)
    db.flush()

    ay = AcademicYear(year_label="2026-27", semester="SEM-II", is_active=True)
    db.add(ay)
    db.flush()

    proj = TimetableProject(
        name="IT - 2026-27 SEM-II",
        department_id=dept.id,
        academic_year_id=ay.id,
        semester="SEM-II"
    )
    db.add(proj)
    db.flush()

    # 2. Add Periods (6 periods per day, Monday to Friday)
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
    periods_def = [
        (1, time(10, 0), time(11, 0), 60, False, None),
        (2, time(11, 0), time(12, 0), 60, False, None),
        (3, time(12, 45), time(13, 45), 60, False, None),
        (4, time(13, 45), time(14, 45), 60, False, None),
        (5, time(15, 0), time(16, 0), 60, False, None),
        (6, time(16, 0), time(17, 0), 60, False, None),
    ]
    for day in days:
        for p_num, s_time, e_time, dur, is_b, lbl in periods_def:
            db.add(TimetablePeriod(
                academic_year_id=ay.id, period_number=p_num, start_time=s_time,
                end_time=e_time, duration_minutes=dur, is_break=is_b, break_label=lbl,
                day_of_week=day
            ))
    db.flush()

    # 3. Add standard rooms (classrooms & labs)
    rooms = [
        Room(room_code="CR1", room_name="Classroom 1", seating_capacity=75, room_type="CLASSROOM"),
        Room(room_code="CR2", room_name="Classroom 2", seating_capacity=75, room_type="CLASSROOM"),
        Room(room_code="CR3", room_name="Classroom 3", seating_capacity=75, room_type="CLASSROOM"),
        Room(room_code="IT_LAB1", room_name="Software Lab 1", seating_capacity=30, room_type="LABORATORY"),
        Room(room_code="IT_LAB2", room_name="Software Lab 2", seating_capacity=30, room_type="LABORATORY"),
        Room(room_code="IT_LAB3", room_name="Network & Project Lab", seating_capacity=30, room_type="LABORATORY"),
        Room(room_code="IT_LAB4", room_name="Hardware & Embedded Lab", seating_capacity=30, room_type="LABORATORY"),
    ]
    for r in rooms:
        db.add(r)
    db.flush()

    # 4. Student Groups
    groups = {}
    for cl in ["SY", "TY", "BTECH", "FY", "MTECH"]:
        full_grp = StudentGroup(
            academic_year_id=ay.id, group_type=GroupType.FULL_COHORT,
            group_code=f"{cl}_ALL", group_name=f"{cl} All Students", estimated_size=72
        )
        db.add(full_grp)
        db.flush()
        groups[f"{cl}_ALL"] = full_grp

        for b in ["I1", "I2", "I3", "I4"]:
            b_grp = StudentGroup(
                academic_year_id=ay.id, group_type=GroupType.PRACTICAL_BATCH,
                group_code=f"{cl}_{b}", group_name=f"{cl} Batch {b}", estimated_size=18
            )
            db.add(b_grp)
            db.flush()
            db.add(StudentGroupMembership(parent_group_id=full_grp.id, child_group_id=b_grp.id))
            groups[f"{cl}_{b}"] = b_grp
    db.flush()

    # 5. Parse Right-Side Batchwise Lab Matrix
    batchwise_labs = {}
    proj_matrix = {}
    curr_cl = "SY"
    for r in range(7, 21):
        c18 = ws.cell(r, 18).value
        c18_str = str(c18 or "").strip().upper()
        if c18_str in ["TY", "TY B.TECH", "TY BTECH", "TY B. TECH"]:
            curr_cl = "TY"
            continue
        elif c18_str in ["SY", "SY B.TECH", "SY BTECH", "SY B. TECH"]:
            curr_cl = "SY"
            continue
        if not c18:
            continue

        subj_name = str(c18).strip()
        i1 = str(ws.cell(r, 19).value or "").strip().upper()
        i2 = str(ws.cell(r, 20).value or "").strip().upper()
        i3 = str(ws.cell(r, 21).value or "").strip().upper()
        i4 = str(ws.cell(r, 22).value or "").strip().upper()

        if "MAJOR PROJECT" in subj_name.upper():
            for b_idx, f_code in enumerate([i1, i2, i3, i4], 1):
                b_name = f"I{b_idx}"
                if f_code:
                    proj_matrix.setdefault(b_name, {})
                    proj_matrix[b_name][f_code] = proj_matrix[b_name].get(f_code, 0) + 2
        else:
            clean_s = "".join([c for c in subj_name.upper() if c.isalnum()])
            batchwise_labs[(curr_cl, clean_s)] = {
                "subj_name": subj_name,
                "batches": {"I1": i1, "I2": i2, "I3": i3, "I4": i4}
            }

    # 6. Parse Left-Side Faculty Blocks
    faculties_data = []
    current_fac = None
    for r in range(8, 73):
        s_no = ws.cell(r, 1).value
        emp_id = ws.cell(r, 2).value
        code = ws.cell(r, 3).value
        name = ws.cell(r, 4).value
        subj = ws.cell(r, 5).value
        c_code = ws.cell(r, 6).value
        cls = ws.cell(r, 7).value
        l_val = ws.cell(r, 8).value
        p_val = ws.cell(r, 9).value
        ip_val = ws.cell(r, 10).value
        proj_val = ws.cell(r, 11).value
        tot12 = ws.cell(r, 12).value

        if code or name or (s_no and str(s_no).strip().replace('.', '').isdigit()):
            f_code = str(code or "").strip().upper()
            f_name = str(name or "").strip()
            if current_fac:
                faculties_data.append(current_fac)
            current_fac = {
                "s_no": s_no, "emp_id": str(emp_id or "").strip(),
                "code": f_code, "name": f_name,
                "stated_col_l": int(float(tot12)) if tot12 is not None else 0,
                "rows": []
            }

        def to_int(v):
            if v is None or str(v).strip() in ['-', '', 'None']: return 0
            try: return int(float(v))
            except: return 0

        l_h = to_int(l_val)
        p_h = to_int(p_val)
        ip_h = to_int(ip_val)
        proj_h = to_int(proj_val)

        if current_fac and (subj or c_code or l_h or p_h or ip_h or proj_h):
            current_fac["rows"].append({
                "row_num": r, "course_code": str(c_code or "").strip(),
                "course_name": str(subj or "").strip(), "class_code": str(cls or "").strip().upper(),
                "L": l_h, "P": p_h, "IP": ip_h, "Proj": proj_h,
                "stated_col_l": current_fac["stated_col_l"]
            })

    if current_fac:
        faculties_data.append(current_fac)

    # 7. Create Faculty in DB
    fac_obj_map = {}
    for fd in faculties_data:
        f_code = fd["code"]
        fac = Faculty(
            department_id=dept.id, primary_code=f_code,
            full_name=fd["name"] or f_code, faculty_type=FacultyType.CORE,
            max_weekly_load_hours=fd["stated_col_l"] if fd["stated_col_l"] > 0 else 20
        )
        db.add(fac)
        db.flush()
        fac_obj_map[f_code] = fac

    courses_map = {}
    def get_or_create_course(c_code: str, c_name: str):
        if not c_code:
            c_code = "".join([w[0] for w in c_name.split() if w]).upper()[:6]
        if c_code not in courses_map:
            course = Course(course_code=c_code, course_title=c_name)
            db.add(course)
            db.flush()
            courses_map[c_code] = course
        return courses_map[c_code]

    # Populate Theory and Floating from left table
    for fd in faculties_data:
        f_code = fd["code"]
        fac_obj = fac_obj_map[f_code]

        for r_item in fd["rows"]:
            c_code = r_item["course_code"]
            c_name = r_item["course_name"]
            cls_code = r_item["class_code"]
            l_h = r_item["L"]
            p_h = r_item["P"]
            ip_h = r_item["IP"]
            proj_h = r_item["Proj"]
            r_num = r_item["row_num"]

            c_upper = c_name.upper()
            code_upper = c_code.upper()
            words = c_upper.split()
            is_ure = ("URE" in words or "RI" in words or "URE/RI" in c_upper or "RE4044" in code_upper) and not ("ALGORITHM" in c_upper)
            is_iip = ("IIP" in words or "IP4024" in code_upper)
            is_ed = ("ED" in words or "ED4084" in code_upper or "IP4084" in code_upper) and not ("EMBEDDED" in c_upper)

            course = get_or_create_course(c_code, c_name)
            cohort_grp = groups.get(f"{cls_code}_ALL") or groups.get("TY_ALL")

            # Theory
            if l_h > 0:
                offering = db.query(CourseOffering).filter_by(
                    project_id=proj.id, course_id=course.id, student_group_id=cohort_grp.id
                ).first()
                if not offering:
                    offering = CourseOffering(
                        project_id=proj.id, academic_year_id=ay.id, course_id=course.id,
                        student_group_id=cohort_grp.id, syllabus_weekly_lecture_hours=l_h
                    )
                    db.add(offering)
                    db.flush()

                th_comp = db.query(CourseComponent).filter_by(
                    course_offering_id=offering.id, component_type=ComponentType.THEORY
                ).first()
                if not th_comp:
                    th_comp = CourseComponent(
                        course_offering_id=offering.id, component_type=ComponentType.THEORY,
                        total_component_hours=l_h
                    )
                    db.add(th_comp)
                    db.flush()
                    pat = SessionPattern(
                        course_component_id=th_comp.id, weekly_frequency=l_h,
                        session_duration_minutes=60, is_consecutive_block=False
                    )
                    db.add(pat)
                    db.flush()
                    for s_idx in range(1, l_h + 1):
                        db.add(SchedulingRequirement(
                            project_id=proj.id, course_component_id=th_comp.id,
                            session_pattern_id=pat.id, target_student_group_id=cohort_grp.id,
                            session_index_in_week=s_idx
                        ))

                alloc = db.query(TeachingAllocation).filter_by(
                    project_id=proj.id, course_component_id=th_comp.id, faculty_id=fac_obj.id
                ).first()
                if not alloc:
                    db.add(TeachingAllocation(
                        project_id=proj.id, course_component_id=th_comp.id, faculty_id=fac_obj.id,
                        target_student_group_id=cohort_grp.id, allocated_weekly_hours=l_h,
                        is_primary_instructor=True
                    ))

                s_type = AcademicSessionType.OPEN_ELECTIVE if "OE" in c_code else AcademicSessionType.THEORY
                db.add(AcademicRequirementItem(
                    project_id=proj.id, academic_year_id=ay.id, course_code=course.course_code,
                    course_name=course.course_title, faculty_id=fac_obj.id, faculty_name=fac_obj.full_name,
                    faculty_code=fac_obj.primary_code, class_code=cls_code, batch_code="ALL",
                    student_group_id=cohort_grp.id, session_type=s_type, theory_hours=l_h,
                    practical_hours=0, tutorial_hours=0, total_hours=l_h,
                    requirement_status=RequirementStatus.COMPULSORY, is_active=True,
                    original_data={"sheet_row": r_num, "source_cell": f"E{r_num}:K{r_num}", "sheet_col_l": fd["stated_col_l"]}
                ))

            # Floating
            if is_ure or is_iip or is_ed:
                fl_type = AcademicSessionType.URE if is_ure else (AcademicSessionType.IIP if is_iip else AcademicSessionType.PROJECT)
                fl_h = ip_h if ip_h > 0 else (p_h if p_h > 0 else (8 if is_ure else 2))
                db.add(AcademicRequirementItem(
                    project_id=proj.id, academic_year_id=ay.id, course_code=course.course_code,
                    course_name=course.course_title, faculty_id=fac_obj.id, faculty_name=fac_obj.full_name,
                    faculty_code=fac_obj.primary_code, class_code=cls_code or "BTECH", batch_code="ALL",
                    student_group_id=cohort_grp.id, session_type=fl_type, theory_hours=0,
                    practical_hours=0, tutorial_hours=0, total_hours=fl_h,
                    requirement_status=RequirementStatus.REVIEW_REQUIRED if (is_ure or is_iip) else RequirementStatus.COMPULSORY,
                    is_active=False,
                    original_data={"sheet_row": r_num, "source_cell": f"E{r_num}:K{r_num}", "sheet_col_l": fd["stated_col_l"]}
                ))

            # FY Courses
            if "EXPLORATION" in c_upper and p_h > 0:
                offering = db.query(CourseOffering).filter_by(project_id=proj.id, course_id=course.id, student_group_id=groups["FY_ALL"].id).first()
                if not offering:
                    offering = CourseOffering(project_id=proj.id, academic_year_id=ay.id, course_id=course.id, student_group_id=groups["FY_ALL"].id, syllabus_weekly_practical_hours=6)
                    db.add(offering)
                    db.flush()
                comp = db.query(CourseComponent).filter_by(course_offering_id=offering.id, component_type=ComponentType.PRACTICAL).first()
                if not comp:
                    comp = CourseComponent(course_offering_id=offering.id, component_type=ComponentType.PRACTICAL, total_component_hours=6)
                    db.add(comp)
                    db.flush()
                    pat = SessionPattern(course_component_id=comp.id, weekly_frequency=3, session_duration_minutes=120, is_consecutive_block=True)
                    db.add(pat)
                    db.flush()
                    for s_idx in range(1, 4):
                        db.add(SchedulingRequirement(
                            project_id=proj.id, course_component_id=comp.id, session_pattern_id=pat.id,
                            target_student_group_id=groups["FY_ALL"].id, session_index_in_week=s_idx
                        ))
                db.add(TeachingAllocation(
                    project_id=proj.id, course_component_id=comp.id, faculty_id=fac_obj.id,
                    target_student_group_id=groups["FY_ALL"].id, allocated_weekly_hours=6, is_primary_instructor=True
                ))
                db.add(AcademicRequirementItem(
                    project_id=proj.id, academic_year_id=ay.id, course_code=course.course_code,
                    course_name=course.course_title, faculty_id=fac_obj.id, faculty_name=fac_obj.full_name,
                    faculty_code=fac_obj.primary_code, class_code="FY", batch_code=f"{f_code}_SEC",
                    student_group_id=groups["FY_ALL"].id, session_type=AcademicSessionType.PRACTICAL,
                    theory_hours=0, practical_hours=6, tutorial_hours=0, total_hours=6,
                    requirement_status=RequirementStatus.COMPULSORY, is_active=True,
                    original_data={"sheet_row": r_num, "source_cell": f"E{r_num}:K{r_num}", "sheet_col_l": fd["stated_col_l"]}
                ))

    # Authoritative Labs from Right Matrix
    created_batch_items = set()
    for (cls_name, clean_k), data in batchwise_labs.items():
        subj_name = data["subj_name"]
        b_map = data["batches"]

        c_code_guess = "CI218" if "DESIGN" in subj_name.upper() else (
            "CI2082" if "DATABASE" in subj_name.upper() else (
                "CI3122" if "FULL" in subj_name.upper() else (
                    "CI328" if "MACHINE" in subj_name.upper() else (
                        "CI2103" if "PYTHON" in subj_name.upper() else (
                            "CI2201" if "WEB" in subj_name.upper() else "".join([w[0] for w in subj_name.split() if w]).upper()[:6]
                        )
                    )
                )
            )
        )
        course = get_or_create_course(c_code_guess, subj_name)
        cohort_grp = groups.get(f"{cls_name}_ALL")

        offering = db.query(CourseOffering).filter_by(project_id=proj.id, course_id=course.id).first()
        if not offering:
            offering = CourseOffering(
                project_id=proj.id, academic_year_id=ay.id, course_id=course.id,
                student_group_id=cohort_grp.id if cohort_grp else None,
                syllabus_weekly_lecture_hours=0, syllabus_weekly_practical_hours=2
            )
            db.add(offering)
            db.flush()

        comp = db.query(CourseComponent).filter_by(course_offering_id=offering.id, component_type=ComponentType.PRACTICAL).first()
        if not comp:
            comp = CourseComponent(
                course_offering_id=offering.id, component_type=ComponentType.PRACTICAL,
                total_component_hours=2
            )
            db.add(comp)
            db.flush()
            pat = SessionPattern(
                course_component_id=comp.id, weekly_frequency=1,
                session_duration_minutes=120, is_consecutive_block=True
            )
            db.add(pat)
            db.flush()

        pat = db.query(SessionPattern).filter_by(course_component_id=comp.id).first()

        for b_name, f_code in b_map.items():
            f_obj = fac_obj_map.get(f_code)
            b_grp = groups.get(f"{cls_name}_{b_name}")
            if not f_obj or not b_grp:
                continue

            req = db.query(SchedulingRequirement).filter_by(
                project_id=proj.id, course_component_id=comp.id, target_student_group_id=b_grp.id
            ).first()
            if not req:
                db.add(SchedulingRequirement(
                    project_id=proj.id, course_component_id=comp.id,
                    session_pattern_id=pat.id if pat else 1, target_student_group_id=b_grp.id,
                    session_index_in_week=1
                ))

            alloc = db.query(TeachingAllocation).filter_by(
                project_id=proj.id, course_component_id=comp.id, target_student_group_id=b_grp.id
            ).first()
            if not alloc:
                db.add(TeachingAllocation(
                    project_id=proj.id, course_component_id=comp.id, faculty_id=f_obj.id,
                    target_student_group_id=b_grp.id, allocated_weekly_hours=2,
                    is_primary_instructor=True
                ))

            item_key = (course.course_code, cls_name, b_name, f_code)
            if item_key not in created_batch_items:
                created_batch_items.add(item_key)
                db.add(AcademicRequirementItem(
                    project_id=proj.id, academic_year_id=ay.id, course_code=course.course_code,
                    course_name=course.course_title, faculty_id=f_obj.id, faculty_name=f_obj.full_name,
                    faculty_code=f_code, class_code=cls_name, batch_code=b_name,
                    student_group_id=b_grp.id, session_type=AcademicSessionType.PRACTICAL,
                    theory_hours=0, practical_hours=2, tutorial_hours=0, total_hours=2,
                    requirement_status=RequirementStatus.COMPULSORY, is_active=True,
                    original_data={"source_matrix": "Cols 18-22", "batch": b_name, "sheet_col_l": f_obj.max_weekly_load_hours}
                ))

    # Major Project CI340
    proj_course = get_or_create_course("CI340", "Major Project")
    proj_offering = db.query(CourseOffering).filter_by(project_id=proj.id, course_id=proj_course.id).first()
    if not proj_offering:
        proj_offering = CourseOffering(
            project_id=proj.id, academic_year_id=ay.id, course_id=proj_course.id,
            student_group_id=groups["TY_ALL"].id, syllabus_weekly_lecture_hours=0,
            syllabus_weekly_practical_hours=0, syllabus_weekly_project_hours=10
        )
        db.add(proj_offering)
        db.flush()

    proj_comp = db.query(CourseComponent).filter_by(course_offering_id=proj_offering.id, component_type=ComponentType.PROJECT).first()
    if not proj_comp:
        proj_comp = CourseComponent(
            course_offering_id=proj_offering.id, component_type=ComponentType.PROJECT,
            total_component_hours=10
        )
        db.add(proj_comp)
        db.flush()
        pat = SessionPattern(
            course_component_id=proj_comp.id, weekly_frequency=5,
            session_duration_minutes=120, is_consecutive_block=True
        )
        db.add(pat)
        db.flush()

    pat = db.query(SessionPattern).filter_by(course_component_id=proj_comp.id).first()

    for b_name, fac_hours in proj_matrix.items():
        b_grp = groups.get(f"TY_{b_name}")
        if not b_grp:
            continue

        for s_idx in range(1, 6):
            db.add(SchedulingRequirement(
                project_id=proj.id, course_component_id=proj_comp.id,
                session_pattern_id=pat.id if pat else 1, target_student_group_id=b_grp.id,
                session_index_in_week=s_idx
            ))

        for f_code, hrs in fac_hours.items():
            f_obj = fac_obj_map.get(f_code)
            if not f_obj:
                continue

            db.add(TeachingAllocation(
                project_id=proj.id, course_component_id=proj_comp.id, faculty_id=f_obj.id,
                target_student_group_id=b_grp.id, allocated_weekly_hours=hrs,
                is_primary_instructor=(hrs >= 4)
            ))

            db.add(AcademicRequirementItem(
                project_id=proj.id, academic_year_id=ay.id, course_code="CI340",
                course_name="Major Project", faculty_id=f_obj.id, faculty_name=f_obj.full_name,
                faculty_code=f_code, class_code="TY", batch_code=b_name,
                student_group_id=b_grp.id, session_type=AcademicSessionType.PROJECT,
                theory_hours=0, practical_hours=0, tutorial_hours=0, total_hours=hrs,
                requirement_status=RequirementStatus.COMPULSORY, is_active=True,
                original_data={"source_matrix": "Cols 18-22 / Rows 16-20", "batch": b_name, "sheet_col_l": f_obj.max_weekly_load_hours}
            ))

    # Create approved snapshot so scheduler can read it
    items = db.query(AcademicRequirementItem).filter_by(project_id=proj.id).all()
    serialized = [
        {
            "id": it.id, "course_code": it.course_code, "course_name": it.course_name,
            "faculty_id": it.faculty_id, "faculty_code": it.faculty_code,
            "class_code": it.class_code, "batch_code": it.batch_code,
            "session_type": it.session_type.value if hasattr(it.session_type, 'value') else it.session_type,
            "theory_hours": it.theory_hours, "practical_hours": it.practical_hours,
            "tutorial_hours": it.tutorial_hours, "total_hours": it.total_hours,
            "is_active": it.is_active, "requirement_status": it.requirement_status.value
        }
        for it in items
    ]
    snap = AcademicRequirementSnapshot(
        project_id=proj.id,
        academic_year_id=ay.id,
        version_number=1,
        snapshot_tag="Approved Academic Requirements",
        total_requirements=len(items),
        active_requirements_count=sum(1 for it in items if it.is_active),
        requirements_data=serialized,
        is_locked=True
    )
    db.add(snap)
    db.commit()

    print(f"\nCreated Project {proj.id} with {len(items)} academic requirements.")
    print(f"Active requirements to be scheduled: {sum(1 for it in items if it.is_active)}")

    # 8. Run CP-SAT Scheduler on SY class first (or SY + TY)
    scheduler = CPSATScheduler(
        db=db,
        academic_year_id=ay.id,
        department_id=dept.id
    )

    print("\nExecuting CP-SAT Solver...")
    result = scheduler.build_and_solve(
        time_limit_seconds=30.0,
        project_id=proj.id,
        selected_classes=None
    )

    print("\n========================================================")
    print("=== CP-SAT SOLVER EXECUTION RESULT ===")
    print("========================================================")
    print(f"Status: {result.get('solver_status')}")
    print(f"Runtime Seconds: {result.get('runtime_seconds')}")
    print(f"Version ID: {result.get('version_id')}")
    print(f"Sessions Generated: {result.get('sessions_generated')}")
    print(f"Validation Status: {result.get('validation_status')}")
    print(f"Faculty Conflicts: {result.get('faculty_conflicts')}")
    print(f"Student Conflicts: {result.get('student_conflicts')}")
    print(f"Room Conflicts: {result.get('room_conflicts')}")
    print(f"Break Violations: {result.get('break_violations')}")

    vid = result.get('version_id')
    sessions = db.query(TimetableSession).filter_by(timetable_version_id=vid).all()
    print(f"\nTotal sessions in DB for version {vid}: {len(sessions)}")

    breakdown = {}
    for s in sessions:
        req = s.scheduling_requirement
        if req:
            grp = req.target_student_group
            comp = req.course_component
            off = comp.course_offering if comp else None
            crs = off.course if off else None
            g_code = grp.group_code if grp else "UNKNOWN"
            c_type = comp.component_type.value if comp else "UNKNOWN"
            c_title = crs.course_title if crs else "UNKNOWN"
        else:
            g_code = "CENTRAL"
            c_type = "CENTRAL"
            c_title = s.central_slot.slot_name if s.central_slot else "Central Slot"

        facs = [sf.faculty.primary_code for sf in s.session_faculty_members if sf.faculty]
        f_code = ", ".join(facs) if facs else "NONE"
        
        key = (g_code, c_type, c_title, f_code)
        breakdown[key] = breakdown.get(key, 0) + 1

    print("\nScheduled Session Breakdown:")
    print(f"{'Group':<14} | {'Type':<12} | {'Sessions':<8} | {'Faculty':<8} | {'Course'}")
    print("-" * 75)
    for (g_code, c_type, c_title, f_code), count in sorted(breakdown.items()):
        print(f"{g_code:<14} | {c_type:<12} | {count:<8} | {f_code:<8} | {c_title}")

    db.close()

if __name__ == "__main__":
    run_solver_test()
