import os
import io
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
import openpyxl
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import Base, SessionLocal
from tests.test_multi_department_generalization import seed_global_axioms
from app.models.manual_entry import ManualTimetableDraft
from app.parser.manual_data_ingestor import ManualDataIngestor
from app.exporters.excel_loadsheet_generator import ExcelLoadSheetGenerator
from app.solver.cpsat_scheduler import CPSATScheduler
from app.validator.independent_validator import IndependentValidator
from app.parser.excel_loader import run_normalization_pipeline, detect_table_structure
from app.api.v1.manual_creation import save_draft, get_draft, validate_draft, ManualDraftPayload

@pytest.fixture
def db():
    session = SessionLocal()
    yield session
    session.close()

def test_manual_draft_crud_and_validation(db: Session):
    """Verifies that manual timetable drafts can be saved, fetched, and validated."""
    payload_data = {
        "institution_name": "Rajarambapu Institute of Technology",
        "department_name": "Department of Information Technology",
        "department_code": "IT",
        "hod_name": "Dr. Test HOD",
        "academic_year_label": "2026-27",
        "semester": "SEM-II",
        "working_days": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
        "classes_config": [
            {"class_name": "SY", "student_count": 72, "batch_count": 4},
            {"class_name": "TY", "student_count": 72, "batch_count": 4}
        ],
        "subjects_config": [
            {"name": "Database Management Systems", "code": "CI2062", "class_name": "SY", "category": "CORE", "theory_hours": 3, "practical_hours": 0},
            {"name": "Database Management Systems lab", "code": "CI2082", "class_name": "SY", "category": "PRACTICAL", "theory_hours": 0, "practical_hours": 4},
            {"name": "Machine Learning", "code": "CI3042", "class_name": "TY", "category": "CORE", "theory_hours": 3, "practical_hours": 0},
            {"name": "Major Project", "code": "CI340", "class_name": "TY", "category": "PROJECT", "theory_hours": 0, "practical_hours": 0, "project_hours": 10}
        ],
        "faculty_config": [
            {"name": "Dr. A. C. Adamuthe", "code": "ACA", "employee_id": "E00569", "max_workload": 18, "subjects": "CI340, CI2062"},
            {"name": "Prof. S. P. Patil", "code": "SPP", "employee_id": "E01089", "max_workload": 18, "subjects": "CI3042, CI2082"}
        ],
        "infrastructure_config": [
            {"room_code": "CR-26", "room_name": "Classroom 26", "room_type": "CLASSROOM", "capacity": 72, "is_department_exclusive": True},
            {"room_code": "L1", "room_name": "Lab 1", "room_type": "LABORATORY", "capacity": 25, "is_department_exclusive": True}
        ],
        "locked_slots_config": []
    }
    payload = ManualDraftPayload(**payload_data)

    # 1. Save draft
    res = save_draft(payload=payload, draft_id=None, db=db)
    assert res["status"] == "success"
    draft_id = res["draft_id"]
    assert draft_id is not None

    # 2. Get draft
    draft_data = get_draft(draft_id=draft_id, db=db)
    assert draft_data["department_code"] == "IT"
    assert len(draft_data["subjects_config"]) == 4

    # 3. Validate draft
    val_data = validate_draft(draft_id=draft_id, db=db)
    assert val_data["is_valid"] is True
    assert val_data["classes_count"] == 2
    assert val_data["subjects_count"] == 4

