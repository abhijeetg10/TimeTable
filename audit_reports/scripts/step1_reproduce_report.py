import os
import sys
import tempfile
import openpyxl
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.abspath('backend'))
from app.core.database import Base
from app.models import (
    Department, AcademicYear, Faculty, StudentGroup, GroupType,
    Course, CourseOffering, CourseComponent, SessionPattern, ComponentType,
    TeachingAllocation, SchedulingRequirement, TimetableProject
)
from app.models.academic_review import (
    AcademicRequirementItem, RequirementStatus, AcademicSessionType
)
from app.parser.excel_loader import run_normalization_pipeline
from app.api.v1.academic_review import _init_review_items_from_db

# 1. Run SEM-II load sheet in isolated temp database
excel_path = 'sample_data/2026-27_SEM-II_lOADSHEET.xlsx'
engine = create_engine('sqlite:///:memory:', echo=False)
Base.metadata.create_all(bind=engine)
Session = sessionmaker(bind=engine)
db = Session()

print('================================================================================')
print('=== STEP 1: REPRODUCTION REPORT — INGESTION PIPELINE ON SEM-II LOAD SHEET ===')
print('================================================================================')

pipeline_res = run_normalization_pipeline(
    db=db,
    excel_path=excel_path,
    year_label='2026-27',
    semester='SEM-II'
)
print('Ingestion Result:', pipeline_res)

ay = db.query(AcademicYear).first()
proj = TimetableProject(
    name='Temp Review Project',
    department_id=1,
    academic_year_id=ay.id if ay else 1,
    semester='SEM-II'
)
db.add(proj)
db.flush()

review_items = _init_review_items_from_db(db, proj)
db.commit()

# Query faculties and review items
faculties = db.query(Faculty).all()
print(f'\nTotal Faculties Ingested: {len(faculties)}')
print(f'Total AcademicRequirementItems Initialized: {len(review_items)}')

# Build per-faculty breakdown
fac_report = {}
for f in faculties:
    fac_report[f.id] = {
        'id': f.id,
        'code': f.primary_code,
        'name': f.full_name,
        'max_target': f.max_weekly_load_hours,
        'stored_load': 0,
        'theory_hours': 0,
        'practical_hours': 0,
        'tutorial_hours': 0,
        'items': []
    }

for it in review_items:
    if not it.faculty_id or it.faculty_id not in fac_report:
        continue
    h = it.total_hours if it.total_hours > 0 else (it.theory_hours + it.practical_hours + it.tutorial_hours)
    f_rep = fac_report[it.faculty_id]
    f_rep['stored_load'] += h
    f_rep['theory_hours'] += it.theory_hours
    f_rep['practical_hours'] += it.practical_hours
    f_rep['tutorial_hours'] += it.tutorial_hours
    f_rep['items'].append(it)

sorted_facs = sorted(fac_report.values(), key=lambda x: x['stored_load'], reverse=True)

print('\n================================================================================')
print('=== COMPLETE PER-FACULTY STORED WORKLOAD TABLE ===')
print('================================================================================')
print(f"{'Code':<5} | {'Faculty Name':<32} | {'Stored Load':<12} | {'Th':<4} | {'Pr':<4} | {'Tut':<4} | {'Max Target':<10} | {'Items Count'}")
print('-' * 95)
for d in sorted_facs:
    print(f"{d['code']:<5} | {d['name'][:32]:<32} | {d['stored_load']:<12} | {d['theory_hours']:<4} | {d['practical_hours']:<4} | {d['tutorial_hours']:<4} | {d['max_target']:<10} | {len(d['items'])}")

print('\n================================================================================')
print('=== DETAILED CONTRIBUTING ITEMS PER FACULTY (SOURCE ROWS & CELLS) ===')
print('================================================================================')
for d in sorted_facs:
    print(f"\n>>> Faculty: {d['code']} — {d['name']} (Stored Total: {d['stored_load']} hrs)")
    for it in d['items']:
        h = it.total_hours if it.total_hours > 0 else (it.theory_hours + it.practical_hours + it.tutorial_hours)
        orig = it.original_data or {}
        src_cell = orig.get('source_cell') or orig.get('sheet_row') or 'Derived'
        print(f"    - ID {it.id:2d}: {it.course_code:10s} | {it.course_name[:28]:28s} | Class={it.class_code:5s} | Batch={it.batch_code:4s} | "
              f"Type={it.session_type:20s} | L={it.theory_hours} P={it.practical_hours} T={it.tutorial_hours} -> Tot={h}h | Status={it.requirement_status}")

db.close()
