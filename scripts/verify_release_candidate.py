"""
=============================================================================
MANDATORY RELEASE CANDIDATE VERIFICATION SCRIPT
Rajarambapu Institute of Technology (RIT) – Intelligent Timetable Generator
=============================================================================
Usage: python scripts/verify_release_candidate.py
Executes:
  1. Verified Database Backup Check
  2. Fresh Primary Load Sheet (Load Sheet.xlsx) Ingestion Pipeline Audit
  3. Fresh Production Timetable Generation (CP-SAT Solver)
  4. Deterministic Independent Zero-Collision Validation Audit
  5. Multi-Page PDF Master Booklet Export Verification
  6. Multi-Tab Excel Workbook Export Verification
=============================================================================
"""
import sys
import os
import sqlite3
import openpyxl
import fitz
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

backend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'backend'))
if backend_path not in sys.path:
    sys.path.insert(0, backend_path)

from app.core.database import SessionLocal, Base
from app.solver.cpsat_scheduler import CPSATScheduler
from app.validator.independent_validator import IndependentValidator
from app.exporters.pdf_timetable import PDFTimetableExporter
from app.exporters.excel_timetable import ExcelTimetableExporter
from app.parser.excel_loader import run_normalization_pipeline
from app.models import TimetableProject, AcademicYear, Department, Faculty, Course


