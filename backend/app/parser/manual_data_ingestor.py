import re
from datetime import time as dt_time
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session

from app.models import (
    Department, AcademicYear, TimetablePeriod, StudentGroup, StudentGroupMembership, GroupType,
    Course, CourseOffering, CourseComponent, SessionPattern, ComponentType,
    SchedulingRequirement, TeachingAllocation, Faculty, FacultyPreference,
    Room, CentralSlot, CentralSlotScope, TimetableProject, ProjectStatus,
    VerificationStatus
)
from app.models.manual_entry import ManualTimetableDraft

def _parse_time_str(t_str: str) -> dt_time:
    """Parses '10:00', '10:00:00', or '10 AM' into datetime.time."""
    if not t_str:
        return dt_time(10, 0)
    t_clean = str(t_str).strip()
    match = re.match(r"^(\d{1,2}):(\d{2})", t_clean)
    if match:
        h, m = int(match.group(1)), int(match.group(2))
        return dt_time(h, m)
    # 12-hour format fallback
    match_12 = re.match(r"^(\d{1,2})\s*(AM|PM)", t_clean, re.I)
    if match_12:
        h = int(match_12.group(1))
        meridiem = match_12.group(2).upper()
        if meridiem == "PM" and h < 12:
            h += 12
        elif meridiem == "AM" and h == 12:
            h = 0
        return dt_time(h, 0)
    return dt_time(10, 0)

