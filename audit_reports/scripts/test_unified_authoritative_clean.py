import os
import sys
import openpyxl
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.abspath('backend'))
from app.core.database import Base
from app.models import (
    Department, AcademicYear, Faculty, StudentGroup, GroupType, StudentGroupMembership,
    Course, CourseOffering, CourseComponent, SessionPattern, ComponentType,
    TeachingAllocation, SchedulingRequirement, TimetableProject, VerificationFlag,
    CentralSlot, Room
)
from app.models.academic_review import (
    AcademicRequirementItem, RequirementStatus, AcademicSessionType
)
from app.solver.faculty_workload_calculator import compute_all_faculty_workloads

def test_authoritative_clean():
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

    # 2. Student Groups
    groups = {}
    for cl in ["SY", "TY", "BTECH", "FY", "MTECH"]:
        full_grp = StudentGroup(
            academic_year_id=ay.id,
            group_type=GroupType.FULL_COHORT,
            group_code=f"{cl}_ALL",
            group_name=f"{cl} All Students",
            estimated_size=72
        )
        db.add(full_grp)
        db.flush()
        groups[f"{cl}_ALL"] = full_grp

        for b in ["I1", "I2", "I3", "I4"]:
            b_grp = StudentGroup(
                academic_year_id=ay.id,
                group_type=GroupType.PRACTICAL_BATCH,
                group_code=f"{cl}_{b}",
                group_name=f"{cl} Batch {b}",
                estimated_size=18
            )
            db.add(b_grp)
            db.flush()
            db.add(StudentGroupMembership(parent_group_id=full_grp.id, child_group_id=b_grp.id))
            groups[f"{cl}_{b}"] = b_grp

    db.flush()

    # 3. Parse Right-Side Batchwise Lab Matrix (Cols 18-22, Rows 7-20)
    batchwise_labs = {} # (class_code, clean_name) -> { "I1": fac, "I2": fac, ... }
    proj_matrix = {}    # batch -> list of (faculty_code, sessions_count, hours)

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

    # Helper: Normalize subject name to match matrix keys
    def find_matrix_match(class_code: str, name: str):
        c_clean = "".join([c for c in name.upper() if c.isalnum()])
        for (m_cl, m_k), data in batchwise_labs.items():
            if m_cl == class_code and (m_k in c_clean or c_clean in m_k):
                return (m_cl, m_k), data
        return None, None

    # 4. Parse Left-Side Faculty Blocks (Rows 8-72)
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

        # Check for formula anomaly in cell N67
        if r == 67:
            n67_val = ws.cell(67, 14).value
            if n67_val == 52 or (n67_val and n67_val > 30):
                flag = VerificationFlag(
                    entity_table="excel_source_records",
                    entity_id=r,
                    field_name="cell_N67",
                    flag_type="EXCEL_FORMULA_ANOMALY",
                    system_notes="Cell N67 contains misplaced departmental column sum formula '=SUM(I24:I66)' evaluating to 52 practical hours. Reconciled with stated total in Column L (13 hours) and row items."
                )
                db.add(flag)

        if code or name or (s_no and str(s_no).strip().replace('.', '').isdigit()):
            f_code = str(code or "").strip().upper()
            f_name = str(name or "").strip()
            if current_fac:
                faculties_data.append(current_fac)
            current_fac = {
                "s_no": s_no,
                "emp_id": str(emp_id or "").strip(),
                "code": f_code,
                "name": f_name,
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
            s_name = str(subj or "").strip()
            c_code_str = str(c_code or "").strip()
            cls_str = str(cls or "").strip().upper()

            current_fac["rows"].append({
                "row_num": r,
                "course_code": c_code_str,
                "course_name": s_name,
                "class_code": cls_str,
                "L": l_h,
                "P": p_h,
                "IP": ip_h,
                "Proj": proj_h,
                "stated_col_l": current_fac["stated_col_l"]
            })

    if current_fac:
        faculties_data.append(current_fac)

    # 5. Populate Canonical Models in DB
    fac_obj_map = {}
    for fd in faculties_data:
        f_code = fd["code"]
        fac = Faculty(
            department_id=dept.id,
            primary_code=f_code,
            full_name=fd["name"] or f_code,
            max_weekly_load_hours=fd["stated_col_l"] if fd["stated_col_l"] > 0 else 20
        )
        db.add(fac)
        db.flush()
        fac_obj_map[f_code] = fac

    # Courses & Offerings Registry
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

    # Process all faculty left rows:
    # Theory lectures, FY Practical courses (SH1894, SH1914), and Floating Tracks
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

            # Check if this course is Major Project or in right batch matrix
            is_major_proj = "MAJOR PROJECT" in c_name.upper() or "CI340" in c_code.upper() or proj_h > 0
            m_key, m_data = find_matrix_match(cls_code, c_name)

            # Precise identification of floating tracks (NO false "RI" substring matching!)
            c_upper = c_name.upper()
            code_upper = c_code.upper()
            words = c_upper.split()
            is_ure = ("URE" in words or "RI" in words or "URE/RI" in c_upper or "RE4044" in code_upper) and not ("ALGORITHM" in c_upper)
            is_iip = ("IIP" in words or "IP4024" in code_upper)
            is_ed = ("ED" in words or "ED4084" in code_upper or "IP4084" in code_upper) and not ("EMBEDDED" in c_upper)

            course = get_or_create_course(c_code, c_name)
            cohort_grp = groups.get(f"{cls_code}_ALL") or groups.get("TY_ALL")

            # A. Theory Component (L > 0)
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

                # Allocation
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

            # B. Floating Tracks (URE/RI, IIP, ED)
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
                    is_active=False, # Floating tracks do not get placed into timetable slots
                    original_data={"sheet_row": r_num, "source_cell": f"E{r_num}:K{r_num}", "sheet_col_l": fd["stated_col_l"]}
                ))

            # C. FY Practical Courses (SH1894 Engineering Exploration 6h, SH1914 PPS Lab 12h)
            if "EXPLORATION" in c_upper and p_h > 0:
                # 3 sessions of 2h = 6h per instructor
                offering = db.query(CourseOffering).filter_by(
                    project_id=proj.id, course_id=course.id, student_group_id=groups["FY_ALL"].id
                ).first()
                if not offering:
                    offering = CourseOffering(
                        project_id=proj.id, academic_year_id=ay.id, course_id=course.id,
                        student_group_id=groups["FY_ALL"].id, syllabus_weekly_practical_hours=6
                    )
                    db.add(offering)
                    db.flush()
                comp = db.query(CourseComponent).filter_by(
                    course_offering_id=offering.id, component_type=ComponentType.PRACTICAL
                ).first()
                if not comp:
                    comp = CourseComponent(
                        course_offering_id=offering.id, component_type=ComponentType.PRACTICAL,
                        total_component_hours=6
                    )
                    db.add(comp)
                    db.flush()
                # Allocation for this faculty
                db.add(TeachingAllocation(
                    project_id=proj.id, course_component_id=comp.id, faculty_id=fac_obj.id,
                    target_student_group_id=groups["FY_ALL"].id, allocated_weekly_hours=6,
                    is_primary_instructor=True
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
            elif "PPS" in c_upper and p_h > 0 and not is_major_proj:
                # MSK PPS Lab: 12h = 6 sessions of 2h
                offering = db.query(CourseOffering).filter_by(
                    project_id=proj.id, course_id=course.id, student_group_id=groups["FY_ALL"].id
                ).first()
                if not offering:
                    offering = CourseOffering(
                        project_id=proj.id, academic_year_id=ay.id, course_id=course.id,
                        student_group_id=groups["FY_ALL"].id, syllabus_weekly_practical_hours=12
                    )
                    db.add(offering)
                    db.flush()
                comp = db.query(CourseComponent).filter_by(
                    course_offering_id=offering.id, component_type=ComponentType.PRACTICAL
                ).first()
                if not comp:
                    comp = CourseComponent(
                        course_offering_id=offering.id, component_type=ComponentType.PRACTICAL,
                        total_component_hours=12
                    )
                    db.add(comp)
                    db.flush()
                db.add(TeachingAllocation(
                    project_id=proj.id, course_component_id=comp.id, faculty_id=fac_obj.id,
                    target_student_group_id=groups["FY_ALL"].id, allocated_weekly_hours=12,
                    is_primary_instructor=True
                ))
                db.add(AcademicRequirementItem(
                    project_id=proj.id, academic_year_id=ay.id, course_code=course.course_code,
                    course_name=course.course_title, faculty_id=fac_obj.id, faculty_name=fac_obj.full_name,
                    faculty_code=fac_obj.primary_code, class_code="FY", batch_code="ALL",
                    student_group_id=groups["FY_ALL"].id, session_type=AcademicSessionType.PRACTICAL,
                    theory_hours=0, practical_hours=12, tutorial_hours=0, total_hours=12,
                    requirement_status=RequirementStatus.COMPULSORY, is_active=True,
                    original_data={"sheet_row": r_num, "source_cell": f"E{r_num}:K{r_num}", "sheet_col_l": fd["stated_col_l"]}
                ))

    # 6. Authoritative Batchwise Lab Allocations (from Right Matrix)
    # Maps every batch to its EXACT assigned faculty:
    # CI218: VVJ -> I1, I2; PTS -> I3, I4
    # CI328: SPP -> I1, I2; SPS -> I3, I4
    # CI2082: VUP -> I1, I2; TNK -> I3, I4
    # CI3122: ARJ -> I1, I2; TNK -> I3, I4
    # CI2103: RSP -> I1, I2; SPS -> I3, I4
    # CI2201: PSP -> I1, I2, I3, I4
    created_batch_items = set()
    for (cls_name, clean_k), data in batchwise_labs.items():
        subj_name = data["subj_name"]
        b_map = data["batches"]

        # Map to course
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
                syllabus_weekly_lecture_hours=0, syllabus_weekly_practical_hours=2,
                syllabus_weekly_project_hours=0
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

            # Requirement (1 session of 2h for this batch)
            req = db.query(SchedulingRequirement).filter_by(
                project_id=proj.id, course_component_id=comp.id, target_student_group_id=b_grp.id
            ).first()
            if not req:
                db.add(SchedulingRequirement(
                    project_id=proj.id, course_component_id=comp.id,
                    session_pattern_id=pat.id if pat else 1, target_student_group_id=b_grp.id,
                    session_index_in_week=1
                ))

            # Idempotent teaching allocation
            alloc = db.query(TeachingAllocation).filter_by(
                project_id=proj.id, course_component_id=comp.id, target_student_group_id=b_grp.id
            ).first()
            if not alloc:
                db.add(TeachingAllocation(
                    project_id=proj.id, course_component_id=comp.id, faculty_id=f_obj.id,
                    target_student_group_id=b_grp.id, allocated_weekly_hours=2,
                    is_primary_instructor=True
                ))

            # Review item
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

    # 7. Major Project (CI340) Authoritative Allocations
    # Sessions 1, 2, 3: I1: ACA(6h), I2: SUM(6h), I3: RSP(6h), I4: VVJ(6h)
    # Sessions 4, 5:    I1: ARJ(4h), I2: VUP(4h), I3: SPP(4h), I4: DSB(4h)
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

        # 5 sessions of 2h = 10h per batch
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

    db.commit()

    # Now verify all 15 faculty workloads with the unified calculator!
    workloads = compute_all_faculty_workloads(db, project_id=proj.id)

    print("\n==========================================================================================")
    print("=== ACCEPTANCE TEST: UNIFIED FACULTY WORKLOAD RECONCILIATION FOR ALL 15 FACULTIES ===")
    print("==========================================================================================")
    print(f"{'Code':<5} | {'Faculty Name':<30} | {'Col L':<6} | {'Total Workload':<15} | {'Sched Contact':<14} | {'Th':<3} | {'Pr':<3} | {'Proj':<4} | {'IP':<3} | {'URE':<3} | {'ED':<3} | {'Status'}")
    print("-" * 115)

    all_matched = True
    for f_code in ["ACA", "DSB", "SPP", "SUM", "PTS", "DTM", "MNM", "ARJ", "MSK", "RSP", "VUP", "VVJ", "SPS", "TNK", "PSP"]:
        d = workloads.get(f_code, {})
        col_l = d.get("sheet_stated_load", 0)
        tot = d.get("total_workload", 0)
        contact = d.get("schedulable_contact_hours", 0)
        th = d.get("theory_hours", 0)
        pr = d.get("practical_hours", 0)
        proj_h = d.get("project_hours", 0)
        ip = d.get("ip_hours", 0)
        ure = d.get("ure_hours", 0)
        ed = d.get("ed_hours", 0)

        matched = (tot == col_l)
        if not matched: all_matched = False
        st_label = "MATCH 100%" if matched else f"MISMATCH ({tot} vs {col_l})"
        print(f"{f_code:<5} | {d.get('faculty_name','')[:30]:<30} | {col_l:<6} | {tot:<15} | {contact:<14} | {th:<3} | {pr:<3} | {proj_h:<4} | {ip:<3} | {ure:<3} | {ed:<3} | {st_label}")

    print("\nALL 15 MATCHED:", all_matched)
    assert all_matched, "Not all 15 faculty matched!"

    # Check flags
    flags = db.query(VerificationFlag).all()
    print(f"\nVerification Flags Logged: {len(flags)}")
    for fl in flags:
        print(f"  Flag [{fl.flag_type}] ({fl.verification_status}): {fl.system_notes}")

    db.close()

if __name__ == "__main__":
    test_authoritative_clean()