def run_mandatory_release_verification():
    print("=" * 80)
    print("  RIT IT DEPARTMENT – MANDATORY RELEASE READINESS VERIFICATION")
    print("=" * 80)

    # 1. VERIFIED DATABASE BACKUP CHECK
    print("\n[CHECK 1/6] Verifying Database Backup Integrity...")
    backup_path = os.path.join(backend_path, "timetable_backup.db")
    assert os.path.exists(backup_path), f"Backup database not found at {backup_path}"
    
    b_conn = sqlite3.connect(backup_path)
    cur = b_conn.cursor()
    cur.execute("PRAGMA integrity_check;")
    chk = cur.fetchone()[0]
    b_conn.close()
    assert chk == "ok", f"Backup database failed integrity check: {chk}"
    print(f"  --> PASS: Verified backup present at {backup_path} (PRAGMA integrity_check: {chk})")

    # 2. FRESH PRIMARY LOAD SHEET INGESTION PIPELINE VERIFICATION
    print("\n[CHECK 2/6] Verifying Fresh Primary Load Sheet Ingestion (Load Sheet.xlsx)...")
    excel_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'Load Sheet.xlsx'))
    assert os.path.exists(excel_path), f"Primary load sheet not found at {excel_path}"
    
    # Run in an isolated staging memory database to verify fresh upload without mutating production state
    staging_engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=staging_engine)
    staging_db = sessionmaker(bind=staging_engine)()
    try:
        norm_res = run_normalization_pipeline(
            db=staging_db,
            excel_path=excel_path,
            year_label="2026-27",
            semester="SEM-II",
            dept_code="IT"
        )
        assert norm_res["status"] == "SUCCESS", f"Ingestion failed: {norm_res}"
        assert norm_res["faculty_loaded"] >= 10, f"Expected >= 10 faculty, got {norm_res['faculty_loaded']}"
        assert norm_res["teaching_allocations_extracted"] >= 50, f"Expected >= 50 allocations, got {norm_res['teaching_allocations_extracted']}"
        print(f"  --> PASS: Fresh Ingestion Pipeline Verified ({norm_res['faculty_loaded']} faculty, {norm_res['teaching_allocations_extracted']} allocations)")
    finally:
        staging_db.close()

    # 3. FRESH PRODUCTION TIMETABLE GENERATION
    print("\n[CHECK 3/6] Executing Fresh Timetable Generation on Production Database via CP-SAT...")
    db = SessionLocal()
    try:
        ay = db.query(AcademicYear).filter_by(is_active=True).first()
        dept = db.query(Department).filter_by(dept_code="IT").first()
        proj = db.query(TimetableProject).filter_by(department_id=dept.id).first()

        assert ay is not None, "No active academic year found in database"
        assert dept is not None, "IT Department not found in database"
        assert proj is not None, "Default project not found in database"

        scheduler = CPSATScheduler(db=db, academic_year_id=ay.id, department_id=dept.id)
        solve_res = scheduler.build_and_solve(
            time_limit_seconds=30.0,
            project_id=proj.id,
            selected_classes=proj.selected_classes,
            constraint_config=proj.constraint_config,
            version_tag="RELEASE_1.0_PRODUCTION_VERIFIED"
        )

        assert solve_res["solver_status"] in ["OPTIMAL", "FEASIBLE"], f"Solver failed: {solve_res}"
        fresh_version_id = solve_res["version_id"]
        v_num = solve_res["version_number"]
        sessions_count = solve_res["sessions_generated"]
        print(f"  --> PASS: Solver Status = {solve_res['solver_status']} in {solve_res['runtime_seconds']}s")
        print(f"  --> Fresh Timetable Version Generated: #{v_num} (ID: {fresh_version_id})")
        print(f"  --> Total Scheduled Sessions: {sessions_count}")

        # 4. DETERMINISTIC INDEPENDENT ZERO-COLLISION VALIDATION
        print("\n[CHECK 4/6] Executing Independent Zero-Collision Validation Engine...")
        validator = IndependentValidator(db, fresh_version_id)
        val_report = validator.validate()

        print(f"  Audited Sessions: {val_report['total_sessions_audited']}")
        print(f"  Faculty Conflicts: {val_report['faculty_conflicts_count']}")
        print(f"  Classroom / Lab Conflicts: {val_report['room_conflicts_count']}")
        print(f"  Student Cohort Conflicts: {val_report['student_conflicts_count']}")
        print(f"  Lunch Break Violations: {val_report['break_violations_count']}")
        print(f"  Central Slot Violations: {val_report['central_slot_violations_count']}")
        print(f"  Consecutive Block Violations: {val_report['consecutive_block_violations_count']}")

        assert val_report["overall_status"] == "PASS", f"Validation audit failed: {val_report}"
        assert val_report["faculty_conflicts_count"] == 0
        assert val_report["room_conflicts_count"] == 0
        assert val_report["student_conflicts_count"] == 0
        assert val_report["break_violations_count"] == 0
        assert val_report["central_slot_violations_count"] == 0
        assert val_report["consecutive_block_violations_count"] == 0
        print("  --> PASS: Independent Validation Status = PASS (0 Hard Constraint Clashes)")

        # 5. MULTI-PAGE PDF MASTER BOOKLET EXPORT
        print("\n[CHECK 5/6] Generating and Verifying Master PDF Booklet Export...")
        pdf_exporter = PDFTimetableExporter(db, fresh_version_id)
        pdf_buf = pdf_exporter.export_master_booklet_pdf()
        pdf_bytes = pdf_buf.getvalue()
        assert len(pdf_bytes) > 50000, f"PDF export too small: {len(pdf_bytes)} bytes"

        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        page_count = len(doc)
        assert page_count >= 20, f"Expected >= 20 pages in Master Booklet, got {page_count}"

        pdf_text = ""
        for p in doc:
            pdf_text += p.get_text() + "\n"
        assert "RIT" in pdf_text or "Rajarambapu" in pdf_text
        print(f"  --> PASS: Generated Master Booklet PDF ({len(pdf_bytes)} bytes, {page_count} pages)")

        # 6. MULTI-TAB EXCEL WORKBOOK EXPORT
        print("\n[CHECK 6/6] Generating and Verifying Multi-Tab Excel Workbook Export...")
        excel_exporter = ExcelTimetableExporter(db, fresh_version_id)
        excel_buf = excel_exporter.export_workbook()
        excel_bytes = excel_buf.getvalue()
        assert len(excel_bytes) > 10000, f"Excel export too small: {len(excel_bytes)} bytes"

        excel_buf.seek(0)
        wb = openpyxl.load_workbook(excel_buf)
        tab_names = wb.sheetnames
        assert len(tab_names) >= 2, f"Expected >= 2 tabs, got {tab_names}"
        print(f"  --> PASS: Generated Excel Workbook ({len(excel_bytes)} bytes, Tabs: {tab_names})")

        print("\n" + "=" * 80)
        print("  ALL MANDATORY RELEASE CHECKS HAVE PASSED WITH 100% SUCCESS!")
        print(f"  FRESH PRODUCTION VERSION ID: {fresh_version_id} (Version #{v_num})")
        print("=" * 80)
        return fresh_version_id, v_num
    finally:
        db.close()


if __name__ == "__main__":
    v_id, v_num = run_mandatory_release_verification()
    sys.exit(0)
