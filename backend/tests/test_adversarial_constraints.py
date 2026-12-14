import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import (
    Base, AcademicYear, Department, Faculty, FacultyType, Room,
    StudentGroup, GroupType, StudentGroupMembership, Course,
    CourseComponent, ComponentType, SessionPattern, CourseOffering,
    SchedulingRequirement, TimetableProject, ProjectStatus, ElectiveTrack,
    ElectiveOption, TeachingAllocation, SessionLockType
)
from app.solver.cpsat_scheduler import CPSATScheduler, SolverOutcome
from tests.test_multi_department_generalization import seed_global_axioms, helper_add_theory, helper_add_lab


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    seed_global_axioms(session)
    yield session
    session.close()


def test_adversarial_classroom_shortage(db_session):
    """
    Adversarial Challenge 1: Severe Classroom Shortage.
    Demand: 2 distinct student cohorts require 20 lectures each (total 40 room-hours).
    Supply: Only 1 classroom exists in total (max 30 weekly periods = 5 days x 6 periods).
    Mathematically impossible (Pigeonhole principle: 40 hours into 30 slots).
    The solver MUST return INFEASIBLE or MODEL_INVALID, NEVER OPTIMAL/FEASIBLE.
    """
    ay = AcademicYear(year_label="2027-28", semester="SEM-I", is_active=True)
    dept = Department(dept_code="ADV_RO", dept_name="Adversarial Testing Dept", hod_name="Dr. Test")
    db_session.add_all([ay, dept])
    db_session.commit()

    f1 = Faculty(department_id=dept.id, primary_code="ADV_F1", full_name="Faculty 1", faculty_type=FacultyType.CORE)
    f2 = Faculty(department_id=dept.id, primary_code="ADV_F2", full_name="Faculty 2", faculty_type=FacultyType.CORE)
    f3 = Faculty(department_id=dept.id, primary_code="ADV_F3", full_name="Faculty 3", faculty_type=FacultyType.CORE)
    f4 = Faculty(department_id=dept.id, primary_code="ADV_F4", full_name="Faculty 4", faculty_type=FacultyType.CORE)
    db_session.add_all([f1, f2, f3, f4])

    # Exactly 1 classroom exists: max capacity 30 hours/week
    cr = Room(room_code="ONLY-CR", room_name="Only Classroom", room_type="CLASSROOM", seating_capacity=80, is_department_exclusive=True)
    central = Room(room_code="CENTRAL", room_name="Central Venue", room_type="CLASSROOM", seating_capacity=200)
    db_session.add_all([cr, central])
    db_session.commit()

    grp_a = StudentGroup(academic_year_id=ay.id, group_code="GRP_A", group_name="Class A", group_type=GroupType.FULL_COHORT, estimated_size=40)
    grp_b = StudentGroup(academic_year_id=ay.id, group_code="GRP_B", group_name="Class B", group_type=GroupType.FULL_COHORT, estimated_size=40)
    db_session.add_all([grp_a, grp_b])
    db_session.commit()

    # Cohort A needs 20 theory hours
    helper_add_theory(db_session, ay.id, grp_a, "ADV101", "Theory A1", 5, f1)
    helper_add_theory(db_session, ay.id, grp_a, "ADV102", "Theory A2", 5, f1)
    helper_add_theory(db_session, ay.id, grp_a, "ADV103", "Theory A3", 5, f1)
    helper_add_theory(db_session, ay.id, grp_a, "ADV104", "Theory A4", 5, f1)

    # Cohort B needs 20 theory hours
    helper_add_theory(db_session, ay.id, grp_b, "ADV105", "Theory B1", 5, f2)
    helper_add_theory(db_session, ay.id, grp_b, "ADV106", "Theory B2", 5, f2)
    helper_add_theory(db_session, ay.id, grp_b, "ADV107", "Theory B3", 5, f3)
    helper_add_theory(db_session, ay.id, grp_b, "ADV108", "Theory B4", 5, f4)

    db_session.commit()

    scheduler = CPSATScheduler(db=db_session, academic_year_id=ay.id, department_id=dept.id)
    result = scheduler.build_and_solve(time_limit_seconds=5.0)

    print("Result for Classroom Shortage:", result["solver_status"])
    assert result["solver_status"] in ["INFEASIBLE", "MODEL_INVALID"]
    assert result["solver_status"] not in ["OPTIMAL", "FEASIBLE"]


