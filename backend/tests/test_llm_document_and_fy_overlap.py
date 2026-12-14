import json
from datetime import time as dt_time
from pathlib import Path
import openpyxl
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models import (
    Department, AcademicYear, Faculty, StudentGroup, GroupType,
    Course, CourseOffering, CourseComponent, SessionPattern, ComponentType,
    TeachingAllocation, SchedulingRequirement, Room, TimetableProject,
    SchedulingRule, TimetableVersion, TimetableSession, SessionFaculty,
    SessionStudentGroup, SolverOutcome, CentralSlot, SessionLockType
)
from app.models.academic_review import AcademicRequirementItem
from app.parser.llm_document_analyzer import (
    extract_text_from_any_document, analyze_document_with_llm
)
from app.solver.cpsat_scheduler import CPSATScheduler
from app.validator.independent_validator import IndependentValidator


@pytest.fixture
def mem_db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()


def test_extract_text_from_various_formats(tmp_path):
    txt_file = tmp_path / "constraints.txt"
    txt_file.write_text("FY Fixed Slot: Prof. VVJ teaches FY PPS Lab on Monday 11:00 AM to 12:00 PM.", encoding="utf-8")
    assert "VVJ" in extract_text_from_any_document(str(txt_file))

    xlsx_file = tmp_path / "fy_notes.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Notes"
    ws.append(["Faculty", "Day", "Time", "Class"])
    ws.append(["VVJ", "Monday", "11:00-12:00", "FY"])
    wb.save(xlsx_file)
    xlsx_txt = extract_text_from_any_document(str(xlsx_file))
    assert "VVJ" in xlsx_txt and "FY" in xlsx_txt