def test_manual_data_ingestor_and_cpsat_solver(db: Session):
    """Verifies that manual data translates to canonical models and CP-SAT solves with 0 collisions."""
    payload = {
        "institution_name": "Rajarambapu Institute of Technology",
        "department_name": "Department of Information Technology",
        "department_code": "IT",
        "academic_year_label": "2026-27",
        "semester": "SEM-II",
        "classes_config": [
            {"class_name": "TY", "student_count": 72, "batch_count": 4}
        ],
        "subjects_config": [
            {"name": "Machine Learning", "code": "CI3042", "class_name": "TY", "category": "CORE", "theory_hours": 3, "practical_hours": 0},
            {"name": "Machine Learning Lab", "code": "CI328", "class_name": "TY", "category": "PRACTICAL", "theory_hours": 0, "practical_hours": 4},
            {"name": "Major Project", "code": "CI340", "class_name": "TY", "category": "PROJECT", "theory_hours": 0, "practical_hours": 0, "project_hours": 10}
        ],
        "faculty_config": [
            {"name": "Dr. A. C. Adamuthe", "code": "ACA", "employee_id": "E00569", "max_workload": 18, "subjects": "CI340"},
            {"name": "Prof. S. P. Patil", "code": "SPP", "employee_id": "E01089", "max_workload": 18, "subjects": "CI3042, CI328"}
        ],
        "infrastructure_config": [
            {"room_code": "CR-26", "room_name": "Classroom 26", "room_type": "CLASSROOM", "capacity": 72, "is_department_exclusive": True},
            {"room_code": "L1", "room_name": "Lab 1", "room_type": "LABORATORY", "capacity": 25, "is_department_exclusive": True},
            {"room_code": "L2", "room_name": "Lab 2", "room_type": "LABORATORY", "capacity": 25, "is_department_exclusive": True}
        ],
        "locked_slots_config": []
    }

    ingestor = ManualDataIngestor(db=db)
    proj = ingestor.ingest_dict(payload, project_name="Test Manual Ingestion Solver")
    assert proj.id is not None

    # Solve via unified CP-SAT engine
    scheduler = CPSATScheduler(
        db=db,
        academic_year_id=proj.academic_year_id,
        department_id=proj.department_id
    )
    result = scheduler.build_and_solve(time_limit_seconds=15.0, project_id=proj.id, selected_classes=["TY"])
    assert result["solver_status"] in ["OPTIMAL", "FEASIBLE"]
    assert result["sessions_generated"] > 0

    ver_id = result["version_id"]
    validator = IndependentValidator(db=db, timetable_version_id=ver_id)
    report = validator.validate()
    assert report["overall_status"] == "PASS"

def test_manual_excel_loadsheet_export_and_reimport(tmp_path):
    """Verifies that generated load sheet follows university template and can be re-ingested."""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    seed_global_axioms(session)

    payload = {
        "institution_name": "Rajarambapu Institute of Technology",
        "department_name": "Department of Information Technology",
        "academic_year_label": "2026-27",
        "semester": "SEM-II",
        "classes_config": [
            {"class_name": "TY", "student_count": 72, "batch_count": 4}
        ],
        "subjects_config": [
            {"name": "Machine Learning", "code": "CI3042", "class_name": "TY", "category": "CORE", "theory_hours": 3, "practical_hours": 0},
            {"name": "Machine Learning Lab", "code": "CI328", "class_name": "TY", "category": "PRACTICAL", "theory_hours": 0, "practical_hours": 4}
        ],
        "faculty_config": [
            {"name": "Prof. S. P. Patil", "code": "SPP", "employee_id": "E01089", "subjects": ["CI3042", "CI328"]}
        ],
        "infrastructure_config": []
    }

    # 1. Generate Excel stream
    gen = ExcelLoadSheetGenerator(payload)
    bio = gen.generate()
    assert len(bio.getvalue()) > 1000

    # 2. Inspect structure
    wb = openpyxl.load_workbook(bio)
    assert "lOADSHEET" in wb.sheetnames
    ws = wb["lOADSHEET"]
    header_row, col_map = detect_table_structure(ws)
    assert header_row >= 4
    assert "fac" in col_map and "sub" in col_map and "code" in col_map

    # 3. Save to temp file and re-import via normalization pipeline
    temp_excel = tmp_path / "manual_exported_loadsheet.xlsx"
    temp_excel.write_bytes(bio.getvalue())

    norm_res = run_normalization_pipeline(
        db=session,
        excel_path=str(temp_excel),
        year_label="2026-27",
        semester="SEM-II",
        dept_code="IT"
    )
    assert norm_res["status"] == "SUCCESS"
    assert norm_res["teaching_allocations_extracted"] > 0
    session.close()
