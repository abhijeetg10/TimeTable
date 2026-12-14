from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models import (
    AcademicYear,
    Department,
    Faculty,
    LearnedPreference,
    Room,
    TimetableProject,
)
from app.api.v1.ai_assistant import (
    AIActionPayload,
    AIApplyRequest,
    AIQueryRequest,
    RLRewardRequest,
    apply_ai_actions,
    consult_ai_assistant,
    list_learned_preferences,
    record_rl_reward,
    get_ai_onboarding_interview,
)

engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def test_chat_to_fix_query_and_rl_reward_lifecycle():
    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()
    try:
        ay = AcademicYear(year_label="2026-27", semester="SEM-II", is_active=True)
        dept = Department(dept_code="IT", dept_name="Information Technology")
        db.add_all([ay, dept])
        db.flush()
        fac = Faculty(department_id=dept.id, primary_code="ARJ", full_name="Prof. ARJ")
        room = Room(room_code="CR-26", room_name="Classroom 26", room_type="CLASSROOM", seating_capacity=70)
        proj = TimetableProject(
            name="RL Test Project",
            academic_year_id=ay.id,
            department_id=dept.id,
        )
        db.add_all([fac, room, proj])
        db.commit()

        # 1. Chat-to-Fix query for soft subject spread
        q_data = consult_ai_assistant(
            AIQueryRequest(
                project_id=proj.id,
                prompt="Make subject spread soft constraint and avoid consecutive lectures",
            ),
            db=db,
        )
        assert q_data["requires_confirmation"] is True
        assert any(a["action_type"] == "soft_constraint" for a in q_data["proposed_actions"])

        # 2. Chat-to-Fix query for faculty EEDP unavailability
        q_fac = consult_ai_assistant(
            AIQueryRequest(
                project_id=proj.id,
                prompt="Prof. ARJ has FY EEDP on Friday 3 to 5, mark busy",
            ),
            db=db,
        )
        assert q_fac["requires_confirmation"] is True
        assert any(a["action_type"] == "faculty_unavailability" for a in q_fac["proposed_actions"])

        # 3. Record LearnedPreference (as apply_ai_actions does)
        pref = LearnedPreference(
            preference_key="soft_subject_spread",
            title="Soft Subject Spread (<=2/day, avoid consecutive)",
            category="SOLVER_PREFERENCE",
            rule_logic=q_data["proposed_actions"][0]["rule_logic"],
            reward_score=1.0,
            positive_count=1,
            negative_count=0,
            is_active=True,
        )
        db.add(pref)
        db.commit()
        pref_id = pref.id

        # 4. Positive RL reward (+1 -> 2.0)
        r_pos = record_rl_reward(
            RLRewardRequest(preference_ids=[pref_id], reward=1, note="Looks great!"),
            db=db,
        )
        assert r_pos["preferences"][0]["reward_score"] == 2.0

        # 5. Repeated negative RL rewards (-1 x4 -> -2.0 -> auto-deactivates)
        for _ in range(4):
            r_neg = record_rl_reward(
                RLRewardRequest(preference_ids=[pref_id], reward=-1),
                db=db,
            )
        assert r_neg["preferences"][0]["reward_score"] == -2.0
        assert r_neg["preferences"][0]["is_active"] is False

        # 6. List learned preferences
        list_res = list_learned_preferences(db=db)
        assert list_res["total"] >= 1

        # 7. Proactive onboarding interview
        onb = get_ai_onboarding_interview(project_id=proj.id, db=db)
        assert len(onb["questions"]) >= 4
        assert len(onb["quick_chips"]) >= 4
        assert "Program Electives" in onb["greeting_markdown"]
    finally:
        db.close()
