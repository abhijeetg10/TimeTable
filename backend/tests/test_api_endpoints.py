import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from app.main import health_check
from app.api.v1.faculty import list_faculty
from app.api.v1.rooms import get_rooms
from app.api.v1.curriculum import list_offerings
from app.api.v1.ai_assistant import list_scheduling_rules
from app.api.v1.verification import list_flags
from app.api.v1.projects_management import list_projects
from app.api.v1.timetables import get_version_sessions, list_versions
from app.models import TimetableVersion
from app.core.database import SessionLocal

@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()

def test_health_check():
    res = health_check()
    assert res["status"] == "HEALTHY"
    assert res["database"] == "CONNECTED"
    assert "RIT" in res["system"]

def test_faculty_endpoint(db):
    res = list_faculty(db=db)
    assert "faculty" in res
    assert len(res["faculty"]) >= 15
    codes = [f["primary_code"] for f in res["faculty"]]
    assert "DSB" in codes
    assert "SPP" in codes

def test_rooms_endpoint(db):
    res = get_rooms(db=db)
    assert "rooms" in res
    assert len(res["rooms"]) >= 10
    codes = [r["room_code"] for r in res["rooms"]]
    assert "CR-26" in codes
    assert "CR-27" in codes
    assert "L1" in codes

def test_curriculum_endpoint(db):
    res = list_offerings(db=db)
    assert "offerings" in res
    assert len(res["offerings"]) > 0
    codes = [o["course_code"] for o in res["offerings"]]
    assert "CI330" in codes

def test_rules_endpoint(db):
    res = list_scheduling_rules(None, None, False, db=db)
    assert res["status"] == "SUCCESS"
    assert res["total"] >= 10
    assert len(res["rules"]) >= 10
    rule_codes = [r["rule_code"] for r in res["rules"]]
    assert "RULE-GEN-001" in rule_codes
    assert "RULE-GEN-006" in rule_codes

def test_verification_flags_endpoint(db):
    res = list_flags(db=db)
    assert "flags" in res
    assert "total" in res

def test_projects_endpoint(db):
    res = list_projects(db=db)
    assert isinstance(res, list)
    assert len(res) >= 1
    p = res[0]
    assert p["department_code"] == "IT"

def test_timetable_versions_endpoint(db):
    res = list_versions(academic_year_id=2, db=db)
    assert isinstance(res, list)
    assert len(res) >= 1
    v = res[0]
    assert v["solver_status"] in ["OPTIMAL", "FEASIBLE"]

def test_timetable_sessions_endpoint(db):
    latest_v = db.query(TimetableVersion).order_by(TimetableVersion.id.desc()).first()
    assert latest_v is not None, "No TimetableVersion found in DB"
    res = get_version_sessions(version_id=latest_v.id, view_type="class", filter_val="TY", db=db)
    assert "sessions" in res
    assert len(res["sessions"]) > 0
    s0 = res["sessions"][0]
    assert "day" in s0
    assert "start_time" in s0
    assert "room_code" in s0
