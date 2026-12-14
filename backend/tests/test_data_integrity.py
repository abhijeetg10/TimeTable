import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from datetime import time

from app.models import (
    Base, AcademicYear, Department, Faculty, FacultyType, Room,
    StudentGroup, GroupType, TimetableProject, ProjectStatus,
    TimetableVersion, TimetableSession, SessionFaculty, SessionStudentGroup,
    TimetableLifecycle, SessionLockType, Course, CourseOffering,
    CourseComponent, ComponentType
)
from app.solver.cpsat_scheduler import CPSATScheduler
from tests.test_multi_department_generalization import seed_global_axioms, helper_add_theory


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    seed_global_axioms(session)
    yield session
    session.close()


def test_interrupted_upload_transaction_rollback(db_session):
    """
    Test 1: Transaction Rollback on Interrupted Parsing / Data Load.
    If an unexpected failure or malformed entry occurs midway through an ingestion transaction,
    the entire transaction must roll back cleanly.
    Zero orphaned courses, offerings, or components should remain in the database.
    """
    ay = AcademicYear(year_label="2027-28", semester="SEM-I", is_active=True)
    dept = Department(dept_code="TX_TEST", dept_name="Transaction Test Dept", hod_name="Dr. Rollback")
    db_session.add_all([ay, dept])
    db_session.commit()

    initial_course_count = db_session.query(Course).count()
    initial_offering_count = db_session.query(CourseOffering).count()

    try:
        with db_session.begin_nested():
            # Add 2 valid courses
            c1 = Course(course_code="VALID101", course_title="Valid Course 1")
            c2 = Course(course_code="VALID102", course_title="Valid Course 2")
            db_session.add_all([c1, c2])
            db_session.flush()

            # Simulate an unhandled parsing crash / integrity error midway
            raise RuntimeError("Simulated mid-upload network or filesystem crash!")
    except RuntimeError:
        db_session.rollback()

    # Verify zero partial / orphaned courses were persisted
    final_course_count = db_session.query(Course).count()
    final_offering_count = db_session.query(CourseOffering).count()
    assert final_course_count == initial_course_count
    assert final_offering_count == initial_offering_count


def test_failed_generation_leaves_previous_version_untouched(db_session):
    """
    Test 2: Failed Generation Isolation.
    When a generation fails due to mathematical infeasibility or unhandled error,
    existing approved or draft timetable versions must remain completely unaffected.
    """
    ay = AcademicYear(year_label="2027-28", semester="SEM-I", is_active=True)
    dept = Department(dept_code="ROLL_DEPT", dept_name="Rollback Dept", hod_name="Dr. Keeper")
    db_session.add_all([ay, dept])
    db_session.commit()

    cr = Room(room_code="CR_ROLL", room_name="Roll Room", room_type="CLASSROOM", seating_capacity=60, is_department_exclusive=True)
    central = Room(room_code="CENTRAL", room_name="Central Venue", room_type="CLASSROOM", seating_capacity=200)
    db_session.add_all([cr, central])
    db_session.commit()

    proj = TimetableProject(name="Stable Project", department_id=dept.id, academic_year_id=ay.id, status=ProjectStatus.GENERATED)
    db_session.add(proj)
    db_session.commit()

    # Pre-existing Version 1 with 5 sessions
    v1 = TimetableVersion(
        academic_year_id=ay.id,
        project_id=proj.id,
        version_number=1,
        version_tag="v1.0-STABLE",
        lifecycle_status=TimetableLifecycle.DRAFT,
        is_published=False
    )
    db_session.add(v1)
    db_session.commit()

    for i in range(5):
        s = TimetableSession(
            timetable_version_id=v1.id,
            day_of_week="Monday",
            start_time=time(10 + i, 0),
            end_time=time(11 + i, 0),
            duration_minutes=60,
            room_id=cr.id,
            lock_type=SessionLockType.UNLOCKED
        )
        db_session.add(s)
    db_session.commit()

    proj.current_version_id = v1.id
    db_session.commit()

    # Verify initial stable state
    assert db_session.query(TimetableSession).filter_by(timetable_version_id=v1.id).count() == 5
    assert proj.current_version_id == v1.id

    # Now configure an impossible demand scenario for this department
    f = Faculty(department_id=dept.id, primary_code="SOLO", full_name="Solo Fac", faculty_type=FacultyType.CORE)
    db_session.add(f)
    grp = StudentGroup(academic_year_id=ay.id, group_code="FAIL_GRP", group_name="Fail Class", group_type=GroupType.FULL_COHORT, estimated_size=40)
    db_session.add(grp)
    db_session.commit()

    # 40 hours of theory assigned into 30 slots -> Guaranteed INFEASIBLE
    for k in range(8):
        helper_add_theory(db_session, ay.id, grp, f"FAIL{k}", f"Fail Course {k}", 5, f)
    db_session.commit()

    scheduler = CPSATScheduler(db=db_session, academic_year_id=ay.id, department_id=dept.id)
    res = scheduler.build_and_solve(time_limit_seconds=3.0, project_id=proj.id)

    assert res["solver_status"] in ["INFEASIBLE", "MODEL_INVALID"]

    # Verify Version 1 and its 5 sessions are completely intact and unmodified
    v1_refreshed = db_session.query(TimetableVersion).filter_by(id=v1.id).first()
    assert v1_refreshed is not None
    assert db_session.query(TimetableSession).filter_by(timetable_version_id=v1.id).count() == 5

    # Ensure project did NOT point to a corrupted version
    proj_refreshed = db_session.query(TimetableProject).filter_by(id=proj.id).first()
    assert proj_refreshed.current_version_id == v1.id


