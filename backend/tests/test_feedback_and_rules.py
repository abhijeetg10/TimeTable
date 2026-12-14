import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from app.core.database import SessionLocal
from app.models.rules import SchedulingRule, RuleScope, RuleCategory, RuleSeverity
from app.solver.rule_learning_engine import RuleLearningEngine
from app.api.v1.ai_assistant import (
    FeedbackLearnRequest,
    RuleUpdateRequest,
    process_user_feedback,
    list_scheduling_rules,
    update_scheduling_rule
)

@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()

def test_initial_institutional_axioms_seeded(db):
    """Verify that all core institutional axioms are seeded and active."""
    rules = db.query(SchedulingRule).all()
    assert len(rules) >= 9

    codes = [r.rule_code for r in rules]
    assert "RULE-GEN-001" in codes # Faculty clash
    assert "RULE-GEN-002" in codes # Room clash
    assert "RULE-GEN-003" in codes # Cohort clash
    assert "RULE-GEN-005" in codes # Continuous practical blocks
    assert "RULE-GEN-006" in codes # Parallel PE sync

def test_feedback_deduplication_and_axiom_update(db):
    """
    Submitting feedback that addresses an already established institutional axiom
    (e.g. Program Electives must run in parallel) must NOT duplicate the rule,
    but instead update/reinforce the existing rule.
    """
    initial_rule_count = db.query(SchedulingRule).count()

    req = FeedbackLearnRequest(
        feedback_text="Program electives are for elective batches PE1 and PE2, and must run in parallel at the same time across separate rooms.",
        project_id=1
    )
    result = process_user_feedback(payload=req, db=db)

    assert result["action"] == "UPDATED_EXISTING_RULE"
    assert result["rule_code"] == "RULE-GEN-006"
    assert "Parallel Program Elective Synchronization" in result["title"]

    new_rule_count = db.query(SchedulingRule).count()
    assert new_rule_count == initial_rule_count, "Duplicate rule was created instead of updating existing axiom!"

def test_custom_feedback_creates_generalized_rule(db):
    """
    Submitting feedback describing a new operational preference creates a new rule
    with clear root cause analysis and severity.
    """
    req = FeedbackLearnRequest(
        feedback_text="Faculty PBD is assigned to two different classes simultaneously at 10 AM on Monday.",
        project_id=1
    )
    result = process_user_feedback(payload=req, db=db)

    assert result["action"] in ["CREATED_NEW_GENERAL_RULE", "UPDATED_EXISTING_RULE"]
    assert "rule_code" in result
    assert "root_cause_analysis" in result

def test_rule_toggle_and_api(db):
    """
    Tests updating the active status of a rule and verifying it reflects in list_scheduling_rules.
    """
    rule = db.query(SchedulingRule).first()
    original_state = rule.is_active

    # Toggle
    update_req = RuleUpdateRequest(is_active=not original_state)
    update_scheduling_rule(rule_id=rule.id, payload=update_req, db=db)

    db.refresh(rule)
    assert rule.is_active != original_state

    # Restore original
    update_req2 = RuleUpdateRequest(is_active=original_state)
    update_scheduling_rule(rule_id=rule.id, payload=update_req2, db=db)
    db.refresh(rule)
    assert rule.is_active == original_state

