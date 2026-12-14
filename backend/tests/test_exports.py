import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import io
import pytest
import openpyxl
from app.core.database import SessionLocal
from app.models import TimetableVersion
from app.exporters.pdf_timetable import PDFTimetableExporter
from app.exporters.excel_timetable import ExcelTimetableExporter

@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()

def test_master_booklet_pdf_export(db):
    latest_v = db.query(TimetableVersion).order_by(TimetableVersion.id.desc()).first()
    assert latest_v is not None
    exporter = PDFTimetableExporter(db, latest_v.id)
    pdf_buf = exporter.export_master_booklet_pdf()
    bytes_data = pdf_buf.getvalue()
    assert len(bytes_data) > 50000, f"Master PDF is suspiciously small: {len(bytes_data)} bytes"
    assert bytes_data.startswith(b"%PDF"), "Master booklet output is not a valid PDF file"

def test_faculty_booklet_pdf_export(db):
    latest_v = db.query(TimetableVersion).order_by(TimetableVersion.id.desc()).first()
    exporter = PDFTimetableExporter(db, latest_v.id)
    pdf_buf = exporter.export_faculty_booklet_pdf()
    bytes_data = pdf_buf.getvalue()
    assert len(bytes_data) > 30000
    assert bytes_data.startswith(b"%PDF")

def test_classes_pdf_export(db):
    latest_v = db.query(TimetableVersion).order_by(TimetableVersion.id.desc()).first()
    exporter = PDFTimetableExporter(db, latest_v.id)
    pdf_buf = exporter.export_classes_pdf()
    bytes_data = pdf_buf.getvalue()
    assert len(bytes_data) > 20000
    assert bytes_data.startswith(b"%PDF")

def test_classrooms_and_labs_pdf_export(db):
    latest_v = db.query(TimetableVersion).order_by(TimetableVersion.id.desc()).first()
    exporter = PDFTimetableExporter(db, latest_v.id)
    cr_buf = exporter.export_classrooms_pdf()
    lab_buf = exporter.export_labs_pdf()
    assert len(cr_buf.getvalue()) > 20000
    assert len(lab_buf.getvalue()) > 20000
    assert cr_buf.getvalue().startswith(b"%PDF")
    assert lab_buf.getvalue().startswith(b"%PDF")

def test_excel_timetable_export(db):
    latest_v = db.query(TimetableVersion).order_by(TimetableVersion.id.desc()).first()
    exporter = ExcelTimetableExporter(db, latest_v.id)
    excel_buf = exporter.export_workbook()
    bytes_data = excel_buf.getvalue()
    assert len(bytes_data) > 5000, "Excel output is too small"

    # Verify that the generated stream is a readable Excel workbook
    excel_buf.seek(0)
    wb = openpyxl.load_workbook(excel_buf)
    sheet_names = wb.sheetnames
    assert len(sheet_names) >= 2, f"Expected multiple sheets, got {sheet_names}"
    assert any("B.Tech" in name or "Master" in name or "Faculty" in name for name in sheet_names)

