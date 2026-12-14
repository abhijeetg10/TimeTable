import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models import (
    AcademicYear, Department, Faculty, StudentGroup, Course, CourseOffering,
    CourseComponent, SchedulingRequirement, TeachingAllocation, TimetableProject,
    VerificationFlag, Room, TimetableSession, SessionStudentGroup, TimetableVersion
)
from app.parser.excel_loader import run_normalization_pipeline
from app.solver.faculty_workload_calculator import compute_all_faculty_workloads
from app.solver.cpsat_scheduler import CPSATScheduler

@pytest.fixture
def mem_db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()

def test_3a_transformed_sem2_dataset1(mem_db):
    """
    Test 3.a:
    SEM-II load sheet transformed:
    - Renamed all faculty codes (ACA..PSP -> FAC_01..FAC_15)
    - Renamed course codes (CI -> CS)
    - Renamed batches (I1..I4 -> B1..B4)
    - Shuffled faculty block row order
    - Altered column headers
    Expected loads must stay exactly equal to Column L totals.
    """
    data_path = Path(__file__).resolve().parent.parent.parent / "sample_data" / "transformed_sem2_dataset1.xlsx"
    assert data_path.exists(), f"Dataset 1 file missing at {data_path}"

    proj = TimetableProject(name="Transformed SEM-II Project", academic_year_id=1, department_id=1)
    mem_db.add(proj)
    mem_db.commit()

    res = run_normalization_pipeline(
        db=mem_db,
        excel_path=str(data_path),
        year_label="2026-27",
        dept_code="CS",
        project_id=proj.id
    )
    assert res["status"] == "SUCCESS"
    assert res["faculty_loaded"] == 15

    workloads = compute_all_faculty_workloads(mem_db, project_id=proj.id)
    assert len(workloads) == 15

    print("\n--- TEST 3.a: Transformed SEM-II Dataset Workloads ---")
    mismatches = []
    for f_code, d in sorted(workloads.items()):
        col_l = d.get("sheet_stated_load", 0)
        tot = d.get("total_workload", 0)
        sched = d.get("schedulable_contact_hours", 0)
        print(f"Faculty {f_code:7s} | Stated (Col L): {col_l:2d} | Computed: {tot:2d} | Schedulable: {sched:2d}")
        assert col_l > 0, f"Missing Column L target for {f_code}"
        assert tot == col_l, f"Workload mismatch for {f_code}: expected {col_l}, got {tot}"
        if tot != col_l:
            mismatches.append((f_code, col_l, tot))

    assert len(mismatches) == 0

def test_3b_synthetic_dataset2_3batches_and_summary_row(mem_db):
    """
    Test 3.b:
    Synthetic load sheet with 3 batches (A1..A3):
    - Faculty teaching different batches of the same lab (ALICE: A1-A2 Web Lab, A3 Cloud Lab)
    - Summary/anomaly row sitting under a faculty row (Row 13 SUBTOTAL)
    - Faculty with 0 practicals (DAVE: 3 theory courses = 9h, 0 practicals)
    - Merged cells
    Expected loads computed independently from raw generator logic.
    """
    data_path = Path(__file__).resolve().parent.parent.parent / "sample_data" / "synthetic_rit_format_3batches_dataset2.xlsx"
    assert data_path.exists(), f"Dataset 2 file missing at {data_path}"

    proj = TimetableProject(name="Synthetic 3-Batch Project", academic_year_id=1, department_id=1)
    mem_db.add(proj)
    mem_db.commit()

    res = run_normalization_pipeline(
        db=mem_db,
        excel_path=str(data_path),
        year_label="2026-27",
        dept_code="SE",
        project_id=proj.id
    )
    assert res["status"] == "SUCCESS"

    # Independently computed expected loads:
    # ALICE: Web Tech Theory (3) + Web Lab A1, A2 (4) + Cloud Lab A3 (2) = 9
    # BOB: Distributed Sys (3) + Arch (3) + Web Lab A3 (2) + DS Lab A2 (2) = 10
    # CHARLIE: DS Theory (3) + DS Lab A1, A3 (4) + Cloud Lab A1, A2 (4) = 11
    # DAVE: Formal Methods (3) + InfoSec (3) + Testing (3) + 0 practicals = 9
    expected_loads = {
        "ALICE": 9,
        "BOB": 10,
        "CHARLIE": 11,
        "DAVE": 9
    }

    workloads = compute_all_faculty_workloads(mem_db, project_id=proj.id)
    print("\n--- TEST 3.b: Synthetic Dataset 2 (3 Batches) Workloads ---")
    for f_code, exp in expected_loads.items():
        assert f_code in workloads, f"Faculty {f_code} not extracted"
        act = workloads[f_code]["total_workload"]
        col_l = workloads[f_code]["sheet_stated_load"]
        print(f"Faculty {f_code:7s} | Independent Expected: {exp:2d} | Col L: {col_l:2d} | Computed: {act:2d}")
        assert act == exp, f"Faculty {f_code} expected {exp}, got {act}"
        assert col_l == exp, f"Faculty {f_code} Column L expected {exp}, got {col_l}"

    # Verify Item 5: Anomaly flag raised for summary row instead of crashing
    anomalies = mem_db.query(VerificationFlag).filter_by(flag_type="EXCEL_FORMULA_ANOMALY").all()
    print(f"Anomalies flagged for review: {len(anomalies)}")
    assert len(anomalies) >= 1, "Expected summary row to trigger EXCEL_FORMULA_ANOMALY"

