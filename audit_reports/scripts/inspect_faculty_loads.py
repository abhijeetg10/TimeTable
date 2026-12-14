import sys
import os
from pathlib import Path

# Add backend to sys.path
sys.path.insert(0, os.path.abspath('backend'))

from app.core.database import SessionLocal
from app.models import Faculty, Department, AcademicYear, TimetableProject
from app.models.academic_review import AcademicRequirementItem, RequirementStatus
from app.models.allocations import TeachingAllocation
from app.models.curriculum import CourseOffering, CourseComponent, Course

db = SessionLocal()
for pid in [1, 2]:
    p = db.query(TimetableProject).filter_by(id=pid).first()
    if not p:
        continue
    print(f"\n==========================================")
    print(f"=== PROJECT {pid}: {p.name} ===")
    print(f"==========================================")
    items = db.query(AcademicRequirementItem).filter_by(project_id=pid).all()
    print(f"Total AcademicRequirementItems in project: {len(items)}")

    fac_totals = {}
    for it in items:
        if not it.faculty_id:
            continue
        h = it.total_hours if it.total_hours > 0 else (it.theory_hours + it.practical_hours + it.tutorial_hours)
        fac_totals.setdefault(it.faculty_id, {'code': it.faculty_code, 'name': it.faculty_name, 'hours': 0, 'items': []})
        fac_totals[it.faculty_id]['hours'] += h
        fac_totals[it.faculty_id]['items'].append(it)

    sorted_fac = sorted(fac_totals.items(), key=lambda x: x[1]['hours'], reverse=True)
    for fid, data in sorted_fac:
        print(f"  {data['code']} ({data['name']}): {data['hours']} hrs across {len(data['items'])} items")

    print(f"\n--- Top 6 Faculties in Project {pid} Details ---")
    for fid, data in sorted_fac[:6]:
        print(f"\n>> {data['code']} ({data['name']}) -> Total: {data['hours']} hrs")
        for it in data['items']:
            h = it.total_hours if it.total_hours > 0 else (it.theory_hours + it.practical_hours + it.tutorial_hours)
            orig = it.original_data or {}
            src = orig.get("sheet_row") or orig.get("source_cell") or orig.get("cell") or "N/A"
            print(f"     ID {it.id:3d} | {it.class_code:5s} | Batch: {it.batch_code:5s} | Course: {it.course_code:10s} - {it.course_name[:30]:30s} | Type: {it.session_type:20s} | Th={it.theory_hours} Pr={it.practical_hours} Tut={it.tutorial_hours} -> Tot={h:2d} (status={it.requirement_status}, active={it.is_active})")
