import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from datetime import time
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.core.database import Base
from app.models import (
    AcademicYear, StudentGroup, StudentGroupMembership, GroupType,
    Department, Faculty, FacultyType, Room, CentralSlot, CentralSlotScope,
    Course, CourseOffering, CourseComponent, SessionPattern, ComponentType,
    SchedulingRequirement, TimetableVersion, TimetableSession, SessionFaculty, SessionStudentGroup,
    TimetableLifecycle, SessionLockType
)
from app.validator.independent_validator import IndependentValidator

@pytest.fixture
def test_db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    # Seed base test fixtures
    ay = AcademicYear(year_label="2026-27", semester="SEM-I")
    dept = Department(dept_code="IT", dept_name="IT Dept")
    session.add_all([ay, dept])
    session.commit()

    # Groups: SY_ALL with batches I1, I2
    sy = StudentGroup(academic_year_id=ay.id, group_type=GroupType.FULL_COHORT, group_code="SY_ALL", group_name="SY IT", estimated_size=70)
    i1 = StudentGroup(academic_year_id=ay.id, group_type=GroupType.PRACTICAL_BATCH, group_code="SY_I1", group_name="Batch I1", estimated_size=18)
    i2 = StudentGroup(academic_year_id=ay.id, group_type=GroupType.PRACTICAL_BATCH, group_code="SY_I2", group_name="Batch I2", estimated_size=18)
    session.add_all([sy, i1, i2])
    session.commit()

    session.add_all([
        StudentGroupMembership(parent_group_id=sy.id, child_group_id=i1.id),
        StudentGroupMembership(parent_group_id=sy.id, child_group_id=i2.id),
    ])

    # Faculty: ACA, DSB, MSK (On leave)
    aca = Faculty(department_id=dept.id, primary_code="ACA", full_name="Dr. A. C. Adamuthe")
    dsb = Faculty(department_id=dept.id, primary_code="DSB", full_name="Dr. D. S. Bhosale")
    msk = Faculty(department_id=dept.id, primary_code="MSK", full_name="Prof. M. S. Kanase", is_on_leave=True)

    # Rooms: CR-26 (Classroom, 75), IL1 (Lab, 25)
    cr26 = Room(room_code="CR-26", room_name="Classroom 26", room_type="CLASSROOM", seating_capacity=75)
    il1 = Room(room_code="IL1", room_name="IT Lab 1", room_type="LABORATORY", seating_capacity=25)

    # Version
    version = TimetableVersion(academic_year_id=ay.id, version_number=1, lifecycle_status=TimetableLifecycle.DRAFT)

    session.add_all([aca, dsb, msk, cr26, il1, version])
    session.commit()

    yield session
    session.close()

def test_validator_clean_valid_schedule(test_db):
    # Two disjoint batches at the same time in different labs -> PASS
    v = test_db.query(TimetableVersion).first()
    il1 = test_db.query(Room).filter_by(room_code="IL1").first()
    aca = test_db.query(Faculty).filter_by(primary_code="ACA").first()
    i1 = test_db.query(StudentGroup).filter_by(group_code="SY_I1").first()

    # Monday 10:00 - 11:00
    s1 = TimetableSession(timetable_version_id=v.id, day_of_week="Monday", start_time=time(10, 0), end_time=time(11, 0), duration_minutes=60, room_id=il1.id)
    test_db.add(s1)
    test_db.commit()
    test_db.add(SessionFaculty(timetable_session_id=s1.id, faculty_id=aca.id))
    test_db.add(SessionStudentGroup(timetable_session_id=s1.id, student_group_id=i1.id))
    test_db.commit()

    validator = IndependentValidator(test_db, v.id)
    report = validator.validate()
    assert report["overall_status"] == "PASS"
    assert report["faculty_conflicts_count"] == 0
    assert report["student_conflicts_count"] == 0
    assert report["room_conflicts_count"] == 0

def test_validator_catches_faculty_overlap(test_db):
    # Same faculty scheduled in two rooms at the same time -> FAIL
    v = test_db.query(TimetableVersion).first()
    cr26 = test_db.query(Room).filter_by(room_code="CR-26").first()
    il1 = test_db.query(Room).filter_by(room_code="IL1").first()
    aca = test_db.query(Faculty).filter_by(primary_code="ACA").first()
    i1 = test_db.query(StudentGroup).filter_by(group_code="SY_I1").first()
    i2 = test_db.query(StudentGroup).filter_by(group_code="SY_I2").first()

    s1 = TimetableSession(timetable_version_id=v.id, day_of_week="Monday", start_time=time(10, 0), end_time=time(11, 0), duration_minutes=60, room_id=cr26.id)
    s2 = TimetableSession(timetable_version_id=v.id, day_of_week="Monday", start_time=time(10, 30), end_time=time(11, 30), duration_minutes=60, room_id=il1.id)
    test_db.add_all([s1, s2])
    test_db.commit()

    test_db.add(SessionFaculty(timetable_session_id=s1.id, faculty_id=aca.id))
    test_db.add(SessionStudentGroup(timetable_session_id=s1.id, student_group_id=i1.id))
    test_db.add(SessionFaculty(timetable_session_id=s2.id, faculty_id=aca.id))
    test_db.add(SessionStudentGroup(timetable_session_id=s2.id, student_group_id=i2.id))
    test_db.commit()

    validator = IndependentValidator(test_db, v.id)
    report = validator.validate()
    assert report["overall_status"] == "FAIL"
    assert report["faculty_conflicts_count"] == 1
    assert report["details"]["faculty_conflicts"][0]["faculty_code"] == "ACA"

