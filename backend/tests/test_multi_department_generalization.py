import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models import (
    AcademicYear, Department, Faculty, FacultyType, Room,
    StudentGroup, StudentGroupMembership, GroupType,
    Course, CourseOffering, CourseComponent, SessionPattern, ComponentType,
    SchedulingRequirement, TeachingAllocation,
    ElectiveTrack, ElectiveOption,
    TimetableProject, ProjectStatus, TimetableVersion, TimetableSession
)
from app.models.rules import SchedulingRule, RuleScope, RuleCategory, RuleSeverity, RuleStatus
from app.solver.cpsat_scheduler import CPSATScheduler
from app.validator.independent_validator import IndependentValidator

def seed_global_axioms(session):
    axioms = [
        SchedulingRule(
            rule_code="RULE-GEN-001",
            title="Faculty Clash Prevention",
            description="A faculty member cannot be assigned to overlapping time slots.",
            category=RuleCategory.FACULTY_CLASH,
            scope=RuleScope.GLOBAL,
            severity=RuleSeverity.HARD_CONSTRAINT,
            status=RuleStatus.ACTIVE,
            is_active=True,
            is_system_axiom=True
        ),
        SchedulingRule(
            rule_code="RULE-GEN-002",
            title="Classroom Double-Booking Prevention",
            description="A venue can host only one session per time slot.",
            category=RuleCategory.CLASSROOM_CLASH,
            scope=RuleScope.GLOBAL,
            severity=RuleSeverity.HARD_CONSTRAINT,
            status=RuleStatus.ACTIVE,
            is_active=True,
            is_system_axiom=True
        ),
        SchedulingRule(
            rule_code="RULE-GEN-003",
            title="Student Cohort Hierarchy Clash Prevention",
            description="Students cannot attend overlapping sessions.",
            category=RuleCategory.STUDENT_COHORT_CLASH,
            scope=RuleScope.GLOBAL,
            severity=RuleSeverity.HARD_CONSTRAINT,
            status=RuleStatus.ACTIVE,
            is_active=True,
            is_system_axiom=True
        ),
        SchedulingRule(
            rule_code="RULE-GEN-005",
            title="Continuous Laboratory Practical Blocks",
            description="Laboratory sessions must occupy exactly 2 consecutive hours.",
            category=RuleCategory.LAB_CONSECUTIVE_BLOCK,
            scope=RuleScope.GLOBAL,
            severity=RuleSeverity.HARD_CONSTRAINT,
            status=RuleStatus.ACTIVE,
            is_active=True,
            is_system_axiom=True
        ),
        SchedulingRule(
            rule_code="RULE-GEN-006",
            title="Parallel Program Elective Synchronization",
            description="Elective tracks must run in parallel across separate rooms.",
            category=RuleCategory.PARALLEL_ELECTIVE_SYNC,
            scope=RuleScope.GLOBAL,
            severity=RuleSeverity.HARD_CONSTRAINT,
            status=RuleStatus.ACTIVE,
            is_active=True,
            is_system_axiom=True
        ),
    ]
    session.add_all(axioms)
    session.commit()

def helper_add_theory(session, ay_id, group, code, title, l_hrs, faculty):
    c = Course(course_code=code, course_title=title)
    session.add(c)
    session.flush()
    co = CourseOffering(course_id=c.id, academic_year_id=ay_id, student_group_id=group.id)
    session.add(co)
    session.flush()
    comp = CourseComponent(course_offering_id=co.id, component_type=ComponentType.THEORY, total_component_hours=l_hrs)
    session.add(comp)
    session.flush()
    pat = SessionPattern(course_component_id=comp.id, weekly_frequency=l_hrs, session_duration_minutes=60, is_consecutive_block=False)
    session.add(pat)
    session.flush()
    for s_idx in range(1, l_hrs + 1):
        req = SchedulingRequirement(course_component_id=comp.id, session_pattern_id=pat.id, target_student_group_id=group.id, session_index_in_week=s_idx)
        session.add(req)
    session.add(TeachingAllocation(course_component_id=comp.id, faculty_id=faculty.id, target_student_group_id=group.id, allocated_weekly_hours=l_hrs, is_primary_instructor=True))
    session.flush()
    return comp