def test_adversarial_faculty_overload(db_session):
    """
    Adversarial Challenge 2: Faculty Load Exceeding Total Weekly Time Budget.
    Demand: A single faculty is assigned 35 hours of lectures.
    Available Slots: 5 days x 6 periods = 30 slots max.
    No faculty member can teach 35 hours in a 30-hour week.
    The solver MUST return INFEASIBLE or MODEL_INVALID.
    """
    ay = AcademicYear(year_label="2027-28", semester="SEM-I", is_active=True)
    dept = Department(dept_code="ADV_FAC", dept_name="Faculty Dept", hod_name="Dr. Fac")
    db_session.add_all([ay, dept])
    db_session.commit()

    solo_fac = Faculty(department_id=dept.id, primary_code="OVERLOADED", full_name="Dr. Overworked", faculty_type=FacultyType.CORE)
    db_session.add(solo_fac)

    # Enough rooms exist
    cr1 = Room(room_code="CR-1", room_name="Room 1", room_type="CLASSROOM", seating_capacity=80, is_department_exclusive=True)
    cr2 = Room(room_code="CR-2", room_name="Room 2", room_type="CLASSROOM", seating_capacity=80, is_department_exclusive=True)
    central = Room(room_code="CENTRAL", room_name="Central Venue", room_type="CLASSROOM", seating_capacity=200)
    db_session.add_all([cr1, cr2, central])
    db_session.commit()

    grp1 = StudentGroup(academic_year_id=ay.id, group_code="GRP_1", group_name="Class 1", group_type=GroupType.FULL_COHORT, estimated_size=40)
    grp2 = StudentGroup(academic_year_id=ay.id, group_code="GRP_2", group_name="Class 2", group_type=GroupType.FULL_COHORT, estimated_size=40)
    db_session.add_all([grp1, grp2])
    db_session.commit()

    # Assign 35 hours across 7 courses of 5 hours each to the same solo faculty
    helper_add_theory(db_session, ay.id, grp1, "OV1", "Course 1", 5, solo_fac)
    helper_add_theory(db_session, ay.id, grp1, "OV2", "Course 2", 5, solo_fac)
    helper_add_theory(db_session, ay.id, grp1, "OV3", "Course 3", 5, solo_fac)
    helper_add_theory(db_session, ay.id, grp1, "OV4", "Course 4", 5, solo_fac)
    helper_add_theory(db_session, ay.id, grp2, "OV5", "Course 5", 5, solo_fac)
    helper_add_theory(db_session, ay.id, grp2, "OV6", "Course 6", 5, solo_fac)
    helper_add_theory(db_session, ay.id, grp2, "OV7", "Course 7", 5, solo_fac)

    db_session.commit()

    scheduler = CPSATScheduler(db=db_session, academic_year_id=ay.id, department_id=dept.id)
    result = scheduler.build_and_solve(time_limit_seconds=5.0)

    print("Result for Faculty Overload:", result["solver_status"])
    assert result["solver_status"] in ["INFEASIBLE", "MODEL_INVALID"]


def test_adversarial_impossible_simultaneous_electives(db_session):
    """
    Adversarial Challenge 3: Conflicting Parallel Elective Faculty.
    Elective track PE1 has 2 parallel courses that MUST run at the exact same time.
    However, the administrator mistakenly assigned the EXACT SAME faculty member
    to teach BOTH elective options.
    Because one faculty member cannot be in two different classrooms at the same time,
    this configuration is mathematically impossible.
    The solver MUST detect infeasibility and refuse to generate an invalid schedule.
    """
    ay = AcademicYear(year_label="2027-28", semester="SEM-I", is_active=True)
    dept = Department(dept_code="ADV_ELE", dept_name="Elective Dept", hod_name="Dr. Elec")
    db_session.add_all([ay, dept])
    db_session.commit()

    # Only 1 faculty assigned to both electives
    cloned_faculty = Faculty(department_id=dept.id, primary_code="CLONED_FAC", full_name="Dr. Cloned", faculty_type=FacultyType.CORE)
    db_session.add(cloned_faculty)

    # 2 classrooms exist
    cr1 = Room(room_code="CR-ELE1", room_name="Elec Room 1", room_type="CLASSROOM", seating_capacity=50, is_department_exclusive=True)
    cr2 = Room(room_code="CR-ELE2", room_name="Elec Room 2", room_type="CLASSROOM", seating_capacity=50, is_department_exclusive=True)
    central = Room(room_code="CENTRAL", room_name="Central Venue", room_type="CLASSROOM", seating_capacity=200)
    db_session.add_all([cr1, cr2, central])
    db_session.commit()

    cohort = StudentGroup(academic_year_id=ay.id, group_code="ADV_COHORT", group_name="Adv Class", group_type=GroupType.FULL_COHORT, estimated_size=60)
    db_session.add(cohort)
    db_session.commit()

    pe1_grp = StudentGroup(academic_year_id=ay.id, group_code="ADV_PE1", group_name="Option 1", group_type=GroupType.ELECTIVE_GROUP, estimated_size=30)
    pe2_grp = StudentGroup(academic_year_id=ay.id, group_code="ADV_PE2", group_name="Option 2", group_type=GroupType.ELECTIVE_GROUP, estimated_size=30)
    db_session.add_all([pe1_grp, pe2_grp])
    db_session.commit()
    db_session.add_all([
        StudentGroupMembership(parent_group_id=cohort.id, child_group_id=pe1_grp.id),
        StudentGroupMembership(parent_group_id=cohort.id, child_group_id=pe2_grp.id)
    ])
    db_session.commit()

    # Track requiring synchronization
    track = ElectiveTrack(academic_year_id=ay.id, parent_student_group_id=cohort.id, track_code="ADV_TRACK", track_name="Adv Track", is_synchronized=True)
    db_session.add(track)
    db_session.commit()

    comp_pe1 = helper_add_theory(db_session, ay.id, pe1_grp, "PE_OPT1", "Elective Option A", 3, cloned_faculty)
    comp_pe2 = helper_add_theory(db_session, ay.id, pe2_grp, "PE_OPT2", "Elective Option B", 3, cloned_faculty)

    db_session.add_all([
        ElectiveOption(elective_track_id=track.id, course_component_id=comp_pe1.id, disjoint_student_group_id=pe1_grp.id),
        ElectiveOption(elective_track_id=track.id, course_component_id=comp_pe2.id, disjoint_student_group_id=pe2_grp.id)
    ])
    db_session.commit()

    scheduler = CPSATScheduler(db=db_session, academic_year_id=ay.id, department_id=dept.id)
    result = scheduler.build_and_solve(time_limit_seconds=5.0)

    print("Result for Conflicting Elective Faculty:", result["solver_status"])
    assert result["solver_status"] in ["INFEASIBLE", "MODEL_INVALID"]


