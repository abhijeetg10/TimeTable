import os
import sys
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.abspath('backend'))
from app.core.database import Base
from app.models import Faculty, Course, CourseOffering, SchedulingRequirement, TimetableProject, Department, AcademicYear
from app.parser.authoritative_excel_loader import run_normalization_pipeline
from app.solver.faculty_workload_calculator import compute_all_faculty_workloads

def test_on_semii():
    engine = create_engine('sqlite:///:memory:', echo=False)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()

    dept = Department(dept_code="IT", dept_name="Information Technology")
    db.add(dept)
    db.flush()

    ay = AcademicYear(year_label="2026-27", semester="SEM-II", is_active=True)
    db.add(ay)
    db.flush()

    proj = TimetableProject(name="IT SEM-II", department_id=dept.id, academic_year_id=ay.id, semester="SEM-II")
    db.add(proj)
    db.flush()

    res = run_normalization_pipeline(
        db=db,
        excel_path='sample_data/2026-27_SEM-II_lOADSHEET.xlsx',
        year_label="2026-27",
        semester="SEM-II",
        dept_code="IT",
        project_id=proj.id
    )

    print("Pipeline result:", res)
    workloads = compute_all_faculty_workloads(db, project_id=proj.id)

    all_matched = True
    print("\n--- Faculty Workload Verification ---")
    for f_code in ["ACA", "DSB", "SPP", "SUM", "PTS", "DTM", "MNM", "ARJ", "MSK", "RSP", "VUP", "VVJ", "SPS", "TNK", "PSP"]:
        d = workloads.get(f_code, {})
        col_l = d.get("sheet_stated_load", 0)
        tot = d.get("total_workload", 0)
        sched = d.get("schedulable_contact_hours", 0)
        matched = (tot == col_l)
        if not matched: all_matched = False
        print(f"{f_code:<5} | Col L: {col_l:<3} | Total: {tot:<3} | Sched: {sched:<3} | Matched: {matched}")

    assert all_matched, "Not all matched on SEM-II!"
    print("ALL 15 MATCHED 100% ON REAL SEM-II!")
    db.close()

def test_on_original():
    engine = create_engine('sqlite:///:memory:', echo=False)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()

    orig_path = 'sample_data/Load Sheet.xlsx'
    if not os.path.exists(orig_path):
        orig_path = 'Load Sheet.xlsx'

    res = run_normalization_pipeline(
        db=db,
        excel_path=orig_path,
        year_label="2026-27",
        semester="SEM-II",
        dept_code="IT"
    )

    fac_count = db.query(Faculty).count()
    course_count = db.query(Course).count()
    req_count = db.query(SchedulingRequirement).count()
    print(f"\nOriginal Sheet: fac={fac_count}, courses={course_count}, reqs={req_count}")
    assert fac_count >= 10
    assert course_count >= 5
    assert req_count >= 15
    print("Original Sheet Ingestion PASSED!")
    db.close()

if __name__ == "__main__":
    test_on_semii()
    test_on_original()