class ManualDataIngestor:
    """
    Translates manual timetable creation drafts and form payloads into canonical
    relational entities across the database, guaranteeing 100% interoperability with
    the CP-SAT scheduling engine and Independent Collision-Free Auditor.
    """
    def __init__(self, db: Session):
        self.db = db

    def ingest_draft(self, draft: ManualTimetableDraft, project_name: Optional[str] = None) -> TimetableProject:
        """Converts a ManualTimetableDraft model into canonical database entities and creates a TimetableProject."""
        payload = {
            "institution_name": draft.institution_name,
            "department_name": draft.department_name,
            "department_code": draft.department_code,
            "hod_name": draft.hod_name,
            "academic_year_label": draft.academic_year_label,
            "semester": draft.semester,
            "working_days": draft.working_days or ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
            "daily_periods": draft.daily_periods or [],
            "classes_config": draft.classes_config or [],
            "subjects_config": draft.subjects_config or [],
            "faculty_config": draft.faculty_config or [],
            "infrastructure_config": draft.infrastructure_config or [],
            "locked_slots_config": draft.locked_slots_config or []
        }
        return self.ingest_dict(payload, project_name=project_name, draft_id=draft.id)

    def ingest_dict(self, data: Dict[str, Any], project_name: Optional[str] = None, draft_id: Optional[int] = None) -> TimetableProject:
        db = self.db

        # 1. Department
        dept_code = (data.get("department_code") or "IT").upper().strip()
        dept_name = data.get("department_name") or f"Department of {dept_code}"
        hod_name = data.get("hod_name") or "Head of Department"

        dept = db.query(Department).filter_by(dept_code=dept_code).first()
        if not dept:
            dept = Department(dept_code=dept_code, dept_name=dept_name, hod_name=hod_name)
            db.add(dept)
            db.flush()
        else:
            dept.dept_name = dept_name
            dept.hod_name = hod_name

        # 2. Academic Year
        year_label = data.get("academic_year_label") or "2026-27"
        semester = (data.get("semester") or "SEM-II").upper().strip()

        ay = db.query(AcademicYear).filter_by(year_label=year_label, semester=semester).first()
        if not ay:
            db.query(AcademicYear).update({"is_active": False})
            ay = AcademicYear(year_label=year_label, semester=semester, is_active=True)
            db.add(ay)
            db.flush()
        else:
            ay.is_active = True

        # 3. Working Days and Periods Grid
        working_days = data.get("working_days") or ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
        periods_def = data.get("daily_periods") or [
            {"period": 1, "start": "10:00", "end": "11:00"},
            {"period": 2, "start": "11:00", "end": "12:00"},
            {"period": "LUNCH", "start": "12:00", "end": "12:45", "is_break": True, "label": "Lunch Break"},
            {"period": 3, "start": "12:45", "end": "13:45"},
            {"period": 4, "start": "13:45", "end": "14:45"},
            {"period": "RECESS", "start": "14:45", "end": "15:00", "is_break": True, "label": "Recess"},
            {"period": 5, "start": "15:00", "end": "16:00"},
            {"period": 6, "start": "16:00", "end": "17:00"}
        ]

        # Standard university 6-period teaching grid
        standard_periods = [
            (1, dt_time(10, 0), dt_time(11, 0), 60, False, None),
            (2, dt_time(11, 0), dt_time(12, 0), 60, False, None),
            (3, dt_time(12, 45), dt_time(13, 45), 60, False, None),
            (4, dt_time(13, 45), dt_time(14, 45), 60, False, None),
            (5, dt_time(15, 0), dt_time(16, 0), 60, False, None),
            (6, dt_time(16, 0), dt_time(17, 0), 60, False, None),
        ]

        for day in working_days:
            for p_num, s_time, e_time, dur_min, is_b, lbl in standard_periods:
                exists = db.query(TimetablePeriod).filter_by(
                    academic_year_id=ay.id, day_of_week=day, period_number=p_num
                ).first()
                if not exists:
                    p_rec = TimetablePeriod(
                        academic_year_id=ay.id,
                        period_number=p_num,
                        start_time=s_time,
                        end_time=e_time,
                        duration_minutes=dur_min,
                        is_break=is_b,
                        break_label=lbl,
                        day_of_week=day
                    )
                    db.add(p_rec)
        db.flush()

        # 4. Student Groups & Practical Batches
        classes_config = data.get("classes_config") or []
        group_map: Dict[str, StudentGroup] = {}
        child_batches_map: Dict[str, List[StudentGroup]] = {}
        classes_detected = []

        for c_item in classes_config:
            c_name = str(c_item.get("class_name") or c_item.get("name") or "TY").upper().strip()
            classes_detected.append(c_name)
            strength = int(c_item.get("student_count") or c_item.get("strength") or 72)
            batch_count = int(c_item.get("batch_count") or 4)

            cohort_code = f"{c_name}_ALL"
            cohort_grp = db.query(StudentGroup).filter_by(academic_year_id=ay.id, group_code=cohort_code).first()
            if not cohort_grp:
                cohort_grp = StudentGroup(
                    academic_year_id=ay.id,
                    group_type=GroupType.YEAR_COHORT,
                    group_code=cohort_code,
                    group_name=f"{c_name} Class",
                    estimated_size=strength
                )
                db.add(cohort_grp)
                db.flush()
            else:
                cohort_grp.estimated_size = strength
            group_map[cohort_code] = cohort_grp
            group_map[c_name] = cohort_grp

            # Generate practical batches (e.g. SY_B1, SY_B2, SY_B3, SY_B4)
            batches_list = []
            prefix_char = dept_code[:1].upper() if dept_code else "B"
            for b_num in range(1, batch_count + 1):
                b_code = f"{c_name}_{prefix_char}{b_num}"
                b_grp = db.query(StudentGroup).filter_by(academic_year_id=ay.id, group_code=b_code).first()
                if not b_grp:
                    b_grp = StudentGroup(
                        academic_year_id=ay.id,
                        group_type=GroupType.PRACTICAL_BATCH,
                        group_code=b_code,
                        group_name=f"{c_name} Batch {b_num}",
                        estimated_size=max(1, strength // batch_count)
                    )
                    db.add(b_grp)
                    db.flush()
                    db.add(StudentGroupMembership(parent_group_id=cohort_grp.id, child_group_id=b_grp.id))
                group_map[b_code] = b_grp
                batches_list.append(b_grp)
            child_batches_map[c_name] = batches_list
        db.flush()

        # 5. Infrastructure & Rooms
        infra_config = data.get("infrastructure_config") or []
        for r_item in infra_config:
            r_code = str(r_item.get("room_code") or r_item.get("code") or "").upper().strip()
            if not r_code:
                continue
            r_name = str(r_item.get("room_name") or r_item.get("name") or r_code)
            r_type = str(r_item.get("room_type") or r_item.get("type") or "CLASSROOM").upper()
            if "LAB" in r_type:
                r_type = "LABORATORY"
            else:
                r_type = "CLASSROOM"
            cap = int(r_item.get("capacity") or r_item.get("seating_capacity") or (25 if r_type == "LABORATORY" else 72))
            is_dept_excl = bool(r_item.get("is_department_exclusive", True))

            room_obj = db.query(Room).filter_by(room_code=r_code).first()
            if not room_obj:
                room_obj = Room(
                    room_code=r_code,
                    room_name=r_name,
                    room_type=r_type,
                    seating_capacity=cap,
                    is_department_exclusive=is_dept_excl
                )
                db.add(room_obj)
            else:
                room_obj.room_name = r_name
                room_obj.room_type = r_type
                room_obj.seating_capacity = cap
                room_obj.is_department_exclusive = is_dept_excl
        db.flush()

        # 6. Faculty Roster & Profiles
        faculty_config = data.get("faculty_config") or []
        fac_by_code: Dict[str, Faculty] = {}
        fac_by_name: Dict[str, Faculty] = {}

        for f_item in faculty_config:
            f_name = str(f_item.get("name") or f_item.get("faculty_name") or "").strip()
            if not f_name:
                continue
            f_code = str(f_item.get("code") or f_item.get("faculty_code") or f_item.get("abbreviation") or f_name[:3]).upper().strip()
            f_empid = str(f_item.get("employee_id") or f_item.get("emp_id") or "")
            f_desig = str(f_item.get("designation") or "Assistant Professor")
            max_load = int(f_item.get("max_workload") or f_item.get("max_weekly_hours") or 18)

            fac_obj = db.query(Faculty).filter(
                (Faculty.primary_code == f_code) | (Faculty.full_name == f_name)
            ).first()
            if not fac_obj:
                fac_obj = Faculty(
                    department_id=dept.id,
                    full_name=f_name,
                    primary_code=f_code,
                    max_weekly_load_hours=max_load,
                    max_daily_sessions=4,
                    verification_status=VerificationStatus.VERIFIED
                )
                db.add(fac_obj)
                db.flush()
            else:
                fac_obj.department_id = dept.id
                fac_obj.max_weekly_load_hours = max_load

            fac_by_code[f_code] = fac_obj
            fac_by_name[f_name.upper()] = fac_obj
        db.flush()

        # 7. Subjects, Offerings, Components, Requirements & Teaching Allocations
        subjects_config = data.get("subjects_config") or []
        for s_item in subjects_config:
            s_name = str(s_item.get("name") or s_item.get("subject_name") or "").strip()
            s_code = str(s_item.get("code") or s_item.get("subject_code") or s_name[:6]).upper().strip()
            if not s_code or not s_name:
                continue
            s_class = str(s_item.get("class_name") or s_item.get("class") or "TY").upper().strip()
            cat = str(s_item.get("category") or s_item.get("subject_category") or "CORE").upper()
            is_oe = ("OE" in cat or "OPEN" in cat or s_code.startswith("OE"))
            is_mdm = ("MDM" in cat or "MULTI" in cat or "MDM" in s_code)

            th_hrs = int(s_item.get("theory_hours") or 0)
            pr_hrs = int(s_item.get("practical_hours") or 0)
            tut_hrs = int(s_item.get("tutorial_hours") or 0)
            proj_hrs = int(s_item.get("project_hours") or 0)

            # Project hours configuration
            if proj_hrs == 0 and ("PROJECT" in cat or "PROJECT" in s_name.upper()):
                proj_hrs = 10

            cohort_grp = group_map.get(s_class) or group_map.get(f"{s_class}_ALL")
            if not cohort_grp:
                cohort_grp = db.query(StudentGroup).filter_by(academic_year_id=ay.id).first()

            # Ensure Course
            course = db.query(Course).filter_by(course_code=s_code).first()
            if not course:
                course = Course(
                    course_code=s_code,
                    course_title=s_name,
                    is_open_elective=is_oe,
                    is_multidisciplinary=is_mdm,
                    verification_status=VerificationStatus.VERIFIED
                )
                db.add(course)
                db.flush()
            else:
                course.course_title = s_name
                course.is_open_elective = is_oe
                course.is_multidisciplinary = is_mdm

            # Ensure CourseOffering
            offering = db.query(CourseOffering).filter_by(
                academic_year_id=ay.id, course_id=course.id, student_group_id=cohort_grp.id
            ).first()
            if not offering:
                offering = CourseOffering(
                    academic_year_id=ay.id,
                    course_id=course.id,
                    student_group_id=cohort_grp.id,
                    syllabus_weekly_lecture_hours=th_hrs,
                    syllabus_weekly_practical_hours=pr_hrs,
                    syllabus_weekly_project_hours=proj_hrs
                )
                db.add(offering)
                db.flush()

            # Resolved assigned faculty for this subject
            assigned_fac_list = []
            assigned_fac_names = s_item.get("faculty") or s_item.get("faculty_names") or []
            if isinstance(assigned_fac_names, str):
                assigned_fac_names = [assigned_fac_names]
            for fn in assigned_fac_names:
                fn_clean = str(fn).strip()
                f_match = fac_by_code.get(fn_clean.upper()) or fac_by_name.get(fn_clean.upper())
                if f_match and f_match not in assigned_fac_list:
                    assigned_fac_list.append(f_match)

            # Check global faculty config for mappings to this subject
            for f_conf in faculty_config:
                f_assigned_subs = f_conf.get("subjects") or f_conf.get("subject_codes") or []
                if isinstance(f_assigned_subs, str):
                    f_assigned_subs = [f_assigned_subs]
                for sub_ident in f_assigned_subs:
                    if str(sub_ident).upper().strip() in [s_code, s_name.upper()]:
                        f_m = fac_by_code.get(str(f_conf.get("code") or "").upper().strip()) or fac_by_name.get(str(f_conf.get("name") or "").upper().strip())
                        if f_m and f_m not in assigned_fac_list:
                            assigned_fac_list.append(f_m)

            # A. THEORY COMPONENT
            if th_hrs > 0:
                th_comp = db.query(CourseComponent).filter_by(
                    course_offering_id=offering.id, component_type=ComponentType.THEORY
                ).first()
                if not th_comp:
                    th_comp = CourseComponent(
                        course_offering_id=offering.id,
                        component_type=ComponentType.THEORY,
                        total_component_hours=th_hrs
                    )
                    db.add(th_comp)
                    db.flush()
                    pat = SessionPattern(
                        course_component_id=th_comp.id,
                        weekly_frequency=th_hrs,
                        session_duration_minutes=60,
                        is_consecutive_block=False
                    )
                    db.add(pat)
                    db.flush()
                    for idx in range(1, th_hrs + 1):
                        db.add(SchedulingRequirement(
                            course_component_id=th_comp.id,
                            session_pattern_id=pat.id,
                            target_student_group_id=cohort_grp.id,
                            session_index_in_week=idx,
                            verification_status=VerificationStatus.VERIFIED
                        ))
                # Add allocations
                for idx, f_obj in enumerate(assigned_fac_list):
                    alloc_hrs = th_hrs if len(assigned_fac_list) == 1 else max(1, th_hrs // len(assigned_fac_list))
                    exists_alloc = db.query(TeachingAllocation).filter_by(
                        course_component_id=th_comp.id, faculty_id=f_obj.id, target_student_group_id=cohort_grp.id
                    ).first()
                    if not exists_alloc:
                        db.add(TeachingAllocation(
                            course_component_id=th_comp.id,
                            faculty_id=f_obj.id,
                            target_student_group_id=cohort_grp.id,
                            allocated_weekly_hours=alloc_hrs,
                            is_primary_instructor=(idx == 0)
                        ))

            # B. PRACTICAL COMPONENT
            if pr_hrs > 0:
                pr_comp = db.query(CourseComponent).filter_by(
                    course_offering_id=offering.id, component_type=ComponentType.PRACTICAL
                ).first()
                child_batches = child_batches_map.get(s_class) or [cohort_grp]
                if not pr_comp:
                    pr_comp = CourseComponent(
                        course_offering_id=offering.id,
                        component_type=ComponentType.PRACTICAL,
                        total_component_hours=pr_hrs
                    )
                    db.add(pr_comp)
                    db.flush()
                    pat = SessionPattern(
                        course_component_id=pr_comp.id,
                        weekly_frequency=1,
                        session_duration_minutes=120,
                        is_consecutive_block=True
                    )
                    db.add(pat)
                    db.flush()
                    for b_grp in child_batches:
                        db.add(SchedulingRequirement(
                            course_component_id=pr_comp.id,
                            session_pattern_id=pat.id,
                            target_student_group_id=b_grp.id,
                            session_index_in_week=1,
                            verification_status=VerificationStatus.VERIFIED
                        ))
                # Add allocations
                for b_idx, b_grp in enumerate(child_batches):
                    assigned_f = assigned_fac_list[b_idx % len(assigned_fac_list)] if assigned_fac_list else None
                    if assigned_f:
                        exists_alloc = db.query(TeachingAllocation).filter_by(
                            course_component_id=pr_comp.id, faculty_id=assigned_f.id, target_student_group_id=b_grp.id
                        ).first()
                        if not exists_alloc:
                            db.add(TeachingAllocation(
                                course_component_id=pr_comp.id,
                                faculty_id=assigned_f.id,
                                target_student_group_id=b_grp.id,
                                allocated_weekly_hours=2,
                                is_primary_instructor=True
                            ))

            # C. PROJECT COMPONENT (Multi-session project guidance blocks or general project)
            if proj_hrs > 0:
                proj_comp = db.query(CourseComponent).filter_by(
                    course_offering_id=offering.id, component_type=ComponentType.PROJECT
                ).first()
                proj_freq = max(1, proj_hrs // 2)
                total_proj_hours = proj_hrs
                if not proj_comp:
                    proj_comp = CourseComponent(
                        course_offering_id=offering.id,
                        component_type=ComponentType.PROJECT,
                        total_component_hours=total_proj_hours
                    )
                    db.add(proj_comp)
                    db.flush()
                    pat = SessionPattern(
                        course_component_id=proj_comp.id,
                        weekly_frequency=proj_freq,
                        session_duration_minutes=120,
                        is_consecutive_block=True
                    )
                    db.add(pat)
                    db.flush()
                    for s_idx in range(1, proj_freq + 1):
                        db.add(SchedulingRequirement(
                            course_component_id=proj_comp.id,
                            session_pattern_id=pat.id,
                            target_student_group_id=cohort_grp.id,
                            session_index_in_week=s_idx,
                            verification_status=VerificationStatus.VERIFIED
                        ))
                # Distribute allocations
                for idx, f_obj in enumerate(assigned_fac_list):
                    exists_alloc = db.query(TeachingAllocation).filter_by(
                        course_component_id=proj_comp.id, faculty_id=f_obj.id, target_student_group_id=cohort_grp.id
                    ).first()
                    if not exists_alloc:
                        db.add(TeachingAllocation(
                            course_component_id=proj_comp.id,
                            faculty_id=f_obj.id,
                            target_student_group_id=cohort_grp.id,
                            allocated_weekly_hours=2,
                            is_primary_instructor=(idx == 0)
                        ))
        db.flush()

        # 8. Fixed & Locked Central Slots
        locked_slots = data.get("locked_slots_config") or []
        for l_item in locked_slots:
            slot_name = str(l_item.get("name") or l_item.get("slot_name") or "Institutional Slot").strip()
            slot_day = str(l_item.get("day") or l_item.get("day_of_week") or "Monday").capitalize()
            s_time = _parse_time_str(l_item.get("start_time", "12:45"))
            e_time = _parse_time_str(l_item.get("end_time", "14:45"))
            dur = (e_time.hour * 60 + e_time.minute) - (s_time.hour * 60 + s_time.minute)
            if dur <= 0:
                dur = 120

            cs = db.query(CentralSlot).filter_by(
                academic_year_id=ay.id, slot_name=slot_name, day_of_week=slot_day, start_time=s_time
            ).first()
            if not cs:
                cs = CentralSlot(
                    academic_year_id=ay.id,
                    slot_name=slot_name,
                    day_of_week=slot_day,
                    start_time=s_time,
                    end_time=e_time,
                    duration_minutes=dur,
                    is_hard_locked=True
                )
                db.add(cs)
                db.flush()

            # Scopes for room or cohort lock
            r_lock_code = l_item.get("room_code")
            c_lock_code = l_item.get("class_code")
            r_obj = db.query(Room).filter_by(room_code=r_lock_code).first() if r_lock_code else None
            g_obj = group_map.get(c_lock_code) if c_lock_code else None
            if r_obj or g_obj:
                exists_sc = db.query(CentralSlotScope).filter_by(central_slot_id=cs.id).first()
                if not exists_sc:
                    db.add(CentralSlotScope(
                        central_slot_id=cs.id,
                        restricted_student_group_id=g_obj.id if g_obj else None,
                        reserved_room_id=r_obj.id if r_obj else None
                    ))
        db.flush()

        # 9. Create or Update TimetableProject
        p_name = project_name or f"{dept_code} {year_label} {semester} Manual Schedule"
        proj = db.query(TimetableProject).filter_by(
            academic_year_id=ay.id, department_id=dept.id, name=p_name
        ).first()
        if not proj:
            proj = TimetableProject(
                name=p_name,
                academic_year_id=ay.id,
                department_id=dept.id,
                semester=semester,
                status=ProjectStatus.DRAFT,
                working_days=working_days,
                selected_classes=classes_detected or ["SY", "TY"]
            )
            db.add(proj)
            db.flush()
        else:
            proj.selected_classes = classes_detected or ["SY", "TY"]
            proj.working_days = working_days

        # Link draft if provided
        if draft_id:
            draft_rec = db.query(ManualTimetableDraft).filter_by(id=draft_id).first()
            if draft_rec:
                draft_rec.project_id = proj.id
                draft_rec.status = "COMMITTED"

        db.commit()
        return proj
