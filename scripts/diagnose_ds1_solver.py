import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.core.database import Base
from app.models import Room, TimetableProject
from app.parser.excel_loader import run_normalization_pipeline
from app.solver.cpsat_scheduler import CPSATScheduler

engine = create_engine("sqlite:///:memory:")
Base.metadata.create_all(bind=engine)
Session = sessionmaker(bind=engine)
db = Session()

rooms = [
    Room(room_code=f"CR-{i}", room_name=f"Classroom {i}", room_type="CLASSROOM") for i in range(1, 15)
] + [
    Room(room_code=f"LAB-{i}", room_name=f"Lab {i}", room_type="LABORATORY") for i in range(1, 20)
] + [
    Room(room_code="CENTRAL", room_name="Central Venue", room_type="CLASSROOM")
]
db.add_all(rooms)
db.commit()

proj = TimetableProject(name="Proj DS1", academic_year_id=1, department_id=1)
db.add(proj)
db.commit()

run_normalization_pipeline(
    db=db,
    excel_path="sample_data/transformed_sem2_dataset1.xlsx",
    year_label="2026-27",
    dept_code="CS",
    project_id=proj.id
)

for sel in [["TY"], ["SY"], ["FY"], ["TY", "SY"], ["TY", "SY", "FY"]]:
    sch = CPSATScheduler(db=db, academic_year_id=1, department_id=1)
    res = sch.build_and_solve(time_limit_seconds=10.0, project_id=proj.id, selected_classes=sel)
    print(f"Selected classes: {sel} -> Status: {res.get('solver_status')}, Sessions: {res.get('sessions_generated')}")
