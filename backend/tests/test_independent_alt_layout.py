from pathlib import Path
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models import (
    AcademicYear, Department, Faculty, StudentGroup, Course,
    TimetableProject, VerificationFlag
)
from app.parser.excel_loader import run_normalization_pipeline
from app.solver.faculty_workload_calculator import compute_all_faculty_workloads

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

def test_sheet4_no_matrix_different_column_order(mem_db):
    """
    Tests Dataset 4:
    - Different column order: Course Code, Course Title, Faculty Name, Abbr, Class, Batch, L, P, T, Total
    - No batch matrix on right; practicals specified directly per row in left table.
    - Ground truth expected loads computed by external generator script:
      MORPH: 10 (OS 3L + OS Lab B1 2P + OS Lab B2 2P + Adv Net 3L)
      TRIN:   9 (DS 3L + DS Lab B1 2P + DS Lab B2 2P + DS Lab B3 2P)
      NEO:   14 (AI 4L + ML Lab B1 2P + ML Lab B2 2P + ML Lab B3 2P + Capstone 4L)
      CYPH:   8 (Discrete Maths 4L + TOC 4L, 0 practicals)
    """
    file_path = Path(__file__).resolve().parent.parent.parent / "sample_data" / "alt_layout_sheet4_no_matrix.xlsx"
    assert file_path.exists(), f"Sheet 4 file missing at {file_path}"

    expected_ground_truth = {
        "MORPH": 10,
        "TRIN": 9,
        "NEO": 14,
        "CYPH": 8
    }

    proj = TimetableProject(name="Alt Layout Sheet 4 Project", academic_year_id=1, department_id=1)
    mem_db.add(proj)
    mem_db.commit()

    res = run_normalization_pipeline(
        db=mem_db,
        excel_path=str(file_path),
        year_label="2026-27",
        dept_code="CS",
        project_id=proj.id
    )
    assert res["status"] == "SUCCESS"

    workloads = compute_all_faculty_workloads(mem_db, project_id=proj.id)
    print("\n--- TEST: Sheet 4 (No Matrix, Different Column Order) Ground Truth Comparison ---")
    for f_code, exp_load in expected_ground_truth.items():
        assert f_code in workloads, f"Faculty {f_code} was not extracted"
        actual_load = workloads[f_code]["total_workload"]
        print(f"Faculty {f_code:6s} | Ground Truth Expected: {exp_load:2d} | Computed: {actual_load:2d}")
        assert actual_load == exp_load, f"Faculty {f_code} expected {exp_load}, got {actual_load}"

def test_sheet5_split_sections(mem_db):
    """
    Tests Dataset 5:
    - Multi-section / split load sheet across tabs.
    - Ground truth expected loads:
      BW: 7 in Section A (SE 3L + SE Lab 4P)
      CK: 8 in Section A (Cloud 4L + Cloud Lab 4P)
    """
    file_path = Path(__file__).resolve().parent.parent.parent / "sample_data" / "alt_layout_sheet5_split_sections.xlsx"
    assert file_path.exists(), f"Sheet 5 file missing at {file_path}"

    proj = TimetableProject(name="Alt Layout Sheet 5 Project", academic_year_id=1, department_id=1)
    mem_db.add(proj)
    mem_db.commit()

    res = run_normalization_pipeline(
        db=mem_db,
        excel_path=str(file_path),
        year_label="2026-27",
        dept_code="CS",
        project_id=proj.id
    )
    assert res["status"] == "SUCCESS"

    workloads = compute_all_faculty_workloads(mem_db, project_id=proj.id)
    print("\n--- TEST: Sheet 5 (Split Section Sheet) Ground Truth Comparison ---")
    expected_sec_a = {
        "BW": 7,
        "CK": 8
    }
    for f_code, exp_load in expected_sec_a.items():
        assert f_code in workloads, f"Faculty {f_code} was not extracted from sheet"
        actual_load = workloads[f_code]["total_workload"]
        print(f"Faculty {f_code:6s} | Expected: {exp_load:2d} | Computed: {actual_load:2d}")
        assert actual_load == exp_load, f"Faculty {f_code} expected {exp_load}, got {actual_load}"
