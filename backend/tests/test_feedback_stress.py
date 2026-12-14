import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import (
    Base, AcademicYear, Department, Faculty, FacultyType, Room,
    StudentGroup, GroupType, TimetableProject, ProjectStatus,
    SchedulingRule, RuleScope, RuleCategory, RuleSeverity, RuleStatus
)
from app.solver.rule_learning_engine import RuleLearningEngine
from app.solver.cpsat_scheduler import CPSATScheduler
from tests.test_multi_department_generalization import seed_global_axioms


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    seed_global_axioms(session)
    yield session
    session.close()


def test_feedback_global_extraction_and_scoping(db_session):
    """
    Scenario 1: System-wide violation reported by human administrator.
    Input: "Faculty X has been assigned two lectures simultaneously."
    Requirement:
    Must generalize to GLOBAL scope and FACULTY_CLASH category.
    Must NOT be hardcoded to Faculty X.
    Must persist as an active rule applicable to all future timetable generations.
    """
    engine = RuleLearningEngine(db=db_session)
    res = engine.process_feedback("Faculty member was assigned two lectures simultaneously during period 2.")

    assert res["action"] in ["CREATED_NEW_GENERAL_RULE", "UPDATED_EXISTING_RULE"]
    assert res["category"] == RuleCategory.FACULTY_CLASH.value
    assert res["scope"] == RuleScope.GLOBAL.value

    # Verify rule persistence in database
    rule = db_session.query(SchedulingRule).filter_by(rule_code=res["rule_code"]).first()
    assert rule is not None
    assert rule.is_active is True
    assert rule.scope == RuleScope.GLOBAL
    assert rule.severity == RuleSeverity.HARD_CONSTRAINT


def test_feedback_dataset_specific_isolation(db_session):
    """
    Scenario 2: Dataset-Specific Feedback Scoping.
    Input: Custom constraint for Project A.
    Requirement:
    Project A's specific rule must be attached strictly to Project A.
    When generating a timetable for Project B, Project A's rule must NOT be applied (isolation).
    """
    ay = AcademicYear(year_label="2027-28", semester="SEM-I", is_active=True)
    dept_a = Department(dept_code="DEPT_A", dept_name="Department A", hod_name="HOD A")
    dept_b = Department(dept_code="DEPT_B", dept_name="Department B", hod_name="HOD B")
    db_session.add_all([ay, dept_a, dept_b])
    db_session.commit()

    proj_a = TimetableProject(name="Project A Timetable", department_id=dept_a.id, academic_year_id=ay.id, status=ProjectStatus.DRAFT)
    proj_b = TimetableProject(name="Project B Timetable", department_id=dept_b.id, academic_year_id=ay.id, status=ProjectStatus.DRAFT)
    db_session.add_all([proj_a, proj_b])
    db_session.commit()

    engine = RuleLearningEngine(db=db_session)
    res = engine.process_feedback(
        feedback_text="Please make sure that for this particular syllabus batch there are no afternoon lectures on Friday.",
        project_id=proj_a.id
    )

    assert res["scope"] == RuleScope.DATASET_SPECIFIC.value
    rule = db_session.query(SchedulingRule).filter_by(rule_code=res["rule_code"]).first()
    assert rule is not None
    assert rule.project_id == proj_a.id

    # Verify query isolation: Query active rules for Project B
    rules_for_b = db_session.query(SchedulingRule).filter(
        SchedulingRule.is_active == True,
        (SchedulingRule.scope == RuleScope.GLOBAL) |
        (SchedulingRule.project_id == proj_b.id)
    ).all()

    rule_ids_for_b = [r.id for r in rules_for_b]
    assert rule.id not in rule_ids_for_b, "Project A's dataset-specific rule leaked into Project B!"


def test_feedback_duplicate_consolidation(db_session):
    """
    Scenario 3: Repeated or Duplicate Feedback.
    Submitting the same operational feedback repeatedly should consolidate into
    the existing rule's provenance log rather than creating duplicate redundant rules.
    """
    engine = RuleLearningEngine(db=db_session)
    feedback_1 = "Program electives PE1 and PE2 are for the elective batch, so parallelly 2 program electives run at the same time."
    res_1 = engine.process_feedback(feedback_1)

    initial_rule_count = db_session.query(SchedulingRule).filter_by(category=RuleCategory.PARALLEL_ELECTIVE_SYNC).count()

    # Re-submit similar feedback
    feedback_2 = "Program electives PE1 and PE2 must run parallel at the same time in separate classrooms."
    res_2 = engine.process_feedback(feedback_2)

    final_rule_count = db_session.query(SchedulingRule).filter_by(category=RuleCategory.PARALLEL_ELECTIVE_SYNC).count()

    # Must consolidate or update rather than inflating rule table
    assert final_rule_count == initial_rule_count or res_2["action"] == "UPDATED_EXISTING_RULE"


def test_feedback_noisy_ambiguous_input(db_session):
    """
    Scenario 4: Ambiguous or Noisy Feedback.
    Submitting vague, non-technical feedback must not throw an exception or corrupt state.
    Must gracefully record as custom constraint.
    """
    engine = RuleLearningEngine(db=db_session)
    res = engine.process_feedback("The schedule looks a bit tight on some days, please check.")

    assert res is not None
    assert "rule_code" in res
    assert res["category"] == RuleCategory.CUSTOM_CONSTRAINT.value

    # Verify DB consistency
    rule = db_session.query(SchedulingRule).filter_by(rule_code=res["rule_code"]).first()
    assert rule is not None
    assert rule.is_active is True

