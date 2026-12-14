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
    TimetableVersion, TimetableSession, SchedulingRule, RuleCategory, RuleScope
)
from app.solver.cpsat_scheduler import CPSATScheduler
from app.validator.independent_validator import IndependentValidator

db_path = 'd:/TT/audit_reports/test_generation.db'
engine = create_engine(f'sqlite:///{db_path}')
Session = sessionmaker(bind=engine)
db = Session()

base_version = db.query(TimetableVersion).filter_by(id=1).first()
base_sessions = {s.scheduling_requirement_id: (s.day_of_week, s.start_time, s.room_id) for s in base_version.sessions if s.scheduling_requirement_id}
print(f"Base Version 1 has {len(base_sessions)} requirements mapped to sessions.")

ay = db.query(AcademicYear).first()
dept = db.query(Department).first()

def measure_disruption(new_version_id):
    new_v = db.query(TimetableVersion).get(new_version_id)
    new_sessions = {s.scheduling_requirement_id: (s.day_of_week, s.start_time, s.room_id) for s in new_v.sessions if s.scheduling_requirement_id}
    
    common_reqs = set(base_sessions.keys()) & set(new_sessions.keys())
    moved = 0
    room_changed = 0
    slot_changed = 0
    for r_id in common_reqs:
        b_day, b_start, b_room = base_sessions[r_id]
        n_day, n_start, n_room = new_sessions[r_id]
        if (b_day, b_start) != (n_day, n_start):
            slot_changed += 1
            moved += 1
        elif b_room != n_room:
            room_changed += 1
            moved += 1
            
    val = IndependentValidator(db, new_version_id).validate()
    status = val.get("overall_status") if isinstance(val, dict) else getattr(val, "overall_status", "UNKNOWN")
    return {
        "total_common": len(common_reqs),
        "moved_count": moved,
        "slot_changed": slot_changed,
        "room_changed": room_changed,
        "stability_pct": (1.0 - (moved / max(1, len(common_reqs)))) * 100.0,
        "validator_status": status
    }

scenario_results = {}

# --- SCENARIO 1: Locked Session ---
print("\n=== SCENARIO 1: Locked Session ===")
# Pin a requirement to Monday slot 0 (Period 1)
test_req = db.query(SchedulingRequirement).first()
test_req.is_pinned_slot = True
test_req.pinned_day_of_week = "Monday"
test_req.pinned_start_slot = 0 # Monday Period 1
db.commit()

sc1_solver = CPSATScheduler(db, ay.id, dept.id if dept else None)
sc1_res = sc1_solver.build_and_solve(time_limit_seconds=15.0, version_tag="Scenario 1: Locked Session")
sc1_metrics = measure_disruption(sc1_res["version_id"])
scenario_results["Scenario 1 (Locked Session)"] = sc1_metrics
print("Scenario 1 Result:", sc1_metrics)

# Reset test_req pin
test_req.is_pinned_slot = False
db.commit()

# --- SCENARIO 2: Faculty Leave ---
print("\n=== SCENARIO 2: Faculty Leave ===")
# Mark Dr. Bhosale on leave
dsb = db.query(Faculty).filter(Faculty.primary_code.like("%DSB%")).first()
if dsb:
    dsb.is_on_leave = True
    db.commit()
    sc2_solver = CPSATScheduler(db, ay.id, dept.id if dept else None)
    sc2_res = sc2_solver.build_and_solve(time_limit_seconds=15.0, version_tag="Scenario 2: Faculty Leave")
    sc2_metrics = measure_disruption(sc2_res["version_id"])
    scenario_results["Scenario 2 (Faculty Leave)"] = sc2_metrics
    print("Scenario 2 Result:", sc2_metrics)
    dsb.is_on_leave = False
    db.commit()
else:
    print("DSB not found, skipping leave test")

# --- SCENARIO 3: Faculty Unavailable Period (Ban Slot) ---
print("\n=== SCENARIO 3: Faculty Unavailable Period ===")
rule = SchedulingRule(
    academic_year_id=ay.id,
    rule_code="AUDIT_SC3_BAN_SLOT",
    rule_category=RuleCategory.FACULTY_AVAILABILITY,
    scope=RuleScope.ACADEMIC_YEAR,
    rule_logic={"type": "ban_slot", "faculty_code": "SPP", "day": "Monday", "period": 1},
    penalty_weight=1000,
    is_active=True
)
db.add(rule)
db.commit()