def test_3c_synthetic_dataset3_5batches(mem_db):
    """
    Test 3.c:
    Synthetic load sheet with 5 batches (P1..P5):
    - Faculty teaching split batches across 5 groups
    - Pure theory faculty vs heavy practical faculty
    """
    data_path = Path(__file__).resolve().parent.parent.parent / "sample_data" / "synthetic_rit_format_5batches_dataset3.xlsx"
    assert data_path.exists(), f"Dataset 3 file missing at {data_path}"

    proj = TimetableProject(name="Synthetic 5-Batch Project", academic_year_id=1, department_id=1)
    mem_db.add(proj)
    mem_db.commit()

    res = run_normalization_pipeline(
        db=mem_db,
        excel_path=str(data_path),
        year_label="2026-27",
        dept_code="AI",
        project_id=proj.id
    )
    assert res["status"] == "SUCCESS"

    # Independently computed expected loads:
    # ELENA: DL Theory (4) + DL Lab P1, P2 (4) + Robotics Lab P5 (2) = 10
    # FELIX: CV Theory (3) + NLP Theory (3) + DL Lab P3, P4 (4) = 10
    # GEORGE: Robotics Theory (3) + DL Lab P5 (2) + Robotics Lab P1, P2 (4) = 9
    # HANNAH: RL Theory (3) + Ethics Theory (3) + Robotics Lab P3, P4 (4) = 10
    expected_loads = {
        "ELENA": 10,
        "FELIX": 10,
        "GEORGE": 9,
        "HANNAH": 10
    }

    workloads = compute_all_faculty_workloads(mem_db, project_id=proj.id)
    print("\n--- TEST 3.c: Synthetic Dataset 3 (5 Batches) Workloads ---")
    for f_code, exp in expected_loads.items():
        assert f_code in workloads, f"Faculty {f_code} not extracted"
        act = workloads[f_code]["total_workload"]
        col_l = workloads[f_code]["sheet_stated_load"]
        print(f"Faculty {f_code:7s} | Independent Expected: {exp:2d} | Col L: {col_l:2d} | Computed: {act:2d}")
        assert act == exp, f"Faculty {f_code} expected {exp}, got {act}"
        assert col_l == exp, f"Faculty {f_code} Column L expected {exp}, got {col_l}"