def test_adversarial_impossible_cohort_overload(db_session):
    """
    Adversarial Challenge 4: Cohort Scheduled Beyond Weekly Availability.
    Demand: Cohort needs 38 hours of lectures.
    Available Slots: 5 days x 6 periods + Sat 4 morning periods = 34 slots max.
    Pigeonhole principle: A class of students cannot take 38 hours in 34 available slots.
    The solver MUST return INFEASIBLE or MODEL_INVALID.
    """
    ay = AcademicYear(year_label="2027-28", semester="SEM-I", is_active=True)
    dept = Department(dept_code="ADV_COH", dept_name="Cohort Dept", hod_name="Dr. Coh")
    db_session.add_all([ay, dept])
    db_session.commit()

    f1 = Faculty(department_id=dept.id, primary_code="F_1", full_name="Prof. 1", faculty_type=FacultyType.CORE)
    f2 = Faculty(department_id=dept.id, primary_code="F_2", full_name="Prof. 2", faculty_type=FacultyType.CORE)
    f3 = Faculty(department_id=dept.id, primary_code="F_3", full_name="Prof. 3", faculty_type=FacultyType.CORE)
    f4 = Faculty(department_id=dept.id, primary_code="F_4", full_name="Prof. 4", faculty_type=FacultyType.CORE)
    f5 = Faculty(department_id=dept.id, primary_code="F_5", full_name="Prof. 5", faculty_type=FacultyType.CORE)
    f6 = Faculty(department_id=dept.id, primary_code="F_6", full_name="Prof. 6", faculty_type=FacultyType.CORE)
    f7 = Faculty(department_id=dept.id, primary_code="F_7", full_name="Prof. 7", faculty_type=FacultyType.CORE)
    f8 = Faculty(department_id=dept.id, primary_code="F_8", full_name="Prof. 8", faculty_type=FacultyType.CORE)
    db_session.add_all([f1, f2, f3, f4, f5, f6, f7, f8])

    cr1 = Room(room_code="CR-A", room_name="Room A", room_type="CLASSROOM", seating_capacity=80, is_department_exclusive=True)
    cr2 = Room(room_code="CR-B", room_name="Room B", room_type="CLASSROOM", seating_capacity=80, is_department_exclusive=True)
    central = Room(room_code="CENTRAL", room_name="Central Venue", room_type="CLASSROOM", seating_capacity=200)
    db_session.add_all([cr1, cr2, central])
    db_session.commit()

    grp = StudentGroup(academic_year_id=ay.id, group_code="STUDENT_OVERLOAD", group_name="Overloaded Class", group_type=GroupType.FULL_COHORT, estimated_size=50)
    db_session.add(grp)
    db_session.commit()

    # 38 hours total demand for this cohort (exceeds max 34 slots)
    helper_add_theory(db_session, ay.id, grp, "SUB1", "Subject 1", 5, f1)
    helper_add_theory(db_session, ay.id, grp, "SUB2", "Subject 2", 5, f2)
    helper_add_theory(db_session, ay.id, grp, "SUB3", "Subject 3", 5, f3)
    helper_add_theory(db_session, ay.id, grp, "SUB4", "Subject 4", 5, f4)
    helper_add_theory(db_session, ay.id, grp, "SUB5", "Subject 5", 5, f5)
    helper_add_theory(db_session, ay.id, grp, "SUB6", "Subject 6", 5, f6)
    helper_add_theory(db_session, ay.id, grp, "SUB7", "Subject 7", 5, f7)
    helper_add_theory(db_session, ay.id, grp, "SUB8", "Subject 8", 4, f8)

    db_session.commit()

    scheduler = CPSATScheduler(db=db_session, academic_year_id=ay.id, department_id=dept.id)
    result = scheduler.build_and_solve(time_limit_seconds=5.0)

    print("Result for Cohort Overload:", result["solver_status"])
    assert result["solver_status"] in ["INFEASIBLE", "MODEL_INVALID"]
