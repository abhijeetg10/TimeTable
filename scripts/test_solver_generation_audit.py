import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.core.database import Base
from app.models import (
    Room, SchedulingRequirement, TimetableSession, StudentGroup,
    TimetableProject, SessionStudentGroup
)
from app.parser.excel_loader import run_normalization_pipeline
from app.solver.cpsat_scheduler import CPSATScheduler

def run_solver_audit(ds_name, excel_path, dept_code):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()

    # Seed enough classrooms and labs
    rooms = [
        Room(room_code=f"CR-{i}", room_name=f"Classroom {i}", room_type="CLASSROOM") for i in range(1, 10)
    ] + [
        Room(room_code=f"LAB-{i}", room_name=f"Lab {i}", room_type="LABORATORY") for i in range(1, 15)
    ] + [
        Room(room_code="CENTRAL", room_name="Central Venue", room_type="CLASSROOM")
    ]
    db.add_all(rooms)
    db.commit()

    proj = TimetableProject(name=f"Proj {ds_name}", academic_year_id=1, department_id=1)
    db.add(proj)
    db.commit()

    norm_res = run_normalization_pipeline(
        db=db,
        excel_path=excel_path,
        year_label="2026-27",
        dept_code=dept_code,
        project_id=proj.id
    )

    scheduler = CPSATScheduler(db=db, academic_year_id=1, department_id=1)
    solve_res = scheduler.build_and_solve(time_limit_seconds=25.0, project_id=proj.id)
    
    print(f"\n{'='*75}")
    print(f"AUDIT FOR: {ds_name}")
    print(f"Solver Status: {solve_res.get('solver_status')} | Sessions Generated: {solve_res.get('sessions_generated')}")
    print(f"{'='*75}")

    # Count requirements per group
    reqs = db.query(SchedulingRequirement).filter_by(project_id=proj.id).all()
    req_per_group = {}
    for r in reqs:
        grp = db.query(StudentGroup).filter_by(id=r.target_student_group_id).first()
        g_name = grp.group_code if grp else f"Group_{r.target_student_group_id}"
        req_per_group[g_name] = req_per_group.get(g_name, 0) + 1

    # Count scheduled sessions per group from TimetableSession
    sched_per_group = {}
    sessions = db.query(TimetableSession).all()
    for s in sessions:
        for sg in s.session_groups:
            grp = sg.student_group
            g_name = grp.group_code if grp else f"Group_{sg.student_group_id}"
            sched_per_group[g_name] = sched_per_group.get(g_name, 0) + 1

    header = f"{'Cohort / Batch':<25} | {'Required Sessions':<20} | {'Scheduled Sessions':<20} | {'Difference':<12} | {'Status':<10}"
    print(header)
    print("-" * len(header))

    all_match = True
    for g_name in sorted(req_per_group.keys()):
        req_cnt = req_per_group[g_name]
        sched_cnt = sched_per_group.get(g_name, 0)
        diff = req_cnt - sched_cnt
        status = "MATCH" if diff == 0 else f"SHORTFALL ({diff})"
        if diff != 0:
            all_match = False
        print(f"{g_name:<25} | {req_cnt:<20} | {sched_cnt:<20} | {diff:<12} | {status:<10}")

    print(f"Dataset Overall Result: {'ALL SESSIONS MATCH (100% Scheduled)' if all_match else 'SHORTFALL DETECTED'}")
    return all_match

if __name__ == "__main__":
    r1 = run_solver_audit("Dataset 1 (Transformed SEM-II)", "sample_data/transformed_sem2_dataset1.xlsx", "CS")
    r2 = run_solver_audit("Dataset 2 (3 Batches SE)", "sample_data/synthetic_rit_format_3batches_dataset2.xlsx", "SE")
    r3 = run_solver_audit("Dataset 3 (5 Batches AI)", "sample_data/synthetic_rit_format_5batches_dataset3.xlsx", "AI")
    print(f"\nFinal Combined Verdict: {'PASS' if (r1 and r2 and r3) else 'FAIL'}")
