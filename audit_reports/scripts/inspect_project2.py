import sys
import os
sys.path.insert(0, os.path.abspath('backend'))
from app.core.database import SessionLocal
from app.models.academic_review import AcademicRequirementItem

db = SessionLocal()
for pid in [1, 2]:
    items = db.query(AcademicRequirementItem).filter_by(project_id=pid).all()
    print(f"=== Project {pid} items count: {len(items)} ===")
    facs = {}
    for it in items:
        if not it.faculty_id: continue
        h = it.total_hours if it.total_hours > 0 else (it.theory_hours + it.practical_hours + it.tutorial_hours)
        facs.setdefault(it.faculty_id, {"code": it.faculty_code, "name": it.faculty_name, "h": 0, "items": []})
        facs[it.faculty_id]["h"] += h
        facs[it.faculty_id]["items"].append(it)

    for fid, d in sorted(facs.items(), key=lambda x: x[1]["h"], reverse=True):
        print(f"  {d['code']:5s} ({d['name'][:30]:30s}): {d['h']:2d} hrs across {len(d['items'])} items")