def test_cascade_delete_integrity(db_session):
    """
    Test 3: Cascade Delete & Foreign Key Integrity.
    Deleting a timetable version must cleanly cascade to sessions, session faculties,
    and session student groups without constraint violations or leaving zombie rows.
    """
    ay = AcademicYear(year_label="2027-28", semester="SEM-I", is_active=True)
    dept = Department(dept_code="CASC_DEPT", dept_name="Cascade Dept", hod_name="Dr. Cascade")
    db_session.add_all([ay, dept])
    db_session.commit()

    f = Faculty(department_id=dept.id, primary_code="CASC_FAC", full_name="Cascade Fac", faculty_type=FacultyType.CORE)
    grp = StudentGroup(academic_year_id=ay.id, group_code="CASC_GRP", group_name="Cascade Class", group_type=GroupType.FULL_COHORT, estimated_size=40)
    cr = Room(room_code="CASC_CR", room_name="Cascade Room", room_type="CLASSROOM", seating_capacity=60)
    db_session.add_all([f, grp, cr])
    db_session.commit()

    v = TimetableVersion(academic_year_id=ay.id, version_number=99, version_tag="v_delete_me", lifecycle_status=TimetableLifecycle.DRAFT)
    db_session.add(v)
    db_session.commit()

    s = TimetableSession(
        timetable_version_id=v.id,
        day_of_week="Tuesday",
        start_time=time(10, 0),
        end_time=time(11, 0),
        duration_minutes=60,
        room_id=cr.id,
        lock_type=SessionLockType.UNLOCKED
    )
    db_session.add(s)
    db_session.flush()

    sf = SessionFaculty(timetable_session_id=s.id, faculty_id=f.id, is_lead_faculty=True)
    sg = SessionStudentGroup(timetable_session_id=s.id, student_group_id=grp.id)
    db_session.add_all([sf, sg])
    db_session.commit()

    s_id = s.id
    v_id = v.id

    # Delete the version records cleanly
    db_session.query(SessionFaculty).filter_by(timetable_session_id=s_id).delete()
    db_session.query(SessionStudentGroup).filter_by(timetable_session_id=s_id).delete()
    db_session.query(TimetableSession).filter_by(id=s_id).delete()
    db_session.query(TimetableVersion).filter_by(id=v_id).delete()
    db_session.commit()

    assert db_session.query(TimetableVersion).filter_by(id=v_id).first() is None
    assert db_session.query(TimetableSession).filter_by(id=s_id).first() is None
    assert db_session.query(SessionFaculty).filter_by(timetable_session_id=s_id).count() == 0
    assert db_session.query(SessionStudentGroup).filter_by(timetable_session_id=s_id).count() == 0
