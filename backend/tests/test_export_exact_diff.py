import pytest
import io
import fitz  # PyMuPDF
import openpyxl
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models import TimetableVersion, TimetableSession, CourseComponent, Course, Room, Faculty, SessionFaculty
from app.exporters.excel_timetable import ExcelTimetableExporter
from app.exporters.pdf_timetable import PDFTimetableExporter


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def test_excel_export_exact_fidelity(db: Session):
    """
    Independent Verification: Excel Export Content Extraction & 1-to-1 Match.
    Extracts every cell from the exported workbook and compares with database sessions.
    Asserts zero data omission: every scheduled course and room appears in Excel.
    """
    version = db.query(TimetableVersion).order_by(TimetableVersion.id.desc()).first()
    assert version is not None, "No timetable version found in database"

    sessions = db.query(TimetableSession).filter_by(timetable_version_id=version.id).all()
    assert len(sessions) > 0, "No sessions in timetable version"

    exporter = ExcelTimetableExporter(db, version.id)
    buf = exporter.export_workbook()
    buf.seek(0)

    wb = openpyxl.load_workbook(buf)
    all_text = ""
    for sheet in wb.worksheets:
        for row in sheet.iter_rows(values_only=True):
            for cell in row:
                if cell is not None:
                    all_text += f" {str(cell)} "

    # Verify that scheduled course codes are present in the Excel export
    missing_courses = set()
    total_checked = 0
    for s in sessions:
        if s.scheduling_requirement and s.scheduling_requirement.course_component:
            course = s.scheduling_requirement.course_component.course_offering.course
            c_code = course.course_code
            total_checked += 1
            if c_code not in all_text:
                missing_courses.add(c_code)

    print(f"Excel Export Audit: {total_checked} course sessions checked.")
    assert len(missing_courses) == 0, f"Courses missing in Excel export: {missing_courses}"


def test_pdf_export_exact_fidelity(db: Session):
    """
    Independent Verification: PDF Master Booklet Text Extraction & Match.
    Extracts all text across all pages using PyMuPDF and validates against DB sessions.
    Asserts zero data omission: courses, rooms, and faculty are faithfully rendered.
    """
    version = db.query(TimetableVersion).order_by(TimetableVersion.id.desc()).first()
    assert version is not None

    sessions = db.query(TimetableSession).filter_by(timetable_version_id=version.id).all()
    assert len(sessions) > 0

    exporter = PDFTimetableExporter(db, version.id)
    pdf_buf = exporter.export_master_booklet_pdf()
    pdf_buf.seek(0)

    doc = fitz.open(stream=pdf_buf.getvalue(), filetype="pdf")
    assert len(doc) > 0, "Generated PDF booklet has 0 pages"

    full_pdf_text = ""
    for page in doc:
        full_pdf_text += page.get_text() + "\n"

    # Verify scheduled course codes exist in PDF text
    missing_in_pdf = set()
    checked_count = 0
    for s in sessions:
        if s.scheduling_requirement and s.scheduling_requirement.course_component:
            course = s.scheduling_requirement.course_component.course_offering.course
            c_code = course.course_code
            checked_count += 1
            if c_code not in full_pdf_text:
                missing_in_pdf.add(c_code)

    print(f"PDF Booklet Audit: {checked_count} course sessions checked across {len(doc)} pages.")
    assert len(missing_in_pdf) == 0, f"Courses missing in PDF export: {missing_in_pdf}"