def helper_add_lab(session, ay_id, parent_group, batches, code, title, p_hrs, faculties):
    c = Course(course_code=code, course_title=title)
    session.add(c)
    session.flush()
    co = CourseOffering(course_id=c.id, academic_year_id=ay_id, student_group_id=parent_group.id)
    session.add(co)
    session.flush()
    comp = CourseComponent(course_offering_id=co.id, component_type=ComponentType.PRACTICAL, total_component_hours=p_hrs)
    session.add(comp)
    session.flush()
    pat = SessionPattern(course_component_id=comp.id, weekly_frequency=max(1, p_hrs // 2), session_duration_minutes=120, is_consecutive_block=True)
    session.add(pat)
    session.flush()
    for b_idx, b in enumerate(batches):
        req = SchedulingRequirement(course_component_id=comp.id, session_pattern_id=pat.id, target_student_group_id=b.id, session_index_in_week=1)
        session.add(req)
        session.add(TeachingAllocation(course_component_id=comp.id, faculty_id=faculties[b_idx].id, target_student_group_id=b.id, allocated_weekly_hours=p_hrs, is_primary_instructor=True))
    session.flush()
    return comp

# ==============================================================================
# DATASET 1: MECHANICAL ENGINEERING (ME)
# ==============================================================================
def test_dataset_1_mechanical_engineering():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    seed_global_axioms(session)

    ay = AcademicYear(year_label="2027-28", semester="SEM-II", is_active=True)
    dept = Department(dept_code="ME", dept_name="Department of Mechanical Engineering", hod_name="Dr. S. K. Patil")
    session.add_all([ay, dept])
    session.commit()

    f1 = Faculty(department_id=dept.id, primary_code="ME_PATIL", full_name="Prof. M. Patil", faculty_type=FacultyType.CORE)
    f2 = Faculty(department_id=dept.id, primary_code="ME_KULKARNI", full_name="Prof. M. Kulkarni", faculty_type=FacultyType.CORE)
    f3 = Faculty(department_id=dept.id, primary_code="ME_SHINDE", full_name="Prof. M. Shinde", faculty_type=FacultyType.CORE)
    f4 = Faculty(department_id=dept.id, primary_code="ME_JADHAV", full_name="Prof. M. Jadhav", faculty_type=FacultyType.CORE)
    session.add_all([f1, f2, f3, f4])

    cr1 = Room(room_code="ME-CR1", room_name="Mech Lecture Hall", room_type="CLASSROOM", seating_capacity=75, is_department_exclusive=True)
    lab1 = Room(room_code="ME-THERMO_LAB", room_name="Thermodynamics Lab", room_type="LABORATORY", seating_capacity=35, is_department_exclusive=True)
    lab2 = Room(room_code="ME-CAD_LAB", room_name="CAD/CAM Computing Center", room_type="LABORATORY", seating_capacity=35, is_department_exclusive=True)
    central = Room(room_code="CENTRAL", room_name="Central Venue", room_type="CLASSROOM", seating_capacity=200)
    session.add_all([cr1, lab1, lab2, central])
    session.commit()

    cohort = StudentGroup(academic_year_id=ay.id, group_code="ME_SY", group_name="SY Mechanical", group_type=GroupType.FULL_COHORT, estimated_size=65)
    session.add(cohort)
    session.commit()

    m1 = StudentGroup(academic_year_id=ay.id, group_code="ME_SY_M1", group_name="Batch M1", group_type=GroupType.PRACTICAL_BATCH, estimated_size=32)
    m2 = StudentGroup(academic_year_id=ay.id, group_code="ME_SY_M2", group_name="Batch M2", group_type=GroupType.PRACTICAL_BATCH, estimated_size=33)
    session.add_all([m1, m2])
    session.commit()
    session.add_all([
        StudentGroupMembership(parent_group_id=cohort.id, child_group_id=m1.id),
        StudentGroupMembership(parent_group_id=cohort.id, child_group_id=m2.id)
    ])
    session.commit()

    helper_add_theory(session, ay.id, cohort, "ME201", "Applied Thermodynamics", 4, f1)
    helper_add_theory(session, ay.id, cohort, "ME202", "Fluid Mechanics & Machinery", 3, f2)
    helper_add_theory(session, ay.id, cohort, "ME203", "Theory of Machines", 3, f3)
    helper_add_lab(session, ay.id, cohort, [m1, m2], "ME204", "Thermodynamics Lab", 2, [f1, f4])
    helper_add_lab(session, ay.id, cohort, [m1, m2], "ME205", "CAD Modeling Lab", 2, [f3, f2])

    proj = TimetableProject(name="Mechanical 2028 Schedule", department_id=dept.id, academic_year_id=ay.id, status=ProjectStatus.DRAFT)
    session.add(proj)
    session.commit()

    scheduler = CPSATScheduler(db=session, academic_year_id=ay.id, department_id=dept.id)
    res = scheduler.build_and_solve(time_limit_seconds=15.0, project_id=proj.id)

    assert res["solver_status"] in ["OPTIMAL", "FEASIBLE"]
    assert res["validation_status"] == "PASS"
    assert res["faculty_conflicts"] == 0
    assert res["room_conflicts"] == 0
    assert res["student_conflicts"] == 0
    assert res["consecutive_block_violations"] == 0

    val = IndependentValidator(session, res["version_id"])
    report = val.validate()
    assert report["overall_status"] == "PASS"
    print("\n✓ DATASET 1 (Mechanical Engineering) SOLVED OPTIMALLY WITH 0 CONFLICTS!")
    session.close()

# ==============================================================================
# DATASET 2: CIVIL ENGINEERING (CE) WITH PARALLEL ELECTIVE TRACK
# ==============================================================================
def test_dataset_2_civil_engineering_parallel_pe():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    seed_global_axioms(session)

    ay = AcademicYear(year_label="2027-28", semester="SEM-I", is_active=True)
    dept = Department(dept_code="CE", dept_name="Department of Civil Engineering", hod_name="Dr. P. D. Kumbhar")
    session.add_all([ay, dept])
    session.commit()

    f1 = Faculty(department_id=dept.id, primary_code="CE_DESHMUKH", full_name="Dr. C. Deshmukh", faculty_type=FacultyType.CORE)
    f2 = Faculty(department_id=dept.id, primary_code="CE_PAWAR", full_name="Prof. C. Pawar", faculty_type=FacultyType.CORE)
    f3 = Faculty(department_id=dept.id, primary_code="CE_SALUNKHE", full_name="Prof. C. Salunkhe", faculty_type=FacultyType.CORE)
    f4 = Faculty(department_id=dept.id, primary_code="CE_BHOSALE", full_name="Prof. C. Bhosale", faculty_type=FacultyType.CORE)
    f5 = Faculty(department_id=dept.id, primary_code="CE_KALE", full_name="Prof. C. Kale", faculty_type=FacultyType.CORE)
    session.add_all([f1, f2, f3, f4, f5])

    cr1 = Room(room_code="CE-CR1", room_name="Civil Hall 1", room_type="CLASSROOM", seating_capacity=70, is_department_exclusive=True)
    cr2 = Room(room_code="CE-CR2", room_name="Civil Hall 2", room_type="CLASSROOM", seating_capacity=70, is_department_exclusive=True)
    lab1 = Room(room_code="CE-SURVEY_LAB", room_name="Surveying Lab", room_type="LABORATORY", seating_capacity=35, is_department_exclusive=True)
    central = Room(room_code="CENTRAL", room_name="Central Venue", room_type="CLASSROOM", seating_capacity=200)
    session.add_all([cr1, cr2, lab1, central])
    session.commit()

    cohort = StudentGroup(academic_year_id=ay.id, group_code="CE_TY", group_name="TY Civil", group_type=GroupType.FULL_COHORT, estimated_size=60)
    session.add(cohort)
    session.commit()

    c1 = StudentGroup(academic_year_id=ay.id, group_code="CE_TY_C1", group_name="Batch C1", group_type=GroupType.PRACTICAL_BATCH, estimated_size=30)
    c2 = StudentGroup(academic_year_id=ay.id, group_code="CE_TY_C2", group_name="Batch C2", group_type=GroupType.PRACTICAL_BATCH, estimated_size=30)
    pe1 = StudentGroup(academic_year_id=ay.id, group_code="CE_TY_PE1", group_name="Elective Choice 1", group_type=GroupType.ELECTIVE_GROUP, estimated_size=30)
    pe2 = StudentGroup(academic_year_id=ay.id, group_code="CE_TY_PE2", group_name="Elective Choice 2", group_type=GroupType.ELECTIVE_GROUP, estimated_size=30)
    session.add_all([c1, c2, pe1, pe2])
    session.commit()
    session.add_all([
        StudentGroupMembership(parent_group_id=cohort.id, child_group_id=c1.id),
        StudentGroupMembership(parent_group_id=cohort.id, child_group_id=c2.id),
        StudentGroupMembership(parent_group_id=cohort.id, child_group_id=pe1.id),
        StudentGroupMembership(parent_group_id=cohort.id, child_group_id=pe2.id)
    ])
    session.commit()

    helper_add_theory(session, ay.id, cohort, "CE301", "Design of Concrete Structures", 4, f1)
    helper_add_theory(session, ay.id, cohort, "CE302", "Geotechnical Engineering", 3, f2)
    helper_add_lab(session, ay.id, cohort, [c1, c2], "CE303", "Advanced Surveying Lab", 2, [f3, f4])

    # Parallel Electives Track: Transportation (PE1) vs Water Resources (PE2)
    track = ElectiveTrack(academic_year_id=ay.id, parent_student_group_id=cohort.id, track_code="CE-PE1", track_name="Civil Elective I", is_synchronized=True)
    session.add(track)
    session.commit()

    comp_pe1 = helper_add_theory(session, ay.id, pe1, "CE304", "Transportation Engineering", 3, f4)
    comp_pe2 = helper_add_theory(session, ay.id, pe2, "CE305", "Water Resource Engineering", 3, f5)

    session.add_all([
        ElectiveOption(elective_track_id=track.id, course_component_id=comp_pe1.id, disjoint_student_group_id=pe1.id),
        ElectiveOption(elective_track_id=track.id, course_component_id=comp_pe2.id, disjoint_student_group_id=pe2.id)
    ])
    session.commit()

    proj = TimetableProject(name="Civil 2028 Schedule", department_id=dept.id, academic_year_id=ay.id, status=ProjectStatus.DRAFT)
    session.add(proj)
    session.commit()

    scheduler = CPSATScheduler(db=session, academic_year_id=ay.id, department_id=dept.id)
    res = scheduler.build_and_solve(time_limit_seconds=15.0, project_id=proj.id)

    assert res["solver_status"] in ["OPTIMAL", "FEASIBLE"]
    assert res["validation_status"] == "PASS"
    assert res["faculty_conflicts"] == 0
    assert res["room_conflicts"] == 0
    assert res["student_conflicts"] == 0

    val = IndependentValidator(session, res["version_id"])
    report = val.validate()
    assert report["overall_status"] == "PASS"

    # Verify parallel PE exact synchronization
    version = session.query(TimetableVersion).filter_by(id=res["version_id"]).first()
    pe_sessions = [s for s in version.sessions if s.scheduling_requirement.course_component.course_offering.course.course_code in ["CE304", "CE305"]]
    assert len(pe_sessions) == 6

    pe_by_slot = {}
    for s in pe_sessions:
        slot_key = (s.day_of_week, s.start_time)
        pe_by_slot.setdefault(slot_key, []).append(s)

    assert len(pe_by_slot) == 3
    for slot_key, sess_list in pe_by_slot.items():
        assert len(sess_list) == 2
        rooms = [s.room_id for s in sess_list]
        assert len(rooms) == len(set(rooms)), "Parallel CE electives collided in room!"

    print("\n✓ DATASET 2 (Civil Engineering Parallel PE) SOLVED OPTIMALLY WITH 0 CONFLICTS!")
    session.close()

# ==============================================================================
# DATASET 3: ELECTRICAL ENGINEERING (EE) CONSTRAINED SINGLE-ROOM
# ==============================================================================
def test_dataset_3_electrical_engineering():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    seed_global_axioms(session)

    ay = AcademicYear(year_label="2026-27", semester="SEM-II", is_active=True)
    dept = Department(dept_code="EE", dept_name="Department of Electrical Engineering", hod_name="Dr. V. N. Kalkhambkar")
    session.add_all([ay, dept])
    session.commit()

    f1 = Faculty(department_id=dept.id, primary_code="EE_KULKARNI", full_name="Dr. E. Kulkarni", faculty_type=FacultyType.CORE)
    f2 = Faculty(department_id=dept.id, primary_code="EE_CHAVAN", full_name="Prof. E. Chavan", faculty_type=FacultyType.CORE)
    f3 = Faculty(department_id=dept.id, primary_code="EE_MANE", full_name="Prof. E. Mane", faculty_type=FacultyType.CORE)
    session.add_all([f1, f2, f3])

    cr1 = Room(room_code="EE-CR101", room_name="Electrical Hall 101", room_type="CLASSROOM", seating_capacity=60, is_department_exclusive=True)
    lab1 = Room(room_code="EE-POWER_LAB", room_name="Power Systems Lab", room_type="LABORATORY", seating_capacity=30, is_department_exclusive=True)
    central = Room(room_code="CENTRAL", room_name="Central Venue", room_type="CLASSROOM", seating_capacity=200)
    session.add_all([cr1, lab1, central])
    session.commit()

    cohort = StudentGroup(academic_year_id=ay.id, group_code="EE_BTECH", group_name="B.Tech Electrical", group_type=GroupType.FULL_COHORT, estimated_size=55)
    session.add(cohort)
    session.commit()

    e1 = StudentGroup(academic_year_id=ay.id, group_code="EE_E1", group_name="Batch E1", group_type=GroupType.PRACTICAL_BATCH, estimated_size=28)
    e2 = StudentGroup(academic_year_id=ay.id, group_code="EE_E2", group_name="Batch E2", group_type=GroupType.PRACTICAL_BATCH, estimated_size=27)
    session.add_all([e1, e2])
    session.commit()
    session.add_all([
        StudentGroupMembership(parent_group_id=cohort.id, child_group_id=e1.id),
        StudentGroupMembership(parent_group_id=cohort.id, child_group_id=e2.id)
    ])
    session.commit()

    helper_add_theory(session, ay.id, cohort, "EE401", "Power System Operation", 3, f1)
    helper_add_theory(session, ay.id, cohort, "EE402", "High Voltage Engineering", 3, f2)
    helper_add_lab(session, ay.id, cohort, [e1, e2], "EE403", "Power Systems Simulation Lab", 2, [f3, f1])

    proj = TimetableProject(name="Electrical 2027 Schedule", department_id=dept.id, academic_year_id=ay.id, status=ProjectStatus.DRAFT)
    session.add(proj)
    session.commit()

    scheduler = CPSATScheduler(db=session, academic_year_id=ay.id, department_id=dept.id)
    res = scheduler.build_and_solve(time_limit_seconds=15.0, project_id=proj.id)

    assert res["solver_status"] in ["OPTIMAL", "FEASIBLE"]
    assert res["validation_status"] == "PASS"
    assert res["faculty_conflicts"] == 0
    assert res["room_conflicts"] == 0
    assert res["student_conflicts"] == 0

    val = IndependentValidator(session, res["version_id"])
    report = val.validate()
    assert report["overall_status"] == "PASS"
    print("\n✓ DATASET 3 (Electrical Engineering Constrained) SOLVED OPTIMALLY WITH 0 CONFLICTS!")
    session.close()

