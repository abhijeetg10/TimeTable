import os
import sys
import time
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, 'backend')
from app.core.database import Base
from app.models import (
    Department, AcademicYear, Faculty, Course, CourseOffering,
    CourseComponent, ComponentType, StudentGroup, GroupType,
    SchedulingRequirement, TeachingAllocation, CentralSlot, Room,
    TimetableVersion, TimetableSession
)
from app.parser.excel_loader import run_normalization_pipeline
from app.parser.central_slots_loader import parse_central_slots_document
from app.parser.room_parser import parse_rooms_from_file, sync_extracted_rooms_to_db
from app.solver.cpsat_scheduler import CPSATScheduler
from app.validator.independent_validator import IndependentValidator

db_file = 'd:/TT/audit_reports/test_generation.db'
if os.path.exists(db_file): os.remove(db_file)

engine = create_engine(f'sqlite:///{db_file}')
Base.metadata.create_all(bind=engine)
Session = sessionmaker(bind=engine)
db = Session()

excel_path = 'd:/TT/backend/app/uploads/2026-27_SEM-II_lOADSHEET.xlsx'
slots_pdf = 'd:/TT/backend/app/uploads/central_slots_COMMON_Slot_AY2025-26_SEM-II.pdf'
rooms_pdf = 'd:/TT/backend/app/uploads/aux_rooms_ClassRoom.pdf'

print("=== 1. Ingesting Real Load Sheet, Central Slots & Rooms ===")
run_normalization_pipeline(db, excel_path, '2026-27', 'SEM-II')

ay = db.query(AcademicYear).filter_by(year_label='2026-27', semester='SEM-II').first()
dept = db.query(Department).first()
dept_code = dept.dept_code if dept else "IT"

print(f"Academic Year ID: {ay.id}, Dept: {dept_code}")

parse_central_slots_document(db, slots_pdf, ay.id, dept_code=dept_code)
rooms_data = parse_rooms_from_file(rooms_pdf)
sync_extracted_rooms_to_db(db, rooms_data, purge_unlisted=False)

print(f"Total Central Slots: {db.query(CentralSlot).count()}")
print(f"Total Rooms: {db.query(Room).count()}")
print(f"Total Scheduling Requirements: {db.query(SchedulingRequirement).count()}")

# 2. Run CP-SAT Solver with 3 different random seeds
seeds = [42, 123, 999]
results = {}

for s in seeds:
    print(f"\n--- Running Solver with Random Seed {s} ---")
    scheduler = CPSATScheduler(
        db=db,
        academic_year_id=ay.id,
        department_id=dept.id if dept else None
    )
    scheduler.solver.parameters.random_seed = s
    t0 = time.time()
    try:
        solve_res = scheduler.build_and_solve(
            time_limit_seconds=30.0,
            version_tag=f"Audit Solve Seed {s}"
        )
        elapsed = time.time() - t0
        version_id = solve_res.get("version_id")
        version = db.query(TimetableVersion).filter_by(id=version_id).first()
        sessions = db.query(TimetableSession).filter_by(timetable_version_id=version_id).all()
        
        # Run app's independent validator
        validator = IndependentValidator(db, version_id)
        val_result = validator.validate()
        
        results[s] = {
            "status": "SUCCESS",
            "solver_status": version.solver_status if version else solve_res.get("status"),
            "version_id": version_id,
            "sessions_count": len(sessions),
            "elapsed": elapsed,
            "metrics": version.soft_objective_metrics if version else None,
            "val_result": val_result
        }
        print(f"Seed {s}: {results[s]['solver_status']} in {elapsed:.2f}s | Sessions: {len(sessions)} | Val Status: {val_result.get('overall_status')}")
        print(f"  Conflicts: Faculty={val_result.get('faculty_conflict_count',0)}, Room={val_result.get('room_conflict_count',0)}, Student={val_result.get('student_conflict_count',0)}, Central={val_result.get('central_slot_violation_count',0)}")
    except Exception as e:
        import traceback
        traceback.print_exc()
        results[s] = {
            "status": "FAILED",
            "error": str(e),
            "elapsed": time.time() - t0
        }
        print(f"Seed {s} FAILED: {e}")

print("\n=== SUMMARY OF 3 SEEDS ===")
for s, r in results.items():
    print(f"Seed {s}: status={r.get('solver_status', r.get('status'))}, elapsed={r.get('elapsed',0):.2f}s, sessions={r.get('sessions_count',0)}")

db.close()
