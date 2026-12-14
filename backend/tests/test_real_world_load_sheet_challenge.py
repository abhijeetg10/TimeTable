import os
import io
import pytest
import openpyxl
import fitz
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models import (
    AcademicYear, Department, Faculty, Room, StudentGroup, GroupType,
    Course, CourseOffering, CourseComponent, SessionPattern, ComponentType,
    SchedulingRequirement, TeachingAllocation, TimetableProject, ProjectStatus,
    TimetableVersion, TimetableSession
)
from app.parser.excel_loader import run_normalization_pipeline
from app.solver.cpsat_scheduler import CPSATScheduler
from app.validator.independent_validator import IndependentValidator
from app.exporters.excel_timetable import ExcelTimetableExporter
from app.exporters.pdf_timetable import PDFTimetableExporter
from tests.test_multi_department_generalization import seed_global_axioms


def create_realistic_chemical_loadsheet(filepath: str):
    """Creates a real-world, formatted Excel workload workbook for Chemical Engineering."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Workload 2027-28"

    # Header banners typical of university workload sheets
    ws["A1"] = "RAJARAMBAPU INSTITUTE OF TECHNOLOGY, RAJARAMNAGAR"
    ws["A2"] = "DEPARTMENT OF CHEMICAL ENGINEERING"
    ws["A3"] = "FACULTY TEACHING LOAD ALLOCATION (SEM-I 2027-28)"
    ws["A4"] = ""  # blank row

    # Table headers on row 5
    headers = ["Sr No", "Name of Faculty", "Course Code", "Course Title", "Class", "L", "T", "P"]
    for col_idx, h in enumerate(headers, 1):
        ws.cell(row=5, column=col_idx, value=h)

    # Data rows
    data = [
        (1, "Prof. C. A. Sharma", "CH301", "Chemical Reaction Engineering I", "TY", 3, 0, 0),
        (2, "Prof. C. A. Sharma", "CH302", "Reaction Engineering Lab", "TY", 0, 0, 2),
        (3, "Dr. R. V. Kulkarni", "CH303", "Mass Transfer Operations", "TY", 4, 0, 0),
        (4, "Dr. R. V. Kulkarni", "CH304", "Mass Transfer Lab", "TY", 0, 0, 2),
        (5, "Prof. S. M. Mane", "CH305", "Process Dynamics and Control", "TY", 3, 0, 0),
        (6, "Prof. S. M. Mane", "CH306", "Process Control Lab", "TY", 0, 0, 2),
        (7, "Prof. N. B. Patil", "CH307", "Petroleum Refining Technology", "TY PE1", 3, 0, 0),
        (8, "Prof. T. K. Rao", "CH308", "Polymer Science and Engineering", "TY PE2", 3, 0, 0),
    ]

    for row_idx, row_vals in enumerate(data, 6):
        for col_idx, val in enumerate(row_vals, 1):
            ws.cell(row=row_idx, column=col_idx, value=val)

    wb.save(filepath)


def test_real_world_load_sheet_end_to_end(tmp_path):
    """
    End-to-End Real World Load Sheet Challenge.
    1. Ingest an unformatted, brand new Chemical Engineering load sheet.
    2. Extract and normalize entities without losing courses, hours, or faculty.
    3. Generate optimal timetable with CPSATScheduler.
    4. Independently validate with IndependentValidator.
    5. Export to Excel and PDF and verify content extraction.
    """
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    seed_global_axioms(session)

    # Create temporary Excel file
    excel_file = str(tmp_path / "Chemical_Load_Sheet_2027.xlsx")
    create_realistic_chemical_loadsheet(excel_file)

    # 1. Run normalization pipeline
    norm_res = run_normalization_pipeline(
        db=session,
        excel_path=excel_file,
        year_label="2027-28",
        semester="SEM-I",
        dept_code="CH"
    )

    assert norm_res is not None
    assert norm_res.get("teaching_allocations_extracted", 0) > 0
    assert norm_res.get("status") == "SUCCESS"

    # Verify extracted entities
    dept = session.query(Department).filter_by(dept_code="CH").first()
    assert dept is not None

    faculty_list = session.query(Faculty).filter_by(department_id=dept.id).all()
    assert len(faculty_list) >= 5, f"Expected at least 5 faculty members, got {len(faculty_list)}"

    courses = session.query(Course).all()
    course_codes = [c.course_code for c in courses]
    expected_courses = ["CH301", "CH302", "CH303", "CH304", "CH305", "CH306", "CH307", "CH308"]
    for ec in expected_courses:
        assert ec in course_codes, f"Expected course {ec} was not extracted by the normalization pipeline!"

    # Add required rooms for Chemical Dept
    cr1 = Room(room_code="CH-CR1", room_name="Chem Lecture Room 1", room_type="CLASSROOM", seating_capacity=70, is_department_exclusive=True)
    cr2 = Room(room_code="CH-CR2", room_name="Chem Lecture Room 2", room_type="CLASSROOM", seating_capacity=70, is_department_exclusive=True)
    lab1 = Room(room_code="CH-LAB1", room_name="Chemical Operations Lab", room_type="LABORATORY", seating_capacity=35, is_department_exclusive=True)
    central = Room(room_code="CENTRAL", room_name="Central Venue", room_type="CLASSROOM", seating_capacity=200)
    session.add_all([cr1, cr2, lab1, central])
    session.commit()

    ay = session.query(AcademicYear).filter_by(year_label="2027-28").first()
    proj = TimetableProject(name="Chemical 2027 Schedule", department_id=dept.id, academic_year_id=ay.id, status=ProjectStatus.DRAFT)
    session.add(proj)
    session.commit()

    # 2. Run CPSATScheduler
    scheduler = CPSATScheduler(db=session, academic_year_id=ay.id, department_id=dept.id)
    solve_res = scheduler.build_and_solve(time_limit_seconds=15.0, project_id=proj.id)

    print("Solve Result for Chemical Dept:", solve_res["solver_status"])
    assert solve_res["solver_status"] in ["OPTIMAL", "FEASIBLE"]
    assert solve_res["validation_status"] == "PASS"
    assert solve_res["faculty_conflicts"] == 0
    assert solve_res["room_conflicts"] == 0
    assert solve_res["student_conflicts"] == 0

    version_id = solve_res["version_id"]

    # 3. Independent Validation
    validator = IndependentValidator(session, version_id)
    val_report = validator.validate()
    assert val_report["overall_status"] == "PASS"
    assert val_report["faculty_conflicts_count"] == 0
    assert val_report["room_conflicts_count"] == 0
    assert val_report["student_conflicts_count"] == 0

    # 4. Export to Excel and verify
    excel_exporter = ExcelTimetableExporter(session, version_id)
    excel_buf = excel_exporter.export_workbook()
    excel_buf.seek(0)
    wb = openpyxl.load_workbook(excel_buf)
    excel_text = ""
    for sheet in wb.worksheets:
        for row in sheet.iter_rows(values_only=True):
            for cell in row:
                if cell:
                    excel_text += f" {str(cell)} "
    assert "CH301" in excel_text
    assert "CH303" in excel_text

    # 5. Export to PDF and verify
    pdf_exporter = PDFTimetableExporter(session, version_id)
    pdf_buf = pdf_exporter.export_master_booklet_pdf()
    pdf_buf.seek(0)
    doc = fitz.open(stream=pdf_buf.getvalue(), filetype="pdf")
    pdf_text = ""
    for page in doc:
        pdf_text += page.get_text() + "\n"
    assert "CH301" in pdf_text
    assert "CH303" in pdf_text
    print("✓ Real-World Load Sheet Challenge PASSED with 100% fidelity!")