def test_llm_analyzer_fy_overlap_only_and_cpsat_enforcement(tmp_path, mem_db, monkeypatch):
    """
    Verifies that:
    1. LLM analyzer reads supporting documents (constraints/other) and records:
       - FY fixed slots taught by department faculty ONLY as 'fy_faculty_busy' rules
         (zero FY StudentGroup, CourseOffering, or SchedulingRequirement created).
       - Fixed rooms and faculty unavailability as SchedulingRules.
    2. CPSATScheduler blocks BOTH 1-hour lectures AND 2-hour practicals from overlapping
       a faculty member's FY fixed slot.
    3. IndependentValidator catches any overlap against FY fixed slots.
    """
    dept = Department(dept_code="IT", dept_name="Information Technology")
    mem_db.add(dept)
    mem_db.flush()

    ay = AcademicYear(year_label="2026-27", semester="SEM-II", is_active=True)
    mem_db.add(ay)
    mem_db.flush()

    proj = TimetableProject(name="IT SEM-II Test", academic_year_id=ay.id, department_id=dept.id, semester="SEM-II")
    mem_db.add(proj)
    mem_db.flush()

    fac = Faculty(department_id=dept.id, primary_code="VVJ", full_name="Prof. V. V. Jadhav", max_weekly_load_hours=18)
    mem_db.add(fac)
    mem_db.flush()

    cr1 = Room(room_code="CR-26", room_name="Classroom 26", room_type="CLASSROOM", seating_capacity=72)
    l1 = Room(room_code="L1", room_name="Lab 1", room_type="LABORATORY", seating_capacity=25)
    l2 = Room(room_code="L2", room_name="Lab 2", room_type="LABORATORY", seating_capacity=25)
    mem_db.add_all([cr1, l1, l2])
    mem_db.flush()

    grp_all = StudentGroup(academic_year_id=ay.id, group_type=GroupType.FULL_COHORT, group_code="SY_ALL", group_name="SY All", estimated_size=60)
    grp_b1 = StudentGroup(academic_year_id=ay.id, group_type=GroupType.PRACTICAL_BATCH, group_code="SY_B1", group_name="SY B1", estimated_size=20)
    mem_db.add_all([grp_all, grp_b1])
    mem_db.flush()

    c_lab = Course(course_code="IT202", course_title="DAA Lab")
    mem_db.add(c_lab)
    mem_db.flush()

    off = CourseOffering(project_id=proj.id, academic_year_id=ay.id, course_id=c_lab.id, student_group_id=grp_b1.id, syllabus_weekly_practical_hours=2)
    mem_db.add(off)
    mem_db.flush()

    comp = CourseComponent(course_offering_id=off.id, component_type=ComponentType.PRACTICAL, total_component_hours=2)
    mem_db.add(comp)
    mem_db.flush()

    pat = SessionPattern(course_component_id=comp.id, weekly_frequency=1, session_duration_minutes=120, is_consecutive_block=True)
    mem_db.add(pat)
    mem_db.flush()

    req = SchedulingRequirement(project_id=proj.id, course_component_id=comp.id, session_pattern_id=pat.id, target_student_group_id=grp_b1.id, session_index_in_week=1)
    alloc = TeachingAllocation(project_id=proj.id, course_component_id=comp.id, faculty_id=fac.id, target_student_group_id=grp_b1.id, allocated_weekly_hours=2, is_primary_instructor=True)
    mem_db.add_all([req, alloc])
    mem_db.commit()

    # Write supporting doc explaining FY slot + unavailability + room pin
    doc_file = tmp_path / "fy_and_constraints.txt"
    doc_file.write_text(
        "1. Prof. VVJ teaches FY PPS Lab on Monday 11:00-12:00. Avoid overlapping department sessions.\n"
        "2. Prof. VVJ is unavailable Tuesday through Saturday all day.\n"
        "3. DAA Lab for SY must run in L2.",
        encoding="utf-8"
    )

    mock_llm_json = {
        "summary": "Extracted 1 FY faculty overlap slot for VVJ, Tue-Sat unavailability, and L2 room pin for DAA Lab.",
        "fy_faculty_fixed_slots": [
            {
                "faculty_code": "VVJ",
                "faculty_name": "Prof. V. V. Jadhav",
                "day": "Monday",
                "start_time": "11:00",
                "end_time": "12:00",
                "course_or_note": "FY PPS Lab"
            }
        ],
        "faculty_unavailability": [
            {"faculty_code": "VVJ", "day": "Tuesday", "start_time": None, "end_time": None, "reason": "Test isolation to Monday"},
            {"faculty_code": "VVJ", "day": "Wednesday", "start_time": None, "end_time": None, "reason": "Test isolation to Monday"},
            {"faculty_code": "VVJ", "day": "Thursday", "start_time": None, "end_time": None, "reason": "Test isolation to Monday"},
            {"faculty_code": "VVJ", "day": "Friday", "start_time": None, "end_time": None, "reason": "Test isolation to Monday"},
            {"faculty_code": "VVJ", "day": "Saturday", "start_time": None, "end_time": None, "reason": "Test isolation to Monday"}
        ],
        "fixed_room_assignments": [
            {"course_code_or_title": "DAA Lab", "class_code": "SY", "room_code": "L2", "reason": "Explicitly pinned to L2"}
        ],
        "fixed_course_slots": [],
        "other_constraints": [],
        "ambiguities": []
    }

    monkeypatch.setattr("app.parser.llm_document_analyzer.settings.GEMINI_API_KEY", "test_key_placeholder")
    monkeypatch.setattr("app.parser.llm_document_analyzer.call_gemini_llm", lambda **kwargs: json.dumps(mock_llm_json))

    analysis = analyze_document_with_llm(
        db=mem_db,
        file_path=str(doc_file),
        doc_type="other",
        dept_code="IT",
        project_id=proj.id,
        doc_label="FY Faculty Schedule"
    )

    assert analysis["status"] == "ANALYZED"
    assert analysis["counts"]["fy_faculty_busy_slots"] == 1
    assert analysis["counts"]["faculty_unavailability_rules"] == 5
    assert analysis["counts"]["fixed_room_rules"] == 1

    # Verify NO FY offerings or requirements were created (overlap guard only!)
    assert mem_db.query(CourseOffering).count() == 1
    assert mem_db.query(SchedulingRequirement).count() == 1
    assert mem_db.query(AcademicRequirementItem).count() == 0

    # Run CP-SAT solver: Monday 10:00-12:00 would overlap 11:00-12:00 FY busy slot,
    # so CP-SAT MUST place VVJ's 2h DAA Lab on Monday at 12:45-14:45 or 15:00-17:00 AND in L2!
    scheduler = CPSATScheduler(db=mem_db, academic_year_id=ay.id, department_id=dept.id)
    res = scheduler.build_and_solve(time_limit_seconds=15.0, project_id=proj.id)
    assert res["solver_status"] in ("OPTIMAL", "FEASIBLE")
    assert res["validation_status"] == "PASS"

    sessions = mem_db.query(TimetableSession).filter_by(timetable_version_id=res["version_id"]).all()
    assert len(sessions) == 1
    s = sessions[0]
    assert s.day_of_week == "Monday"
    assert s.start_time >= dt_time(12, 45), f"2h lab overlapped Monday 11:00-12:00 FY busy slot! Got {s.start_time}-{s.end_time}"
    assert s.room.room_code == "L2"

    # Also prove IndependentValidator catches an artificial overlap against the FY busy slot
    bad_ver = TimetableVersion(academic_year_id=ay.id, project_id=proj.id, version_number=99, version_tag="Bad", solver_status=SolverOutcome.FEASIBLE)
    mem_db.add(bad_ver)
    mem_db.flush()
    bad_sess = TimetableSession(
        timetable_version_id=bad_ver.id,
        scheduling_requirement_id=req.id,
        day_of_week="Monday",
        start_time=dt_time(10, 0),
        end_time=dt_time(12, 0),
        duration_minutes=120,
        room_id=l2.id
    )
    mem_db.add(bad_sess)
    mem_db.flush()
    mem_db.add(SessionFaculty(timetable_session_id=bad_sess.id, faculty_id=fac.id))
    mem_db.add(SessionStudentGroup(timetable_session_id=bad_sess.id, student_group_id=grp_b1.id))
    mem_db.commit()

    val = IndependentValidator(mem_db, bad_ver.id).validate()
    assert val["overall_status"] == "FAIL"
    assert val["faculty_conflicts_count"] == 1