def test_validator_catches_student_hierarchy_overlap(test_db):
    # Full cohort lecture (SY_ALL) overlaps with batch lab (SY_I1) -> FAIL
    v = test_db.query(TimetableVersion).first()
    cr26 = test_db.query(Room).filter_by(room_code="CR-26").first()
    il1 = test_db.query(Room).filter_by(room_code="IL1").first()
    aca = test_db.query(Faculty).filter_by(primary_code="ACA").first()
    dsb = test_db.query(Faculty).filter_by(primary_code="DSB").first()
    sy = test_db.query(StudentGroup).filter_by(group_code="SY_ALL").first()
    i1 = test_db.query(StudentGroup).filter_by(group_code="SY_I1").first()

    s1 = TimetableSession(timetable_version_id=v.id, day_of_week="Tuesday", start_time=time(10, 0), end_time=time(11, 0), duration_minutes=60, room_id=cr26.id)
    s2 = TimetableSession(timetable_version_id=v.id, day_of_week="Tuesday", start_time=time(10, 0), end_time=time(11, 0), duration_minutes=60, room_id=il1.id)
    test_db.add_all([s1, s2])
    test_db.commit()

    test_db.add(SessionFaculty(timetable_session_id=s1.id, faculty_id=aca.id))
    test_db.add(SessionStudentGroup(timetable_session_id=s1.id, student_group_id=sy.id))

    test_db.add(SessionFaculty(timetable_session_id=s2.id, faculty_id=dsb.id))
    test_db.add(SessionStudentGroup(timetable_session_id=s2.id, student_group_id=i1.id))
    test_db.commit()

    validator = IndependentValidator(test_db, v.id)
    report = validator.validate()
    assert report["overall_status"] == "FAIL"
    assert report["student_conflicts_count"] == 1

def test_validator_catches_lunch_break_violation(test_db):
    # Session overlapping 12:00 PM - 12:45 PM -> FAIL
    v = test_db.query(TimetableVersion).first()
    cr26 = test_db.query(Room).filter_by(room_code="CR-26").first()
    aca = test_db.query(Faculty).filter_by(primary_code="ACA").first()
    i1 = test_db.query(StudentGroup).filter_by(group_code="SY_I1").first()

    # 11:30 - 12:30 (overlaps lunch)
    s1 = TimetableSession(timetable_version_id=v.id, day_of_week="Wednesday", start_time=time(11, 30), end_time=time(12, 30), duration_minutes=60, room_id=cr26.id)
    test_db.add(s1)
    test_db.commit()
    test_db.add(SessionFaculty(timetable_session_id=s1.id, faculty_id=aca.id))
    test_db.add(SessionStudentGroup(timetable_session_id=s1.id, student_group_id=i1.id))
    test_db.commit()

    validator = IndependentValidator(test_db, v.id)
    report = validator.validate()
    assert report["overall_status"] == "FAIL"
    assert report["break_violations_count"] >= 1

def test_validator_catches_leave_faculty(test_db):
    # Session assigned to faculty on leave (MSK) -> FAIL
    v = test_db.query(TimetableVersion).first()
    cr26 = test_db.query(Room).filter_by(room_code="CR-26").first()
    msk = test_db.query(Faculty).filter_by(primary_code="MSK").first()
    i1 = test_db.query(StudentGroup).filter_by(group_code="SY_I1").first()

    s1 = TimetableSession(timetable_version_id=v.id, day_of_week="Thursday", start_time=time(10, 0), end_time=time(11, 0), duration_minutes=60, room_id=cr26.id)
    test_db.add(s1)
    test_db.commit()
    test_db.add(SessionFaculty(timetable_session_id=s1.id, faculty_id=msk.id))
    test_db.add(SessionStudentGroup(timetable_session_id=s1.id, student_group_id=i1.id))
    test_db.commit()

    validator = IndependentValidator(test_db, v.id)
    report = validator.validate()
    assert report["overall_status"] == "FAIL"
    assert report["leave_violations_count"] == 1
    assert report["details"]["leave_violations"][0]["faculty_code"] == "MSK"

def test_validator_catches_central_slot_conflict(test_db):
    # Department lecture during locked central mentoring slot -> FAIL
    v = test_db.query(TimetableVersion).first()
    ay = test_db.query(AcademicYear).first()
    cr26 = test_db.query(Room).filter_by(room_code="CR-26").first()
    aca = test_db.query(Faculty).filter_by(primary_code="ACA").first()
    sy = test_db.query(StudentGroup).filter_by(group_code="SY_ALL").first()

    # Create locked Central Slot: Mentoring Wednesday 11:00 - 12:00 for SY_ALL
    cs = CentralSlot(academic_year_id=ay.id, slot_name="Mentoring", day_of_week="Wednesday", start_time=time(11, 0), end_time=time(12, 0))
    test_db.add(cs)
    test_db.flush()
    scope = CentralSlotScope(central_slot_id=cs.id, restricted_student_group_id=sy.id)
    test_db.add(scope)
    test_db.commit()

    # Ordinary session for SY scheduled on Wednesday 11:00 - 12:00
    s1 = TimetableSession(timetable_version_id=v.id, day_of_week="Wednesday", start_time=time(11, 0), end_time=time(12, 0), duration_minutes=60, room_id=cr26.id)
    test_db.add(s1)
    test_db.commit()
    test_db.add(SessionFaculty(timetable_session_id=s1.id, faculty_id=aca.id))
    test_db.add(SessionStudentGroup(timetable_session_id=s1.id, student_group_id=sy.id))
    test_db.commit()

    validator = IndependentValidator(test_db, v.id)
    report = validator.validate()
    assert report["overall_status"] == "FAIL"
    assert report["central_slot_violations_count"] == 1

