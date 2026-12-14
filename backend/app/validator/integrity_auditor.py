"""
Exhaustive Timetable Integrity & Zero-Collision Auditor for Rajarambapu Institute of Technology.
Audits faculty, classrooms, student cohorts, practical batches, breaks, and central locked slots.
"""

from typing import Dict, List, Any
from sqlalchemy.orm import Session
from app.models import (
    TimetableVersion, TimetableSession, Faculty, Room,
    StudentGroup, CentralSlot, ComponentType, SessionLockType
)
from app.validator.independent_validator import IndependentValidator, time_to_minutes, intervals_overlap

class TimetableIntegrityAuditor:
    def __init__(self, db: Session, version_id: int):
        self.db = db
        self.version_id = version_id
        self.version = db.query(TimetableVersion).filter_by(id=version_id).first()
        if not self.version:
            raise ValueError(f"No timetable version found with ID {version_id}")

        self.sessions = (
            db.query(TimetableSession)
            .filter_by(timetable_version_id=self.version_id)
            .all()
        )
        self.central_slots = (
            db.query(CentralSlot)
            .filter_by(academic_year_id=self.version.academic_year_id)
            .all()
        )

    def run_exhaustive_audit(self) -> Dict[str, Any]:
        """Runs 6 mathematical integrity checks on the timetable sessions."""
        results = {
            "version_id": self.version_id,
            "version_number": self.version.version_number,
            "total_sessions": len(self.sessions),
            "checks": {},
            "all_passed": True,
            "total_violations": 0,
            "ai_diagnostic": ""
        }

        # Check 1: Faculty Overlaps
        fac_clashes = self._audit_faculty_overlaps()
        results["checks"]["faculty_overlaps"] = {
            "name": "Faculty Collision-Free Guarantee",
            "description": "Verifies that no faculty member is double-booked across lectures, labs, or central slots.",
            "passed": len(fac_clashes) == 0,
            "count": len(fac_clashes),
            "details": fac_clashes
        }

        # Check 2: Room Overlaps
        room_clashes = self._audit_room_overlaps()
        results["checks"]["room_overlaps"] = {
            "name": "Classroom & Lab Double-Booking Guarantee",
            "description": "Verifies that every classroom and computer lab is reserved by at most one class at any period.",
            "passed": len(room_clashes) == 0,
            "count": len(room_clashes),
            "details": room_clashes
        }

        # Check 3: Student Cohort & Batch Overlaps
        batch_clashes = self._audit_student_batch_overlaps()
        results["checks"]["student_batch_overlaps"] = {
            "name": "Student Cohort & Batch Integrity Guarantee",
            "description": "Verifies that whole-class theory sessions never overlap with practical batches (B1..B4).",
            "passed": len(batch_clashes) == 0,
            "count": len(batch_clashes),
            "details": batch_clashes
        }

        # Check 4: Room Suitability & Capacity
        room_issues = self._audit_room_suitability_and_capacity()
        results["checks"]["room_suitability_and_capacity"] = {
            "name": "Room Capacity & Facility Suitability",
            "description": "Verifies that labs are held in laboratories and seating capacity meets or exceeds student group size.",
            "passed": len(room_issues) == 0,
            "count": len(room_issues),
            "details": room_issues
        }

        # Check 5: Protected Lunch & Recess Breaks
        break_issues = self._audit_breaks()
        results["checks"]["break_protection"] = {
            "name": "Lunch Break & Recess Protection",
            "description": "Guarantees no classes overlap with universal Lunch Break (12:00-12:45 PM) or Recess (2:45-3:00 PM).",
            "passed": len(break_issues) == 0,
            "count": len(break_issues),
            "details": break_issues
        }

        # Check 6: Central Institutional Slot Preservation
        central_issues = self._audit_central_slots()
        results["checks"]["central_slots"] = {
            "name": "Central Institutional Slot Preservation",
            "description": "Verifies that locked institutional slots (MDM, Open Electives, Japanese) remain preserved without departmental clashes.",
            "passed": len(central_issues) == 0,
            "count": len(central_issues),
            "details": central_issues
        }

        all_passed = all(chk["passed"] for chk in results["checks"].values())
        results["all_passed"] = all_passed
        total_violations = sum(chk["count"] for chk in results["checks"].values())
        results["total_violations"] = total_violations

        if all_passed:
            results["ai_diagnostic"] = (
                f"### ✅ 100% Mathematically Collision-Free Timetable Guaranteed\n"
                f"Version #{self.version.version_number} has been exhaustively verified against all institutional constraints:\n"
                f"- **Zero Faculty Conflicts:** Every faculty member teaches exactly one course at any time.\n"
                f"- **Zero Room Clashes:** No room or laboratory is double-booked.\n"
                f"- **Zero Batch Overlaps:** Whole-class lectures and parallel lab sub-batches are perfectly disjunct.\n"
                f"- **Break Immunity:** Universal Lunch (12:00–12:45 PM) and Recess (02:45–03:00 PM) are 100% preserved.\n"
                f"- **Central Slot Locking:** All university-wide slots (MDM, Open Electives, Japanese) are protected.\n\n"
                f"**Verdict:** 100% COMPLIANT. Ready for official distribution and publication!"
            )
        else:
            diag_lines = [
                f"### ⚠️ Constraints Violated ({total_violations} instances detected)\n"
            ]
            for chk_key, chk_data in results["checks"].items():
                if not chk_data["passed"]:
                    diag_lines.append(f"#### ❌ {chk_data['name']} ({chk_data['count']} conflicts)")
                    for d in chk_data["details"][:4]:
                        diag_lines.append(f"- {d}")
            diag_lines.append(
                "\n#### 💡 AI-Assisted Recommendation to Fix:\n"
                "1. Click **'Re-run CP-SAT'** to mathematically eliminate the conflict while respecting all constraints.\n"
                "2. If manually adjusting, use the **'Chat with your Timetable'** query bar to verify target room and faculty availability before moving."
            )
            results["ai_diagnostic"] = "\n".join(diag_lines)

        return results

    def _audit_faculty_overlaps(self) -> List[str]:
        clashes = []
        n = len(self.sessions)
        for i in range(n):
            s1 = self.sessions[i]
            s1_st = time_to_minutes(s1.start_time)
            s1_end = time_to_minutes(s1.end_time)
            s1_facs = {sf.faculty_id for sf in s1.session_faculty_members if sf.faculty_id}

            for j in range(i + 1, n):
                s2 = self.sessions[j]
                if s1.day_of_week != s2.day_of_week:
                    continue
                s2_st = time_to_minutes(s2.start_time)
                s2_end = time_to_minutes(s2.end_time)

                if intervals_overlap(s1_st, s1_end, s2_st, s2_end):
                    s2_facs = {sf.faculty_id for sf in s2.session_faculty_members if sf.faculty_id}
                    shared = s1_facs.intersection(s2_facs)
                    for f_id in shared:
                        fac = self.db.query(Faculty).filter_by(id=f_id).first()
                        fac_name = fac.full_name if fac else f"ID {f_id}"
                        c1 = s1.scheduling_requirement.course_component.course_offering.course.course_code
                        c2 = s2.scheduling_requirement.course_component.course_offering.course.course_code
                        clashes.append(
                            f"Faculty {fac_name} ({fac.primary_code if fac else ''}) double-booked on {s1.day_of_week} ({s1.start_time.strftime('%H:%M')} – {s1.end_time.strftime('%H:%M')}): `{c1}` vs `{c2}`"
                        )
        return clashes

    def _get_session_code(self, s: TimetableSession) -> str:
        if s.scheduling_requirement and s.scheduling_requirement.course_component and s.scheduling_requirement.course_component.course_offering:
            return s.scheduling_requirement.course_component.course_offering.course.course_code
        if s.central_slot:
            return s.central_slot.slot_name
        return "Session"

    def _audit_room_overlaps(self) -> List[str]:
        clashes = []
        n = len(self.sessions)
        for i in range(n):
            s1 = self.sessions[i]
            if not s1.room_id:
                continue
            s1_st = time_to_minutes(s1.start_time)
            s1_end = time_to_minutes(s1.end_time)

            for j in range(i + 1, n):
                s2 = self.sessions[j]
                if not s2.room_id or s1.room_id != s2.room_id:
                    continue
                if s1.day_of_week != s2.day_of_week:
                    continue
                s2_st = time_to_minutes(s2.start_time)
                s2_end = time_to_minutes(s2.end_time)

                if intervals_overlap(s1_st, s1_end, s2_st, s2_end):
                    s1_is_central = (s1.lock_type == SessionLockType.CENTRAL_LOCKED)
                    s2_is_central = (s2.lock_type == SessionLockType.CENTRAL_LOCKED)
                    s1_has_reserved = s1.central_slot and any(sc.reserved_room_id == s1.room_id for sc in s1.central_slot.scopes if sc.reserved_room_id)
                    s2_has_reserved = s2.central_slot and any(sc.reserved_room_id == s2.room_id for sc in s2.central_slot.scopes if sc.reserved_room_id)
                    s1_is_campus = bool(s1.room and s1.room.room_code in ["CENTRAL", "CENTRAL_SLOT", "CAMPUS"])
                    s2_is_campus = bool(s2.room and s2.room.room_code in ["CENTRAL", "CENTRAL_SLOT", "CAMPUS"])

                    if (s1_is_central and not s1_has_reserved) or (s2_is_central and not s2_has_reserved) or s1_is_campus or s2_is_campus:
                        continue

                    r = s1.room
                    c1 = self._get_session_code(s1)
                    c2 = self._get_session_code(s2)
                    clashes.append(
                        f"Room {r.room_code if r else s1.room_id} collision on {s1.day_of_week} ({s1.start_time.strftime('%H:%M')} – {s1.end_time.strftime('%H:%M')}): `{c1}` vs `{c2}`"
                    )
        return clashes

    def _audit_student_batch_overlaps(self) -> List[str]:
        clashes = []
        validator = IndependentValidator(self.db, self.version_id)
        n = len(self.sessions)
        for i in range(n):
            s1 = self.sessions[i]
            s1_st = time_to_minutes(s1.start_time)
            s1_end = time_to_minutes(s1.end_time)
            s1_grps = [sg.student_group_id for sg in s1.session_groups if sg.student_group_id]

            for j in range(i + 1, n):
                s2 = self.sessions[j]
                if s1.day_of_week != s2.day_of_week:
                    continue
                s2_st = time_to_minutes(s2.start_time)
                s2_end = time_to_minutes(s2.end_time)

                if intervals_overlap(s1_st, s1_end, s2_st, s2_end):
                    s2_grps = [sg.student_group_id for sg in s2.session_groups if sg.student_group_id]
                    for g1_id in s1_grps:
                        for g2_id in s2_grps:
                            if validator.groups_conflict(g1_id, g2_id):
                                g1 = self.db.query(StudentGroup).filter_by(id=g1_id).first()
                                g2 = self.db.query(StudentGroup).filter_by(id=g2_id).first()
                                c1 = self._get_session_code(s1)
                                c2 = self._get_session_code(s2)
                                clashes.append(
                                    f"Student Batch Clash on {s1.day_of_week} ({s1.start_time.strftime('%H:%M')}): `{g1.group_code if g1 else ''}` ({c1}) overlaps with `{g2.group_code if g2 else ''}` ({c2})"
                                )
        return clashes

    def _audit_room_suitability_and_capacity(self) -> List[str]:
        issues = []
        for s in self.sessions:
            if s.lock_type == SessionLockType.CENTRAL_LOCKED:
                continue
            room = s.room
            if not room:
                continue
            req = s.scheduling_requirement
            if not req or not req.course_component:
                continue

            comp = req.course_component
            c = comp.course_offering.course
            if comp.component_type == ComponentType.PRACTICAL and room.room_type != "LABORATORY":
                issues.append(f"Suitability Error: Practical Lab `{c.course_code}` placed in non-laboratory `{room.room_code}` ({room.room_type})")
            elif comp.component_type == ComponentType.THEORY and room.room_type not in ["CLASSROOM", "SEMINAR_HALL"]:
                issues.append(f"Suitability Error: Theory Class `{c.course_code}` placed in laboratory `{room.room_code}`")

            # Capacity
            for sg in s.session_groups:
                grp = sg.student_group
                if grp and grp.estimated_size and grp.estimated_size > room.seating_capacity:
                    issues.append(f"Capacity Overload: Cohort `{grp.group_code}` ({grp.estimated_size} students) exceeds `{room.room_code}` capacity ({room.seating_capacity} seats)")
        return issues

    def _audit_breaks(self) -> List[str]:
        issues = []
        lunch_st, lunch_end = 12 * 60, 12 * 60 + 45
        recess_st, recess_end = 14 * 60 + 45, 15 * 60

        for s in self.sessions:
            s_st = time_to_minutes(s.start_time)
            s_end = time_to_minutes(s.end_time)
            c = self._get_session_code(s)

            if intervals_overlap(s_st, s_end, lunch_st, lunch_end):
                issues.append(f"Lunch Break Violation: Session `{c}` on {s.day_of_week} overlaps 12:00 PM – 12:45 PM")
            if intervals_overlap(s_st, s_end, recess_st, recess_end):
                issues.append(f"Recess Violation: Session `{c}` on {s.day_of_week} overlaps 02:45 PM – 03:00 PM")
        return issues

    def _audit_central_slots(self) -> List[str]:
        issues = []
        for cs in self.central_slots:
            cs_st = time_to_minutes(cs.start_time)
            cs_end = time_to_minutes(cs.end_time)

            restricted_cohorts = set()
            for sc in cs.scopes:
                if sc.restricted_student_group:
                    restricted_cohorts.add(sc.restricted_student_group.group_code.upper())

            for s in self.sessions:
                if s.lock_type == SessionLockType.CENTRAL_LOCKED:
                    continue
                if s.day_of_week != cs.day_of_week:
                    continue
                s_st = time_to_minutes(s.start_time)
                s_end = time_to_minutes(s.end_time)

                if intervals_overlap(s_st, s_end, cs_st, cs_end):
                    req = s.scheduling_requirement
                    c = self._get_session_code(s)
                    grp = (req.target_student_group.group_code if req and req.target_student_group else "").upper()
                    
                    is_colliding = False
                    for r_grp in restricted_cohorts:
                        r_prefix = r_grp.split('_')[0]
                        if r_prefix in grp:
                            is_colliding = True
                            break

                    if is_colliding:
                        issues.append(
                            f"Central Slot Collision: Department session `{c}` ({grp}) collides with locked `{cs.slot_name}` on {cs.day_of_week} ({cs.start_time.strftime('%H:%M')} – {cs.end_time.strftime('%H:%M')})"
                        )
        return issues

