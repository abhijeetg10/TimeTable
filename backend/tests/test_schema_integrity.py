import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from datetime import time
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.core.database import Base
from app.models import (
    AcademicYear, TimetablePeriod, StudentGroup, StudentGroupMembership, GroupType,
    Department, Faculty, FacultyAlias, FacultyType,
    Course, CourseOffering, CourseComponent, SessionPattern, ComponentType,
    TeachingAllocation, SchedulingRequirement,
    ElectiveTrack, ElectiveOption,
    ProjectActivity, ProjectGroup,
    CentralSlot, CentralSlotScope,
    Room, TimetableVersion, TimetableSession, SessionFaculty, SessionStudentGroup,
    ValidationRun, VerificationFlag, ExcelSourceRecord, VerificationStatus,
    TimetableLifecycle, SolverOutcome, SessionLockType
)

@pytest.fixture
def db_session():
    # In-memory SQLite engine for tests
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()

def test_source_traceability_and_verification_flags(db_session):
    # Test recording an Excel cell and flagging an ambiguity
    src = ExcelSourceRecord(
        source_filename="Load Sheet.xlsx",
        worksheet_name="2026-27-Faculty Load ",
        cell_row=48,
        cell_col=4,
        cell_coordinate="R48C04",
        raw_value="SH1914",
        extracted_data_type="str"
    )
    db_session.add(src)
    db_session.commit()

    flag = VerificationFlag(
        source_record_id=src.id,
        entity_table="courses",
        entity_id=1,
        field_name="course_code",
        flag_type="TYPO_CODE",
        verification_status=VerificationStatus.NEEDS_CONFIRMATION,
        system_notes="PE-I-NOSQL course code SH1914 matches FY PPS Lab. Flagged for admin verification."
    )
    db_session.add(flag)
    db_session.commit()

    retrieved = db_session.query(VerificationFlag).first()
    assert retrieved.verification_status == VerificationStatus.NEEDS_CONFIRMATION
    assert retrieved.source_record.cell_coordinate == "R48C04"
    assert retrieved.source_record.raw_value == "SH1914"

def test_student_group_hierarchy_and_batch_partitioning(db_session):
    # Test SY IT -> Batches I1, I2, I3, I4 DAG structure
    ay = AcademicYear(year_label="2026-27", semester="SEM-I", is_active=True)
    db_session.add(ay)
    db_session.commit()

    sy_cohort = StudentGroup(
        academic_year_id=ay.id,
        group_type=GroupType.FULL_COHORT,
        group_code="SY_IT",
        group_name="Second Year B.Tech IT",
        estimated_size=72
    )
    db_session.add(sy_cohort)
    db_session.commit()

    batches = []
    for b_code in ["SY_I1", "SY_I2", "SY_I3", "SY_I4"]:
        b = StudentGroup(
            academic_year_id=ay.id,
            group_type=GroupType.PRACTICAL_BATCH,
            group_code=b_code,
            group_name=f"Batch {b_code}",
            estimated_size=18
        )
        db_session.add(b)
        db_session.commit()
        batches.append(b)
        # Link to parent SY IT
        membership = StudentGroupMembership(
            parent_group_id=sy_cohort.id,
            child_group_id=b.id,
            is_exclusive_partition=True
        )
        db_session.add(membership)

    db_session.commit()

    # Query children of SY_IT
    children = db_session.query(StudentGroupMembership).filter_by(parent_group_id=sy_cohort.id).all()
    assert len(children) == 4
    child_codes = [c.child_group.group_code for c in children]
    assert "SY_I1" in child_codes
    assert "SY_I4" in child_codes

