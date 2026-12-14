import os
import sys
import openpyxl
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, 'backend')
from app.core.database import Base
from app.models import (
    Department, AcademicYear, Faculty, Course, CourseOffering,
    CourseComponent, ComponentType, StudentGroup, GroupType,
    SchedulingRequirement, TeachingAllocation, CentralSlot, Room
)
from app.parser.excel_loader import run_normalization_pipeline

# 1. Read Raw Sheet
wb = openpyxl.load_workbook('d:/TT/backend/app/uploads/2026-27_SEM-II_lOADSHEET.xlsx', data_only=True)
ws = wb['lOADSHEET']

raw_rows = []
current_faculty = None
current_abbr = None
current_emp = None

for r in range(8, ws.max_row + 1):
    vals = [ws.cell(r, c).value for c in range(1, 13)]
    sno, empid, abbr, fac, subj, ccode, cls, l_val, p_val, ip_val, proj_val, tot = vals[:12]
    
    if fac and str(fac).strip():
        current_faculty = str(fac).strip()
        current_abbr = str(abbr).strip() if abbr else None
        current_emp = str(empid).strip() if empid else None
    
    if subj and str(subj).strip():
        raw_rows.append({
            "row_idx": r,
            "faculty": current_faculty,
            "abbr": current_abbr,
            "emp_id": current_emp,
            "subject": str(subj).strip(),
            "course_code": str(ccode).strip() if ccode else None,
            "class_code": str(cls).strip() if cls else None,
            "theory_hrs": float(l_val) if l_val and str(l_val).replace('.','',1).isdigit() else 0.0,
            "practical_hrs": float(p_val) if p_val and str(p_val).replace('.','',1).isdigit() else 0.0,
            "ip_hrs": float(ip_val) if ip_val and str(ip_val).replace('.','',1).isdigit() else 0.0,
            "proj_hrs": float(proj_val) if proj_val and str(proj_val).replace('.','',1).isdigit() else 0.0,
            "total_reported": tot
        })

print(f"Extracted {len(raw_rows)} raw load rows from Excel.")

# 2. Run Application Normalization Pipeline in isolated audit SQLite DB
audit_db_path = 'd:/TT/audit_reports/audit_run.db'
if os.path.exists(audit_db_path):
    os.remove(audit_db_path)

engine = create_engine(f'sqlite:///{audit_db_path}')
Base.metadata.create_all(bind=engine)
AuditSession = sessionmaker(bind=engine)
db = AuditSession()

try:
    print("\nRunning application normalization pipeline...")
    pipeline_res = run_normalization_pipeline(
        db=db,
        excel_path='d:/TT/backend/app/uploads/2026-27_SEM-II_lOADSHEET.xlsx',
        year_label='2026-27',
        semester='SEM-II',
        project_id=None
    )
    print("Pipeline result:", pipeline_res)
    
    # Check parsed entities
    parsed_fac = db.query(Faculty).all()
    parsed_courses = db.query(Course).all()
    parsed_comps = db.query(CourseComponent).all()
    parsed_allocs = db.query(TeachingAllocation).all()
    parsed_reqs = db.query(SchedulingRequirement).all()
    
    print(f"\n--- PARSED TOTALS ---")
    print(f"Faculty count: {len(parsed_fac)}")
    print(f"Course count: {len(parsed_courses)}")
    print(f"Course components: {len(parsed_comps)}")
    print(f"Teaching allocations: {len(parsed_allocs)}")
    print(f"Scheduling requirements: {len(parsed_reqs)}")
    
    # Calculate parsed hours
    th_hours = sum(c.weekly_hours for c in parsed_comps if c.component_type == ComponentType.THEORY)
    pr_hours = sum(c.weekly_hours for c in parsed_comps if c.component_type == ComponentType.PRACTICAL)
    print(f"Parsed Weekly Theory Hours: {th_hours}")
    print(f"Parsed Weekly Practical Hours: {pr_hours}")

finally:
    db.close()
