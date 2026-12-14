"""
Default Departments & Projects Seeder
Initializes default engineering departments and projects in the database.
Usage: python scripts/seed_projects.py
"""
import sys
import os

backend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'backend'))
if backend_path not in sys.path:
    sys.path.insert(0, backend_path)

from app.core.database import SessionLocal
from app.models import Department, AcademicYear, TimetableVersion, TimetableProject, ProjectStatus

db = SessionLocal()

default_depts = [
    ("IT", "Information Technology", "Dr. A. C. Adamuthe"),
    ("CSE", "Computer Science and Engineering", "Head of CSE"),
    ("MECH", "Mechanical Engineering", "Head of Mechanical"),
    ("CIVIL", "Civil Engineering", "Head of Civil"),
    ("ELECT", "Electrical Engineering", "Head of Electrical"),
    ("ETC", "Electronics & Telecommunication", "Head of ETC")
]

dept_map = {}
for code, name, hod in default_depts:
    dept = db.query(Department).filter_by(dept_code=code).first()
    if not dept:
        dept = Department(dept_code=code, dept_name=name, hod_name=hod)
        db.add(dept)
        db.flush()
    dept_map[code] = dept

it_dept = dept_map["IT"]

versions = db.query(TimetableVersion).all()
for v in versions:
    if not v.project_id:
        ay = db.query(AcademicYear).filter_by(id=v.academic_year_id).first()
        sem = ay.semester if ay else "SEM-I"
        ay_label = ay.year_label if ay else "2026-27"
        proj_name = f"{it_dept.dept_name} - {ay_label} {sem}"
        
        proj = db.query(TimetableProject).filter_by(name=proj_name).first()
        if not proj:
            proj = TimetableProject(
                name=proj_name,
                department_id=it_dept.id,
                academic_year_id=v.academic_year_id,
                semester=sem,
                status=ProjectStatus.VALIDATED if v.is_published else ProjectStatus.GENERATED,
                selected_classes=["FY", "SY", "TY", "B.Tech", "M.Tech"],
                constraint_config={"max_theory_daily": 4, "practical_block_duration": 2},
                uploaded_documents={"load_sheet": "backend/app/uploads/2026-27_SEM-II_lOADSHEET.xlsx"},
                current_version_id=v.id
            )
            db.add(proj)
            db.flush()
        v.project_id = proj.id
        if not proj.current_version_id:
            proj.current_version_id = v.id

db.commit()
print("Projects successfully seeded! Current projects count:", db.query(TimetableProject).count())
db.close()