def test_faculty_aliases_resolution(db_session):
    # Test alias resolution: 'SSP' and 'Mrs.S.P.Patil' resolve to Prof. S. P. Patil
    dept = Department(dept_code="IT", dept_name="Information Technology", hod_name="Dr. A. C. Adamuthe")
    db_session.add(dept)
    db_session.commit()

    fac = Faculty(
        department_id=dept.id,
        primary_code="SPP",
        full_name="Prof. S. P. Patil",
        faculty_type=FacultyType.CORE,
        max_weekly_load_hours=18
    )
    db_session.add(fac)
    db_session.commit()

    alias1 = FacultyAlias(faculty_id=fac.id, alias_string="SSP", context_note="Sheet title initial variation")
    alias2 = FacultyAlias(faculty_id=fac.id, alias_string="Mrs.S.P.Patil", context_note="Personal timetable sheet header")
    db_session.add_all([alias1, alias2])
    db_session.commit()

    # Resolve 'SSP'
    resolved = db_session.query(FacultyAlias).filter_by(alias_string="SSP").first()
    assert resolved is not None
    assert resolved.faculty.primary_code == "SPP"
    assert resolved.faculty.full_name == "Prof. S. P. Patil"

def test_course_components_and_session_patterns(db_session):
    # Test practical course component requires explicit session pattern (2x2h or 1x4h)
    ay = AcademicYear(year_label="2026-27", semester="SEM-I")
    dept = Department(dept_code="IT", dept_name="Information Technology")
    db_session.add_all([ay, dept])
    db_session.commit()

    group = StudentGroup(academic_year_id=ay.id, group_type=GroupType.FULL_COHORT, group_code="SY_IT", group_name="SY IT")
    course = Course(course_code="CI2052", course_title="Object Oriented Programming with Java Lab")
    db_session.add_all([group, course])
    db_session.commit()

    offering = CourseOffering(
        academic_year_id=ay.id,
        course_id=course.id,
        student_group_id=group.id,
        syllabus_weekly_lecture_hours=3,
        syllabus_weekly_practical_hours=4
    )
    db_session.add(offering)
    db_session.commit()

    # Create Practical component (4 hours total)
    comp = CourseComponent(
        course_offering_id=offering.id,
        component_type=ComponentType.PRACTICAL,
        total_component_hours=4
    )
    db_session.add(comp)
    db_session.commit()

    # Configure session pattern explicitly: 2 sessions of 120 mins each
    pattern = SessionPattern(
        course_component_id=comp.id,
        weekly_frequency=2,
        session_duration_minutes=120,
        is_consecutive_block=True,
        required_room_category="LABORATORY",
        pattern_status=VerificationStatus.VERIFIED
    )
    db_session.add(pattern)
    db_session.commit()

    assert comp.total_component_hours == 4
    assert pattern.weekly_frequency * (pattern.session_duration_minutes / 60) == 4

def test_multi_faculty_session_staffing(db_session):
    # Test practical session staffed by both lead faculty and lab assistant
    ay = AcademicYear(year_label="2026-27", semester="SEM-I")
    dept = Department(dept_code="IT", dept_name="Information Technology")
    db_session.add_all([ay, dept])
    db_session.commit()

    f1 = Faculty(department_id=dept.id, primary_code="RSP", full_name="Mrs. R. S. Patil")
    f2 = Faculty(department_id=dept.id, primary_code="PSP", full_name="Mrs. P. S. Patil", faculty_type=FacultyType.TEACHING_ASSISTANT)
    room = Room(room_code="IL1", room_name="IT Lab 1", room_type="LABORATORY", seating_capacity=25)
    version = TimetableVersion(academic_year_id=ay.id, version_number=1, lifecycle_status=TimetableLifecycle.DRAFT)
    db_session.add_all([f1, f2, room, version])
    db_session.commit()

    session = TimetableSession(
        timetable_version_id=version.id,
        day_of_week="Monday",
        start_time=time(10, 0),
        end_time=time(12, 0),
        duration_minutes=120,
        room_id=room.id,
        lock_type=SessionLockType.UNLOCKED
    )
    db_session.add(session)
    db_session.commit()

    sf1 = SessionFaculty(timetable_session_id=session.id, faculty_id=f1.id, is_lead_faculty=True)
    sf2 = SessionFaculty(timetable_session_id=session.id, faculty_id=f2.id, is_lead_faculty=False)
    db_session.add_all([sf1, sf2])
    db_session.commit()

    assigned_staff = db_session.query(SessionFaculty).filter_by(timetable_session_id=session.id).all()
    assert len(assigned_staff) == 2
    codes = [s.faculty.primary_code for s in assigned_staff]
    assert "RSP" in codes and "PSP" in codes

