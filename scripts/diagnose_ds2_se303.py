import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.core.database import Base
from app.models import Room, TimetableProject, SchedulingRequirement, AcademicRequirementItem
from app.parser.excel_loader import run_normalization_pipeline
from app.solver.cpsat_scheduler import CPSATScheduler

engine = create_engine("sqlite:///:memory:")
Base.metadata.create_all(bind=engine)
Session = sessionmaker(bind=engine)
db = Session()

proj = TimetableProject(name="Proj SE", academic_year_id=1, department_id=1)
db.add(proj)
db.commit()

rooms = [Room(room_code=f'CR-{i}', room_name=f'CR {i}', room_type='CLASSROOM') for i in range(1, 10)] + [Room(room_code=f'LAB-{i}', room_name=f'Lab {i}', room_type='LABORATORY') for i in range(1, 15)] + [Room(room_code='CENTRAL', room_name='Central', room_type='CLASSROOM')]
db.add_all(rooms)
db.commit()

run_normalization_pipeline(db=db, excel_path="sample_data/synthetic_rit_format_3batches_dataset2.xlsx", year_label="2026-27", dept_code="SE", project_id=proj.id)

sch = CPSATScheduler(db=db, academic_year_id=1, department_id=1)
# Step 1: all_reqs
all_reqs = sch.db.query(SchedulingRequirement).filter_by(project_id=proj.id).all()
print("Step 1: all_reqs count:", len(all_reqs))

# Let's check which step drops SE303
# Let's check if SE303 is in all_reqs
print("SE303 in all_reqs:", any(r.course_component.course_offering.course.course_code == "SE303" for r in all_reqs))

# Run build_and_solve
res = sch.build_and_solve(time_limit_seconds=15.0, project_id=proj.id)

# Check which requirements are in TimetableSession
from app.models import TimetableSession
sessions = db.query(TimetableSession).all()
scheduled_r_ids = {s.scheduling_requirement_id for s in sessions}
print("Sessions saved:", len(sessions))
for r in all_reqs:
    c = r.course_component.course_offering.course
    is_sched = r.id in scheduled_r_ids
    print(f"Req {r.id}: {c.course_code} {c.course_title} | Scheduled: {is_sched}")