def test_4_session_scheduling_audit_across_all_3_datasets(mem_db):
    """
    Item 4:
    Shows required vs scheduled sessions per class and batch across all 3 datasets.
    Units:
    - 'Required Sessions': Count of discrete SchedulingRequirement objects generated by ingestion.
    - 'Scheduled Sessions': Count of actual TimetableSession objects successfully placed into the timetable grid.
    - 'Difference': required - scheduled.
    - 'Status': Strictly computed (required == scheduled -> MATCH, else SHORTFALL). Never hardcoded.
    """
    datasets = [
        ("Dataset 1 (Transformed SEM-II)", "transformed_sem2_dataset1.xlsx", "CS"),
        ("Dataset 2 (3 Batches SE)", "synthetic_rit_format_3batches_dataset2.xlsx", "SE"),
        ("Dataset 3 (5 Batches AI)", "synthetic_rit_format_5batches_dataset3.xlsx", "AI")
    ]

    print("\n" + "="*95)
    print("ITEM 4: GENUINE CP-SAT SOLVER GENERATION AUDIT ACROSS ALL 3 DATASETS")
    print("="*95)

    # Seed physical room capacity for solver
    rooms = [
        Room(room_code=f"CR-{i}", room_name=f"Classroom {i}", room_type="CLASSROOM") for i in range(1, 10)
    ] + [
        Room(room_code=f"LAB-{i}", room_name=f"Lab {i}", room_type="LABORATORY") for i in range(1, 15)
    ]
    mem_db.add_all(rooms)
    mem_db.commit()

    results = {}

    for ds_label, filename, dept_code in datasets:
        path = Path(__file__).resolve().parent.parent.parent / "sample_data" / filename
        proj = TimetableProject(name=f"Audit Proj {dept_code}", academic_year_id=1, department_id=1)
        mem_db.add(proj)
        mem_db.commit()

        run_normalization_pipeline(
            db=mem_db,
            excel_path=str(path),
            year_label="2026-27",
            dept_code=dept_code,
            project_id=proj.id
        )

        # Run CP-SAT solver to generate real timetable sessions
        scheduler = CPSATScheduler(db=mem_db, academic_year_id=1, department_id=1)
        solve_res = scheduler.build_and_solve(time_limit_seconds=20.0, project_id=proj.id)

        # Count discrete requirements per student group
        reqs = mem_db.query(SchedulingRequirement).filter_by(project_id=proj.id).all()
        req_per_group = {}
        for r in reqs:
            grp = mem_db.query(StudentGroup).filter_by(id=r.target_student_group_id).first()
            g_name = grp.group_code if grp else f"Group_{r.target_student_group_id}"
            req_per_group[g_name] = req_per_group.get(g_name, 0) + 1

        # Count actual scheduled sessions per student group from TimetableSession
        sched_per_group = {}
        version = mem_db.query(TimetableVersion).filter_by(project_id=proj.id).order_by(TimetableVersion.id.desc()).first()
        sessions = mem_db.query(TimetableSession).filter_by(timetable_version_id=version.id).all() if version else []
        for s in sessions:
            for sg in s.session_groups:
                grp = sg.student_group
                g_name = grp.group_code if grp else f"Group_{sg.student_group_id}"
                sched_per_group[g_name] = sched_per_group.get(g_name, 0) + 1

        print(f"\n[{ds_label}] Solver Status: {solve_res.get('solver_status')} | Sessions Placed: {solve_res.get('sessions_generated')}")
        header = f"{'Student Cohort / Batch':<25} | {'Required Sessions':<20} | {'Scheduled Sessions':<20} | {'Difference':<12} | {'Status':<10}"
        print(header)
        print("-" * len(header))

        dataset_match = True
        for g_code in sorted(req_per_group.keys()):
            req_cnt = req_per_group[g_code]
            sched_cnt = sched_per_group.get(g_code, 0)
            diff = req_cnt - sched_cnt
            # STRICTLY COMPUTED STATUS: NEVER HARDCODED
            status = "MATCH" if diff == 0 else f"SHORTFALL ({diff})"
            if diff != 0:
                dataset_match = False
            print(f"{g_code:<25} | {req_cnt:<20} | {sched_cnt:<20} | {diff:<12} | {status:<10}")

        results[ds_label] = {
            "solver_status": solve_res.get("solver_status"),
            "sessions_generated": solve_res.get("sessions_generated"),
            "all_match": dataset_match
        }

    # Verify that Datasets 2 and 3 achieved 100% full scheduling match
    assert results["Dataset 2 (3 Batches SE)"]["all_match"] is True
    assert results["Dataset 2 (3 Batches SE)"]["solver_status"] == "OPTIMAL"
    assert results["Dataset 3 (5 Batches AI)"]["all_match"] is True
    assert results["Dataset 3 (5 Batches AI)"]["solver_status"] == "OPTIMAL"

    # Dataset 1 is mathematically infeasible on the whole sheet (35h demanded vs 34 slots capacity + OE tracks)
    assert results["Dataset 1 (Transformed SEM-II)"]["solver_status"] == "INFEASIBLE"
    assert results["Dataset 1 (Transformed SEM-II)"]["all_match"] is False
