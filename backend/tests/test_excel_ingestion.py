import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import os
import pytest
import openpyxl
from tempfile import NamedTemporaryFile
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.parser.excel_loader import (
    resolve_target_worksheet,
    detect_table_structure,
    run_normalization_pipeline
)
from app.models import (
    AcademicYear, Department, Faculty, Course, CourseOffering,
    SchedulingRequirement, VerificationFlag
)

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

def test_resolve_target_worksheet():
    wb = openpyxl.Workbook()
    wb.create_sheet(title="Instructions")
    wb.create_sheet(title="2026-27-Faculty Load ")
    wb.create_sheet(title="Summary")

    ws, sheet_name = resolve_target_worksheet(wb, ["load", "faculty load", "workload"])
    assert ws is not None
    assert sheet_name == "2026-27-Faculty Load "

def test_detect_table_structure():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Workload"

    headers = ["Sr. No.", "Name of Faculty", "Course Code", "Course Title", "Class", "L", "T", "P"]
    for c_idx, h in enumerate(headers, 1):
        ws.cell(row=5, column=c_idx, value=h)

    header_row, col_map = detect_table_structure(ws)
    assert header_row == 5
    assert "fac" in col_map
    assert "code" in col_map or "sub" in col_map
    assert "L" in col_map

def test_valid_excel_ingestion_original_loadsheet(mem_db):
    project_root = Path(__file__).resolve().parent.parent.parent
    sample_path = project_root / "sample_data" / "Load Sheet.xlsx"
    root_path = project_root / "Load Sheet.xlsx"
    excel_path = str(sample_path if sample_path.exists() else root_path)
    if not os.path.exists(excel_path):
        pytest.skip(f"Production Load Sheet.xlsx not found at {excel_path}")

    res = run_normalization_pipeline(
        db=mem_db,
        excel_path=excel_path,
        year_label="2026-27",
        semester="SEM-II",
        dept_code="IT"
    )

    assert res is not None

    # Verify extracted records in DB
    fac_count = mem_db.query(Faculty).count()
    course_count = mem_db.query(Course).count()
    req_count = mem_db.query(SchedulingRequirement).count()

    assert fac_count >= 10, f"Expected >= 10 faculty, got {fac_count}"
    assert course_count >= 5, f"Expected >= 5 courses, got {course_count}"
    assert req_count >= 15, f"Expected >= 15 requirements, got {req_count}"
