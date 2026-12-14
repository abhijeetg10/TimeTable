import pytest
import openpyxl
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models import (
    AcademicYear, Department, Faculty, StudentGroup, Course,
    TimetableProject, VerificationFlag
)
from app.models.academic_review import (
    AcademicRequirementItem, RequirementStatus, AcademicSessionType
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

def create_test_sheet(
    tmp_path: Path,
    stated_total: int = 15,
    col_l_blank: bool = False,
    matrix_missing_batch: bool = False,
    formula_val_under_30: bool = False
) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "LOAD SHEET"

    # Header Row
    headers = [
        "S.No", "Emp ID", "Abbr", "Faculty Name",
        "Subject", "Course Code", "Class",
        "L", "P", "IP", "Proj", "Total",
        "", "", "", "", "",
        "Subject Name", "B1", "B2"
    ]
    ws.append(headers)

    # Faculty Block Row 1 (Theory)
    # L = 3, P = 0, stated Column L
    tot_val = None if col_l_blank else stated_total
    ws.append([
        1, "EMP01", "ALPHA", "Dr. Alpha",
        "Data Structures", "CS201", "SY",
        3, 0, 0, 0, tot_val,
        "", "", "", "", "",
        "DS Lab", "ALPHA", "BETA" if matrix_missing_batch else "ALPHA"
    ])

    # Faculty Block Row 2 (Practical in Left Table: P = 4)
    # If formula_val_under_30 is True, write =SUM(I2:I2) into the cell with evaluated value 4
    if formula_val_under_30:
        ws.cell(row=3, column=1, value="")
        ws.cell(row=3, column=5, value="DS Lab")
        ws.cell(row=3, column=6, value="CS202")
        ws.cell(row=3, column=7, value="SY")
        ws.cell(row=3, column=8, value=0)
        # Structural formula with value under 30
        c_p = ws.cell(row=3, column=9, value="=SUM(I2:I2)")
        ws.cell(row=3, column=10, value=0)
        ws.cell(row=3, column=11, value=0)
    else:
        ws.append([
            "", "", "", "",
            "DS Lab", "CS202", "SY",
            0, 4, 0, 0, "",
            "", "", "", "", "",
            "", "", ""
        ])

    file_path = tmp_path / "test_sheet.xlsx"
    wb.save(file_path)
    return file_path

def test_2a_column_l_deliberately_wrong(tmp_path, mem_db):
    """
    Test 2.a:
    Column L is deliberately set to 15 (theory 3 + practical 4 = 7, error is +8).
    - Computed load must equal 7 (the row sum).
    - WORKLOAD_TARGET_MISMATCH must be raised.
    """
    sheet_path = create_test_sheet(tmp_path, stated_total=15, col_l_blank=False)

    proj = TimetableProject(name="Test 2a Project", academic_year_id=1, department_id=1)
    mem_db.add(proj)
    mem_db.commit()

    res = run_normalization_pipeline(
        db=mem_db,
        excel_path=str(sheet_path),
        year_label="2026-27",
        dept_code="CS",
        project_id=proj.id
    )
    assert res["status"] == "SUCCESS"

    workloads = compute_all_faculty_workloads(mem_db, project_id=proj.id)
    assert "ALPHA" in workloads
    alpha = workloads["ALPHA"]

    # Computed total must equal row items sum (3h theory + 4h practical = 7h), NOT 15h
    assert alpha["total_workload"] == 7
    assert alpha["sheet_stated_load"] == 15

    # VerificationFlag must be raised for WORKLOAD_TARGET_MISMATCH
    flags = mem_db.query(VerificationFlag).filter_by(flag_type="WORKLOAD_TARGET_MISMATCH").all()
    assert len(flags) >= 1
    assert any("differs from Column L stated total (15h)" in f.system_notes for f in flags)

def test_2b_column_l_blank(tmp_path, mem_db):
    """
    Test 2.b:
    Column L is blank.
    - Computed load must equal 7 (from rows).
    - FACULTY_WORKLOAD_UNSPECIFIED must be raised.
    """
    sheet_path = create_test_sheet(tmp_path, col_l_blank=True)

    proj = TimetableProject(name="Test 2b Project", academic_year_id=1, department_id=1)
    mem_db.add(proj)
    mem_db.commit()

    res = run_normalization_pipeline(
        db=mem_db,
        excel_path=str(sheet_path),
        year_label="2026-27",
        dept_code="CS",
        project_id=proj.id
    )
    assert res["status"] == "SUCCESS"

    workloads = compute_all_faculty_workloads(mem_db, project_id=proj.id)
    assert "ALPHA" in workloads
    assert workloads["ALPHA"]["total_workload"] == 7

    flags = mem_db.query(VerificationFlag).filter_by(flag_type="FACULTY_WORKLOAD_UNSPECIFIED").all()
    assert len(flags) >= 1
    assert any("has no workload specified in Column L" in f.system_notes for f in flags)

def test_2c_matrix_missing_batch_flag(tmp_path, mem_db):
    """
    Test 2.c:
    Lab matrix is missing one batch for ALPHA:
    Left table specifies 4 practical hours, but matrix assigns only B1 (2h) to ALPHA and B2 to BETA.
    - MATRIX_LEFT_TABLE_MISMATCH must be raised (not silent loss).
    """
    sheet_path = create_test_sheet(tmp_path, stated_total=7, matrix_missing_batch=True)

    proj = TimetableProject(name="Test 2c Project", academic_year_id=1, department_id=1)
    mem_db.add(proj)
    mem_db.commit()

    res = run_normalization_pipeline(
        db=mem_db,
        excel_path=str(sheet_path),
        year_label="2026-27",
        dept_code="CS",
        project_id=proj.id
    )
    assert res["status"] == "SUCCESS"

    flags = mem_db.query(VerificationFlag).filter_by(flag_type="MATRIX_LEFT_TABLE_MISMATCH").all()
    assert len(flags) >= 1
    assert any("ALPHA practical hours in left table (4h) do not match batch matrix allocation (2h)" in f.system_notes for f in flags)

def test_2d_structural_formula_under_30_flag(tmp_path, mem_db):
    """
    Test 2.d:
    A formula cell (=SUM(...)) placed inside a faculty row with NO TOTAL label and a value under 30.
    - Detected structurally via non-evaluated formula text and flagged as EXCEL_FORMULA_ANOMALY.
    """
    sheet_path = create_test_sheet(tmp_path, stated_total=7, formula_val_under_30=True)

    proj = TimetableProject(name="Test 2d Project", academic_year_id=1, department_id=1)
    mem_db.add(proj)
    mem_db.commit()

    res = run_normalization_pipeline(
        db=mem_db,
        excel_path=str(sheet_path),
        year_label="2026-27",
        dept_code="CS",
        project_id=proj.id
    )
    assert res["status"] == "SUCCESS"

    flags = mem_db.query(VerificationFlag).filter_by(flag_type="EXCEL_FORMULA_ANOMALY").all()
    assert len(flags) >= 1
    assert any("Contains range aggregation formula" in f.system_notes for f in flags)

def test_2e_column_l_never_used_in_load_calculation(mem_db):
    """
    Test 2.e:
    Mathematically proves the workload calculator never adds Column L to total_workload.
    We create items with deliberate Column L = 999.
    Total workload MUST strictly equal the sum of course hours (3 + 2 = 5), NOT 999.
    """
    proj = TimetableProject(name="Test 2e Project", academic_year_id=1, department_id=1)
    mem_db.add(proj)
    mem_db.commit()

    # Create Faculty
    fac = Faculty(department_id=1, primary_code="BETA", full_name="Dr. Beta", max_weekly_load_hours=999)
    mem_db.add(fac)
    mem_db.commit()

    # Item 1: Theory 3h with Column L set to 999
    mem_db.add(AcademicRequirementItem(
        project_id=proj.id,
        academic_year_id=1,
        course_code="CS301",
        course_name="Database Systems",
        faculty_id=fac.id,
        faculty_code="BETA",
        faculty_name="Dr. Beta",
        class_code="TY",
        batch_code="ALL",
        session_type=AcademicSessionType.THEORY,
        theory_hours=3,
        practical_hours=0,
        tutorial_hours=0,
        total_hours=3,
        requirement_status=RequirementStatus.COMPULSORY,
        is_active=True,
        original_data={"sheet_col_l": 999}
    ))

    # Item 2: Practical 2h with Column L set to 999
    mem_db.add(AcademicRequirementItem(
        project_id=proj.id,
        academic_year_id=1,
        course_code="CS302",
        course_name="DBMS Lab",
        faculty_id=fac.id,
        faculty_code="BETA",
        faculty_name="Dr. Beta",
        class_code="TY",
        batch_code="B1",
        session_type=AcademicSessionType.PRACTICAL,
        theory_hours=0,
        practical_hours=2,
        tutorial_hours=0,
        total_hours=2,
        requirement_status=RequirementStatus.COMPULSORY,
        is_active=True,
        original_data={"sheet_col_l": 999}
    ))
    mem_db.commit()

    workloads = compute_all_faculty_workloads(mem_db, project_id=proj.id)
    assert "BETA" in workloads
    beta = workloads["BETA"]

    # Assert total_workload is exactly 5 (3 + 2), and NOT 999
    assert beta["total_workload"] == 5, f"total_workload should be 5, got {beta['total_workload']}"
    assert beta["sheet_stated_load"] == 999
    assert beta["reconciled"] is False
    assert beta["discrepancy"] == (5 - 999)