sc3_solver = CPSATScheduler(db, ay.id, dept.id if dept else None)
sc3_res = sc3_solver.build_and_solve(time_limit_seconds=15.0, version_tag="Scenario 3: Ban Slot")
sc3_metrics = measure_disruption(sc3_res["version_id"])
scenario_results["Scenario 3 (Faculty Unavailable)"] = sc3_metrics
print("Scenario 3 Result:", sc3_metrics)

db.delete(rule)
db.commit()

# --- SCENARIO 4: Room Removed ---
print("\n=== SCENARIO 4: Room Removed ===")
cr26 = db.query(Room).filter(Room.room_code.like("%CR26%")).first()
if cr26:
    cr26.is_active = False
    db.commit()
    sc4_solver = CPSATScheduler(db, ay.id, dept.id if dept else None)
    sc4_res = sc4_solver.build_and_solve(time_limit_seconds=15.0, version_tag="Scenario 4: Room Removed")
    sc4_metrics = measure_disruption(sc4_res["version_id"])
    scenario_results["Scenario 4 (Room Removed)"] = sc4_metrics
    print("Scenario 4 Result:", sc4_metrics)
    cr26.is_active = True
    db.commit()

# --- SCENARIO 5: Course Hours Change ---
print("\n=== SCENARIO 5: Course Hours Change ===")
# Increase a theory component hours from 3 to 4
comp = db.query(CourseComponent).filter_by(component_type=ComponentType.THEORY).first()
if comp:
    orig_hrs = comp.total_component_hours
    comp.total_component_hours = orig_hrs + 1
    # add one scheduling requirement
    extra_req = SchedulingRequirement(
        course_component_id=comp.id,
        session_pattern_id=comp.patterns[0].id if comp.patterns else None,
        target_student_group_id=comp.course_offering.student_group_id,
        session_index_in_week=4
    )
    db.add(extra_req)
    db.commit()
    
    sc5_solver = CPSATScheduler(db, ay.id, dept.id if dept else None)
    sc5_res = sc5_solver.build_and_solve(time_limit_seconds=15.0, version_tag="Scenario 5: Hours Change")
    sc5_metrics = measure_disruption(sc5_res["version_id"])
    scenario_results["Scenario 5 (Course Hours Change)"] = sc5_metrics
    print("Scenario 5 Result:", sc5_metrics)
    
    db.delete(extra_req)
    comp.total_component_hours = orig_hrs
    db.commit()

# --- SCENARIO 6: New Elective Added ---
print("\n=== SCENARIO 6: New Elective Added ===")
# Add a new elective course and component
new_course = Course(
    course_code="PE_AUDIT_99",
    course_title="Audit Advanced Elective Track",
    is_open_elective=True
)
db.add(new_course)
db.flush()

sg = db.query(StudentGroup).first()
new_offering = CourseOffering(
    academic_year_id=ay.id,
    course_id=new_course.id,
    student_group_id=sg.id,
    syllabus_weekly_lecture_hours=3
)
db.add(new_offering)
db.flush()

new_comp = CourseComponent(
    course_offering_id=new_offering.id,
    component_type=ComponentType.THEORY,
    total_component_hours=3
)
db.add(new_comp)
db.flush()

reqs_to_del = []
for idx in range(1, 4):
    r = SchedulingRequirement(
        course_component_id=new_comp.id,
        target_student_group_id=sg.id,
        session_index_in_week=idx
    )
    db.add(r)
    reqs_to_del.append(r)
db.commit()

sc6_solver = CPSATScheduler(db, ay.id, dept.id if dept else None)
sc6_res = sc6_solver.build_and_solve(time_limit_seconds=15.0, version_tag="Scenario 6: New Elective")
sc6_metrics = measure_disruption(sc6_res["version_id"])
scenario_results["Scenario 6 (New Elective Added)"] = sc6_metrics
print("Scenario 6 Result:", sc6_metrics)

# Cleanup
for r in reqs_to_del: db.delete(r)
db.delete(new_comp)
db.delete(new_offering)
db.delete(new_course)
db.commit()

print("\n=== ALL SCENARIOS SUMMARY ===")
for sc, met in scenario_results.items():
    print(f"{sc}: Moved={met['moved_count']}/{met['total_common']} (Slot:{met['slot_changed']}, Room:{met['room_changed']}) | Stability={met['stability_pct']:.1f}% | Validator={met['validator_status']}")

db.close()