def test_compiled_prose_rules_and_multimodal_attachments(tmp_path, mem_db, monkeypatch):
    """
    Verifies:
    1. build_multimodal_attachments handles PNG/JPG images and sparse/scanned PDFs.
    2. Arbitrary prose constraints compiled by LLM into ban_slot(class_code+component_type+before_hour),
       max_daily_hours, and same_time_sync are mathematically enforced by CPSATScheduler.
    """
    from app.parser.llm_document_analyzer import build_multimodal_attachments

    # 1. Multimodal attachments for image and sparse PDF
    png_path = tmp_path / "scan.png"
    png_path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
    atts_img = build_multimodal_attachments(str(png_path), "")
    assert len(atts_img) == 1 and atts_img[0]["mime_type"] == "image/png"

    pdf_path = tmp_path / "scanned.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\n%%EOF\n")
    atts_pdf = build_multimodal_attachments(str(pdf_path), "")
    assert len(atts_pdf) == 1 and atts_pdf[0]["mime_type"] == "application/pdf"

    # 2. End-to-end CP-SAT enforcement of compiled prose rules
    dept = Department(dept_code="CE", dept_name="Computer Engineering")
    mem_db.add(dept)
    mem_db.flush()
    ay = AcademicYear(year_label="2026-27", semester="SEM-I", is_active=True)
    mem_db.add(ay)
    mem_db.flush()
    proj = TimetableProject(name="Compiled Rules Test", academic_year_id=ay.id, department_id=dept.id, semester="SEM-I")
    mem_db.add(proj)
    mem_db.flush()

    f1 = Faculty(department_id=dept.id, primary_code="ALICE", full_name="Prof. Alice", max_weekly_load_hours=12)
    f2 = Faculty(department_id=dept.id, primary_code="BOB", full_name="Prof. Bob", max_weekly_load_hours=12)
    mem_db.add_all([f1, f2])
    mem_db.flush()

    cr1 = Room(room_code="C1", room_name="Classroom 1", room_type="CLASSROOM", seating_capacity=70)
    cr2 = Room(room_code="C2", room_name="Classroom 2", room_type="CLASSROOM", seating_capacity=70)
    lab1 = Room(room_code="LAB1", room_name="Lab 1", room_type="LABORATORY", seating_capacity=30)
    mem_db.add_all([cr1, cr2, lab1])
    mem_db.flush()

    g_sy = StudentGroup(academic_year_id=ay.id, group_type=GroupType.FULL_COHORT, group_code="SY_ALL", group_name="SY", estimated_size=60)
    g_sy_b1 = StudentGroup(academic_year_id=ay.id, group_type=GroupType.PRACTICAL_BATCH, group_code="SY_B1", group_name="SY B1", estimated_size=20)
    g_ty = StudentGroup(academic_year_id=ay.id, group_type=GroupType.FULL_COHORT, group_code="TY_ALL", group_name="TY", estimated_size=60)
    mem_db.add_all([g_sy, g_sy_b1, g_ty])
    mem_db.flush()

    c_lab = Course(course_code="CE201", course_title="Systems Lab")
    c_th1 = Course(course_code="CE202", course_title="Algorithms")
    c_th2 = Course(course_code="CE302", course_title="Compilers")
    mem_db.add_all([c_lab, c_th1, c_th2])
    mem_db.flush()

    def _add_comp(c_obj, grp, c_type, hrs, fac_obj):
        off = CourseOffering(project_id=proj.id, academic_year_id=ay.id, course_id=c_obj.id, student_group_id=grp.id)
        mem_db.add(off)
        mem_db.flush()
        dur = 120 if c_type == ComponentType.PRACTICAL else 60
        freq = (hrs // 2) if c_type == ComponentType.PRACTICAL else hrs
        comp = CourseComponent(course_offering_id=off.id, component_type=c_type, total_component_hours=hrs)
        mem_db.add(comp)
        mem_db.flush()
        pat = SessionPattern(course_component_id=comp.id, weekly_frequency=freq, session_duration_minutes=dur, is_consecutive_block=(dur == 120))
        mem_db.add(pat)
        mem_db.flush()
        for i in range(1, freq + 1):
            mem_db.add(SchedulingRequirement(project_id=proj.id, course_component_id=comp.id, session_pattern_id=pat.id, target_student_group_id=grp.id, session_index_in_week=i))
        mem_db.add(TeachingAllocation(project_id=proj.id, course_component_id=comp.id, faculty_id=fac_obj.id, target_student_group_id=grp.id, allocated_weekly_hours=hrs, is_primary_instructor=True))

    _add_comp(c_lab, g_sy_b1, ComponentType.PRACTICAL, 2, f1)
    _add_comp(c_th1, g_sy, ComponentType.THEORY, 2, f1)
    _add_comp(c_th2, g_ty, ComponentType.THEORY, 2, f2)
    mem_db.commit()

    # Feed scanned image doc returning compiled rules:
    # - No SY practicals before 12:00 PM
    # - ALICE max 2 hours per day
    # - CE202 (Algorithms) and CE302 (Compilers) run at the same time
    captured_attachments = []

    def _mock_gemini(**kwargs):
        captured_attachments.append(kwargs.get("attachments"))
        return json.dumps({
            "summary": "Compiled 3 human-language constraints from scanned policy notice.",
            "fy_faculty_fixed_slots": [],
            "faculty_unavailability": [],
            "fixed_room_assignments": [],
            "fixed_course_slots": [],
            "other_constraints": [
                {
                    "title": "No morning SY labs",
                    "category": "CUSTOM_CONSTRAINT",
                    "severity": "HARD_CONSTRAINT",
                    "rule_type": "ban_slot",
                    "description": "SY practicals must not run before 12:00 PM.",
                    "params": {"class_code": "SY", "component_type": "PRACTICAL", "day": "ALL", "before_hour": 12}
                },
                {
                    "title": "ALICE max 2h per day",
                    "category": "FACULTY_FATIGUE",
                    "severity": "HARD_CONSTRAINT",
                    "rule_type": "max_daily_hours",
                    "description": "Prof. Alice teaches at most 2 hours per day.",
                    "params": {"faculty_code": "ALICE", "max_hours": 2}
                },
                {
                    "title": "Synchronize Algorithms and Compilers",
                    "category": "PARALLEL_ELECTIVE_SYNC",
                    "severity": "HARD_CONSTRAINT",
                    "rule_type": "same_time_sync",
                    "description": "CE202 and CE302 run simultaneously.",
                    "params": {"courses": ["CE202", "CE302"]}
                }
            ],
            "ambiguities": []
        })

    monkeypatch.setattr("app.parser.llm_document_analyzer.settings.GEMINI_API_KEY", "test_key_placeholder")
    monkeypatch.setattr("app.parser.llm_document_analyzer.call_gemini_llm", _mock_gemini)

    res_llm = analyze_document_with_llm(db=mem_db, file_path=str(png_path), doc_type="constraints", dept_code="CE", project_id=proj.id)
    assert res_llm["status"] == "ANALYZED"
    assert res_llm["counts"]["compiled_constraint_rules"] == 3
    assert len(captured_attachments) == 1 and len(captured_attachments[0]) == 1

    sched = CPSATScheduler(db=mem_db, academic_year_id=ay.id, department_id=dept.id)
    sol = sched.build_and_solve(time_limit_seconds=15.0, project_id=proj.id)
    assert sol["solver_status"] in ("OPTIMAL", "FEASIBLE")
    assert sol["validation_status"] == "PASS"

    sessions = mem_db.query(TimetableSession).filter_by(timetable_version_id=sol["version_id"]).all()
    lab_sessions = [s for s in sessions if s.scheduling_requirement.course_component.course_offering.course.course_code == "CE201"]
    assert len(lab_sessions) == 1
    assert lab_sessions[0].start_time >= dt_time(12, 45), f"SY lab violated before_hour=12 rule: {lab_sessions[0].start_time}"

    # Verify CE202 and CE302 slots match identically
    th1_slots = sorted((s.day_of_week, s.start_time) for s in sessions if s.scheduling_requirement.course_component.course_offering.course.course_code == "CE202")
    th2_slots = sorted((s.day_of_week, s.start_time) for s in sessions if s.scheduling_requirement.course_component.course_offering.course.course_code == "CE302")
    assert th1_slots == th2_slots, f"same_time_sync failed: {th1_slots} vs {th2_slots}"

    # Verify ALICE never exceeds 2 hours on any day
    alice_daily = {}
    for s in sessions:
        if any(sf.faculty_id == f1.id for sf in s.session_faculty_members):
            alice_daily[s.day_of_week] = alice_daily.get(s.day_of_week, 0) + (s.duration_minutes // 60)
    assert all(h <= 2 for h in alice_daily.values()), f"ALICE exceeded 2h/day: {alice_daily}"


def test_saturday_full_day_and_external_pin_slot(mem_db, tmp_path, monkeypatch):
    """
    Verifies:
    1. saturday_mode='FULL_DAY_SATURDAY' unlocks Saturday afternoon periods 4 & 5 (15:00-17:00)
       so classes can be scheduled on Saturday all day without a hard cutoff.
    2. An external pin_slot constraint (course absent from LOADSHEET, e.g. 'Scholastic Aptitude-II'
       on Saturday 15:00-17:00 for 'TY CSIT') unlocks Saturday 15:00-17:00, blocks regular TY
       classes from overlapping that window, persists a CENTRAL_LOCKED TimetableSession for TY_ALL,
       and passes IndependentValidator.
    """
    dept = Department(dept_code="IT", dept_name="Information Technology")
    mem_db.add(dept)
    mem_db.flush()
    ay = AcademicYear(year_label="2026-27", semester="EVEN", is_active=True)
    mem_db.add(ay)
    mem_db.flush()
    proj = TimetableProject(
        name="Saturday & External Pin Test",
        academic_year_id=ay.id,
        department_id=dept.id,
        semester="EVEN",
        working_days=6,
    )
    mem_db.add(proj)
    mem_db.flush()

    f1 = Faculty(department_id=dept.id, primary_code="FAC1", full_name="Prof. One", max_weekly_load_hours=14)
    f2 = Faculty(department_id=dept.id, primary_code="FAC2", full_name="Prof. Two", max_weekly_load_hours=14)
    mem_db.add_all([f1, f2])
    mem_db.flush()

    cr1 = Room(room_code="401", room_name="Room 401", room_type="CLASSROOM", seating_capacity=70)
    cr2 = Room(room_code="402", room_name="Room 402", room_type="CLASSROOM", seating_capacity=70)
    mem_db.add_all([cr1, cr2])
    mem_db.flush()

    g_sy = StudentGroup(academic_year_id=ay.id, group_type=GroupType.FULL_COHORT, group_code="SY_ALL", group_name="SY", estimated_size=60)
    g_ty = StudentGroup(academic_year_id=ay.id, group_type=GroupType.FULL_COHORT, group_code="TY_ALL", group_name="TY", estimated_size=60)
    mem_db.add_all([g_sy, g_ty])
    mem_db.flush()

    c_sy = Course(course_code="IT201", course_title="Data Structures")
    c_sy2 = Course(course_code="IT202", course_title="Discrete Math")
    c_ty = Course(course_code="IT301", course_title="Cloud Computing")
    mem_db.add_all([c_sy, c_sy2, c_ty])
    mem_db.flush()

    for c_obj, grp, hrs, fac_obj in [(c_sy, g_sy, 1, f1), (c_sy2, g_sy, 1, f1), (c_ty, g_ty, 1, f2)]:
        off = CourseOffering(project_id=proj.id, academic_year_id=ay.id, course_id=c_obj.id, student_group_id=grp.id)
        mem_db.add(off)
        mem_db.flush()
        comp = CourseComponent(course_offering_id=off.id, component_type=ComponentType.THEORY, total_component_hours=hrs)
        mem_db.add(comp)
        mem_db.flush()
        pat = SessionPattern(course_component_id=comp.id, weekly_frequency=hrs, session_duration_minutes=60, is_consecutive_block=False)
        mem_db.add(pat)
        mem_db.flush()
        for i in range(1, hrs + 1):
            mem_db.add(SchedulingRequirement(project_id=proj.id, course_component_id=comp.id, session_pattern_id=pat.id, target_student_group_id=grp.id, session_index_in_week=i))
        mem_db.add(TeachingAllocation(project_id=proj.id, course_component_id=comp.id, faculty_id=fac_obj.id, target_student_group_id=grp.id, allocated_weekly_hours=hrs, is_primary_instructor=True))

    mem_db.commit()

    txt_path = tmp_path / "sat_constraints.txt"
    txt_path.write_text("Scholastic Aptitude-II on every Saturday 3:00 pm to 5:00 pm for TY CSIT.", encoding="utf-8")

    ban_rules = [
        {
            "title": f"Ban SY {dname}",
            "category": "CUSTOM_CONSTRAINT",
            "severity": "HARD_CONSTRAINT",
            "rule_type": "ban_slot",
            "description": f"SY cannot run on {dname}.",
            "params": {"class_code": "SY", "day": dname}
        }
        for dname in ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
    ] + [
        {
            "title": "Ban SY Sat before 15:00",
            "category": "CUSTOM_CONSTRAINT",
            "severity": "HARD_CONSTRAINT",
            "rule_type": "ban_slot",
            "description": "SY cannot run on Saturday before 15:00.",
            "params": {"class_code": "SY", "day": "Saturday", "before_hour": 15}
        }
    ] + [
        {
            "title": f"Ban TY {dname}",
            "category": "CUSTOM_CONSTRAINT",
            "severity": "HARD_CONSTRAINT",
            "rule_type": "ban_slot",
            "description": f"TY cannot run on {dname}.",
            "params": {"class_code": "TY", "day": dname}
        }
        for dname in ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
    ]

    def _mock_gemini(**kwargs):
        return json.dumps({
            "summary": "Saturday Scholastic Aptitude-II & test day bans.",
            "fy_faculty_fixed_slots": [],
            "faculty_unavailability": [],
            "fixed_room_assignments": [],
            "fixed_course_slots": [
                {
                    "course_code_or_title": "Scholastic Aptitude-II",
                    "class_code": "TY CSIT",
                    "day": "Saturday",
                    "start_time": "15:00",
                    "end_time": "17:00"
                },
                {
                    "course_code_or_title": "UHVPE",
                    "class_code": "DIV M",
                    "day": "Monday",
                    "start_time": "10:00",
                    "end_time": "11:00"
                }
            ],
            "other_constraints": ban_rules,
            "ambiguities": []
        })

    monkeypatch.setattr("app.parser.llm_document_analyzer.settings.GEMINI_API_KEY", "test_key_placeholder")
    monkeypatch.setattr("app.parser.llm_document_analyzer.call_gemini_llm", _mock_gemini)

    res_llm = analyze_document_with_llm(db=mem_db, file_path=str(txt_path), doc_type="constraints", dept_code="IT", project_id=proj.id)
    assert res_llm["status"] == "ANALYZED"
    # UHVPE / DIV M noise must be filtered out for dept_code='IT', leaving 1 fixed_slot_rule (Scholastic Aptitude-II) + 11 ban_slot rules
    assert res_llm["counts"]["fixed_slot_rules"] == 1
    assert res_llm["counts"]["compiled_constraint_rules"] == 11

    sched = CPSATScheduler(db=mem_db, academic_year_id=ay.id, department_id=dept.id)
    sol = sched.build_and_solve(
        time_limit_seconds=15.0,
        project_id=proj.id,
        constraint_config={"saturday_mode": "FULL_DAY_SATURDAY", "avoid_saturday": False}
    )
    assert sol["solver_status"] in ("OPTIMAL", "FEASIBLE")
    assert sol["validation_status"] == "PASS"

    sessions = mem_db.query(TimetableSession).filter_by(timetable_version_id=sol["version_id"]).all()

    # SY IT201 & IT202 must both be placed in Saturday 15:00-17:00
    sy_sessions = [
        s for s in sessions
        if s.scheduling_requirement and s.scheduling_requirement.course_component.course_offering.course.course_code in ("IT201", "IT202")
    ]
    assert len(sy_sessions) == 2
    assert all(s.day_of_week == "Saturday" and s.start_time >= dt_time(15, 0) for s in sy_sessions), (
        f"Expected SY sessions on Saturday >= 15:00, got: {[(s.day_of_week, s.start_time) for s in sy_sessions]}"
    )

    # TY regular IT301 must be on Saturday < 15:00 (never overlapping Scholastic Aptitude-II 15:00-17:00)
    ty_sessions = [
        s for s in sessions
        if s.scheduling_requirement and s.scheduling_requirement.course_component.course_offering.course.course_code == "IT301"
    ]
    assert len(ty_sessions) == 1
    assert all(s.day_of_week == "Saturday" and s.end_time <= dt_time(15, 0) for s in ty_sessions), (
        f"Regular TY IT301 overlapped Saturday 15:00-17:00: {[(s.day_of_week, s.start_time, s.end_time) for s in ty_sessions]}"
    )

    # External Scholastic Aptitude-II must be persisted as CENTRAL_LOCKED on Saturday 15:00-17:00 for TY_ALL
    ext_locked = [
        s for s in sessions
        if s.lock_type == SessionLockType.CENTRAL_LOCKED
        and s.central_slot
        and "Scholastic Aptitude-II" in (s.central_slot.slot_name or "")
    ]
    assert len(ext_locked) == 1
    assert ext_locked[0].day_of_week == "Saturday"
    assert ext_locked[0].start_time == dt_time(15, 0)
    assert ext_locked[0].end_time == dt_time(17, 0)
    assert any(sg.student_group.group_code == "TY_ALL" for sg in ext_locked[0].session_groups)


def test_calendar_overflow_and_practical_min_sessions(mem_db, tmp_path, monkeypatch):
    """
    Verifies:
    1. compute_instructional_weekday_counts computes exact Mon..Sat instructional days from an Academic Calendar.
    2. build_multimodal_attachments slices multi-page PDFs (>12 pages) cleanly.
    3. CPSATScheduler avoids days with < min_practical_sessions (Friday=9 < 10) for labs and
       plans 17:00-17:30 overflow slots when 3-credit theory courses fall below 36 semester lectures.
    """
    from pypdf import PdfWriter
    from app.parser.llm_document_analyzer import (
        build_multimodal_attachments, compute_instructional_weekday_counts
    )
    from app.exporters.pdf_timetable import PDFTimetableExporter

    cal_counts = compute_instructional_weekday_counts({
        "semester_start": "2026-12-21",
        "instructional_end": "2027-03-13",
        "exam_windows": [{"name": "MSE", "start": "2027-01-27", "end": "2027-02-02"}],
        "holidays": ["2026-12-25", "2027-01-26", "2027-02-19", "2027-03-06"],
    })
    assert cal_counts["weekday_counts"] == {
        "Monday": 11, "Tuesday": 10, "Wednesday": 11, "Thursday": 11, "Friday": 9, "Saturday": 10
    }

    big_pdf = tmp_path / "curriculum_16p.pdf"
    pw = PdfWriter()
    for _ in range(16):
        pw.add_blank_page(width=200, height=200)
    with open(big_pdf, "wb") as f:
        pw.write(f)
    atts_big = build_multimodal_attachments(str(big_pdf), "")
    assert len(atts_big) == 1 and atts_big[0]["mime_type"] == "application/pdf"

    dept = Department(dept_code="IT", dept_name="IT")
    mem_db.add(dept)
    mem_db.flush()
    ay = AcademicYear(year_label="2026-27", semester="SEM-II", is_active=True)
    mem_db.add(ay)
    mem_db.flush()
    proj = TimetableProject(
        name="Calendar & Overflow Test",
        academic_year_id=ay.id,
        department_id=dept.id,
        semester="SEM-II",
        working_days=["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"],
    )
    mem_db.add(proj)
    mem_db.flush()

    f1 = Faculty(department_id=dept.id, primary_code="FAC1", full_name="Prof. One", max_weekly_load_hours=18)
    f2 = Faculty(department_id=dept.id, primary_code="FAC2", full_name="Prof. Two", max_weekly_load_hours=18)
    mem_db.add_all([f1, f2])
    mem_db.flush()

    cr1 = Room(room_code="CR1", room_name="Classroom 1", room_type="CLASSROOM", seating_capacity=70)
    lab1 = Room(room_code="LAB1", room_name="Lab 1", room_type="LABORATORY", seating_capacity=30)
    mem_db.add_all([cr1, lab1])
    mem_db.flush()

    g_sy = StudentGroup(academic_year_id=ay.id, group_type=GroupType.FULL_COHORT, group_code="SY_ALL", group_name="SY", estimated_size=60)
    g_sy_b1 = StudentGroup(academic_year_id=ay.id, group_type=GroupType.PRACTICAL_BATCH, group_code="SY_B1", group_name="SY B1", estimated_size=20)
    mem_db.add_all([g_sy, g_sy_b1])
    mem_db.flush()

    c_th = Course(course_code="CI2022", course_title="Algorithms")
    c_lab = Course(course_code="CI218", course_title="Algorithms Lab")
    mem_db.add_all([c_th, c_lab])
    mem_db.flush()

    for c_obj, grp, ctype, hrs, fac_obj in [
        (c_th, g_sy, ComponentType.THEORY, 3, f1),
        (c_lab, g_sy_b1, ComponentType.PRACTICAL, 2, f2),
    ]:
        off = CourseOffering(project_id=proj.id, academic_year_id=ay.id, course_id=c_obj.id, student_group_id=grp.id)
        mem_db.add(off)
        mem_db.flush()
        dur = 120 if ctype == ComponentType.PRACTICAL else 60
        freq = 1 if ctype == ComponentType.PRACTICAL else hrs
        comp = CourseComponent(course_offering_id=off.id, component_type=ctype, total_component_hours=hrs)
        mem_db.add(comp)
        mem_db.flush()
        pat = SessionPattern(course_component_id=comp.id, weekly_frequency=freq, session_duration_minutes=dur, is_consecutive_block=(dur == 120))
        mem_db.add(pat)
        mem_db.flush()
        for i in range(1, freq + 1):
            mem_db.add(SchedulingRequirement(project_id=proj.id, course_component_id=comp.id, session_pattern_id=pat.id, target_student_group_id=grp.id, session_index_in_week=i))
        mem_db.add(TeachingAllocation(project_id=proj.id, course_component_id=comp.id, faculty_id=fac_obj.id, target_student_group_id=grp.id, allocated_weekly_hours=hrs, is_primary_instructor=True))
    mem_db.commit()

    def _mock_gemini(**kwargs):
        return json.dumps({
            "summary": "Calendar + 36 lectures + 5-5:30 PM overflow + 10-12 practicals + specific Saturdays.",
            "fy_faculty_fixed_slots": [],
            "faculty_unavailability": [],
            "fixed_room_assignments": [],
            "fixed_course_slots": [],
            "other_constraints": [
                {
                    "title": "Min 36 lectures per 3-credit theory",
                    "category": "CUSTOM_CONSTRAINT",
                    "severity": "HARD_CONSTRAINT",
                    "rule_type": "min_total_sessions",
                    "description": "Minimum 36 lectures for 3-credit theory.",
                    "params": {"component_type": "THEORY", "credits": 3, "min_sessions": 36}
                },
                {
                    "title": "Overflow 5 PM to 5:30 PM",
                    "category": "CUSTOM_CONSTRAINT",
                    "severity": "HARD_CONSTRAINT",
                    "rule_type": "overflow_slot",
                    "description": "Plan 17:00-17:30 overflow lecture if < 36 lectures fit.",
                    "params": {"start_time": "17:00", "end_time": "17:30", "applicable_credits": 3}
                },
                {
                    "title": "10 to 12 practical sessions",
                    "category": "CUSTOM_CONSTRAINT",
                    "severity": "HARD_CONSTRAINT",
                    "rule_type": "min_total_sessions",
                    "description": "10 to 12 practical sessions per lab.",
                    "params": {"component_type": "PRACTICAL", "min_sessions": 10, "max_sessions": 12}
                }
            ],
            "academic_calendar": {
                "semester_start": "2026-12-21",
                "instructional_end": "2027-03-13",
                "exam_windows": [{"name": "MSE", "start": "2027-01-27", "end": "2027-02-02"}],
                "holidays": ["2026-12-25", "2027-01-26", "2027-02-19", "2027-03-06"]
            },
            "ambiguities": []
        })

    cal_txt = tmp_path / "cal_rules.txt"
    cal_txt.write_text("Sem II: 2026-12-21 to 2027-03-13; min 36 lectures; 17:00-17:30 overflow; 10-12 labs.", encoding="utf-8")
    monkeypatch.setattr("app.parser.llm_document_analyzer.settings.GEMINI_API_KEY", "test_key_placeholder")
    monkeypatch.setattr("app.parser.llm_document_analyzer.call_gemini_llm", _mock_gemini)

    res_llm = analyze_document_with_llm(db=mem_db, file_path=str(cal_txt), doc_type="constraints", dept_code="IT", project_id=proj.id)
    assert res_llm["status"] == "ANALYZED"
    assert res_llm["counts"]["compiled_constraint_rules"] == 4

    sched = CPSATScheduler(db=mem_db, academic_year_id=ay.id, department_id=dept.id)
    sol = sched.build_and_solve(
        time_limit_seconds=15.0,
        project_id=proj.id,
        constraint_config={"saturday_mode": "FULL_DAY_SATURDAY", "avoid_saturday": False}
    )
    assert sol["solver_status"] in ("OPTIMAL", "FEASIBLE")
    assert sol["validation_status"] == "PASS"

    sessions = mem_db.query(TimetableSession).filter_by(timetable_version_id=sol["version_id"]).all()
    lab_sess = [s for s in sessions if s.scheduling_requirement.course_component.component_type == ComponentType.PRACTICAL]
    assert len(lab_sess) == 1
    assert lab_sess[0].day_of_week != "Friday", "Lab placed on Friday (only 9 sessions < 10)"

    ver = mem_db.query(TimetableVersion).filter_by(id=sol["version_id"]).first()
    comp_rep = (ver.soft_objective_metrics or {}).get("calendar_compliance", {})
    assert comp_rep["theory_courses"][0]["total_planned_lectures"] >= 36
    assert comp_rep["practical_courses"][0]["planned_sessions"] >= 10
    assert len(comp_rep.get("saturday_schedule") or []) == 10
    assert len(comp_rep["theory_courses"][0].get("saturday_makeups") or []) >= 3

    # Verify PDF exporter handles booklet generation cleanly
    exporter = PDFTimetableExporter(mem_db, sol["version_id"])
    pdf_bytes = exporter.export_master_booklet_pdf().getvalue()
    assert pdf_bytes.startswith(b"%PDF") and len(pdf_bytes) > 5000



