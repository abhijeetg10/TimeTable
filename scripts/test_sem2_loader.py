import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.core.database import Base
from app.parser.excel_loader import run_normalization_pipeline
from app.models.timetable import TimetableProject
from app.solver.faculty_workload_calculator import compute_all_faculty_workloads

engine = create_engine("sqlite:///:memory:")
Base.metadata.create_all(bind=engine)
Session = sessionmaker(bind=engine)
db = Session()

proj = TimetableProject(name="SEM-II Real Sheet", academic_year_id=1, department_id=1)
db.add(proj)
db.commit()

res = run_normalization_pipeline(
    db=db,
    excel_path="sample_data/2026-27_SEM-II_lOADSHEET.xlsx",
    year_label="2026-27",
    dept_code="IT",
    project_id=proj.id
)

print("Ingestion res:", res)
workloads = compute_all_faculty_workloads(db, project_id=proj.id)
print(f"Total faculties extracted: {len(workloads)}")
mismatches = []
for f_code, d in sorted(workloads.items()):
    col_l = d.get("sheet_stated_load", 0)
    tot = d.get("total_workload", 0)
    sched = d.get("schedulable_contact_hours", 0)
    match = (col_l == tot)
    print(f"{f_code:6s} | Stated Col L: {col_l:2d} | Computed Tot: {tot:2d} | Schedulable: {sched:2d} | Match: {match}")
    if col_l > 0 and col_l != tot:
        mismatches.append((f_code, col_l, tot))

print("Total mismatches with Col L:", len(mismatches))
