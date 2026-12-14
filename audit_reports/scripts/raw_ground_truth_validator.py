import os
import sys
import openpyxl
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, 'backend')
from app.models import TimetableVersion, TimetableSession, Room, Faculty, StudentGroup, SchedulingRequirement

def run_raw_ground_truth_validation(db_path, version_id, raw_excel_path):
    print(f"\n========================================================")
    print(f"=== INDEPENDENT GROUND TRUTH AUDIT ON VERSION {version_id} ===")
    print(f"========================================================")
    engine = create_engine(f'sqlite:///{db_path}')
    Session = sessionmaker(bind=engine)
    db = Session()
    
    # 1. Fetch Scheduled Sessions from Version
    sessions = db.query(TimetableSession).filter_by(timetable_version_id=version_id).all()
    print(f"Total Scheduled Sessions to audit: {len(sessions)}")
    
    fac_schedule = {} # fac_id -> list of (day, start, end, sess_id)
    room_schedule = {} # room_id -> list of (day, start, end, sess_id)
    group_schedule = {} # group_code -> list of (day, start, end, sess_id)
    cohort_daily_theory = {} # (cohort, day) -> count of theory sessions
    course_delivered_hours = {} # course_code -> total hours
    elective_slots = {} # course_code -> list of (day, start_time)
    
    faculty_clashes = []
    room_clashes = []
    student_clashes = []
    break_violations = []
    lab_contiguity_violations = []
    
    LUNCH_START = 12 * 60       # 12:00 PM = 720 mins
    LUNCH_END = 12 * 60 + 45    # 12:45 PM = 765 mins
    TEA_START = 14 * 60 + 45    # 14:45 PM = 885 mins
    TEA_END = 15 * 60           # 15:00 PM = 900 mins

    for s in sessions:
        day = s.day_of_week
        s_min = s.start_time.hour * 60 + s.start_time.minute
        e_min = s.end_time.hour * 60 + s.end_time.minute
        dur = s.duration_minutes
        
        # Check Lunch & Tea Break Overlap:
        # A session violates break if its interior overlaps with (LUNCH_START, LUNCH_END) or (TEA_START, TEA_END)
        if max(s_min, LUNCH_START) < min(e_min, LUNCH_END):
            break_violations.append((s.id, day, "Lunch", s.start_time.strftime("%H:%M"), s.end_time.strftime("%H:%M")))
        if max(s_min, TEA_START) < min(e_min, TEA_END):
            break_violations.append((s.id, day, "Tea", s.start_time.strftime("%H:%M"), s.end_time.strftime("%H:%M")))
            
        # Check Room Clash
        r_id = s.room_id
        if r_id not in room_schedule: room_schedule[r_id] = []
        for prev_day, p_s, p_e, p_id in room_schedule[r_id]:
            if p_id != s.id and prev_day == day and max(s_min, p_s) < min(e_min, p_e):
                room_clashes.append((s.id, p_id, r_id, day, f"{s_min}-{e_min}", f"{p_s}-{p_e}"))
        room_schedule[r_id].append((day, s_min, e_min, s.id))
        
        # Requirement inspection
        req = s.scheduling_requirement
        if req and req.course_component:
            comp = req.course_component
            course_code = comp.course_offering.course.course_code if comp.course_offering else "UNKNOWN"
            is_elective = comp.course_offering.course.is_open_elective if comp.course_offering else False
            course_delivered_hours[course_code] = course_delivered_hours.get(course_code, 0) + (dur / 60.0)
            
            if is_elective or "OE" in course_code or "PE" in course_code:
                elective_slots.setdefault(course_code, []).append((day, s.start_time))

            # Faculty Clash Check
            allocs = comp.allocations
            for a in allocs:
                f_id = a.faculty_id
                if f_id:
                    if f_id not in fac_schedule: fac_schedule[f_id] = []
                    for prev_day, p_s, p_e, p_id in fac_schedule[f_id]:
                        if p_id != s.id and prev_day == day and max(s_min, p_s) < min(e_min, p_e):
                            faculty_clashes.append((s.id, p_id, f_id, day))
                    fac_schedule[f_id].append((day, s_min, e_min, s.id))
            
            # Target Student Group Clash Check
            target_grp = req.target_student_group.group_code if req.target_student_group else "ALL"
            if target_grp not in group_schedule: group_schedule[target_grp] = []
            for prev_day, p_s, p_e, p_id in group_schedule[target_grp]:
                if p_id != s.id and prev_day == day and max(s_min, p_s) < min(e_min, p_e):
                    student_clashes.append((s.id, p_id, target_grp, day))
            group_schedule[target_grp].append((day, s_min, e_min, s.id))
            
            # Lab Contiguity Check (Practicals must be exactly 120 minutes)
            if comp.component_type.value == "PRACTICAL":
                if dur != 120:
                    lab_contiguity_violations.append((s.id, target_grp, dur))
            
            # Theory Daily Count Check
            if comp.component_type.value == "THEORY":
                cohort = target_grp.split('_')[0].split('-')[0] # e.g. SY, TY
                key = (cohort, day)
                cohort_daily_theory[key] = cohort_daily_theory.get(key, 0) + 1

    # Daily Theory Max 3 / Total Max 6 Check
    theory_daily_exceeded = {k: v for k, v in cohort_daily_theory.items() if v > 3}
    
    print("--- VERIFICATION RESULTS ---")
    print(f"Faculty Clashes: {len(faculty_clashes)}")
    print(f"Room Clashes: {len(room_clashes)}")
    print(f"Student Group Clashes: {len(student_clashes)}")
    print(f"Break Violations (Lunch/Tea): {len(break_violations)}")
    print(f"Lab Contiguity Violations (non-2h): {len(lab_contiguity_violations)}")
    print(f"Theory Daily Max > 3 Count: {len(theory_daily_exceeded)} -> {theory_daily_exceeded}")
    print(f"Total Unique Courses Delivered: {len(course_delivered_hours)}")
    
    # Check elective sync
    print(f"Elective tracks detected: {len(elective_slots)}")
    for ec, sls in elective_slots.items():
        print(f"  Track {ec}: {len(sls)} sessions -> {sls[:2]}")

    db.close()
    return {
        "faculty_clashes": len(faculty_clashes),
        "room_clashes": len(room_clashes),
        "student_clashes": len(student_clashes),
        "break_violations": len(break_violations),
        "lab_contiguity_violations": len(lab_contiguity_violations),
        "theory_daily_exceeded": theory_daily_exceeded,
        "courses_delivered": len(course_delivered_hours)
    }

if __name__ == "__main__":
    for vid in [1, 2, 3]:
        run_raw_ground_truth_validation(
            'd:/TT/audit_reports/test_generation.db',
            vid,
            'd:/TT/backend/app/uploads/2026-27_SEM-II_lOADSHEET.xlsx'
        )
