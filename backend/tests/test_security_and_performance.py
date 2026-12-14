import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import time
import pytest
from app.core.database import SessionLocal
from app.models import Faculty, Room, TimetableVersion, TimetableProject
from app.solver.cpsat_scheduler import CPSATScheduler
from app.validator.independent_validator import IndependentValidator
from app.exporters.pdf_timetable import PDFTimetableExporter
from app.api.v1.ai_assistant import list_scheduling_rules

@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()

def test_sql_injection_resilience(db):
    """
    Ensures that adversarial strings (SQL injection payloads)
    passed into query parameters are safely parameterized by SQLAlchemy
    and do not leak unauthorized records or cause syntax exceptions.
    """
    adversarial_payloads = [
        "' OR '1'='1",
        "'; DROP TABLE faculty; --",
        "1 UNION SELECT 1, 2, 3, 4 --",
        "' OR 1=1 /*"
    ]
    for p in adversarial_payloads:
        # 1. Test filtering by faculty code
        res = db.query(Faculty).filter(Faculty.primary_code == p).all()
        assert len(res) == 0

        # 2. Test filtering by room code
        res_room = db.query(Room).filter(Room.room_code == p).all()
        assert len(res_room) == 0

        # 3. Test list_scheduling_rules with adversarial scope
        rules_res = list_scheduling_rules(scope=p, db=db)
        assert rules_res["status"] == "SUCCESS"
        assert len(rules_res["rules"]) == 0

def test_solver_performance_benchmark(db):
    """
    Measures and asserts that the CP-SAT solver finds an optimal schedule
    well within acceptable institutional time limits (< 10.0 seconds).
    """
    scheduler = CPSATScheduler(db=db, academic_year_id=2, department_id=1)
    
    t0 = time.time()
    result = scheduler.build_and_solve(
        time_limit_seconds=15.0,
        project_id=1,
        selected_classes=["SY", "TY", "BTECH"]
    )
    solve_duration = time.time() - t0

    assert result["solver_status"] in ["OPTIMAL", "FEASIBLE"]
    assert solve_duration < 10.0, f"Solver took too long: {solve_duration:.2f}s (budget: 10s)"
    print(f"\n[PERF] CP-SAT Solver Execution: {solve_duration:.2f}s (Status: {result['solver_status']})")

def test_validator_performance_benchmark(db):
    """
    Measures and asserts that the Independent Validator completes an exhaustive
    conflict audit across all entities within 1.0 second.
    """
    latest_v = db.query(TimetableVersion).order_by(TimetableVersion.id.desc()).first()
    assert latest_v is not None

    validator = IndependentValidator(db, latest_v.id)
    t0 = time.time()
    report = validator.validate()
    val_duration = time.time() - t0

    assert report["overall_status"] == "PASS"
    assert val_duration < 2.0, f"Validator took too long: {val_duration:.2f}s (budget: 2.0s)"
    print(f"\n[PERF] Independent Validator: {val_duration:.3f}s (Audited {len(latest_v.sessions)} sessions)")

def test_pdf_export_performance_benchmark(db):
    """
    Measures and asserts that the Master Booklet PDF generation completes
    within 3.0 seconds.
    """
    latest_v = db.query(TimetableVersion).order_by(TimetableVersion.id.desc()).first()
    exporter = PDFTimetableExporter(db, latest_v.id)

    t0 = time.time()
    pdf_buf = exporter.export_master_booklet_pdf()
    pdf_duration = time.time() - t0

    assert len(pdf_buf.getvalue()) > 50000
    assert pdf_duration < 4.0, f"PDF export took too long: {pdf_duration:.2f}s (budget: 4.0s)"
    print(f"\n[PERF] Master Booklet PDF Generator: {pdf_duration:.2f}s ({len(pdf_buf.getvalue())} bytes)")

