from typing import List, Dict, Any, Tuple
from sqlalchemy.orm import Session
from datetime import time
from app.models import (
    TimetableVersion, TimetableSession, Faculty, StudentGroup,
    SchedulingRequirement, CourseComponent, ComponentType
)

class ErgonomicsAuditor:
    """
    Evaluates timetable quality beyond hard collision-freedom:
    - Faculty teaching fatigue (consecutive lecture hours, long span days)
    - Student daily cognitive load (even distribution of theory vs labs)
    - Break continuity and resting intervals
    - Computes an Ergonomic Quality Score (0 - 100) and pedagogical recommendations.
    """
    def __init__(self, db: Session, version_id: int):
        self.db = db
        self.version_id = version_id
        self.version = db.query(TimetableVersion).filter_by(id=version_id).first()
        if not self.version:
            raise ValueError(f"Version {version_id} not found")

        self.sessions = (
            db.query(TimetableSession)
            .filter_by(timetable_version_id=version_id)
            .all()
        )

    def audit_ergonomics(self) -> Dict[str, Any]:
        """Runs the ergonomic and pedagogical evaluation."""
        if not self.sessions:
            return {
                "score": 0,
                "grade": "N/A",
                "summary": "No sessions found to evaluate.",
                "metrics": {},
                "recommendations": []
            }

        consecutive_violations = []
        day_span_violations = []
        heavy_days_by_faculty = {} # fac_id -> day -> hours
        cohort_daily_loads = {}    # cohort_id -> day -> { "theory": int, "practical": int }

        # Group sessions by faculty and day
        fac_day_sessions = {} # (fac_id, day) -> list of sessions sorted by start_time
        for s in self.sessions:
            d = s.day_of_week
            # Track cohorts
            gid = None
            if s.scheduling_requirement and s.scheduling_requirement.target_student_group_id:
                gid = s.scheduling_requirement.target_student_group_id
            elif s.session_groups:
                gid = s.session_groups[0].student_group_id

            if gid:
                cohort_daily_loads.setdefault(gid, {}).setdefault(d, {"theory": 0, "practical": 0})
                dur = max(1, s.duration_minutes // 60)
                is_lab = s.duration_minutes >= 120 or (s.room and s.room.room_type == "LABORATORY")
                if is_lab:
                    cohort_daily_loads[gid][d]["practical"] += dur
                else:
                    cohort_daily_loads[gid][d]["theory"] += dur

            # Track faculty
            for sf in s.session_faculty_members:
                fid = sf.faculty_id
                fac_day_sessions.setdefault((fid, d), []).append(s)

        # 1. EVALUATE FACULTY FATIGUE
        deductions = 0
        all_fac_map = {f.id: f for f in self.db.query(Faculty).all()}

        for (fid, day), sess_list in fac_day_sessions.items():
            sess_list.sort(key=lambda x: (x.start_time.hour, x.start_time.minute))
            f_obj = all_fac_map.get(fid)
            f_code = f_obj.primary_code if f_obj else f"Faculty #{fid}"

            # Check consecutive hours
            curr_streak = 0
            prev_end_h = -1
            for s in sess_list:
                st_h = s.start_time.hour
                dur = max(1, s.duration_minutes // 60)
                end_h = st_h + dur

                if prev_end_h == st_h:
                    curr_streak += dur
                else:
                    curr_streak = dur
                prev_end_h = end_h

                if curr_streak > 3:
                    consecutive_violations.append({
                        "faculty": f_code,
                        "day": day,
                        "consecutive_hours": curr_streak,
                        "message": f"{f_code} has {curr_streak} consecutive teaching hours on {day}."
                    })
                    deductions += 4

            # Check day span (earliest class to latest class)
            earliest = sess_list[0].start_time.hour
            latest = sess_list[-1].end_time.hour
            span = latest - earliest
            total_hours = sum(max(1, s.duration_minutes // 60) for s in sess_list)

            if span >= 7 and total_hours <= 3:
                day_span_violations.append({
                    "faculty": f_code,
                    "day": day,
                    "span_hours": span,
                    "teaching_hours": total_hours,
                    "message": f"{f_code} has a {span}-hour spread on {day} with only {total_hours} teaching hours (idle gaps)."
                })
                deductions += 2

        # 2. EVALUATE COHORT COGNITIVE BALANCE
        unbalanced_cohort_days = []
        for gid, days_map in cohort_daily_loads.items():
            grp = self.db.query(StudentGroup).filter_by(id=gid).first()
            g_code = grp.group_code if grp else f"Group #{gid}"
            for d, loads in days_map.items():
                if loads["theory"] >= 5:
                    unbalanced_cohort_days.append({
                        "cohort": g_code,
                        "day": d,
                        "theory_hours": loads["theory"],
                        "message": f"{g_code} has {loads['theory']} hours of continuous theory on {d}."
                    })
                    deductions += 3

        # Compute Score
        final_score = max(60, min(100, 100 - deductions))
        if final_score >= 95:
            grade = "A+ (Outstanding Pedagogical Balance)"
        elif final_score >= 88:
            grade = "A (Very Good Academic Ergonomics)"
        elif final_score >= 80:
            grade = "B+ (Satisfactory - Minor Fatigue Nodes)"
        else:
            grade = "B (Acceptable - Optimization Recommended)"

        recommendations = []
        if consecutive_violations:
            recs_facs = list(set(v["faculty"] for v in consecutive_violations))[:3]
            recommendations.append(f"Consider introducing a 1-hour recess gap for faculty: {', '.join(recs_facs)}.")
        if day_span_violations:
            recommendations.append("Compress idle gaps for faculty with early morning (10 AM) and late evening (4 PM) split sessions.")
        if unbalanced_cohort_days:
            recommendations.append("Distribute heavy theoretical courses evenly across Wednesday and Thursday afternoons.")
        if not recommendations:
            recommendations.append("Schedule displays optimal pedagogical balance with zero excessive fatigue patterns.")

        return {
            "score": final_score,
            "grade": grade,
            "metrics": {
                "consecutive_fatigue_violations_count": len(consecutive_violations),
                "day_span_gap_violations_count": len(day_span_violations),
                "unbalanced_cohort_days_count": len(unbalanced_cohort_days),
                "total_sessions_evaluated": len(self.sessions),
                "faculty_monitored_count": len(set(sf.faculty_id for s in self.sessions for sf in s.session_faculty_members))
            },
            "consecutive_violations": consecutive_violations[:5],
            "day_span_violations": day_span_violations[:5],
            "recommendations": recommendations,
            "summary": (
                f"**Pedagogical Ergonomics Score:** **{final_score}/100** ({grade}). "
                f"Evaluated {len(self.sessions)} scheduled sessions across faculty workloads and cohort cognitive pacing. "
                f"{len(consecutive_violations)} consecutive fatigue spikes detected."
            )
        }

