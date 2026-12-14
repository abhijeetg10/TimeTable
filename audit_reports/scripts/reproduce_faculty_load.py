import os
import sys
import tempfile
import openpyxl
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Setup paths
sys.path.insert(0, os.path.abspath('backend'))
from app.core.database import Base
from app.models import (
    Department, AcademicYear, Faculty, StudentGroup, GroupType,
    Course, CourseOffering, CourseComponent, SessionPattern, ComponentType,
    TeachingAllocation, SchedulingRequirement, TimetableProject
)
from app.models.academic_review import (
    AcademicRequirementItem, AcademicRequirementAuditLog, AcademicRequirementSnapshot,
    RequirementStatus, AcademicSessionType
)
from app.parser.excel_loader import run_normalization_pipeline
from app.api.v1.academic_review import _init_review_items_from_db

# Choose file to test
file_candidates = [
    'sample_data/Load Sheet.xlsx',
    'sample_data/2026-27_SEM-II_lOADSHEET.xlsx'
]

for excel_file in file_candidates:
    print(f"\n================================================================================")
    print(f"=== TESTING INGESTION ON: {excel_file} ===")
    print(f"================================================================================")
    
    # Create isolated in-memory or temp SQLite DB
    engine = create_engine("sqlite:///:memory:", echo=False)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    
    try:
        res = run_normalization_pipeline(
            db=db,
            excel_path=excel_file,
            year_label="2026-27",
            semester="SEM-II"
        )
        print("Ingestion result:", res)
        
        # Check Project & Academic Year
        proj = db.query(TimetableProject).first()
        ay = db.query(AcademicYear).first()
        if not proj:
            proj = TimetableProject(
                name="Temp Project",
                department_id=1,
                academic_year_id=ay.id if ay else 1,
                semester="SEM-II"
            )
            db.add(proj)
            db.flush()
            
        # Initialize review items like the app does in academic_review.py
        review_items = _init_review_items_from_db(db, proj)
        print(f"Initialized {len(review_items)} AcademicRequirementItems")
        
        # Now analyze Faculty Workloads in DB
        faculties = db.query(Faculty).all()
        print(f"Total faculties found: {len(faculties)}")
        
        # 1. Faculty load from TeachingAllocations directly
        print("\n--- A. FACULTY LOAD FROM TeachingAllocations ---")
        alloc_summary = {}
        for f in faculties:
            allocs = db.query(TeachingAllocation).filter_by(faculty_id=f.id).all()
            tot_h = sum(a.allocated_weekly_hours for a in allocs)
            alloc_summary[f.id] = {
                'code': f.primary_code,
                'name': f.full_name,
                'total_hours': tot_h,
                'alloc_count': len(allocs),
                'allocs': allocs
            }
        
        sorted_allocs = sorted(alloc_summary.values(), key=lambda x: x['total_hours'], reverse=True)
        for d in sorted_allocs:
            print(f"  Faculty {d['code']:5s} ({d['name'][:30]:30s}): Total={d['total_hours']:2d} hrs ({d['alloc_count']} allocs)")
            
        # 2. Faculty load from AcademicRequirementItems (Academic Review logic)
        print("\n--- B. FACULTY LOAD FROM AcademicRequirementItems (Review Logic) ---")
        fac_rev_summary = {}
        items = db.query(AcademicRequirementItem).filter_by(project_id=proj.id).all()
        for it in items:
            if not it.faculty_id:
                continue
            h = it.total_hours if it.total_hours > 0 else (it.theory_hours + it.practical_hours + it.tutorial_hours)
            fac_rev_summary.setdefault(it.faculty_id, {
                'code': it.faculty_code,
                'name': it.faculty_name,
                'theory': 0, 'practical': 0, 'tutorial': 0, 'total': 0,
                'items': []
            })
            fac_rev_summary[it.faculty_id]['theory'] += it.theory_hours
            fac_rev_summary[it.faculty_id]['practical'] += it.practical_hours
            fac_rev_summary[it.faculty_id]['tutorial'] += it.tutorial_hours
            fac_rev_summary[it.faculty_id]['total'] += h
            fac_rev_summary[it.faculty_id]['items'].append(it)
            
        sorted_rev = sorted(fac_rev_summary.values(), key=lambda x: x['total'], reverse=True)
        for d in sorted_rev:
            print(f"  Faculty {d['code']:5s} ({d['name'][:30]:30s}): Total={d['total']:2d} hrs (Th={d['theory']} Pr={d['practical']} Tut={d['tutorial']}) across {len(d['items'])} items")

    except Exception as e:
        print("ERROR during pipeline:", e)
        import traceback
        traceback.print_exc()
    finally:
        db.close()
