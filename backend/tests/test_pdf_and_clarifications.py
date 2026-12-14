import pytest
from sqlalchemy.orm import Session
from app.api.v1.clarifications import get_project_clarifications, resolve_clarification, ResolveClarificationRequest

from app.main import app
from app.core.database import SessionLocal
from app.models import (
    AcademicYear, Department, Faculty, StudentGroup, Course, CourseOffering,
    CourseComponent, ComponentType, SessionPattern, SchedulingRequirement,
    TeachingAllocation, TimetableProject, Room, SchedulingRule, RuleCategory
)
from app.parser.pdf_loader import LLMPDFLoadSheetExtractor, run_pdf_normalization_pipeline
from app.solver.cpsat_scheduler import CPSATScheduler

@pytest.fixture
def db():
    session = SessionLocal()
    yield session
    session.close()


def test_llm_pdf_extractor_and_clarifications(db: Session):
    """
    Tests end-to-end PDF LLM extraction, fixed lab pinning,
    written constraints, and interactive user ambiguity resolution.
    """
    # 1. Setup Department & Project
    dept = db.query(Department).filter_by(dept_code="IT").first()
    if not dept:
        dept = Department(dept_code="IT", dept_name="Department of Information Technology", hod_name="Dr. HOD")
        db.add(dept)
        db.flush()

    ay = db.query(AcademicYear).filter_by(year_label="2026-27-PDF-TEST", semester="SEM-II").first()
    if not ay:
        ay = AcademicYear(year_label="2026-27-PDF-TEST", semester="SEM-II", is_active=False)
        db.add(ay)
        db.flush()

    proj = TimetableProject(
        name="PDF Extraction Test Project",
        department_id=dept.id,
        academic_year_id=ay.id,
        semester="SEM-II",
        selected_classes=["TY"]
    )
    db.add(proj)
    db.flush()

    # 2. Mock LLM Data with fixed labs, written constraints, and user ambiguities
    mock_llm_data = {
        "department_name": "Information Technology",
        "department_code": "IT",
        "academic_year": "2026-27",
        "semester": "SEM-II",
        "faculty": [
            {"code": "FAC1", "name": "Dr. First Faculty", "max_workload": 18},
            {"code": "FAC2", "name": "Prof. Second Faculty", "max_workload": 18}
        ],
        "classes": [
            {"name": "TY", "batches": ["I1", "I2", "I3", "I4"], "student_count": 72}
        ],
        "courses": [
            {"code": "CS301", "name": "Advanced Operating Systems", "class_name": "TY", "theory_hours": 3, "practical_hours": 0, "project_hours": 0}
        ],
        "batchwise_allocations": [
            {
                "class_name": "TY",
                "batches": ["I1", "I2", "I3", "I4"],
                "subject_name": "Major Project",
                "subject_code": "PRJ301",
                "is_project": True,
                "total_hours_per_batch": 10,
                "total_sessions": 5,
                "session_duration_hours": 2,
                "batches_run_in_parallel": True,
                "faculty_split_per_batch": {
                    "I1": [{"faculty_code": "FAC1", "sessions": 3, "hours": 6}, {"faculty_code": "FAC2", "sessions": 2, "hours": 4}],
                    "I2": [{"faculty_code": "FAC1", "sessions": 3, "hours": 6}, {"faculty_code": "FAC2", "sessions": 2, "hours": 4}],
                    "I3": [{"faculty_code": "FAC1", "sessions": 3, "hours": 6}, {"faculty_code": "FAC2", "sessions": 2, "hours": 4}],
                    "I4": [{"faculty_code": "FAC1", "sessions": 3, "hours": 6}, {"faculty_code": "FAC2", "sessions": 2, "hours": 4}]
                }
            }
        ],
        "fixed_labs_and_rooms": [
            {
                "subject_code_or_name": "Major Project",
                "room_code": "L1",
                "room_type": "LABORATORY",
                "reason": "Footnote 3 in PDF indicates project labs conducted in L1"
            }
        ],
        "written_constraints": [
            {
                "title": "Faculty Day Preference",
                "category": "FACULTY_AVAILABILITY",
                "faculty_code": "FAC1",
                "rule_type": "ban_slot",
                "day": "Saturday",
                "description": "Footnote: Dr. First Faculty not available on Saturdays"
            }
        ],
        "ambiguities": [
            {
                "id": "clarif_room_1",
                "category": "ROOM_ALLOCATION",
                "title": "Laboratory Assignment for Operating Systems Lab",
                "question": "The document notes OS Lab requires Unix workstations. Confirm allocation to Lab L1 (Software Lab)?",
                "context": "Page 2 Note: 'Requires Linux environment'",
                "options": ["Assign to Lab L1 (Recommended)", "Assign to Lab L2", "Allow any available lab"],
                "recommended_option": "Assign to Lab L1 (Recommended)",
                "target_entity": "Advanced Operating Systems",
                "status": "PENDING"
            }
        ]
    }

    extractor = LLMPDFLoadSheetExtractor(db, "dummy.pdf")
    counts = extractor.apply_pdf_llm_extractions(ay, dept, mock_llm_data, project_id=proj.id)

    assert counts["faculty"] >= 2
    assert counts["courses"] >= 1
    assert counts["allocations"] >= 4
    assert counts["ambiguities"] == 1

    # Verify fixed room was pinned
    room_l1 = db.query(Room).filter_by(room_code="L1").first()
    assert room_l1 is not None

    reqs = db.query(SchedulingRequirement).join(CourseComponent).join(CourseOffering).join(Course).filter(
        Course.course_code == "PRJ301"
    ).all()
    assert len(reqs) > 0
    for r in reqs:
        assert r.preferred_room_id == room_l1.id

    db.commit()

    # 3. Test Clarification GET Endpoint
    c_data = get_project_clarifications(project_id=proj.id, db=db)
    assert c_data["total"] >= 1
    assert c_data["pending"] >= 1
    assert c_data["clarifications"][0]["id"] == "clarif_room_1"

    # 4. Test Clarification Resolve Endpoint
    res_data = resolve_clarification(
        project_id=proj.id,
        clarification_id="clarif_room_1",
        payload=ResolveClarificationRequest(selected_option="Assign to Lab L1 (Recommended)"),
        db=db
    )
    assert res_data["status"] == "SUCCESS"
    assert res_data["clarification"]["status"] == "RESOLVED"
    assert res_data["clarification"]["resolved_choice"] == "Assign to Lab L1 (Recommended)"

    # Verify project reflects resolved state
    c_data_after = get_project_clarifications(project_id=proj.id, db=db)
    assert c_data_after["pending"] == 0
    assert c_data_after["resolved"] >= 1
