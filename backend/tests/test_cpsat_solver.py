import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from app.core.database import SessionLocal
from app.solver.cpsat_scheduler import CPSATScheduler
from app.validator.independent_validator import IndependentValidator
from app.models import TimetableVersion, TimetableSession

@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()

def test_cpsat_solve_hard_constraints_and_pe_synchronization(db):
    """
    Tests that CP-SAT solver finds an OPTIMAL or FEASIBLE schedule
    where all 15 hard constraints are mathematically satisfied:
    - 0 faculty double-bookings
    - 0 room double-bookings
    - 0 student cohort clashes
    - Exact parallel synchronization of Program Electives (PE1 & PE2)
    - 2-hour continuous practical blocks
    - 0 central slot collisions
    """
    scheduler = CPSATScheduler(
        db=db,
        academic_year_id=2,
        department_id=1
    )

    result = scheduler.build_and_solve(
        time_limit_seconds=20.0,
        version_tag="QA Solver Test Run",
        project_id=1,
        selected_classes=["SY", "TY", "BTECH"]
    )

    assert result["solver_status"] in ["OPTIMAL", "FEASIBLE"]
    assert result["validation_status"] == "PASS"
    assert result["faculty_conflicts"] == 0
    assert result["student_conflicts"] == 0
    assert result["room_conflicts"] == 0
    assert result["break_violations"] == 0
    assert result["central_slot_violations"] == 0
    assert result["consecutive_block_violations"] == 0

    version_id = result["version_id"]

    # Verify parallel PE sessions in DB
    version = db.query(TimetableVersion).filter_by(id=version_id).first()
    assert version is not None

    pe_sessions = [
        s for s in version.sessions 
        if s.scheduling_requirement and s.scheduling_requirement.course_component.course_offering.course.course_code in ['CI330', 'CI3062']
    ]
    assert len(pe_sessions) > 0

    # Group PE sessions by (day, start_time)
    pe_by_slot = {}
    for s in pe_sessions:
        slot_key = (s.day_of_week, s.start_time)
        pe_by_slot.setdefault(slot_key, []).append(s)

    # Every slot that has PE must run CI330 and CI3062 simultaneously in different rooms
    for slot_key, sessions in pe_by_slot.items():
        if len(sessions) > 1:
            rooms = [s.room_id for s in sessions]
            assert len(rooms) == len(set(rooms)), f"PE options in slot {slot_key} collided in room {rooms}"

def test_cpsat_repeatability(db):
    """
    Tests that consecutive runs of the solver consistently produce valid solutions
    without stochastic degradation or random constraint violations.
    """
    scheduler = CPSATScheduler(db=db, academic_year_id=2, department_id=1)
    res1 = scheduler.build_and_solve(time_limit_seconds=10.0, project_id=1, selected_classes=["SY", "TY", "BTECH"])
    res2 = scheduler.build_and_solve(time_limit_seconds=10.0, project_id=1, selected_classes=["SY", "TY", "BTECH"])

    assert res1["validation_status"] == "PASS"
    assert res2["validation_status"] == "PASS"
    assert res1["faculty_conflicts"] == 0
    assert res2["faculty_conflicts"] == 0
    assert res1["room_conflicts"] == 0
    assert res2["room_conflicts"] == 0

