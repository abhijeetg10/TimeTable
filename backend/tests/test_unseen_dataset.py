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

def add_theory_course(session, ay, dept, group, code, title, l_hrs, faculty):
    c = Course(course_code=code, course_title=title)
    session.add(c)
    session.flush()
    co = CourseOffering(course_id=c.id, academic_year_id=ay.id, student_group_id=group.id)
    session.add(co)
    session.flush()
    comp = CourseComponent(course_offering_id=co.id, component_type=ComponentType.THEORY, total_component_hours=l_hrs)
    session.add(comp)
    session.flush()
    pat = SessionPattern(course_component_id=comp.id, weekly_frequency=l_hrs, session_duration_minutes=60, is_consecutive_block=False)
    session.add(pat)
    session.flush()
    for s_idx in range(1, l_hrs + 1):
        req = SchedulingRequirement(
            course_component_id=comp.id,
            session_pattern_id=pat.id,
            target_student_group_id=group.id,
            session_index_in_week=s_idx
        )
        session.add(req)
    session.add(TeachingAllocation(
        course_component_id=comp.id,
        faculty_id=faculty.id,
        target_student_group_id=group.id,
        allocated_weekly_hours=l_hrs,
        is_primary_instructor=True
    ))
    session.flush()
    return comp

def add_lab_course(session, ay, dept, parent_group, batches, code, title, p_hrs, faculties):
    c = Course(course_code=code, course_title=title)
    session.add(c)
    session.flush()
    co = CourseOffering(course_id=c.id, academic_year_id=ay.id, student_group_id=parent_group.id)
    session.add(co)
    session.flush()
    comp = CourseComponent(course_offering_id=co.id, component_type=ComponentType.PRACTICAL, total_component_hours=p_hrs)
    session.add(comp)
    session.flush()
    pat = SessionPattern(course_component_id=comp.id, weekly_frequency=max(1, p_hrs // 2), session_duration_minutes=120, is_consecutive_block=True)
    session.add(pat)
    session.flush()
    for b_idx, b in enumerate(batches):
        req = SchedulingRequirement(
            course_component_id=comp.id,
            session_pattern_id=pat.id,
            target_student_group_id=b.id,
            session_index_in_week=1
        )
        session.add(req)
        session.add(TeachingAllocation(
            course_component_id=comp.id,
            faculty_id=faculties[b_idx].id,
            target_student_group_id=b.id,
            allocated_weekly_hours=p_hrs,
            is_primary_instructor=True
        ))
    session.flush()
    return co

@pytest.fixture
def synthetic_unseen_db():
    """
    Creates an isolated in-memory test database with zero IT department data.
    Seeds a completely novel department: Data Science & AI (DSAI).
    """
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    # 1. Seed Global Institutional Axioms (Universal across all colleges & depts)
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

    # 2. Academic Year & Unseen Department
    ay = AcademicYear(year_label="2027-28", semester="SEM-I", is_active=True)
    dept = Department(dept_code="DS", dept_name="Data Science & Artificial Intelligence", hod_name="Dr. Alan Turing")
    session.add_all([ay, dept])
    session.commit()

    # 3. Unseen Faculty
    f_alice = Faculty(department_id=dept.id, primary_code="ALICE", full_name="Dr. Alice Vance", faculty_type=FacultyType.CORE)
    f_bob = Faculty(department_id=dept.id, primary_code="BOB", full_name="Prof. Bob Miller", faculty_type=FacultyType.CORE)
    f_clara = Faculty(department_id=dept.id, primary_code="CLARA", full_name="Prof. Clara Chen", faculty_type=FacultyType.CORE)
    f_david = Faculty(department_id=dept.id, primary_code="DAVID", full_name="Prof. David Ross", faculty_type=FacultyType.CORE)
    session.add_all([f_alice, f_bob, f_clara, f_david])
    session.commit()

    # 4. Unseen Rooms
    cr1 = Room(room_code="DS-CR1", room_name="Data Science Hall 1", room_type="CLASSROOM", seating_capacity=70, is_department_exclusive=True)
    cr2 = Room(room_code="DS-CR2", room_name="Data Science Hall 2", room_type="CLASSROOM", seating_capacity=70, is_department_exclusive=True)
    lab1 = Room(room_code="DS-LAB1", room_name="AI & Robotics Lab", room_type="LABORATORY", seating_capacity=35, is_department_exclusive=True)
    central = Room(room_code="CENTRAL", room_name="Common Campus Venue", room_type="CLASSROOM", seating_capacity=200)
    session.add_all([cr1, cr2, lab1, central])
    session.commit()

    # 5. Unseen Cohort Groups
    grp_ty = StudentGroup(academic_year_id=ay.id, group_code="DS_TY", group_name="Third Year Data Science", group_type=GroupType.FULL_COHORT, estimated_size=60)
    session.add(grp_ty)
    session.commit()

    b1 = StudentGroup(academic_year_id=ay.id, group_code="DS_TY_B1", group_name="Batch 1", group_type=GroupType.PRACTICAL_BATCH, estimated_size=30)
    b2 = StudentGroup(academic_year_id=ay.id, group_code="DS_TY_B2", group_name="Batch 2", group_type=GroupType.PRACTICAL_BATCH, estimated_size=30)
    pe1 = StudentGroup(academic_year_id=ay.id, group_code="DS_TY_PE1", group_name="PE Option 1", group_type=GroupType.ELECTIVE_GROUP, estimated_size=30)
    pe2 = StudentGroup(academic_year_id=ay.id, group_code="DS_TY_PE2", group_name="PE Option 2", group_type=GroupType.ELECTIVE_GROUP, estimated_size=30)
    session.add_all([b1, b2, pe1, pe2])
    session.commit()

    session.add_all([
        StudentGroupMembership(parent_group_id=grp_ty.id, child_group_id=b1.id),
        StudentGroupMembership(parent_group_id=grp_ty.id, child_group_id=b2.id),
        StudentGroupMembership(parent_group_id=grp_ty.id, child_group_id=pe1.id),
        StudentGroupMembership(parent_group_id=grp_ty.id, child_group_id=pe2.id),
    ])
    session.commit()

    # 6. Unseen Courses & Curriculum
    add_theory_course(session, ay, dept, grp_ty, "DS301", "Deep Learning Architecture", 3, f_alice)
    add_theory_course(session, ay, dept, grp_ty, "DS302", "Big Data Analytics", 3, f_bob)
    add_lab_course(session, ay, dept, grp_ty, [b1, b2], "DS305", "Deep Learning Lab", 2, [f_clara, f_david])

    # Parallel Electives Track (RL vs NLP)
    track = ElectiveTrack(
        academic_year_id=ay.id,
        parent_student_group_id=grp_ty.id,
        track_code="DS-PE1",
        track_name="AI Specialization Elective",
        is_synchronized=True
    )
    session.add(track)
    session.commit()

    comp_rl = add_theory_course(session, ay, dept, pe1, "DS303", "Reinforcement Learning", 3, f_clara)
    comp_nlp = add_theory_course(session, ay, dept, pe2, "DS304", "Natural Language Processing", 3, f_david)

    session.add_all([
        ElectiveOption(elective_track_id=track.id, course_component_id=comp_rl.id, disjoint_student_group_id=pe1.id),
        ElectiveOption(elective_track_id=track.id, course_component_id=comp_nlp.id, disjoint_student_group_id=pe2.id)
    ])
    session.commit()

    # 7. Unseen Project
    proj = TimetableProject(name="Data Science 2028 Schedule", department_id=dept.id, academic_year_id=ay.id, status=ProjectStatus.DRAFT)
    session.add(proj)
    session.commit()

    yield {
        "db": session,
        "ay_id": ay.id,
        "dept_id": dept.id,
        "project_id": proj.id
    }

    session.close()

def test_unseen_dataset_generalization_and_solving(synthetic_unseen_db):
    """
    CRITICAL PROOF OF GENERALIZATION:
    Solves a completely synthetic, unseen academic dataset from scratch.
    Verifies that all institutional axioms (faculty clash, room exclusivity,
    continuous 2-hr practicals, parallel PE synchronization) hold true
    without ANY hardcoding or prior familiarity with this department.
    """
    db = synthetic_unseen_db["db"]
    ay_id = synthetic_unseen_db["ay_id"]
    dept_id = synthetic_unseen_db["dept_id"]
    proj_id = synthetic_unseen_db["project_id"]

    scheduler = CPSATScheduler(
        db=db,
        academic_year_id=ay_id,
        department_id=dept_id
    )

    result = scheduler.build_and_solve(
        time_limit_seconds=15.0,
        version_tag="Synthetic Unseen DSAI Timetable",
        project_id=proj_id
    )

    # 1. Assert Solver Status
    assert result["solver_status"] in ["OPTIMAL", "FEASIBLE"], f"Solver failed on unseen dataset: {result['solver_status']}"
    assert result["validation_status"] == "PASS"

    # 2. Assert Zero Hard Constraint Violations on Unseen Data
    assert result["faculty_conflicts"] == 0, "Faculty clash occurred on unseen dataset!"
    assert result["room_conflicts"] == 0, "Room collision occurred on unseen dataset!"
    assert result["student_conflicts"] == 0, "Student cohort collision occurred on unseen dataset!"
    assert result["consecutive_block_violations"] == 0, "Lab continuity broken on unseen dataset!"

    # 3. Independent Validator Verification
    version_id = result["version_id"]
    validator = IndependentValidator(db, version_id)
    val_report = validator.validate()

    assert val_report["overall_status"] == "PASS"
    assert val_report["faculty_conflicts_count"] == 0
    assert val_report["room_conflicts_count"] == 0
    assert val_report["student_conflicts_count"] == 0

    # 4. Verify Parallel Program Electives in Unseen Dataset
    version = db.query(TimetableVersion).filter_by(id=version_id).first()
    pe_sessions = [
        s for s in version.sessions
        if s.scheduling_requirement and s.scheduling_requirement.course_component.course_offering.course.course_code in ["DS303", "DS304"]
    ]
    assert len(pe_sessions) == 6, f"Expected 6 PE sessions (3 each for DS303 & DS304), got {len(pe_sessions)}"

    # Check exact parallel synchronization
    pe_by_slot = {}
    for s in pe_sessions:
        slot_key = (s.day_of_week, s.start_time)
        pe_by_slot.setdefault(slot_key, []).append(s)

    assert len(pe_by_slot) == 3, f"Expected exactly 3 parallel elective time slots, got {len(pe_by_slot)}"
    for slot_key, sess_list in pe_by_slot.items():
        assert len(sess_list) == 2, f"Slot {slot_key} does not have both PE options running concurrently!"
        rooms = [s.room_id for s in sess_list]
        assert len(rooms) == len(set(rooms)), f"Parallel electives in slot {slot_key} collided in the same room!"

    print("\n✓ UNSEEN DATASET GENERALIZATION PASSED WITH FLYING COLORS!")
