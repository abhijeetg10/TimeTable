from typing import List, Dict, Any, Tuple
from datetime import time, datetime
from sqlalchemy.orm import Session
from app.models import (
    TimetableVersion, TimetableSession, SessionFaculty, SessionStudentGroup,
    StudentGroup, StudentGroupMembership, GroupType, Faculty, Room, CentralSlot, CentralSlotScope,
    SchedulingRequirement, CourseComponent, SessionPattern, ComponentType,
    ValidationRun, TimetableLifecycle, SessionLockType
)

def time_to_minutes(t: time) -> int:
    """Converts a datetime.time to minutes since midnight."""
    return t.hour * 60 + t.minute

def intervals_overlap(s1: int, e1: int, s2: int, e2: int) -> bool:
    """Checks if two time intervals [s1, e1) and [s2, e2) overlap."""
    return max(s1, s2) < min(e1, e2)

class IndependentValidator:
    """
    Deterministic, independent timetable validation engine.
    Audits a timetable version against all departmental hard constraints.
    Zero reliance on solver heuristics or external AI.
    """
    def __init__(self, db: Session, timetable_version_id: int):
        self.db = db
        self.version_id = timetable_version_id
        self.version = db.query(TimetableVersion).filter_by(id=timetable_version_id).first()
        if not self.version:
            raise ValueError(f"TimetableVersion with id {timetable_version_id} not found")

        # Load all sessions for this version with eager joins
        self.sessions = (
            db.query(TimetableSession)
            .filter_by(timetable_version_id=timetable_version_id)
            .all()
        )

        # Build group hierarchy / ancestry cache for student conflict resolution
        self.group_ancestors = {} # group_id -> set of ancestor group_ids
        self._build_group_hierarchy()

        # Department fixed breaks (minutes)
        self.lunch_start = 12 * 60        # 12:00 PM
        self.lunch_end = 12 * 60 + 45     # 12:45 PM
        self.recess_start = 14 * 60 + 45   # 02:45 PM
        self.recess_end = 15 * 60         # 03:00 PM

        # Precompute synchronized parallel elective component pairs
        from app.models.electives import ElectiveTrack
        self.parallel_elective_pairs = set()
        self.parallel_elective_course_pairs = set()
        if self.version:
            tracks = self.db.query(ElectiveTrack).filter_by(
                academic_year_id=self.version.academic_year_id,
                is_synchronized=True
            ).all()
            for t in tracks:
                opt_comps = [opt.course_component_id for opt in t.options if opt.course_component_id]
                opt_courses = [
                    opt.course_component.course_offering.course_id
                    for opt in t.options
                    if opt.course_component and opt.course_component.course_offering
                ]
                for idx1 in range(len(opt_comps)):
                    for idx2 in range(idx1 + 1, len(opt_comps)):
                        self.parallel_elective_pairs.add((opt_comps[idx1], opt_comps[idx2]))
                        self.parallel_elective_pairs.add((opt_comps[idx2], opt_comps[idx1]))
                for idx1 in range(len(opt_courses)):
                    for idx2 in range(idx1 + 1, len(opt_courses)):
                        if opt_courses[idx1] != opt_courses[idx2]:
                            self.parallel_elective_course_pairs.add((opt_courses[idx1], opt_courses[idx2]))
                            self.parallel_elective_course_pairs.add((opt_courses[idx2], opt_courses[idx1]))

    def _build_group_hierarchy(self):
        memberships = self.db.query(StudentGroupMembership).all()
        parent_map = {}
        for m in memberships:
            parent_map.setdefault(m.child_group_id, []).append(m.parent_group_id)

        all_groups = self.db.query(StudentGroup).all()
        for g in all_groups:
            ancestors = set()
            queue = [g.id]
            while queue:
                curr = queue.pop(0)
                parents = parent_map.get(curr, [])
                for p in parents:
                    if p not in ancestors:
                        ancestors.add(p)
                        queue.append(p)
            self.group_ancestors[g.id] = ancestors

    def groups_conflict(self, g1_id: int, g2_id: int) -> bool:
        """Two groups conflict if they are identical, hierarchy ancestors, or share common student cohort batches."""
        if g1_id == g2_id:
            return True
        if g1_id in self.group_ancestors.get(g2_id, set()):
            return True
        if g2_id in self.group_ancestors.get(g1_id, set()):
            return True

        g1 = self.db.query(StudentGroup).filter_by(id=g1_id).first()
        g2 = self.db.query(StudentGroup).filter_by(id=g2_id).first()
        if not g1 or not g2:
            return False

        c1 = (g1.group_code or "").upper().strip()
        c2 = (g2.group_code or "").upper().strip()
        if c1 == c2:
            return True
        if "INSTITUTE" in c1 or "INSTITUTE" in c2:
            return True

        # Check hierarchy memberships: Sibling practical or elective batches under the same cohort
        common_ancestors = self.group_ancestors.get(g1_id, set()).intersection(self.group_ancestors.get(g2_id, set()))
        if common_ancestors:
            if g1.group_type == GroupType.PRACTICAL_BATCH and g2.group_type == GroupType.PRACTICAL_BATCH:
                # Sibling practical batches of the same cohort run concurrently and do NOT clash
                return False
            if g1.group_type == GroupType.ELECTIVE_GROUP and g2.group_type == GroupType.ELECTIVE_GROUP:
                # Parallel elective tracks for the same cohort run concurrently and do NOT clash
                return False

        # Generic cohort and batch extractor (no department or batch hardcoding)
        import re
        def get_cohort_and_batch(code):
            cohort = None
            for ch in ["SY", "TY", "BTECH", "FINAL", "FY", "MTECH"]:
                if ch in code:
                    cohort = "BTECH" if ch in ["BTECH", "FINAL"] else ch
                    break
            
            # Match any batch suffix like M1, M2, B1..B4, C1, B1, BATCH1, etc.
            batch = None
            m = re.search(r'(?:[_\-\s]|^)([A-Z]{0,2}\d+|BATCH[_\-\s]?\d+|[A-D])$', code)
            if m:
                batch = m.group(1).replace("_", "").replace("-", "").replace(" ", "")
            return cohort, batch

        ch1, b1 = get_cohort_and_batch(c1)
        ch2, b2 = get_cohort_and_batch(c2)

        if ch1 and ch2 and ch1 == ch2:
            # Same cohort (e.g. both are TY, SY, etc.)
            is_pe1_g1 = any(k in c1 for k in ["PE1", "ELECTIVE_1", "PE_1", "ELECTIVE1"])
            is_pe2_g1 = any(k in c1 for k in ["PE2", "ELECTIVE_2", "PE_2", "ELECTIVE2"])
            is_pe1_g2 = any(k in c2 for k in ["PE1", "ELECTIVE_1", "PE_1", "ELECTIVE1"])
            is_pe2_g2 = any(k in c2 for k in ["PE2", "ELECTIVE_2", "PE_2", "ELECTIVE2"])

            # Distinct elective batches (PE1 vs PE2) run in parallel and do NOT conflict
            if (is_pe1_g1 and is_pe2_g2) or (is_pe2_g1 and is_pe1_g2):
                return False

            # If both represent practical batches (by type or distinct extracted batch identifiers)
            if g1.group_type == GroupType.PRACTICAL_BATCH and g2.group_type == GroupType.PRACTICAL_BATCH:
                return False

            if b1 is not None and b2 is not None:
                # Both represent specific practical batches - conflict only if it's the exact same batch!
                return b1 == b2

            # If either represents the whole cohort (no specific practical/elective batch), they conflict!
            return True

        return False

    def validate(self) -> Dict[str, Any]:
        faculty_conflicts = []
        student_conflicts = []
        room_conflicts = []
        break_violations = []
        suitability_violations = []
        capacity_violations = []
        leave_violations = []
        central_slot_violations = []
        consecutive_block_violations = []
        daily_limit_violations = []

        # 1. Intra-session pairwise conflict detection (Faculty, Student Groups, Rooms)
        n = len(self.sessions)
        for i in range(n):
            s1 = self.sessions[i]
            s1_start = time_to_minutes(s1.start_time)
            s1_end = time_to_minutes(s1.end_time)
            s1_fac_ids = [sf.faculty_id for sf in s1.session_faculty_members]
            s1_grp_ids = [sg.student_group_id for sg in s1.session_groups]

            # Check Break Restrictions
            if intervals_overlap(s1_start, s1_end, self.lunch_start, self.lunch_end):
                break_violations.append({
                    "session_id": s1.id,
                    "day": s1.day_of_week,
                    "time": f"{s1.start_time} - {s1.end_time}",
                    "violation": "Overlaps with protected Lunch Break (12:00 - 12:45 PM)"
                })
            if intervals_overlap(s1_start, s1_end, self.recess_start, self.recess_end):
                break_violations.append({
                    "session_id": s1.id,
                    "day": s1.day_of_week,
                    "time": f"{s1.start_time} - {s1.end_time}",
                    "violation": "Overlaps with protected Recess (02:45 - 03:00 PM)"
                })

            # Check Room Suitability & Capacity (skip for central slots without reserved room)
            room = s1.room
            req = s1.scheduling_requirement
            is_s1_central = (s1.lock_type == SessionLockType.CENTRAL_LOCKED)
            s1_has_reserved = s1.central_slot and any(sc.reserved_room_id == s1.room_id for sc in s1.central_slot.scopes if sc.reserved_room_id)

            if req and req.course_component and (not is_s1_central or s1_has_reserved):
                comp = req.course_component
                if comp.component_type == ComponentType.PRACTICAL and room.room_type != "LABORATORY":
                    suitability_violations.append({
                        "session_id": s1.id,
                        "room": room.room_code,
                        "room_type": room.room_type,
                        "expected": "LABORATORY",
                        "course": comp.course_offering.course.course_title if comp.course_offering else "Practical"
                    })
                elif comp.component_type == ComponentType.THEORY and room.room_type not in ["CLASSROOM", "SEMINAR_HALL"]:
                    suitability_violations.append({
                        "session_id": s1.id,
                        "room": room.room_code,
                        "room_type": room.room_type,
                        "expected": "CLASSROOM",
                        "course": comp.course_offering.course.course_title if comp.course_offering else "Theory"
                    })

                # Check Capacity
                for sg in s1.session_groups:
                    eff_size = sg.student_group.estimated_size if sg.student_group else 0
                    if comp.component_type == ComponentType.PRACTICAL and room.room_type == "LABORATORY":
                        eff_size = min(eff_size, 25)
                    if sg.student_group and eff_size > room.seating_capacity:
                        capacity_violations.append({
                            "session_id": s1.id,
                            "room": room.room_code,
                            "capacity": room.seating_capacity,
                            "group": sg.student_group.group_code,
                            "students": sg.student_group.estimated_size
                        })

                # Check Consecutive Block Continuity (e.g. 120m block must be continuous)
                if req.session_pattern and req.session_pattern.is_consecutive_block:
                    if s1.duration_minutes < req.session_pattern.session_duration_minutes:
                        consecutive_block_violations.append({
                            "session_id": s1.id,
                            "expected_minutes": req.session_pattern.session_duration_minutes,
                            "actual_minutes": s1.duration_minutes
                        })

            # Check Faculty on Leave / Availability
            for sf in s1.session_faculty_members:
                if sf.faculty and sf.faculty.is_on_leave:
                    leave_violations.append({
                        "session_id": s1.id,
                        "faculty_code": sf.faculty.primary_code,
                        "faculty_name": sf.faculty.full_name,
                        "reason": "Faculty member is officially ON LEAVE"
                    })

            # Pairwise checks against all other sessions
            for j in range(i + 1, n):
                s2 = self.sessions[j]
                if s1.day_of_week != s2.day_of_week:
                    continue

                s2_start = time_to_minutes(s2.start_time)
                s2_end = time_to_minutes(s2.end_time)

                if intervals_overlap(s1_start, s1_end, s2_start, s2_end):
                    # 1. Room Double-Booking Check
                    if s1.room_id == s2.room_id:
                        s1_is_central = (s1.lock_type == SessionLockType.CENTRAL_LOCKED)
                        s2_is_central = (s2.lock_type == SessionLockType.CENTRAL_LOCKED)
                        s1_has_reserved = s1.central_slot and any(sc.reserved_room_id == s1.room_id for sc in s1.central_slot.scopes if sc.reserved_room_id)
                        s2_has_reserved = s2.central_slot and any(sc.reserved_room_id == s2.room_id for sc in s2.central_slot.scopes if sc.reserved_room_id)
                        s1_is_campus_venue = bool(s1.room and s1.room.room_code in ["CENTRAL", "CENTRAL_SLOT", "CAMPUS"])
                        s2_is_campus_venue = bool(s2.room and s2.room.room_code in ["CENTRAL", "CENTRAL_SLOT", "CAMPUS"])

                        # Campus-wide central slots do not create exclusive departmental room collisions
                        if (s1_is_central and not s1_has_reserved) or (s2_is_central and not s2_has_reserved) or s1_is_campus_venue or s2_is_campus_venue:
                            pass
                        else:
                            room_conflicts.append({
                                "session_1_id": s1.id,
                                "session_2_id": s2.id,
                                "room_code": s1.room.room_code if s1.room else str(s1.room_id),
                                "day": s1.day_of_week,
                                "overlap": f"{max(s1_start, s2_start)//60}:{(max(s1_start, s2_start)%60):02d} - {min(s1_end, s2_end)//60}:{(min(s1_end, s2_end)%60):02d}"
                            })

                    # 2. Faculty Overlap Check
                    s2_fac_ids = [sf.faculty_id for sf in s2.session_faculty_members]
                    common_fac = set(s1_fac_ids).intersection(set(s2_fac_ids))
                    for fac_id in common_fac:
                        fac_obj = self.db.query(Faculty).filter_by(id=fac_id).first()
                        faculty_conflicts.append({
                            "session_1_id": s1.id,
                            "session_2_id": s2.id,
                            "faculty_code": fac_obj.primary_code if fac_obj else str(fac_id),
                            "faculty_name": fac_obj.full_name if fac_obj else "Unknown",
                            "day": s1.day_of_week,
                            "time_s1": f"{s1.start_time}-{s1.end_time}",
                            "time_s2": f"{s2.start_time}-{s2.end_time}"
                        })

                    # 3. Student Group Overlap Check (with DAG resolution)
                    # Parallel synchronized electives run concurrently by design
                    if s1.scheduling_requirement and s2.scheduling_requirement:
                        c1_id = s1.scheduling_requirement.course_component_id
                        c2_id = s2.scheduling_requirement.course_component_id
                        if (c1_id, c2_id) in self.parallel_elective_pairs:
                            continue
                        crs1 = s1.scheduling_requirement.course_component.course_offering.course_id if (s1.scheduling_requirement.course_component and s1.scheduling_requirement.course_component.course_offering) else None
                        crs2 = s2.scheduling_requirement.course_component.course_offering.course_id if (s2.scheduling_requirement.course_component and s2.scheduling_requirement.course_component.course_offering) else None
                        if crs1 and crs2 and (crs1, crs2) in self.parallel_elective_course_pairs:
                            continue

                    s2_grp_ids = [sg.student_group_id for sg in s2.session_groups]
                    for g1 in s1_grp_ids:
                        for g2 in s2_grp_ids:
                            if self.groups_conflict(g1, g2):
                                g1_obj = self.db.query(StudentGroup).filter_by(id=g1).first()
                                g2_obj = self.db.query(StudentGroup).filter_by(id=g2).first()
                                student_conflicts.append({
                                    "session_1_id": s1.id,
                                    "session_2_id": s2.id,
                                    "day": s1.day_of_week,
                                    "group_1": g1_obj.group_code if g1_obj else str(g1),
                                    "group_2": g2_obj.group_code if g2_obj else str(g2),
                                    "relation": "Identical or Overlapping Hierarchy"
                                })

        # 2. Check Central Slot Violations against Sessions
        central_slots = self.db.query(CentralSlot).filter_by(academic_year_id=self.version.academic_year_id).all()
        for cs in central_slots:
            cs_start = time_to_minutes(cs.start_time)
            cs_end = time_to_minutes(cs.end_time)
            for sc in cs.scopes:
                for s in self.sessions:
                    if s.lock_type == SessionLockType.CENTRAL_LOCKED:
                        continue
                    if s.day_of_week != cs.day_of_week:
                        continue
                    s_start = time_to_minutes(s.start_time)
                    s_end = time_to_minutes(s.end_time)
                    if intervals_overlap(cs_start, cs_end, s_start, s_end):
                        # Student group conflict with central slot
                        if sc.restricted_student_group_id:
                            for sg in s.session_groups:
                                if self.groups_conflict(sg.student_group_id, sc.restricted_student_group_id):
                                    central_slot_violations.append({
                                        "central_slot": cs.slot_name,
                                        "session_id": s.id,
                                        "day": cs.day_of_week,
                                        "time": f"{cs.start_time} - {cs.end_time}",
                                        "violation": f"Student group attends department session during locked central slot"
                                    })
                        # Room conflict with central slot
                        if sc.reserved_room_id and s.room_id == sc.reserved_room_id:
                            central_slot_violations.append({
                                "central_slot": cs.slot_name,
                                "session_id": s.id,
                                "room_id": s.room_id,
                                "day": cs.day_of_week,
                                "violation": "Department session scheduled in room reserved by central slot"
                            })

        # 3. Check FY Fixed Faculty Busy Slots & Unavailability Rules (avoid faculty overlap)
        from app.models.rules import SchedulingRule, RuleScope
        from app.parser.llm_document_analyzer import parse_time_str
        proj_id = getattr(self.version, "project_id", None)
        busy_rules = self.db.query(SchedulingRule).filter(
            SchedulingRule.is_active == True,
            (SchedulingRule.scope == RuleScope.GLOBAL) |
            (SchedulingRule.academic_year_id == self.version.academic_year_id) |
            (SchedulingRule.project_id == proj_id)
        ).all()

        for rule in busy_rules:
            logic = rule.rule_logic or {}
            if logic.get("type") not in ("fy_faculty_busy", "ban_slot"):
                continue
            r_fac_code = (logic.get("faculty_code") or "").strip().upper()
            r_fac_id = logic.get("faculty_id")
            r_day = logic.get("day")
            st_t = parse_time_str(logic.get("start_time"))
            et_t = parse_time_str(logic.get("end_time"))
            r_start_m = time_to_minutes(st_t) if st_t else 0
            r_end_m = time_to_minutes(et_t) if et_t else 24 * 60

            for s in self.sessions:
                if r_day and r_day != "ALL" and s.day_of_week != r_day:
                    continue
                s_start_m = time_to_minutes(s.start_time)
                s_end_m = time_to_minutes(s.end_time)
                if not intervals_overlap(s_start_m, s_end_m, r_start_m, r_end_m):
                    continue
                for sf in s.session_faculty_members:
                    f_match = (r_fac_id and sf.faculty_id == r_fac_id) or (
                        r_fac_code and sf.faculty and (sf.faculty.primary_code or "").strip().upper() == r_fac_code
                    )
                    if f_match:
                        faculty_conflicts.append({
                            "session_1_id": s.id,
                            "session_2_id": None,
                            "faculty_code": sf.faculty.primary_code if sf.faculty else r_fac_code,
                            "faculty_name": sf.faculty.full_name if sf.faculty else "Unknown",
                            "day": s.day_of_week,
                            "time_s1": f"{s.start_time}-{s.end_time}",
                            "time_s2": f"{logic.get('start_time') or 'ALL'}-{logic.get('end_time') or 'ALL'} ({rule.title})"
                        })

        # Calculate Overall Status
        total_violations = (
            len(faculty_conflicts) +
            len(student_conflicts) +
            len(room_conflicts) +
            len(break_violations) +
            len(suitability_violations) +
            len(capacity_violations) +
            len(leave_violations) +
            len(central_slot_violations) +
            len(consecutive_block_violations)
        )

        overall_status = "PASS" if total_violations == 0 else "FAIL"

        report = {
            "overall_status": overall_status,
            "version_id": self.version_id,
            "total_sessions_audited": len(self.sessions),
            "faculty_conflicts_count": len(faculty_conflicts),
            "student_conflicts_count": len(student_conflicts),
            "room_conflicts_count": len(room_conflicts),
            "break_violations_count": len(break_violations),
            "suitability_violations_count": len(suitability_violations),
            "capacity_violations_count": len(capacity_violations),
            "leave_violations_count": len(leave_violations),
            "central_slot_violations_count": len(central_slot_violations),
            "consecutive_block_violations_count": len(consecutive_block_violations),
            "details": {
                "faculty_conflicts": faculty_conflicts,
                "student_conflicts": student_conflicts,
                "room_conflicts": room_conflicts,
                "break_violations": break_violations,
                "suitability_violations": suitability_violations,
                "capacity_violations": capacity_violations,
                "leave_violations": leave_violations,
                "central_slot_violations": central_slot_violations,
                "consecutive_block_violations": consecutive_block_violations
            }
        }

        # Record validation run in database
        run = ValidationRun(
            timetable_version_id=self.version_id,
            overall_status=overall_status,
            faculty_conflict_count=len(faculty_conflicts),
            student_conflict_count=len(student_conflicts),
            room_conflict_count=len(room_conflicts),
            central_slot_violation_count=len(central_slot_violations),
            consecutive_block_violation_count=len(consecutive_block_violations),
            break_overlap_count=len(break_violations),
            audit_telemetry=report
        )
        self.db.add(run)

        # Update lifecycle status if PASS
        if overall_status == "PASS" and self.version.lifecycle_status == TimetableLifecycle.DRAFT:
            self.version.lifecycle_status = TimetableLifecycle.VALIDATED

        self.db.commit()
        return report

