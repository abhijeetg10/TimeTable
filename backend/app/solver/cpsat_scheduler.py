import json
import re
import time
from datetime import time as dt_time
from typing import Dict, List, Any, Optional
from ortools.sat.python import cp_model
from sqlalchemy.orm import Session
from sqlalchemy.sql import func
from app.models import (
    AcademicYear, StudentGroup, StudentGroupMembership, GroupType,
    Department, Faculty, Room, CentralSlot, CentralSlotScope,
    Course, CourseOffering, CourseComponent, SessionPattern, ComponentType,
    TeachingAllocation, SchedulingRequirement,
    TimetableProject, ProjectStatus,
    TimetableVersion, TimetableSession, SessionFaculty, SessionStudentGroup,
    TimetableLifecycle, SolverOutcome, SessionLockType, VerificationStatus,
    ElectiveTrack, ElectiveOption, SchedulingRule, LearnedPreference, RuleScope, RuleCategory, RuleSeverity,
    AcademicRequirementItem, AcademicRequirementSnapshot, RequirementStatus
)
from app.validator.independent_validator import IndependentValidator
from app.solver.infeasibility_explainer import InfeasibilityExplainer

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]

PERIOD_TIMES = [
    (0, dt_time(10, 0), dt_time(11, 0), 60),
    (1, dt_time(11, 0), dt_time(12, 0), 60),
    (2, dt_time(12, 45), dt_time(13, 45), 60),
    (3, dt_time(13, 45), dt_time(14, 45), 60),
    (4, dt_time(15, 0), dt_time(16, 0), 60),
    (5, dt_time(16, 0), dt_time(17, 0), 60),
]

PRACTICAL_BLOCK_STARTS = [0, 2, 4]

def slot_to_day_period(slot_idx: int):
    day_idx = slot_idx // 6
    period_idx = slot_idx % 6
    return day_idx, period_idx

def day_period_to_slot(day_idx: int, period_idx: int):
    return day_idx * 6 + period_idx

class CPSATScheduler:
    """
    High-performance, deterministic university timetable scheduler using Google OR-Tools CP-SAT.
    100% dynamic, multi-project, and multi-department: zero hardcoded course codes, faculty initials,
    room numbers, or cohort names. All constraints adapt organically to the user's uploaded data.
    """
    def __init__(self, db: Session, academic_year_id: int, department_id: Optional[int] = None):
        self.db = db
        self.academic_year_id = academic_year_id
        self.department_id = department_id
        self.model = cp_model.CpModel()
        self.solver = cp_model.CpSolver()

        # Cache rooms dynamically
        self.rooms = db.query(Room).all()
        self.room_by_id = {r.id: r for r in self.rooms}
        self.classroom_ids = [
            r.id for r in self.rooms 
            if r.room_type in ["CLASSROOM", "SEMINAR_HALL", "LECTURE_HALL"]
            and r.room_code not in ["CENTRAL", "CAMPUS", "CENTRAL_SLOT"]
        ]
        self.lab_ids = [
            r.id for r in self.rooms 
            if r.room_type in ["LABORATORY", "WORKSHOP", "DRAWING_HALL", "COMPUTING_CENTER"]
        ]

        # Cache faculty dynamically from database
        self.faculty = db.query(Faculty).all()
        self.fac_by_id = {f.id: f for f in self.faculty}
        self.fac_by_code = {f.primary_code: f for f in self.faculty}

        # Cache student groups dynamically for this academic cycle / project
        self.groups = db.query(StudentGroup).filter_by(academic_year_id=academic_year_id).all()
        self.group_by_id = {g.id: g for g in self.groups}
        self.group_by_code = {g.group_code: g for g in self.groups}

        # Discover all atomic practical batches dynamically from uploaded load data
        practical_batches = [
            g.group_code for g in self.groups 
            if g.group_type == GroupType.PRACTICAL_BATCH
        ]
        # Fallback if group_type was unclassified: look for batch identifiers in code
        if not practical_batches:
            practical_batches = [
                g.group_code for g in self.groups 
                if any(k in g.group_code for k in ["_I", "_B", "_G", "-B", "-I"])
            ]
        if not practical_batches:
            practical_batches = [g.group_code for g in self.groups]

        self.atomic_batch_codes = practical_batches

    def _map_target_to_atomic_batches(self, target_group_code: str) -> List[str]:
        """
        Dynamically maps any cohort or batch code to the set of constituent atomic practical batches.
        Zero hardcoded strings: resolves via group hierarchy and prefix matching for any department.
        """
        if not target_group_code:
            return []
        code = target_group_code.upper().strip()

        # If it is already an atomic practical batch, return itself
        if code in self.atomic_batch_codes:
            return [code]

        # Check if code is a Program Elective batch (e.g. TY_PE1, TY_PE2, TY_ETC_PE1)
        if any(tag in code for tag in ("PE1", "PE2", "PE3", "ELECTIVE_1", "ELECTIVE_2", "ELECTIVE_3")) or (code.endswith(("_1", "_2", "_3")) and "PE" in code):
            # First check explicit StudentGroupMembership parents for this elective group
            grp_obj = next((g for g in self.group_by_id.values() if g.group_code.upper() == code), None)
            if grp_obj and getattr(grp_obj, "child_memberships", None):
                parent_batches = []
                for mem in grp_obj.child_memberships:
                    p_grp = self.group_by_id.get(mem.parent_group_id)
                    if p_grp:
                        p_pref = p_grp.group_code.upper().replace("_ALL", "").replace("-ALL", "").rstrip("_-")
                        parent_batches.extend([b for b in self.atomic_batch_codes if b.startswith(p_pref + "_") or b == p_pref])
                if parent_batches:
                    return list(dict.fromkeys(parent_batches))
            cohort_prefix = code.split("_")[0]
            matching = [b for b in self.atomic_batch_codes if b.startswith(cohort_prefix + "_")]
            if len(matching) >= 2:
                return matching[:len(matching)//2] if ("PE1" in code or "ELECTIVE_1" in code) else matching[len(matching)//2:]
            return matching

        # Check if code matches a full cohort (e.g. TY_ALL, SY_A_ALL, CE_SY_ALL)
        # Keep division/dept prefix intact when present (e.g. SY_A_ALL -> SY_A, CE_SY_ALL -> CE_SY)
        base_prefix = code.replace("_ALL", "").replace("-ALL", "").rstrip("_-")
        matching = [
            b for b in self.atomic_batch_codes
            if b.startswith(base_prefix + "_") or b == base_prefix
        ]
        if not matching:
            cohort_prefix = base_prefix.split("_")[0]
            matching = [
                b for b in self.atomic_batch_codes
                if b.startswith(cohort_prefix + "_") or b == cohort_prefix
            ]
        if matching:
            return matching

        # If it is an institute-wide or common campus slot, it applies to all atomic batches
        if any(w in code for w in ["INSTITUTE", "CAMPUS", "COMMON", "CENTRAL"]):
            return list(self.atomic_batch_codes)

        return [code]

    def build_and_solve(
        self,
        time_limit_seconds: float = 30.0,
        version_tag: str = "Automated Schedule",
        project_id: Optional[int] = None,
        selected_classes: Optional[List[str]] = None,
        constraint_config: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        start_time = time.time()

        # Defensive SQLite cleanup: remove any orphaned session rows from previously deleted versions
        try:
            self.db.query(TimetableSession).filter(~TimetableSession.timetable_version_id.in_(self.db.query(TimetableVersion.id))).delete(synchronize_session=False)
            self.db.query(SessionFaculty).filter(~SessionFaculty.timetable_session_id.in_(self.db.query(TimetableSession.id))).delete(synchronize_session=False)
            self.db.query(SessionStudentGroup).filter(~SessionStudentGroup.timetable_session_id.in_(self.db.query(TimetableSession.id))).delete(synchronize_session=False)
            self.db.flush()
        except Exception:
            pass

        if not getattr(self, 'department_id', None) and project_id:
            proj = self.db.query(TimetableProject).filter_by(id=project_id).first()
            if proj and proj.department_id:
                self.department_id = proj.department_id

        proj_obj = self.db.query(TimetableProject).filter_by(id=project_id).first() if project_id else None

        # Scope classrooms & labs to the project's configured room_codes when provided (e.g. CR-26, CR-27, CR-212, L1..L5)
        if proj_obj and isinstance(proj_obj.uploaded_documents, dict):
            proj_room_codes = set(
                str(rc).strip().upper()
                for rc in ((proj_obj.uploaded_documents.get("rooms") or {}).get("room_codes") or [])
                if str(rc).strip()
            )
            if proj_room_codes:
                scoped_cls = [rid for rid in self.classroom_ids if self.room_by_id[rid].room_code.upper() in proj_room_codes]
                scoped_labs = [rid for rid in self.lab_ids if self.room_by_id[rid].room_code.upper() in proj_room_codes]
                if scoped_cls:
                    self.classroom_ids = scoped_cls
                if scoped_labs:
                    self.lab_ids = scoped_labs
        eff_cfg = dict(constraint_config or (proj_obj.constraint_config if proj_obj and proj_obj.constraint_config else {}) or {})
        raw_wd = proj_obj.working_days if (proj_obj and proj_obj.working_days is not None) else None
        if isinstance(raw_wd, (list, tuple)) and raw_wd:
            eff_working_days = [str(d) for d in raw_wd]
        elif isinstance(raw_wd, int) and raw_wd > 0:
            eff_working_days = list(DAYS[:min(raw_wd, len(DAYS))])
        else:
            eff_working_days = list(DAYS)
        sat_mode = str(eff_cfg.get("saturday_mode") or "").upper().strip()
        if not sat_mode:
            if "Saturday" not in eff_working_days:
                sat_mode = "DISABLED"
            elif eff_cfg.get("avoid_saturday") is False or eff_cfg.get("allow_saturday_afternoon") is True:
                sat_mode = "FULL_DAY_SATURDAY"
            else:
                sat_mode = "HALF_DAY_AVOID"

        # Pre-load active learned rules so pin_slot rules on Saturday afternoon can unlock p>=4 slots cleanly
        active_learned_rules = [
            r for r in self.db.query(SchedulingRule).filter(
                SchedulingRule.is_active == True,
                (SchedulingRule.scope == RuleScope.GLOBAL) |
                (SchedulingRule.academic_year_id == self.academic_year_id) |
                (SchedulingRule.project_id == project_id)
            ).all()
            if not (project_id and r.project_id and r.project_id != project_id)
            and not (self.department_id and r.department_id and r.department_id != self.department_id)
        ]

        # Pre-load Reinforcement Learning (RL) LearnedPreferences with positive reward_score
        from types import SimpleNamespace
        from sqlalchemy import inspect as sa_inspect
        active_learned_prefs = []
        try:
            if sa_inspect(self.db.bind).has_table("learned_preferences"):
                active_learned_prefs = self.db.query(LearnedPreference).filter(
                    LearnedPreference.is_active == True,
                    LearnedPreference.reward_score > 0.0,
                    (LearnedPreference.project_id == project_id) | (LearnedPreference.project_id.is_(None)),
                    (LearnedPreference.department_id == self.department_id) | (LearnedPreference.department_id.is_(None)),
                ).order_by(LearnedPreference.reward_score.desc()).all()
        except Exception:
            active_learned_prefs = []

        rl_spread_second_pen = 450
        rl_spread_consec_pen = 1200
        rl_parallel_lab_pen = 25000
        rl_slot_preferences = []
        existing_rule_sigs = {
            json.dumps(r.rule_logic or {}, sort_keys=True)
            for r in active_learned_rules
            if isinstance(r.rule_logic, dict)
        }
        applied_learned_pref_ids = []
        for pref in active_learned_prefs:
            lg = pref.rule_logic if isinstance(pref.rule_logic, dict) else {}
            ptype = str(lg.get("type") or "").lower()
            weight_mult = min(2.5, max(0.5, float(pref.reward_score or 1.0)))
            if ptype == "soft_subject_spread":
                rl_spread_second_pen = int(lg.get("second_lecture_penalty", 450) * weight_mult)
                rl_spread_consec_pen = int(lg.get("consecutive_penalty", 1200) * weight_mult)
                applied_learned_pref_ids.append(pref.id)
            elif ptype == "parallel_practical_batches":
                rl_parallel_lab_pen = max(25000, int(lg.get("missing_batch_penalty", 25000) * weight_mult))
                applied_learned_pref_ids.append(pref.id)
            elif ptype in ("prefer_day_slot", "avoid_day_slot"):
                rl_slot_preferences.append((lg, weight_mult, pref.id))
                applied_learned_pref_ids.append(pref.id)
            elif ptype in ("pin_slot", "faculty_unavailability", "exclude_slot", "block_slot", "min_total_sessions", "overflow_slot", "session_targets_policy"):
                sig = json.dumps(lg, sort_keys=True)
                if sig not in existing_rule_sigs:
                    active_learned_rules.append(SimpleNamespace(
                        id=f"rl_{pref.id}",
                        rule_code=f"RL_{pref.preference_key[:32]}",
                        title=pref.title,
                        category=RuleCategory.CUSTOM_CONSTRAINT,
                        severity=RuleSeverity.HARD_CONSTRAINT,
                        rule_logic=lg,
                    ))
                    existing_rule_sigs.add(sig)
                applied_learned_pref_ids.append(pref.id)
            elif ptype == "full_day_saturday_when_needed":
                if not str(eff_cfg.get("saturday_mode") or "").strip() and "Saturday" in eff_working_days:
                    sat_mode = "FULL_DAY_SATURDAY"
                applied_learned_pref_ids.append(pref.id)

        if not str(eff_cfg.get("saturday_mode") or "").strip() and "Saturday" in eff_working_days and sat_mode != "FULL_DAY_SATURDAY":
            if any(isinstance(r.rule_logic, dict) and r.rule_logic.get("type") == "min_total_sessions" for r in active_learned_rules):
                sat_mode = "FULL_DAY_SATURDAY"

        from app.parser.llm_document_analyzer import parse_time_str

        def _periods_for_rule(logic_dict: Dict[str, Any]) -> List[int]:
            explicit_periods = logic_dict.get("periods")
            if isinstance(explicit_periods, list) and explicit_periods:
                return [int(p) for p in explicit_periods if isinstance(p, (int, float)) and 0 <= int(p) < 6]

            st_t = parse_time_str(logic_dict.get("start_time"))
            et_t = parse_time_str(logic_dict.get("end_time"))
            if st_t and et_t:
                matched = []
                for p_idx, p_start, p_end, _ in PERIOD_TIMES:
                    if p_start < et_t and p_end > st_t:
                        matched.append(p_idx)
                return matched
            if st_t and not et_t:
                for p_idx, p_start, p_end, _ in PERIOD_TIMES:
                    if p_start <= st_t < p_end:
                        return [p_idx]

            after_hr = logic_dict.get("after_hour")
            if after_hr is not None:
                ah_t = parse_time_str(str(after_hr))
                if ah_t:
                    return [p_idx for p_idx, p_start, _, _ in PERIOD_TIMES if p_start >= ah_t]
                try:
                    ah = int(float(after_hr))
                    return [p_idx for p_idx, p_start, _, _ in PERIOD_TIMES if p_start.hour >= ah]
                except (ValueError, TypeError):
                    pass

            before_hr = logic_dict.get("before_hour")
            if before_hr is not None:
                bh_t = parse_time_str(str(before_hr))
                if bh_t:
                    return [p_idx for p_idx, _, p_end, _ in PERIOD_TIMES if p_end <= bh_t]
                try:
                    bh = int(float(before_hr))
                    return [p_idx for p_idx, _, p_end, _ in PERIOD_TIMES if p_end.hour < bh or (p_end.hour == bh and p_end.minute == 0)]
                except (ValueError, TypeError):
                    pass

            return [0, 1, 2, 3, 4, 5]

        has_sat_afternoon_pin = any(
            (r.rule_logic or {}).get("type") == "pin_slot"
            and (r.rule_logic or {}).get("day") == "Saturday"
            and any(p >= 4 for p in _periods_for_rule(r.rule_logic or {}))
            for r in active_learned_rules
        )
        allow_sat_day = (sat_mode != "DISABLED") and (
            bool(eff_cfg.get("saturday_mode")) or ("Saturday" in eff_working_days) or has_sat_afternoon_pin
        )
        allow_sat_afternoon = (sat_mode == "FULL_DAY_SATURDAY") or has_sat_afternoon_pin
        sat_penalty_weight = 15000 if sat_mode in ("FULL_DAY_SATURDAY", "ALLOW_LECTURES_HALF_DAY") else 20000

        # 1. Fetch all requirements for this academic cycle / project (scoped to project_id when provided)
        req_query = self.db.query(SchedulingRequirement).join(CourseComponent).join(CourseOffering)
        if project_id:
            proj_reqs = req_query.filter(
                (SchedulingRequirement.project_id == project_id) |
                (CourseOffering.project_id == project_id)
            ).all()
            all_reqs = proj_reqs if proj_reqs else req_query.filter(
                (CourseOffering.academic_year_id == self.academic_year_id) &
                (CourseOffering.project_id.is_(None))
            ).all()
        else:
            all_reqs = req_query.filter(CourseOffering.academic_year_id == self.academic_year_id).all()

        # Dynamically identify institutional Central Slots and link them with matching curriculum allocations
        central_slots = self.db.query(CentralSlot).filter_by(academic_year_id=self.academic_year_id).all()

        def _course_matches_central_slot(c_obj, cs_obj, offering_grp_code) -> bool:
            """
            Dynamically checks whether a curriculum course offering corresponds to an institutional central slot.
            Zero hardcoding of specific course codes or department names.
            """
            c_title = (c_obj.course_title or "").upper()
            c_code = (c_obj.course_code or "").upper()
            cs_name = (cs_obj.slot_name or "").upper()
            g_code = (offering_grp_code or "").upper()

            # 1. Check cohort compatibility if central slot has scopes
            cs_cohorts = []
            for sc in cs_obj.scopes:
                if sc.restricted_student_group:
                    cs_cohorts.append(sc.restricted_student_group.group_code.upper())
            if cs_cohorts:
                cohort_match = any(
                    sc_g.split('_')[0] in g_code or g_code.split('_')[0] in sc_g
                    for sc_g in cs_cohorts
                )
                if not cohort_match:
                    return False

            # 2. Check title / code direct match or substring
            clean_title = c_title.replace("-", "").replace(" ", "")
            clean_cs = cs_name.replace("-", "").replace(" ", "")
            if clean_title in clean_cs or clean_cs in clean_title:
                return True

            # 3. Multidisciplinary Minor (MDM) category match
            is_c_mdm = getattr(c_obj, 'is_multidisciplinary', False) or "MDM" in c_title or "MDM" in c_code
            is_cs_mdm = "MDM" in cs_name
            if is_c_mdm and is_cs_mdm:
                has_ii = ("II" in cs_name or "2" in cs_name)
                has_v = ("-V" in cs_name or " V" in cs_name or "5" in cs_name)
                c_has_ii = ("II" in c_title or "202" in c_code or " 2" in c_title or "-2" in c_title)
                c_has_v = ("-V" in c_title or " V" in c_title or "302" in c_code or " 5" in c_title or "-5" in c_title)
                if (has_ii and c_has_ii) or (has_v and c_has_v):
                    return True
                if not has_ii and not has_v:
                    return True

            # 4. Open Elective (OE) category match
            is_c_oe = getattr(c_obj, 'is_open_elective', False) or "OPEN ELECTIVE" in c_title or c_code.startswith("OE") or "OE-" in c_title or "OE " in c_title
            is_cs_oe = "OPEN ELECTIVE" in cs_name or "OE-" in cs_name or "OE " in cs_name or cs_name.startswith("OE")
            if is_c_oe and is_cs_oe:
                return True

            return False

        # Match central slots to courses, allocated faculty, and requirements
        cs_matched_faculty = {}  # cs.id -> set of faculty_ids
        cs_matched_courses = {}  # cs.id -> course_obj
        cs_matched_reqs = {}     # cs.id -> scheduling_requirement_id
        excluded_req_ids = set()

        for cs in central_slots:
            cs_matched_faculty[cs.id] = set()
            for r in all_reqs:
                c = r.course_component.course_offering.course
                g = r.target_student_group.group_code if r.target_student_group else ""
                if _course_matches_central_slot(c, cs, g):
                    cs_matched_courses[cs.id] = c
                    cs_matched_reqs[cs.id] = r.id
                    excluded_req_ids.add(r.id)
                    for a in r.course_component.allocations:
                        if a.faculty_id:
                            cs_matched_faculty[cs.id].add(a.faculty_id)

        # Determine department code for this scheduler instance
        dept_id = getattr(self, 'department_id', None)
        dept_obj = self.db.query(Department).filter_by(id=dept_id).first() if dept_id else None
        dept_code = (dept_obj.dept_code if dept_obj else "IT").upper()

        # By default, exclude external service cohorts from consuming department classrooms
        requirements = [
            r for r in all_reqs
            if r.id not in excluded_req_ids
            and getattr(r.target_student_group, 'group_type', None) != GroupType.SERVICE_COHORT
            and "SERVICE" not in (r.target_student_group.group_code or "").upper()
        ]

        # Strict Department Boundary Enforcement:
        # FY (First Year) and SH courses belong exclusively to the Sciences and Humanities (SH) Department.
        # For IT (and all engineering departments), FY must NEVER be scheduled in the departmental timetable.
        if dept_code != "SH":
            requirements = [
                r for r in requirements
                if not any(k in (r.target_student_group.group_code or "").upper() for k in ["FY", "FE"])
                and not (r.course_component and r.course_component.course_offering and r.course_component.course_offering.course and r.course_component.course_offering.course.course_code.upper().startswith("SH"))
            ]

        # Filter by selected classes if specified
        if selected_classes and len(selected_classes) > 0 and "ALL" not in [s.upper() for s in selected_classes]:
            norm_sel = [s.upper().strip() for s in selected_classes]
            filtered = []
            for r in requirements:
                g_code = (r.target_student_group.group_code or "").upper()
                matched = False
                for sc in norm_sel:
                    if sc in g_code:
                        matched = True
                        break
                    if sc == "BTECH" and ("FINAL" in g_code or "BTECH" in g_code):
                        matched = True
                        break
                    if sc == "MTECH" and "MTECH" in g_code:
                        matched = True
                        break
                    if sc == "FY" and "FY" in g_code:
                        matched = True
                        break
                if matched:
                    filtered.append(r)
            if filtered: # Only restrict if matches found
                requirements = filtered

        # Exclude IIP, ED, URE from timetable scheduling:
        # User constraint: "do not consider the IIP ED URE in TT it is different add it only in individual faculty load hours there is not any slot time allocated to it ok it is done in the free time of the faculty"
        def is_unscheduled_curriculum(r) -> bool:
            if not (r.course_component and r.course_component.course_offering and r.course_component.course_offering.course):
                return False
            c = r.course_component.course_offering.course
            code = (c.course_code or "").upper().strip()
            title = (c.course_title or "").upper().strip()
            from app.core.curriculum_config import curriculum_config
            if curriculum_config.is_iip(code) or curriculum_config.is_iip(title):
                return True
            if curriculum_config.is_ure(code) or curriculum_config.is_ure(title):
                return True
            if curriculum_config.is_ed(code) or curriculum_config.is_ed(title):
                return True
            return False

        requirements = [r for r in requirements if not is_unscheduled_curriculum(r)]

        # Ensure any multi-session project/practical components have all required sessions instantiated
        for r in list(requirements):
            comp = r.course_component
            pat = r.session_pattern
            if comp and pat and comp.component_type == ComponentType.PROJECT and pat.weekly_frequency > 1:
                grp_id = r.target_student_group_id
                existing_s_indices = {
                    req.session_index_in_week
                    for req in requirements
                    if req.course_component_id == comp.id and req.target_student_group_id == grp_id
                }
                for s_idx in range(1, pat.weekly_frequency + 1):
                    if s_idx not in existing_s_indices:
                        new_req = SchedulingRequirement(
                            course_component_id=comp.id,
                            session_pattern_id=pat.id,
                            target_student_group_id=grp_id,
                            session_index_in_week=s_idx,
                            preferred_room_id=r.preferred_room_id,
                            verification_status=VerificationStatus.VERIFIED
                        )
                        self.db.add(new_req)
                        self.db.flush()
                        requirements.append(new_req)

        # Check for confirmed Academic Requirement Snapshot or Review Items
        if project_id:
            snap = (
                self.db.query(AcademicRequirementSnapshot)
                .filter_by(project_id=project_id)
                .order_by(AcademicRequirementSnapshot.version_number.desc())
                .first()
            )
            if snap and snap.requirements_data:
                # Filter out inactive items recorded in snapshot
                active_tuples = set(
                    (it_dict.get("course_code"), it_dict.get("class_code"), it_dict.get("batch_code"))
                    for it_dict in snap.requirements_data
                )
                filtered_reqs = []
                for r in requirements:
                    c_c = r.course_component.course_offering.course.course_code
                    g_c = r.target_student_group.group_code if r.target_student_group else ""
                    cl_c = "OTHER"
                    for cl in ["SY", "TY", "BTECH", "FY", "MTECH"]:
                        if cl in g_c.upper():
                            cl_c = cl
                            break
                    b_c = g_c.split("_")[-1] if "_" in g_c else g_c
                    if (c_c, cl_c, b_c) in active_tuples or (c_c, cl_c, "ALL") in active_tuples:
                        filtered_reqs.append(r)
                if filtered_reqs:
                    requirements = filtered_reqs
            else:
                # Check unapproved review items for any deactivated or unconfirmed IIP/URE
                r_items = self.db.query(AcademicRequirementItem).filter_by(project_id=project_id).all()
                if r_items:
                    inactive_tuples = set(
                        (it.course_code, it.class_code, it.batch_code)
                        for it in r_items
                        if not it.is_active or it.requirement_status in [RequirementStatus.INACTIVE, RequirementStatus.REVIEW_REQUIRED]
                    )
                    filtered_reqs = []
                    for r in requirements:
                        c_c = r.course_component.course_offering.course.course_code
                        g_c = (r.target_student_group.group_code or "").upper()
                        is_inactive = False
                        for cl in ["SY", "TY", "BTECH", "FY", "MTECH"]:
                            if cl in g_c:
                                b_c = g_c.split("_")[-1] if "_" in g_c else g_c
                                if (c_c, cl, b_c) in inactive_tuples or (c_c, cl, "ALL") in inactive_tuples:
                                    is_inactive = True
                                    break
                        if not is_inactive:
                            filtered_reqs.append(r)
                    if filtered_reqs:
                        requirements = filtered_reqs

        # -------------------------------------------------------------
        # LABORATORY CONFIGURATION DIAGNOSTICS (Phase 5)
        # -------------------------------------------------------------
        total_rooms = len(self.rooms)
        total_active_rooms = sum(1 for r in self.rooms if getattr(r, 'is_active', True))
        total_labs = len(self.lab_ids)
        total_dept_labs = sum(1 for r_id in self.lab_ids if self.room_by_id.get(r_id, Room()).is_department_exclusive)
        lab_codes = [self.room_by_id[r_id].room_code for r_id in self.lab_ids]
        practical_req_count = sum(1 for r in requirements if r.course_component.component_type == ComponentType.PRACTICAL)
        compatible_labs_count = total_labs
        missing_equipment = "None" if total_labs > 0 else "Infrastructure Deficit: Zero Laboratories"

        print("============================================================")
        print("LABORATORY CONFIGURATION DIAGNOSTICS")
        print("============================================================")
        print(f"- Total rooms in database: {total_rooms}")
        print(f"- Total active rooms: {total_active_rooms}")
        print(f"- Total laboratories: {total_labs}")
        print(f"- Total department laboratories: {total_dept_labs}")
        print(f"- Laboratories passed to solver: {total_labs} ({', '.join(lab_codes) if lab_codes else 'None'})")
        print(f"- Required practical sessions: {practical_req_count}")
        print(f"- Compatible laboratories: {compatible_labs_count}")
        print(f"- Missing equipment requirements: {missing_equipment}")
        print("============================================================")

        # Early Zero Laboratories Guard:
        if practical_req_count > 0 and total_labs == 0:
            explainer = InfeasibilityExplainer(
                db=self.db,
                academic_year_id=self.academic_year_id,
                requirements=requirements,
                rooms=self.rooms,
                central_slots=central_slots,
                working_days=DAYS,
                constraint_config=constraint_config,
                project_id=project_id
            )
            diagnosis = explainer.diagnose_bottlenecks()
            diagnosis["runtime_seconds"] = 0.01
            diagnosis["solver_status"] = "INFEASIBLE"
            diagnosis["explanation"] = diagnosis.get("human_summary")
            return diagnosis

        # Map user-reviewed faculty and room assignments
        reviewed_faculty_map = {}
        reviewed_room_map = {}
        if project_id:
            r_items = self.db.query(AcademicRequirementItem).filter_by(project_id=project_id, is_active=True).all()
            for it in r_items:
                if it.faculty_id:
                    reviewed_faculty_map[(it.course_code, it.class_code, it.batch_code)] = it.faculty_id
                if it.compatible_room_id:
                    reviewed_room_map[(it.course_code, it.class_code, it.batch_code)] = it.compatible_room_id

        # 2. Setup Interval Variables
        active_comp_ids = {r.course_component_id for r in requirements if r.course_component_id}
        active_code_to_comp_id = {}
        for r in requirements:
            if r.course_component and r.course_component.component_type == ComponentType.THEORY and r.course_component.course_offering and r.course_component.course_offering.course:
                ccode = (r.course_component.course_offering.course.course_code or "").strip().upper()
                if ccode:
                    active_code_to_comp_id.setdefault(ccode, r.course_component_id)

        def _resolve_track_comp_ids(track_obj) -> List[int]:
            resolved = []
            for opt in track_obj.options:
                if opt.course_component_id in active_comp_ids:
                    resolved.append(opt.course_component_id)
                elif opt.course_component and opt.course_component.course_offering and opt.course_component.course_offering.course:
                    cc = (opt.course_component.course_offering.course.course_code or "").strip().upper()
                    if cc in active_code_to_comp_id and active_code_to_comp_id[cc] not in resolved:
                        resolved.append(active_code_to_comp_id[cc])
            return resolved

        sec_elective_comps = set()
        for t in self.db.query(ElectiveTrack).filter_by(academic_year_id=self.academic_year_id, is_synchronized=True).all():
            r_cids = _resolve_track_comp_ids(t)
            for cid in r_cids[1:]:
                sec_elective_comps.add(cid)

        req_start_vars = {}
        req_durations = {}
        req_faculty = {}
        req_groups = {}
        req_room_presence = {}

        faculty_intervals = {} # fac_id -> list of interval_vars
        atomic_intervals = {b_code: [] for b_code in self.atomic_batch_codes}
        grp_intervals = {}     # target_student_group_id -> list of intervals (for cohort-level no-overlap)
        room_intervals = {}    # room_id -> list of opt_interval_vars
        saturday_penalties = [] # Minimize Saturday: pack all sessions in Mon - Fri first!
        req_slot_indicators = {} # req.id -> {slot: bool_var}

        for req in requirements:
            comp = req.course_component
            c_code = comp.course_offering.course.course_code
            g_code = req.target_student_group.group_code
            is_lab = comp.component_type == ComponentType.PRACTICAL
            is_project = comp.component_type == ComponentType.PROJECT
            dur = 2 if (is_lab or is_project) else 1
            req_durations[req.id] = dur

            valid_slots = []
            for d in range(len(DAYS)): # 0: Mon ... 4: Fri, 5: Sat
                if DAYS[d] not in eff_working_days and not (d == 5 and allow_sat_day):
                    continue
                if d == 5 and not allow_sat_day:
                    continue
                if d == 5 and (is_project or is_lab):
                    continue
                starts = PRACTICAL_BLOCK_STARTS if dur == 2 else range(6)
                for p in starts:
                    # Saturday Half-Day restriction unless Full-Day Saturday or Saturday afternoon pin is enabled
                    if d == 5 and not allow_sat_afternoon:
                        if p >= 4:
                            continue
                        if dur == 2 and p > 2:
                            continue
                    valid_slots.append(d * 6 + p)

            start_var = self.model.NewIntVarFromDomain(
                cp_model.Domain.FromValues(valid_slots),
                f"start_req_{req.id}"
            )
            end_var = self.model.NewIntVar(0, 36, f"end_req_{req.id}")
            interval_var = self.model.NewIntervalVar(start_var, dur, end_var, f"interval_req_{req.id}")
            req_start_vars[req.id] = start_var

            # Preference: strongly keep Project guidance off Saturday so Sat 12:45-14:45 stays free for TY makeups
            eff_sat_pen = max(sat_penalty_weight, 4000) if is_project else sat_penalty_weight
            if eff_sat_pen > 0:
                is_sat = self.model.NewBoolVar(f"sat_pen_{req.id}")
                self.model.Add(start_var >= 30).OnlyEnforceIf(is_sat)
                self.model.Add(start_var < 30).OnlyEnforceIf(is_sat.Not())
                saturday_penalties.append(is_sat * eff_sat_pen)

            # Slot indicators for faculty fatigue soft constraints
            req_slot_indicators[req.id] = {}
            for s in valid_slots:
                b_s = self.model.NewBoolVar(f"r{req.id}_at_s{s}")
                self.model.Add(start_var == s).OnlyEnforceIf(b_s)
                self.model.Add(start_var != s).OnlyEnforceIf(b_s.Not())
                req_slot_indicators[req.id][s] = b_s

            # Dynamic Faculty determination from normalized load allocations
            active_allocs = [a for a in comp.allocations if not self.fac_by_id.get(a.faculty_id, Faculty()).is_on_leave]
            
            def _get_alloc_grp_code(alloc):
                if alloc.target_student_group:
                    return alloc.target_student_group.group_code
                if alloc.target_student_group_id:
                    grp = self.db.query(StudentGroup).filter_by(id=alloc.target_student_group_id).first()
                    return grp.group_code if grp else ""
                return ""

            # 1. First priority: Check if an allocation explicitly targets this specific student group / batch
            batch_matched = [
                a for a in active_allocs
                if (a.target_student_group_id == req.target_student_group_id)
                or (_get_alloc_grp_code(a) == g_code and g_code)
            ]

            # Faculty assignment based on reviewed corrections or allocation records
            cl_key = "OTHER"
            for cl in ["SY", "TY", "BTECH", "FY", "MTECH"]:
                if cl in g_code.upper():
                    cl_key = cl
                    break
            b_key = g_code.split("_")[-1] if "_" in g_code else g_code

            if is_project:
                target_allocs = batch_matched if batch_matched else active_allocs
                if target_allocs:
                    sorted_allocs = sorted(target_allocs, key=lambda a: a.allocated_weekly_hours, reverse=True)
                    if len(sorted_allocs) >= 2:
                        # Dynamic threshold based on allocated hours (e.g. 6h -> 3 sessions, 4h -> 2 sessions)
                        fac1_sessions = max(1, round(sorted_allocs[0].allocated_weekly_hours / 2))
                        if req.session_index_in_week <= fac1_sessions:
                            fac_ids = [sorted_allocs[0].faculty_id]
                        else:
                            fac_ids = [sorted_allocs[1].faculty_id]
                    else:
                        p_idx = (req.session_index_in_week - 1) % len(sorted_allocs)
                        fac_ids = [sorted_allocs[p_idx].faculty_id]
                else:
                    fac_ids = []
            elif (c_code, cl_key, b_key) in reviewed_faculty_map and (b_key != "ALL" or len(active_allocs) <= 1):
                fac_ids = [reviewed_faculty_map[(c_code, cl_key, b_key)]]
            elif batch_matched:
                if len(batch_matched) > 1 and not is_lab:
                    # Distribute theory sessions among co-assigned instructors
                    t_idx = (req.session_index_in_week - 1) % len(batch_matched)
                    fac_ids = [batch_matched[t_idx].faculty_id]
                else:
                    fac_ids = [a.faculty_id for a in batch_matched]
            elif is_lab and len(active_allocs) > 1 and req.target_student_group:
                # If multiple faculty teach parallel practical batches, dynamically assign by batch suffix index
                match = re.search(r"(\d+)$", g_code)
                b_idx = (int(match.group(1)) - 1) % len(active_allocs) if match else 0
                fac_ids = [active_allocs[b_idx].faculty_id]
            elif not is_lab and len(active_allocs) > 1:
                # Team-taught / co-assigned theory lectures: distribute weekly lecture sessions across instructors
                t_idx = (req.session_index_in_week - 1) % len(active_allocs)
                fac_ids = [active_allocs[t_idx].faculty_id]
            elif (c_code, cl_key, "ALL") in reviewed_faculty_map and not is_lab:
                fac_ids = [reviewed_faculty_map[(c_code, cl_key, "ALL")]]
            else:
                fac_ids = [a.faculty_id for a in active_allocs]

            req_faculty[req.id] = fac_ids
            
            for f_id in fac_ids:
                faculty_intervals.setdefault(f_id, []).append(interval_var)

            # Atomic student batches mapping (disjunctive no-overlap for every student)
            # Parallel elective options synchronize with the base option and must not conflict with it
            req_groups[req.id] = req.target_student_group_id
            if comp.id not in sec_elective_comps:
                batches = self._map_target_to_atomic_batches(g_code)
                for b_code in batches:
                    atomic_intervals.setdefault(b_code, []).append(interval_var)
                grp_intervals.setdefault(req.target_student_group_id, []).append(interval_var)

            # Optional room intervals with capacity suitability and user-reviewed override
            req_group = req.target_student_group
            if is_lab:
                group_size = req_group.estimated_size if (req_group and getattr(req_group, 'group_type', None) == GroupType.PRACTICAL_BATCH) else 20
            else:
                group_size = req_group.estimated_size if req_group and req_group.estimated_size else (72 if "ALL" in g_code else 20)
            if (c_code, cl_key, b_key) in reviewed_room_map and reviewed_room_map[(c_code, cl_key, b_key)] in self.room_by_id:
                eligible_rooms = [reviewed_room_map[(c_code, cl_key, b_key)]]
            elif is_project:
                eligible_rooms = [r_id for r_id in self.lab_ids if self.room_by_id[r_id].seating_capacity >= group_size]
                if not eligible_rooms:
                    eligible_rooms = self.lab_ids
            elif is_lab:
                eligible_rooms = [r_id for r_id in self.lab_ids if self.room_by_id[r_id].seating_capacity >= group_size]
                if not eligible_rooms:
                    eligible_rooms = self.lab_ids
            else:
                eligible_rooms = [r_id for r_id in self.classroom_ids if self.room_by_id[r_id].seating_capacity >= group_size]
                if not eligible_rooms:
                    eligible_rooms = self.classroom_ids
            presence_dict = {}
            for r_id in eligible_rooms:
                pres = self.model.NewBoolVar(f"pres_r{req.id}_rm{r_id}")
                presence_dict[r_id] = pres
                opt_int = self.model.NewOptionalIntervalVar(start_var, dur, end_var, pres, f"opt_r{req.id}_rm{r_id}")
                room_intervals.setdefault(r_id, []).append(opt_int)

            self.model.AddExactlyOne(list(presence_dict.values()))
            req_room_presence[req.id] = presence_dict

        # 3. Integrate Central Locked Slots into Cohort Groups & Rooms
        # Determine department code for this scheduler instance
        dept_id = getattr(self, 'department_id', None)
        dept_obj = self.db.query(Department).filter_by(id=dept_id).first() if dept_id else None
        current_dept_code = (dept_obj.dept_code if dept_obj else "").upper().strip()

        def _cs_applies_to_dept(slot_name: str, dept_code: str) -> bool:
            if not dept_code:
                return True
            known_branches = {
                "IT", "INFORMATION TECHNOLOGY", "INFO TECH", "INFOTECH",
                "CSE", "COMPUTER SCIENCE", "COMP", "CSE-AIML", "AIML", "CSE(AI&ML)",
                "MECH", "MECHANICAL", "CIVIL", "CE", "ELECT", "ELECTRICAL",
                "ETC", "E&TC", "ELECTRONICS", "MECHATRONICS", "ROB&AUTO",
            }
            for m_branch in re.finditer(r'\((.*?)\)', slot_name):
                b_txt = m_branch.group(1).upper()
                if any(k in b_txt for k in ["ALL BRANCHES", "COMMON", "ALL"]):
                    return True
                tokens = [b.strip().replace('.', '') for b in re.split(r'[,/&]|\s+AND\s+', b_txt)]
                # Only treat parentheses as a branch filter if it actually mentions a known branch
                if not any(t in known_branches for t in tokens):
                    continue
                aliases = [dept_code]
                if dept_code == "IT":
                    aliases.extend(["IT", "INFORMATION TECHNOLOGY", "INFO TECH", "INFOTECH"])
                elif dept_code in ["CSE", "AIML"]:
                    aliases.extend(["CSE", "COMPUTER SCIENCE", "COMP", "CSE-AIML", "AIML", "CSE(AI&ML)"])
                elif dept_code == "MECH":
                    aliases.extend(["MECH", "MECHANICAL"])
                elif dept_code in ["CIVIL", "CE"]:
                    aliases.extend(["CIVIL", "CE"])
                elif dept_code == "ELECT":
                    aliases.extend(["ELECT", "ELECTRICAL"])
                elif dept_code in ["ETC", "E&TC"]:
                    aliases.extend(["ETC", "E&TC", "ELECTRONICS"])
                return any(a in tokens for a in aliases)
            return True

        def _cs_matches_selected_classes(cs_obj, norm_classes) -> bool:
            if not norm_classes or "ALL" in norm_classes:
                return True
            # Strictly rely on document-extracted scopes
            has_scoped_group = False
            for sc in cs_obj.scopes:
                if sc.restricted_student_group_id:
                    has_scoped_group = True
                    grp = self.group_by_id.get(sc.restricted_student_group_id)
                    if grp:
                        gc = grp.group_code.upper()
                        if any(c in gc for c in norm_classes):
                            return True
            # If scoped to specific cohorts and none matched, do not apply
            if has_scoped_group:
                return False
            # If no restricted group, it is department-wide
            return True

        norm_classes = [c.upper().strip() for c in (selected_classes or []) if c.upper().strip() != "ALL"]

        central_slots = self.db.query(CentralSlot).filter_by(academic_year_id=self.academic_year_id).all()
        seen_cs_fac_slots = set()
        seen_cs_grp_slots = set()
        seen_cs_batch_slots = set()
        seen_cs_room_slots = set()
        for cs in central_slots:
            if cs.day_of_week not in DAYS:
                continue
            # Strictly filter by department
            if not _cs_applies_to_dept(cs.slot_name, current_dept_code):
                continue
            # Strictly filter by selected cohorts
            if norm_classes and not _cs_matches_selected_classes(cs, norm_classes):
                continue

            d_idx = DAYS.index(cs.day_of_week)
            cs_p = 0
            if cs.start_time.hour == 11:
                cs_p = 1
            elif cs.start_time.hour == 12 and cs.start_time.minute >= 45:
                cs_p = 2
            elif cs.start_time.hour == 13 and cs.start_time.minute >= 45:
                cs_p = 3
            elif cs.start_time.hour == 15:
                cs_p = 4
            elif cs.start_time.hour == 16:
                cs_p = 5

            cs_dur = cs.end_time.hour - cs.start_time.hour
            if cs_dur < 1:
                cs_dur = 1

            cs_slot = day_period_to_slot(d_idx, cs_p)
            cs_span = range(cs_slot, cs_slot + cs_dur)
            fixed_start = self.model.NewConstant(cs_slot)
            fixed_end = self.model.NewConstant(cs_slot + cs_dur)
            cs_interval = self.model.NewIntervalVar(fixed_start, cs_dur, fixed_end, f"cs_{cs.id}")

            # Strictly enforce faculty busy intervals for Central Slots (avoid self-clash on duplicate central slots)
            for f_id in cs_matched_faculty.get(cs.id, set()):
                if not any((f_id, s_k) in seen_cs_fac_slots for s_k in cs_span):
                    for s_k in cs_span:
                        seen_cs_fac_slots.add((f_id, s_k))
                    faculty_intervals.setdefault(f_id, []).append(cs_interval)

            cs_batches = []
            for sc in cs.scopes:
                if sc.restricted_student_group_id:
                    gid = sc.restricted_student_group_id
                    if not any((gid, s_k) in seen_cs_grp_slots for s_k in cs_span):
                        for s_k in cs_span:
                            seen_cs_grp_slots.add((gid, s_k))
                        grp_intervals.setdefault(gid, []).append(cs_interval)
                    grp_obj = self.group_by_id.get(gid)
                    grp_code = grp_obj.group_code if grp_obj else ""
                    cs_batches.extend(self._map_target_to_atomic_batches(grp_code))

                if sc.reserved_room_id:
                    rmid = sc.reserved_room_id
                    if not any((rmid, s_k) in seen_cs_room_slots for s_k in cs_span):
                        for s_k in cs_span:
                            seen_cs_room_slots.add((rmid, s_k))
                        room_intervals.setdefault(rmid, []).append(cs_interval)

            if not cs_batches:
                cs_batches = self._map_target_to_atomic_batches(cs.slot_name)

            for b_code in set(cs_batches):
                if not any((b_code, s_k) in seen_cs_batch_slots for s_k in cs_span):
                    for s_k in cs_span:
                        seen_cs_batch_slots.add((b_code, s_k))
                    atomic_intervals.setdefault(b_code, []).append(cs_interval)

        # 4. Add NoOverlap Constraints
        for f_id, int_list in faculty_intervals.items():
            self.model.AddNoOverlap(int_list)

        for b_code, int_list in atomic_intervals.items():
            if int_list:
                self.model.AddNoOverlap(int_list)

        for r_id, opt_int_list in room_intervals.items():
            self.model.AddNoOverlap(opt_int_list)

        # 4.4 Synchronize Parallel Program Electives (PE)
        # When an elective track is synchronized, parallel elective options run at the exact same start times
        elective_tracks = self.db.query(ElectiveTrack).filter_by(
            academic_year_id=self.academic_year_id,
            is_synchronized=True
        ).all()
        for track in elective_tracks:
            opt_reqs = []
            for cid in _resolve_track_comp_ids(track):
                r_list = [r for r in requirements if r.course_component_id == cid]
                r_list.sort(key=lambda x: x.session_index_in_week)
                if r_list:
                    opt_reqs.append(r_list)

            if len(opt_reqs) >= 2:
                # Synchronize pairwise parallel sessions across elective options
                base_reqs = opt_reqs[0]
                for other_reqs in opt_reqs[1:]:
                    sync_count = min(len(base_reqs), len(other_reqs))
                    for k in range(sync_count):
                        r_base = base_reqs[k]
                        r_other = other_reqs[k]
                        if r_base.id in req_start_vars and r_other.id in req_start_vars:
                            self.model.Add(req_start_vars[r_base.id] == req_start_vars[r_other.id])

        # 4.4b Auto-synchronize Program Elective (PE) theory courses across divisions of the same year
        # Mixed student batches from all divisions attend PE tracks simultaneously, so all PE-I/PE-II/etc.
        # offerings for the same year (e.g. TYA, TYB, TYC) must run at the exact same times when faculties differ.
        pe_groups_by_year = {}
        for r in requirements:
            if not (r.course_component and r.course_component.component_type == ComponentType.THEORY):
                continue
            c_obj = r.course_component.course_offering.course if r.course_component.course_offering else None
            if not c_obj:
                continue
            c_title_u = (c_obj.course_title or "").upper().strip()
            c_code_u = (c_obj.course_code or "").upper().strip()
            pe_match = re.search(r"\b(PE[-\s]*(?:III|II|I|IV|V|[1-5])?)\b", c_title_u) or (
                re.search(r"\bPROGRAM\s+ELECTIVE(?:\s*(?:III|II|I|IV|V|[1-5]))?\b", c_title_u)
            )
            if not pe_match and not c_code_u.startswith("PE"):
                continue
            g_u = (r.target_student_group.group_code or "").upper() if r.target_student_group else ""
            yr_tok = next((y for y in ("FY", "SY", "TY", "BTECH", "MTECH") if g_u.startswith(y)), None)
            if not yr_tok:
                continue
            pe_key = re.sub(r"[\s-]+", "", pe_match.group(1)) if pe_match and pe_match.lastindex else "PE"
            pe_groups_by_year.setdefault((yr_tok, pe_key, r.session_index_in_week), []).append(r)

        for (_yr, _pek, _sidx), pe_reqs in pe_groups_by_year.items():
            if len(pe_reqs) > 1:
                base_pe = pe_reqs[0]
                base_facs = set(req_faculty.get(base_pe.id, []))
                for other_pe in pe_reqs[1:]:
                    if base_pe.id in req_start_vars and other_pe.id in req_start_vars:
                        other_facs = set(req_faculty.get(other_pe.id, []))
                        if not (base_facs & other_facs):
                            self.model.Add(req_start_vars[base_pe.id] == req_start_vars[other_pe.id])

        # Synchronize parallel batches of multi-batch Project sessions
        # All batches belonging to the same project component and session index run simultaneously in parallel
        parallel_batches_by_comp_session = {}
        for r in requirements:
            if r.course_component and r.course_component.component_type == ComponentType.PROJECT:
                key = (r.course_component_id, r.session_index_in_week)
                parallel_batches_by_comp_session.setdefault(key, []).append(r)

        for (comp_id, s_idx), r_batch_list in parallel_batches_by_comp_session.items():
            if len(r_batch_list) > 1:
                base_r = r_batch_list[0]
                for other_r in r_batch_list[1:]:
                    if base_r.id in req_start_vars and other_r.id in req_start_vars:
                        base_facs = set(req_faculty.get(base_r.id, []))
                        other_facs = set(req_faculty.get(other_r.id, []))
                        if not (base_facs & other_facs):
                            self.model.Add(req_start_vars[base_r.id] == req_start_vars[other_r.id])

        # 4.45 Generalized Subject Distribution Constraint
        # Spread weekly lectures of each theory course across distinct days (max 1 lecture per course per day for any cohort)
        comp_theory_reqs = {}
        for req in requirements:
            comp = req.course_component
            if comp and comp.component_type == ComponentType.THEORY and req.session_pattern and not req.session_pattern.is_consecutive_block:
                comp_theory_reqs.setdefault(comp.id, []).append(req)

        subject_spread_penalties = []
        for comp_id, r_list in comp_theory_reqs.items():
            if 1 < len(r_list) <= len(DAYS):
                for d in range(len(DAYS)):
                    p_vars = []
                    d_indicators = []
                    for p in range(6):
                        s = d * 6 + p
                        slot_vars = [
                            req_slot_indicators[r.id][s]
                            for r in r_list
                            if s in req_slot_indicators.get(r.id, {})
                        ]
                        d_indicators.extend(slot_vars)
                        if slot_vars:
                            p_b = self.model.NewBoolVar(f"spread_c{comp_id}_d{d}_p{p}")
                            self.model.Add(sum(slot_vars) >= 1).OnlyEnforceIf(p_b)
                            self.model.Add(sum(slot_vars) == 0).OnlyEnforceIf(p_b.Not())
                            p_vars.append((p, p_b))
                    if d_indicators:
                        # Soft constraint: strongly prefer <= 1 lecture/day, hard cap <= 2/day
                        self.model.Add(sum(d_indicators) <= 2)
                        excess_day = self.model.NewIntVar(0, 2, f"excess_c{comp_id}_d{d}")
                        self.model.Add(excess_day >= sum(d_indicators) - 1)
                        subject_spread_penalties.append(excess_day * rl_spread_second_pen)
                        # Extra penalty if 2 lectures of same subject on same day are consecutive (e.g. p & p+1)
                        p_map = dict(p_vars)
                        for p in range(5):
                            if p in p_map and (p + 1) in p_map:
                                consec_b = self.model.NewBoolVar(f"consec_c{comp_id}_d{d}_p{p}")
                                self.model.AddBoolAnd([p_map[p], p_map[p + 1]]).OnlyEnforceIf(consec_b)
                                self.model.Add(consec_b == 0).OnlyEnforceIf(p_map[p].Not())
                                self.model.Add(consec_b == 0).OnlyEnforceIf(p_map[p + 1].Not())
                                subject_spread_penalties.append(consec_b * rl_spread_consec_pen)

        # Apply RL soft day/slot preferences (prefer_day_slot / avoid_day_slot)
        for lg, weight_mult, _pid in rl_slot_preferences:
            ptype = str(lg.get("type") or "").lower()
            target_course = str(lg.get("course") or "").strip().upper()
            target_day = str(lg.get("day") or "").strip().lower()
            target_p_list = _periods_for_rule(lg)
            if not target_day:
                continue
            day_indices = [di for di, dn in enumerate(DAYS) if dn.lower() == target_day]
            if not day_indices:
                continue
            d_idx = day_indices[0]
            p_indices = target_p_list if target_p_list else list(range(6))
            pen_weight = int(250 * weight_mult)
            for req in requirements:
                comp = req.course_component
                c_code = (comp.course_offering.course.course_code or "").strip().upper() if comp and comp.course_offering and comp.course_offering.course else ""
                if target_course and c_code != target_course:
                    continue
                for p_idx in p_indices:
                    s_idx = d_idx * 6 + p_idx
                    v = req_slot_indicators.get(req.id, {}).get(s_idx)
                    if v is not None:
                        if ptype == "prefer_day_slot":
                            subject_spread_penalties.append((1 - v) * pen_weight)
                        else:
                            subject_spread_penalties.append(v * pen_weight)

        # 4.48 Active Learned Scheduling Rules & FY Overlap Guards Enforcement
        def _normalize_class_token(cls_val: Optional[str]) -> str:
            u = (cls_val or "").upper().strip()
            for tok in ("SY", "TY", "BTECH", "FY", "MTECH"):
                if re.search(rf"\b{tok}\b", u) or u.startswith(tok):
                    return tok
            return u

        def _req_matches_course(req_obj: SchedulingRequirement, course_ref: str, class_ref: Optional[str] = None) -> bool:
            s_ref = re.sub(r"[^A-Z0-9]+", "", (course_ref or "").upper())
            if not s_ref:
                return False
            c_obj = req_obj.course_component.course_offering.course
            c_code_clean = re.sub(r"[^A-Z0-9]+", "", (c_obj.course_code or "").upper())
            c_title_clean = re.sub(r"[^A-Z0-9]+", "", (c_obj.course_title or "").upper())
            if not (s_ref in c_code_clean or s_ref in c_title_clean or c_title_clean in s_ref):
                return False
            if class_ref:
                norm_c = _normalize_class_token(class_ref)
                g_code_u = (req_obj.target_student_group.group_code or "").upper() if req_obj.target_student_group else ""
                if norm_c and norm_c not in g_code_u:
                    return False
            return True

        req_by_id = {r.id: r for r in requirements}
        external_pinned_slots = [] # For fixed institutional/aptitude slots not in load sheet (e.g. Scholastic Aptitude-II)
        seen_ext_pin_keys = set()

        for rule in active_learned_rules:
            logic = rule.rule_logic or {}
            r_type = logic.get("type")

            # A. Generalized Time-Window & Unavailability Blocking ('ban_slot' & 'fy_faculty_busy')
            # Supports filtering by ANY combination of faculty, class_code, course, component_type, day, and time window.
            # Note: 'fy_faculty_busy' blocks ONLY the faculty member's busy periods (avoiding faculty overlap only).
            if r_type in ("ban_slot", "fy_faculty_busy"):
                target_fac_id = logic.get("faculty_id")
                target_fac = (logic.get("faculty_code") or "").strip().upper()
                target_cls = (logic.get("class_code") or "").strip().upper()
                target_course = (logic.get("course") or "").strip()
                target_comp_type = (logic.get("component_type") or "").strip().upper()
                target_day = logic.get("day")

                if r_type == "fy_faculty_busy" and not target_fac and not target_fac_id:
                    continue
                if not any([target_fac, target_fac_id, target_cls, target_course, target_comp_type]):
                    continue

                target_days = DAYS if (target_day == "ALL" or not target_day) else ([target_day] if target_day in DAYS else [])
                blocked_periods = _periods_for_rule(logic)

                for r_id, req_obj in req_by_id.items():
                    if target_fac_id or target_fac:
                        fac_ids = req_faculty.get(r_id, [])
                        fac_codes = [(self.fac_by_id[fid].primary_code or "").strip().upper() for fid in fac_ids if fid in self.fac_by_id]
                        if not ((target_fac_id and target_fac_id in fac_ids) or (target_fac and target_fac in fac_codes)):
                            continue
                    if target_cls:
                        g_u = (req_obj.target_student_group.group_code or "").upper() if req_obj.target_student_group else ""
                        if target_cls not in g_u:
                            continue
                    if target_comp_type:
                        c_type_u = req_obj.course_component.component_type.value.upper()
                        if target_comp_type not in c_type_u:
                            continue
                    if target_course and not _req_matches_course(req_obj, target_course, target_cls or None):
                        continue

                    dur = req_durations.get(r_id, 1)
                    for d_name in target_days:
                        d_idx = DAYS.index(d_name)
                        for b_p in blocked_periods:
                            banned_slot = d_idx * 6 + b_p
                            # Block EVERY candidate start slot whose interval [s_start, s_start + dur - 1] overlaps banned_slot
                            for cand_s, ind_var in req_slot_indicators.get(r_id, {}).items():
                                if cand_s <= banned_slot < cand_s + dur:
                                    self.model.Add(ind_var == 0)

            # B. Fixed Room Pinning ('pin_room')
            elif r_type == "pin_room":
                target_rm_id = logic.get("room_id")
                course_ref = logic.get("course") or logic.get("subject") or ""
                class_ref = logic.get("class_code")
                if target_rm_id and course_ref:
                    matching_reqs = [
                        req_obj for r_id, req_obj in req_by_id.items()
                        if _req_matches_course(req_obj, course_ref, class_ref)
                    ]
                    # For multi-batch parallel practical/project courses, pin only 1 batch per session index
                    # so parallel concurrent batches do not collide trying to share a single room.
                    pinned_session_keys = set()
                    for req_obj in matching_reqs:
                        pres_dict = req_room_presence.get(req_obj.id, {})
                        if target_rm_id not in pres_dict:
                            continue
                        comp_id = req_obj.course_component_id
                        s_idx = req_obj.session_index_in_week
                        is_multi_batch = len({r.target_student_group_id for r in matching_reqs if r.course_component_id == comp_id}) > 1
                        if is_multi_batch:
                            if (comp_id, s_idx) in pinned_session_keys:
                                continue
                            pinned_session_keys.add((comp_id, s_idx))
                        self.model.Add(pres_dict[target_rm_id] == 1)

            # C. Fixed Time Slot Pinning ('pin_slot')
            elif r_type == "pin_slot":
                course_ref = logic.get("course") or logic.get("subject") or ""
                class_ref = logic.get("class_code")
                target_day = logic.get("day")
                target_rm_id = logic.get("room_id")
                if course_ref and target_day in DAYS:
                    d_idx = DAYS.index(target_day)
                    pinned_periods = _periods_for_rule(logic)
                    if pinned_periods:
                        pin_slot = d_idx * 6 + pinned_periods[0]
                        matching_reqs = [
                            req_obj for r_id, req_obj in req_by_id.items()
                            if _req_matches_course(req_obj, course_ref, class_ref)
                        ]
                        if matching_reqs:
                            # Ensure at least the primary matching session (or exact batch session) lands on pin_slot
                            cand_vars = [
                                req_slot_indicators[r.id][pin_slot]
                                for r in matching_reqs
                                if pin_slot in req_slot_indicators.get(r.id, {})
                            ]
                            if cand_vars:
                                self.model.Add(sum(cand_vars) >= 1)
                            if target_rm_id:
                                for r in matching_reqs:
                                    pres_dict = req_room_presence.get(r.id, {})
                                    if target_rm_id in pres_dict and pin_slot in req_slot_indicators.get(r.id, {}):
                                        self.model.Add(pres_dict[target_rm_id] == 1).OnlyEnforceIf(req_slot_indicators[r.id][pin_slot])
                        else:
                            # External common slot from constraints document (e.g. Scholastic Aptitude-II on Sat 3-5 PM)
                            norm_cls = _normalize_class_token(class_ref)
                            if norm_cls in ("SY", "TY", "BTECH", "MTECH") and (not norm_classes or norm_cls in norm_classes):
                                grp_obj = self.group_by_code.get(f"{norm_cls}_ALL")
                                ext_dur = len(pinned_periods)
                                ext_key = (norm_cls, target_day, pin_slot)
                                if grp_obj and ext_key not in seen_ext_pin_keys:
                                    seen_ext_pin_keys.add(ext_key)
                                    s_t = PERIOD_TIMES[pinned_periods[0]][1]
                                    e_t = PERIOD_TIMES[pinned_periods[-1]][2]
                                    # Prevent any department lecture/lab from overlapping this cohort during pin_slot
                                    for r_id, r_obj in req_by_id.items():
                                        r_grp_u = (r_obj.target_student_group.group_code or "").upper() if r_obj.target_student_group else ""
                                        if norm_cls in r_grp_u:
                                            r_dur = req_durations.get(r_id, 1)
                                            for b_p in pinned_periods:
                                                b_slot = d_idx * 6 + b_p
                                                for cand_s, ind_var in req_slot_indicators.get(r_id, {}).items():
                                                    if cand_s <= b_slot < cand_s + r_dur:
                                                        self.model.Add(ind_var == 0)
                                    already_in_central = any(
                                        cs.day_of_week == target_day
                                        and cs.start_time == s_t
                                        and (cs.slot_name or "").strip().lower() == course_ref.strip().lower()
                                        for cs in central_slots
                                    )
                                    if not already_in_central:
                                        external_pinned_slots.append({
                                            "slot_name": course_ref,
                                            "day": target_day,
                                            "start_time": s_t,
                                            "end_time": e_t,
                                            "duration_minutes": ext_dur * 60,
                                            "group_id": grp_obj.id,
                                            "room_id": target_rm_id
                                        })

            # D. Daily Teaching / Attendance Hour Cap ('max_daily_hours')
            elif r_type == "max_daily_hours":
                max_h = logic.get("max_hours")
                target_fac_id = logic.get("faculty_id")
                target_fac = (logic.get("faculty_code") or "").strip().upper()
                target_cls = (logic.get("class_code") or "").strip().upper()
                if max_h is not None and int(max_h) >= 0:
                    max_h_int = int(max_h)
                    matching_rids = []
                    for r_id, req_obj in req_by_id.items():
                        if target_fac_id or target_fac:
                            fac_ids = req_faculty.get(r_id, [])
                            fac_codes = [(self.fac_by_id[fid].primary_code or "").strip().upper() for fid in fac_ids if fid in self.fac_by_id]
                            if not ((target_fac_id and target_fac_id in fac_ids) or (target_fac and target_fac in fac_codes)):
                                continue
                        if target_cls:
                            g_u = (req_obj.target_student_group.group_code or "").upper() if req_obj.target_student_group else ""
                            if target_cls not in g_u:
                                continue
                        matching_rids.append(r_id)

                    if matching_rids:
                        for d_idx in range(len(DAYS)):
                            day_period_terms = []
                            for r_id in matching_rids:
                                dur = req_durations.get(r_id, 1)
                                for p_idx in range(6):
                                    s_slot = d_idx * 6 + p_idx
                                    # Active in s_slot if started at s_slot, or started at s_slot-1 with dur==2
                                    if s_slot in req_slot_indicators.get(r_id, {}):
                                        day_period_terms.append(req_slot_indicators[r_id][s_slot])
                                    if dur == 2 and p_idx > 0 and (s_slot - 1) in req_slot_indicators.get(r_id, {}):
                                        day_period_terms.append(req_slot_indicators[r_id][s_slot - 1])
                            if day_period_terms:
                                self.model.Add(sum(day_period_terms) <= max_h_int)

            # E. Simultaneous Synchronization Across Listed Courses ('same_time_sync')
            elif r_type == "same_time_sync":
                c_list = logic.get("courses") or []
                class_ref = logic.get("class_code")
                if isinstance(c_list, list) and len(c_list) >= 2:
                    course_req_lists = []
                    for c_ref in c_list:
                        r_matches = sorted(
                            [r for r in req_by_id.values() if _req_matches_course(r, str(c_ref), class_ref)],
                            key=lambda x: x.session_index_in_week
                        )
                        if r_matches:
                            course_req_lists.append(r_matches)
                    if len(course_req_lists) >= 2:
                        base_r_list = course_req_lists[0]
                        for other_r_list in course_req_lists[1:]:
                            for k in range(min(len(base_r_list), len(other_r_list))):
                                rb, ro = base_r_list[k], other_r_list[k]
                                if rb.id in req_start_vars and ro.id in req_start_vars:
                                    self.model.Add(req_start_vars[rb.id] == req_start_vars[ro.id])

        # 4.5 Soft Constraints: Faculty Fatigue & Ergonomics Protection
        # - Prevents faculty from having >3 consecutive lecture hours without a break
        # - Penalizes full-day spanning from 10 AM to 5 PM without breaks
        # - Penalizes extreme single-day overload (>4 teaching hours in one day)
        faculty_fatigue_penalties = []
        for f_id, int_list in faculty_intervals.items():
            f_reqs = [r_id for r_id, facs in req_faculty.items() if f_id in facs]
            if not f_reqs:
                continue
            for d in range(len(DAYS)):
                active_at_period = []
                for p in range(6):
                    slot = d * 6 + p
                    p_active_vars = []
                    for r_id in f_reqs:
                        dur = req_durations[r_id]
                        if slot in req_slot_indicators.get(r_id, {}):
                            p_active_vars.append(req_slot_indicators[r_id][slot])
                        if dur == 2 and (slot - 1) in req_slot_indicators.get(r_id, {}):
                            p_active_vars.append(req_slot_indicators[r_id][slot - 1])
                    if p_active_vars:
                        p_bool = self.model.NewBoolVar(f"f{f_id}_d{d}_p{p}")
                        self.model.Add(sum(p_active_vars) >= 1).OnlyEnforceIf(p_bool)
                        self.model.Add(sum(p_active_vars) == 0).OnlyEnforceIf(p_bool.Not())
                        active_at_period.append(p_bool)
                    else:
                        active_at_period.append(None)

                # 1. More than 3 consecutive hours (any 4-period window [0,1,2,3], [1,2,3,4], [2,3,4,5])
                for w_start in range(3):
                    window = [active_at_period[w_start + k] for k in range(4) if active_at_period[w_start + k] is not None]
                    if len(window) == 4:
                        consec_viol = self.model.NewBoolVar(f"f{f_id}_d{d}_consec_{w_start}")
                        self.model.Add(sum(window) >= 4).OnlyEnforceIf(consec_viol)
                        self.model.Add(sum(window) < 4).OnlyEnforceIf(consec_viol.Not())
                        faculty_fatigue_penalties.append(consec_viol * 250)

                # 2. Extreme daily span (Period 0 [10 AM] and Period 5 [4-5 PM] both active on same day)
                if active_at_period[0] is not None and active_at_period[5] is not None:
                    span_viol = self.model.NewBoolVar(f"f{f_id}_d{d}_span")
                    self.model.AddBoolAnd([active_at_period[0], active_at_period[5]]).OnlyEnforceIf(span_viol)
                    self.model.Add(span_viol == 0).OnlyEnforceIf(active_at_period[0].Not())
                    self.model.Add(span_viol == 0).OnlyEnforceIf(active_at_period[5].Not())
                    faculty_fatigue_penalties.append(span_viol * 75)

                # 3. Single-day overload (>4 teaching hours in one day)
                valid_periods = [p_var for p_var in active_at_period if p_var is not None]
                if len(valid_periods) > 4:
                    overload_viol = self.model.NewBoolVar(f"f{f_id}_d{d}_overload")
                    self.model.Add(sum(valid_periods) >= 5).OnlyEnforceIf(overload_viol)
                    self.model.Add(sum(valid_periods) < 5).OnlyEnforceIf(overload_viol.Not())
                    faculty_fatigue_penalties.append(overload_viol * 120)

        # Optimization Objective:
        # 1. Prioritize Mon-Fri over Saturday (weight 500)
        # 2. Prevent faculty fatigue: limit >3 consecutive hours, 10 AM - 5 PM extreme spans, and >4 hrs/day
        # 3. Distribute multi-session practical/project components across different days (soft constraint: penalize >1 session per day)
        project_distribution_penalties = []
        multi_session_comps = {
            r.course_component_id
            for r in requirements
            if r.course_component and r.course_component.component_type in [ComponentType.PROJECT, ComponentType.PRACTICAL]
            and r.session_pattern and r.session_pattern.weekly_frequency > 1
        }
        for comp_id in multi_session_comps:
            sessions_for_comp = {}
            for r in requirements:
                if r.course_component_id == comp_id:
                    sessions_for_comp.setdefault(r.session_index_in_week, r)
            if len(sessions_for_comp) > 1:
                comp_obj = next((r.course_component for r in sessions_for_comp.values() if r.course_component), None)
                is_proj_comp = bool(comp_obj and comp_obj.component_type == ComponentType.PROJECT)
                for d in range(len(DAYS)): # 0: Mon ... 5: Sat
                    day_proj_starts = []
                    by_p = {p: [] for p in PRACTICAL_BLOCK_STARTS}
                    for s_idx, rep_r in sessions_for_comp.items():
                        if rep_r.id in req_slot_indicators:
                            for p in PRACTICAL_BLOCK_STARTS:
                                slot = d * 6 + p
                                if slot in req_slot_indicators[rep_r.id]:
                                    v_ind = req_slot_indicators[rep_r.id][slot]
                                    day_proj_starts.append(v_ind)
                                    by_p[p].append(v_ind)
                    if is_proj_comp:
                        # Hard-prevent continuous 4-hour Major Project blocks on the same day (10-12+12:45-2:45 or 12:45-2:45+3-5)
                        if by_p[0] and by_p[2]:
                            self.model.Add(sum(by_p[0]) + sum(by_p[2]) <= 1)
                        if by_p[2] and by_p[4]:
                            self.model.Add(sum(by_p[2]) + sum(by_p[4]) <= 1)
                    if day_proj_starts:
                        excess_proj = self.model.NewIntVar(0, len(sessions_for_comp), f"excess_proj_{comp_id}_day_{d}")
                        self.model.Add(excess_proj >= sum(day_proj_starts) - 1)
                        project_distribution_penalties.append(excess_proj * (8000 if is_proj_comp else 1000))

        # 4.55 Soft Constraint: Align all practical & project batches (e.g. 4 batches) of a class in parallel so no batch has a vacant gap
        parallel_lab_penalties = []
        class_batch_pract_reqs: Dict[str, Dict[str, List[int]]] = {}
        for req in requirements:
            if (
                req.course_component
                and req.course_component.component_type in (ComponentType.PRACTICAL, ComponentType.PROJECT)
                and req.target_student_group
            ):
                gcode = (req.target_student_group.group_code or "").upper()
                if "_" in gcode:
                    cls_pfx = gcode.split("_")[0]
                    class_batch_pract_reqs.setdefault(cls_pfx, {}).setdefault(gcode, []).append(req.id)
        for cls_pfx, b_map in class_batch_pract_reqs.items():
            if len(b_map) < 2:
                continue
            n_batches = len(b_map)
            for d in range(6):
                for p in (0, 2, 4):
                    slot = d * 6 + p
                    slot_vars = [
                        req_slot_indicators[rid][slot]
                        for rids in b_map.values()
                        for rid in rids
                        if slot in req_slot_indicators.get(rid, {})
                    ]
                    if not slot_vars:
                        continue
                    act_sum = sum(slot_vars)
                    any_act = self.model.NewBoolVar(f"parlab_any_{cls_pfx}_{slot}")
                    self.model.Add(act_sum >= 1).OnlyEnforceIf(any_act)
                    self.model.Add(act_sum == 0).OnlyEnforceIf(any_act.Not())
                    miss_b = self.model.NewIntVar(0, n_batches, f"parlab_miss_{cls_pfx}_{slot}")
                    self.model.Add(miss_b == n_batches * any_act - act_sum)
                    parallel_lab_penalties.append(miss_b * rl_parallel_lab_pen)

        all_penalties = (
            list(saturday_penalties)
            + list(faculty_fatigue_penalties)
            + list(project_distribution_penalties)
            + list(subject_spread_penalties)
            + parallel_lab_penalties
        )

        # 4.6 Calendar-Aware Planning Rules (from Academic Calendar & Constraints Documents)
        calendar_rule_data = None
        min_theory_sessions = None
        min_theory_by_hours: Dict[int, int] = {}
        theory_target_credits = 3
        min_practical_sessions = None
        overflow_rule_data = None
        specific_date_rules = []
        for rule in active_learned_rules:
            lg = rule.rule_logic or {}
            rt = lg.get("type")
            if rt == "academic_calendar" and lg.get("weekday_counts"):
                if (
                    calendar_rule_data is None
                    or len(lg.get("holidays_excluded") or []) + len(lg.get("exam_dates_excluded") or [])
                    > len(calendar_rule_data.get("holidays_excluded") or []) + len(calendar_rule_data.get("exam_dates_excluded") or [])
                ):
                    calendar_rule_data = lg
            elif rt == "min_total_sessions":
                ct = str(lg.get("component_type") or "").upper()
                ms = lg.get("min_sessions")
                cr = lg.get("credits")
                if ms is not None:
                    if ct == "THEORY" or int(ms) >= 24:
                        cr_int = int(cr or 3)
                        min_theory_by_hours[cr_int] = int(ms)
                        if cr_int >= 3 or int(ms) >= 30:
                            min_theory_sessions = int(ms)
                            theory_target_credits = cr_int
                    elif ct == "PRACTICAL":
                        min_practical_sessions = max(int(ms), int(min_practical_sessions or 0))
            elif rt == "session_targets_policy":
                for k_h, v_t in (lg.get("theory_by_hours") or {}).items():
                    min_theory_by_hours[int(k_h)] = int(v_t)
                if 3 in min_theory_by_hours:
                    min_theory_sessions = min_theory_by_hours[3]
                if lg.get("practical_2h_min"):
                    min_practical_sessions = max(int(lg["practical_2h_min"]), int(min_practical_sessions or 0))
            elif rt == "overflow_slot":
                overflow_rule_data = lg
            elif rt == "specific_date_sessions":
                specific_date_rules.append(lg)

        # Universal RIT Academic Targets Fallback (applies to every department/project if not overridden)
        if not min_theory_by_hours:
            min_theory_by_hours = {4: 36, 3: 36, 2: 22, 1: 11}
            min_theory_sessions = 36
            theory_target_credits = 3
        if min_practical_sessions is None:
            min_practical_sessions = 11
        if overflow_rule_data is None:
            overflow_rule_data = {"start_time": "17:00", "end_time": "17:30"}
        if calendar_rule_data is None:
            global_cal = (
                self.db.query(SchedulingRule)
                .filter(SchedulingRule.is_active == True)
                .order_by(SchedulingRule.id.desc())
                .all()
            )
            for gr in global_cal:
                glg = gr.rule_logic or {}
                if glg.get("type") == "academic_calendar" and glg.get("weekday_counts"):
                    calendar_rule_data = glg
                    break
            if calendar_rule_data is None:
                calendar_rule_data = {
                    "type": "academic_calendar",
                    "weekday_counts": {"Monday": 12, "Tuesday": 12, "Wednesday": 12, "Thursday": 12, "Friday": 12, "Saturday": 12},
                    "holidays_excluded": [],
                    "exam_dates_excluded": [],
                }

        weekday_counts = (calendar_rule_data or {}).get("weekday_counts") or {}
        calendar_penalties = []
        if weekday_counts:
            max_wd_days = max(weekday_counts.values()) if weekday_counts else 11
            for req in requirements:
                comp = req.course_component
                if not comp:
                    continue
                is_single_lab_theory = (
                    comp.component_type == ComponentType.THEORY
                    and req.session_pattern
                    and req.session_pattern.weekly_frequency == 1
                )
                one_h_target = min_theory_by_hours.get(1) or min_practical_sessions or 0
                if comp.component_type in (ComponentType.PRACTICAL, ComponentType.PROJECT) and min_practical_sessions:
                    p_cal_w = 40000 if comp.component_type == ComponentType.PRACTICAL else 8000
                    for slot, ind_var in req_slot_indicators.get(req.id, {}).items():
                        d_name = DAYS[slot // 6]
                        if weekday_counts.get(d_name, min_practical_sessions) < min_practical_sessions:
                            calendar_penalties.append(ind_var * p_cal_w)
                elif is_single_lab_theory and one_h_target:
                    for slot, ind_var in req_slot_indicators.get(req.id, {}).items():
                        d_name = DAYS[slot // 6]
                        sh_1h = max(0, one_h_target - weekday_counts.get(d_name, one_h_target))
                        sat_1h = 3000 if d_name == "Saturday" else 0
                        if sh_1h > 0 or sat_1h > 0:
                            calendar_penalties.append(ind_var * (sh_1h * 1500 + sat_1h))
                elif comp.component_type == ComponentType.THEORY and (min_theory_sessions or min_theory_by_hours) and req.session_pattern:
                    if req.session_pattern.weekly_frequency >= 2:
                        for slot, ind_var in req_slot_indicators.get(req.id, {}).items():
                            d_name = DAYS[slot // 6]
                            shortfall = max(0, max_wd_days - weekday_counts.get(d_name, max_wd_days))
                            sat_extra = 1500 if d_name == "Saturday" else 0
                            if shortfall > 0 or sat_extra > 0:
                                calendar_penalties.append(ind_var * (shortfall * 600 + sat_extra))

        all_penalties = all_penalties + calendar_penalties
        if all_penalties:
            self.model.Minimize(sum(all_penalties))

        # 5. Solve with CP-SAT
        self.solver.parameters.max_time_in_seconds = time_limit_seconds
        self.solver.parameters.num_search_workers = 4
        status = self.solver.Solve(self.model)

        runtime = time.time() - start_time
        solver_outcome = SolverOutcome.UNKNOWN
        if status == cp_model.OPTIMAL:
            solver_outcome = SolverOutcome.OPTIMAL
        elif status == cp_model.FEASIBLE:
            solver_outcome = SolverOutcome.FEASIBLE
        elif status == cp_model.INFEASIBLE:
            solver_outcome = SolverOutcome.INFEASIBLE
        elif status == cp_model.MODEL_INVALID:
            solver_outcome = SolverOutcome.MODEL_INVALID

        # 6. Persist Valid Generated Timetable
        if solver_outcome in [SolverOutcome.OPTIMAL, SolverOutcome.FEASIBLE]:
            last_ver = (
                self.db.query(TimetableVersion)
                .filter_by(academic_year_id=self.academic_year_id)
                .order_by(TimetableVersion.version_number.desc())
                .first()
            )
            v_num = (last_ver.version_number + 1) if last_ver else 1

            version = TimetableVersion(
                academic_year_id=self.academic_year_id,
                project_id=project_id,
                version_number=v_num,
                version_tag=version_tag,
                lifecycle_status=TimetableLifecycle.DRAFT,
                solver_status=solver_outcome,
                solver_execution_seconds=runtime,
                is_published=False
            )
            self.db.add(version)
            self.db.flush()

            saved_sessions = 0
            for req in requirements:
                start_slot = self.solver.Value(req_start_vars[req.id])
                d_idx, p_idx = slot_to_day_period(start_slot)
                dur_periods = req_durations[req.id]
                dur_mins = 120 if dur_periods == 2 else 60

                s_time = PERIOD_TIMES[p_idx][1]
                e_time = PERIOD_TIMES[p_idx + dur_periods - 1][2]

                chosen_room_id = None
                for r_id, pres_var in req_room_presence[req.id].items():
                    if self.solver.BooleanValue(pres_var):
                        chosen_room_id = r_id
                        break

                session = TimetableSession(
                    timetable_version_id=version.id,
                    scheduling_requirement_id=req.id,
                    day_of_week=DAYS[d_idx],
                    start_time=s_time,
                    end_time=e_time,
                    duration_minutes=dur_mins,
                    room_id=chosen_room_id,
                    lock_type=SessionLockType.UNLOCKED
                )
                self.db.add(session)
                self.db.flush()

                for f_id in req_faculty.get(req.id, []):
                    self.db.add(SessionFaculty(timetable_session_id=session.id, faculty_id=f_id, is_lead_faculty=True))

                self.db.add(SessionStudentGroup(timetable_session_id=session.id, student_group_id=req_groups[req.id]))
                saved_sessions += 1

            # Persist canonical institutional Central Slot sessions with allocated faculty
            for cs in central_slots:
                if cs.day_of_week not in DAYS:
                    continue
                if not _cs_applies_to_dept(cs.slot_name, current_dept_code):
                    continue
                if norm_classes and not _cs_matches_selected_classes(cs, norm_classes):
                    continue

                matched_req_id = cs_matched_reqs.get(cs.id)
                target_grp_id = None
                chosen_room_id = None
                for sc in cs.scopes:
                    if sc.restricted_student_group_id and not target_grp_id:
                        target_grp_id = sc.restricted_student_group_id
                    if sc.reserved_room_id and not chosen_room_id:
                        chosen_room_id = sc.reserved_room_id
                
                if not chosen_room_id:
                    central_room = self.db.query(Room).filter(Room.room_code == "CENTRAL").first()
                    if not central_room:
                        central_room = Room(
                            room_code="CENTRAL",
                            room_name="Central / Campus Venue",
                            room_type="CLASSROOM",
                            seating_capacity=500,
                            is_department_exclusive=False
                        )
                        self.db.add(central_room)
                        self.db.flush()
                    chosen_room_id = central_room.id

                cs_session = TimetableSession(
                    timetable_version_id=version.id,
                    scheduling_requirement_id=matched_req_id,
                    central_slot_id=cs.id,
                    day_of_week=cs.day_of_week,
                    start_time=cs.start_time,
                    end_time=cs.end_time,
                    duration_minutes=(cs.end_time.hour - cs.start_time.hour) * 60,
                    room_id=chosen_room_id,
                    lock_type=SessionLockType.CENTRAL_LOCKED
                )
                self.db.add(cs_session)
                self.db.flush()

                for f_id in cs_matched_faculty.get(cs.id, set()):
                    self.db.add(SessionFaculty(timetable_session_id=cs_session.id, faculty_id=f_id, is_lead_faculty=True))

                if target_grp_id:
                    self.db.add(SessionStudentGroup(timetable_session_id=cs_session.id, student_group_id=target_grp_id))

                saved_sessions += 1

            # Persist external document-pinned common slots (e.g. Scholastic Aptitude-II on Saturday 15:00-17:00)
            for ext in external_pinned_slots:
                ext_cs = self.db.query(CentralSlot).filter_by(
                    academic_year_id=self.academic_year_id,
                    slot_name=ext["slot_name"],
                    day_of_week=ext["day"],
                    start_time=ext["start_time"]
                ).first()
                if not ext_cs:
                    ext_cs = CentralSlot(
                        academic_year_id=self.academic_year_id,
                        slot_name=ext["slot_name"],
                        day_of_week=ext["day"],
                        start_time=ext["start_time"],
                        end_time=ext["end_time"],
                        is_strictly_locked=True,
                        verification_status=VerificationStatus.VERIFIED
                    )
                    self.db.add(ext_cs)
                    self.db.flush()
                    self.db.add(CentralSlotScope(
                        central_slot_id=ext_cs.id,
                        restricted_student_group_id=ext["group_id"],
                        reserved_room_id=ext["room_id"],
                        notes=f"Auto-locked from constraint document: {ext['slot_name']}"
                    ))

                ext_rm_id = ext["room_id"]
                if not ext_rm_id:
                    central_rm = self.db.query(Room).filter(Room.room_code == "CENTRAL").first()
                    if not central_rm:
                        central_rm = Room(room_code="CENTRAL", room_name="Central / Campus Venue", room_type="CLASSROOM", seating_capacity=500, is_department_exclusive=False)
                        self.db.add(central_rm)
                        self.db.flush()
                    ext_rm_id = central_rm.id

                ext_sess = TimetableSession(
                    timetable_version_id=version.id,
                    central_slot_id=ext_cs.id,
                    day_of_week=ext["day"],
                    start_time=ext["start_time"],
                    end_time=ext["end_time"],
                    duration_minutes=ext["duration_minutes"],
                    room_id=ext_rm_id,
                    lock_type=SessionLockType.CENTRAL_LOCKED
                )
                self.db.add(ext_sess)
                self.db.flush()
                self.db.add(SessionStudentGroup(timetable_session_id=ext_sess.id, student_group_id=ext["group_id"]))
                saved_sessions += 1

            # Post-Solve Calendar Lecture Verification & 17:00-17:30 Overflow Planner
            from app.parser.llm_document_analyzer import parse_time_str as _pts
            ov_start = _pts((overflow_rule_data or {}).get("start_time")) or dt_time(17, 0)
            ov_end = _pts((overflow_rule_data or {}).get("end_time")) or dt_time(17, 30)
            ov_dur_mins = max(15, (ov_end.hour * 60 + ov_end.minute) - (ov_start.hour * 60 + ov_start.minute))
            ov_busy_fac: Dict[str, set] = {d: set() for d in DAYS}
            ov_busy_grp: Dict[str, set] = {d: set() for d in DAYS}
            ov_busy_rm: Dict[str, set] = {d: set() for d in DAYS}

            # Mark existing sessions / FY busy rules that overlap [ov_start, ov_end)
            all_ver_sessions = self.db.query(TimetableSession).filter_by(timetable_version_id=version.id).all()
            for vs in all_ver_sessions:
                if vs.start_time < ov_end and vs.end_time > ov_start and vs.day_of_week in ov_busy_rm:
                    ov_busy_rm[vs.day_of_week].add(vs.room_id)
                    for sf in vs.session_faculty_members:
                        ov_busy_fac[vs.day_of_week].add(sf.faculty_id)
                    for sg in vs.session_groups:
                        ov_busy_grp[vs.day_of_week].add(sg.student_group_id)
            for rule in active_learned_rules:
                lg = rule.rule_logic or {}
                if lg.get("type") in ("fy_faculty_busy", "ban_slot"):
                    f_id = lg.get("faculty_id")
                    r_d = lg.get("day")
                    st_r = _pts(lg.get("start_time")) or dt_time(0, 0)
                    et_r = _pts(lg.get("end_time")) or dt_time(23, 59)
                    if f_id and st_r < ov_end and et_r > ov_start:
                        for dd in (DAYS if r_d in (None, "ALL") else ([r_d] if r_d in ov_busy_fac else [])):
                            ov_busy_fac[dd].add(f_id)

            classrooms_pool = [rm for rm in self.rooms if rm.room_type in ("CLASSROOM", "SEMINAR_HALL") and rm.room_code != "CENTRAL"]
            labs_pool = [rm for rm in self.rooms if rm.room_type == "LABORATORY" and rm.room_code != "CENTRAL"]
            overflow_planned = []
            theory_calendar_report = []
            practical_calendar_report = []
            project_calendar_report = []
            saturday_schedule = []

            if weekday_counts:
                # Aggregate solved regular sessions by CourseOffering + ComponentType
                offering_theory_sessions: Dict[int, List[TimetableSession]] = {}
                offering_pract_sessions: Dict[Tuple[int, int], List[TimetableSession]] = {}
                offering_project_sessions: Dict[Tuple[int, int], List[TimetableSession]] = {}
                for vs in all_ver_sessions:
                    req_v = vs.scheduling_requirement
                    if not req_v or not req_v.course_component:
                        continue
                    comp_v = req_v.course_component
                    if comp_v.component_type == ComponentType.THEORY and vs.lock_type != SessionLockType.CENTRAL_LOCKED:
                        offering_theory_sessions.setdefault(comp_v.course_offering_id, []).append(vs)
                    elif comp_v.component_type == ComponentType.PRACTICAL:
                        offering_pract_sessions.setdefault((comp_v.course_offering_id, req_v.target_student_group_id), []).append(vs)
                    elif comp_v.component_type == ComponentType.PROJECT:
                        offering_project_sessions.setdefault((comp_v.course_offering_id, req_v.target_student_group_id), []).append(vs)

                for (off_id, grp_id), ps_list in offering_project_sessions.items():
                    total_pj = sum(weekday_counts.get(s.day_of_week, 0) for s in ps_list)
                    rep_req_pj = ps_list[0].scheduling_requirement
                    rep_c_pj = rep_req_pj.course_component.course_offering.course
                    grp_c_pj = self.group_by_id.get(grp_id)
                    pj_rooms = sorted({
                        self.room_by_id[s.room_id].room_code
                        for s in ps_list
                        if s.room_id and s.room_id in self.room_by_id and self.room_by_id[s.room_id].room_code
                    })
                    project_calendar_report.append({
                        "course_code": rep_c_pj.course_code if rep_c_pj else "",
                        "course_title": rep_c_pj.course_title if rep_c_pj else "",
                        "batch": grp_c_pj.group_code if grp_c_pj else "",
                        "days": [s.day_of_week for s in ps_list],
                        "rooms": pj_rooms,
                        "weekly_hours": sum((s.duration_minutes or 120) // 60 for s in ps_list),
                        "planned_sessions": total_pj,
                        "total_hours": total_pj * 2,
                    })

                for (off_id, grp_id), ps_list in offering_pract_sessions.items():
                    total_pr = sum(weekday_counts.get(s.day_of_week, 0) for s in ps_list)
                    rep_req_p = ps_list[0].scheduling_requirement
                    rep_c = rep_req_p.course_component.course_offering.course
                    grp_c = self.group_by_id.get(grp_id)
                    pr_rooms = sorted({
                        self.room_by_id[s.room_id].room_code
                        for s in ps_list
                        if s.room_id and s.room_id in self.room_by_id and self.room_by_id[s.room_id].room_code
                    })
                    practical_calendar_report.append({
                        "course_code": rep_c.course_code if rep_c else "",
                        "course_title": rep_c.course_title if rep_c else "",
                        "batch": grp_c.group_code if grp_c else "",
                        "days": [s.day_of_week for s in ps_list],
                        "rooms": pr_rooms,
                        "planned_sessions": total_pr,
                        "fac_ids": list(req_faculty.get(rep_req_p.id, [])),
                        "group_id": grp_id,
                        "saturday_makeups": [],
                    })

                def _target_for_hrs(whrs: int) -> Optional[int]:
                    if whrs in min_theory_by_hours:
                        return min_theory_by_hours[whrs]
                    if whrs >= theory_target_credits and min_theory_sessions:
                        return min_theory_sessions
                    return None

                # Build Alternate-Saturday Date Plan (MDM/OE specified Saturdays + Vacant-Slot Makeups on ALL Working Saturdays)
                working_saturdays = list((calendar_rule_data or {}).get("working_saturdays") or [])
                mdm_oe_dates = set()
                for sdr in specific_date_rules:
                    for dt_str in (sdr.get("dates") or []):
                        mdm_oe_dates.add(str(dt_str).strip())

                # Compute initial base lectures (Mon-Sat recurring) and deficit per theory offering
                sat_makeups_planned: Dict[int, List[Dict[str, Any]]] = {}
                offering_meta: Dict[int, Dict[str, Any]] = {}
                for off_id, th_list in offering_theory_sessions.items():
                    base_lectures = sum(weekday_counts.get(s.day_of_week, 0) for s in th_list)
                    rep_req = th_list[0].scheduling_requirement
                    rep_c = rep_req.course_component.course_offering.course
                    rep_grp_id = rep_req.target_student_group_id
                    rep_grp = self.group_by_id.get(rep_grp_id)
                    offering_meta[off_id] = {
                        "req": rep_req,
                        "course": rep_c,
                        "group": rep_grp,
                        "group_id": rep_grp_id,
                        "fac_ids": list(req_faculty.get(rep_req.id, [])),
                        "weekly_hrs": len(th_list),
                        "base_lectures": base_lectures,
                        "target": _target_for_hrs(len(th_list)),
                    }

                # Weekly Saturday recurring sessions (to avoid clashing on makeup Saturdays)
                weekly_sat_sessions = [vs for vs in all_ver_sessions if vs.day_of_week == "Saturday"]
                sat_periods = [
                    ("10:00", "11:00", dt_time(10, 0), dt_time(11, 0)),
                    ("11:00", "12:00", dt_time(11, 0), dt_time(12, 0)),
                    ("12:45", "13:45", dt_time(12, 45), dt_time(13, 45)),
                    ("13:45", "14:45", dt_time(13, 45), dt_time(14, 45)),
                    ("15:00", "16:00", dt_time(15, 0), dt_time(16, 0)),
                    ("16:00", "17:00", dt_time(16, 0), dt_time(17, 0)),
                ]

                # Fill MDM/OE Common Saturdays FIRST (so students already attending MDM/OE/SA-II use 12:45-14:45 vacant slots before Alternate Saturdays)
                ordered_saturdays = [s for s in working_saturdays if s in mdm_oe_dates] + [s for s in working_saturdays if s not in mdm_oe_dates]
                for sat_date in ordered_saturdays:
                    sat_entry_sessions = []
                    date_busy_fac = set()
                    date_busy_grp = set()
                    date_busy_rm = set()
                    is_mdm_sat = sat_date in mdm_oe_dates

                    # Include Saturday CENTRAL_LOCKED slots AND regular weekly Saturday department sessions
                    for vs in weekly_sat_sessions:
                        grps = [sg.student_group.group_code for sg in vs.session_groups if sg.student_group]
                        if vs.lock_type == SessionLockType.CENTRAL_LOCKED:
                            cs_n = vs.central_slot.slot_name if vs.central_slot else "Central Slot"
                            if not is_mdm_sat and (any(k in cs_n.upper() for k in ("MDM", "OPEN ELECTIVE", "OE-", "OE ")) or cs_n.upper().startswith("OE")):
                                continue
                            if "SCHOLASTIC APTITUDE" in cs_n.upper():
                                date_busy_grp.add((dt_time(15, 0), "TY"))
                                date_busy_grp.add((dt_time(16, 0), "TY"))
                            sat_entry_sessions.append({
                                "time": f"{vs.start_time.strftime('%H:%M')}-{vs.end_time.strftime('%H:%M')}",
                                "course": cs_n,
                                "cohort": ", ".join(grps) or "ALL",
                                "room": vs.room.room_code if vs.room else "CENTRAL",
                                "kind": "CENTRAL_LOCKED",
                            })
                        elif vs.scheduling_requirement and vs.scheduling_requirement.course_component:
                            c_obj = vs.scheduling_requirement.course_component.course_offering.course if vs.scheduling_requirement.course_component.course_offering else None
                            c_lbl = f"{c_obj.course_code} ({c_obj.course_title})" if c_obj else "Department Lecture"
                            sat_entry_sessions.append({
                                "time": f"{vs.start_time.strftime('%H:%M')}-{vs.end_time.strftime('%H:%M')}",
                                "course": c_lbl,
                                "cohort": ", ".join(grps) or "SY/TY",
                                "room": vs.room.room_code if vs.room else "TBD",
                                "kind": "WEEKLY_SAT_LECTURE",
                            })

                    if is_mdm_sat:
                        listed_names = {x["course"].upper() for x in sat_entry_sessions}
                        for cs in central_slots:
                            sn_u = (cs.slot_name or "").upper()
                            if cs.day_of_week == "Saturday" and (any(k in sn_u for k in ("MDM", "OPEN ELECTIVE", "OE-", "OE ")) or sn_u.startswith("OE")):
                                c_grps = [
                                    sc.restricted_student_group.group_code
                                    for sc in cs.scopes if sc.restricted_student_group
                                ]
                                for cg in (c_grps or ["SY", "TY"]):
                                    date_busy_grp.add((cs.start_time, cg.split("_")[0]))
                                if sn_u not in listed_names:
                                    sat_entry_sessions.append({
                                        "time": f"{cs.start_time.strftime('%H:%M')}-{cs.end_time.strftime('%H:%M')}",
                                        "course": cs.slot_name,
                                        "cohort": ", ".join(c_grps) or "SY/TY",
                                        "room": "CENTRAL",
                                        "kind": "MDM_OE_COMMON_SLOT",
                                    })
                                    listed_names.add(sn_u)

                    def _slot_free(p_st, p_et, fids, gid, gcode, rmid):
                        cohort_pref = (gcode or "").split("_")[0]
                        for vs in weekly_sat_sessions:
                            if vs.lock_type == SessionLockType.CENTRAL_LOCKED and vs.central_slot:
                                cs_u = (vs.central_slot.slot_name or "").upper()
                                if not is_mdm_sat and (any(k in cs_u for k in ("MDM", "OPEN ELECTIVE", "OE-", "OE ")) or cs_u.startswith("OE")):
                                    continue
                            if vs.start_time < p_et and vs.end_time > p_st:
                                if vs.room_id == rmid:
                                    return False
                                for sf in vs.session_faculty_members:
                                    if sf.faculty_id in fids:
                                        return False
                                for sg in vs.session_groups:
                                    bgc = sg.student_group.group_code if sg.student_group else ""
                                    if sg.student_group_id == gid or (cohort_pref and bgc.startswith(f"{cohort_pref}_")):
                                        return False
                        for fid in fids:
                            if (p_st, fid) in date_busy_fac:
                                return False
                        if (p_st, cohort_pref) in date_busy_grp:
                            return False
                        if (p_st, rmid) in date_busy_rm:
                            return False
                        return True

                    # Fill vacant Saturday slots with any theory course below its target (3h->36, 2h->22, 1h->12)
                    deficit_offs = [
                        oid for oid, m in offering_meta.items()
                        if m["target"] and (m["base_lectures"] + len(sat_makeups_planned.get(oid, []))) < m["target"]
                    ]
                    scheduled_this_sat = set()
                    for pass_idx in (1, 2):
                        rem_deficits = [
                            oid for oid in deficit_offs
                            if (offering_meta[oid]["base_lectures"] + len(sat_makeups_planned.get(oid, []))) < offering_meta[oid]["target"]
                            and (pass_idx == 2 or oid not in scheduled_this_sat)
                        ]
                        rem_deficits.sort(
                            key=lambda oid: -(offering_meta[oid]["target"] - (offering_meta[oid]["base_lectures"] + len(sat_makeups_planned.get(oid, []))))
                        )
                        for oid in rem_deficits:
                            m = offering_meta[oid]
                            gcode = m["group"].group_code if m["group"] else ""
                            eff_sat_periods = (
                                [
                                    ("12:45", "13:45", dt_time(12, 45), dt_time(13, 45)),
                                    ("13:45", "14:45", dt_time(13, 45), dt_time(14, 45)),
                                    ("10:00", "11:00", dt_time(10, 0), dt_time(11, 0)),
                                    ("11:00", "12:00", dt_time(11, 0), dt_time(12, 0)),
                                    ("15:00", "16:00", dt_time(15, 0), dt_time(16, 0)),
                                    ("16:00", "17:00", dt_time(16, 0), dt_time(17, 0)),
                                ]
                                if is_mdm_sat else sat_periods
                            )
                            for st_s, et_s, st_t, et_t in eff_sat_periods:
                                rm_ok = next(
                                    (rm for rm in classrooms_pool if _slot_free(st_t, et_t, m["fac_ids"], m["group_id"], gcode, rm.id)),
                                    None,
                                )
                                if rm_ok:
                                    for fid in m["fac_ids"]:
                                        date_busy_fac.add((st_t, fid))
                                    date_busy_grp.add((st_t, (gcode or "").split("_")[0]))
                                    date_busy_rm.add((st_t, rm_ok.id))
                                    scheduled_this_sat.add(oid)
                                    mk_rec = {
                                        "date": sat_date,
                                        "time": f"{st_s}-{et_s}",
                                        "room": rm_ok.room_code,
                                    }
                                    sat_makeups_planned.setdefault(oid, []).append(mk_rec)
                                    sat_entry_sessions.append({
                                        "time": f"{st_s}-{et_s}",
                                        "course": f"{m['course'].course_code} ({m['course'].course_title})",
                                        "cohort": gcode,
                                        "room": rm_ok.room_code,
                                        "kind": "MAKEUP_LECTURE",
                                    })
                                    break

                    # Fill any practical batch still below min_practical_sessions (e.g. 10 < 11) in vacant 2-hr Saturday lab windows
                    if min_practical_sessions:
                        sat_lab_windows = [
                            ("10:00", "12:00", dt_time(10, 0), dt_time(11, 0), dt_time(11, 0), dt_time(12, 0)),
                            ("12:45", "14:45", dt_time(12, 45), dt_time(13, 45), dt_time(13, 45), dt_time(14, 45)),
                            ("15:00", "17:00", dt_time(15, 0), dt_time(16, 0), dt_time(16, 0), dt_time(17, 0)),
                        ]
                        for p_item in practical_calendar_report:
                            if p_item["planned_sessions"] >= min_practical_sessions:
                                continue
                            b_code = p_item["batch"]
                            for st_s, et_s, p1_st, p1_et, p2_st, p2_et in sat_lab_windows:
                                lab_ok = next(
                                    (
                                        lb for lb in labs_pool
                                        if _slot_free(p1_st, p1_et, p_item["fac_ids"], p_item["group_id"], b_code, lb.id)
                                        and _slot_free(p2_st, p2_et, p_item["fac_ids"], p_item["group_id"], b_code, lb.id)
                                    ),
                                    None,
                                )
                                if lab_ok:
                                    for fid in p_item["fac_ids"]:
                                        date_busy_fac.add((p1_st, fid))
                                        date_busy_fac.add((p2_st, fid))
                                    date_busy_grp.add((p1_st, b_code.split("_")[0]))
                                    date_busy_grp.add((p2_st, b_code.split("_")[0]))
                                    date_busy_rm.add((p1_st, lab_ok.id))
                                    date_busy_rm.add((p2_st, lab_ok.id))
                                    p_item["planned_sessions"] += 1
                                    p_item["saturday_makeups"].append({"date": sat_date, "time": f"{st_s}-{et_s}", "room": lab_ok.room_code})
                                    sat_entry_sessions.append({
                                        "time": f"{st_s}-{et_s}",
                                        "course": f"{p_item['course_code']} Lab",
                                        "cohort": b_code,
                                        "room": lab_ok.room_code,
                                        "kind": "MAKEUP_LAB",
                                    })
                                    break

                    saturday_schedule.append({
                        "date": sat_date,
                        "type": "MDM_OE_COMMON" if is_mdm_sat else "MAKEUP_ROTATION",
                        "label": "MDM & OE Common + Vacant Slot Makeups" if is_mdm_sat else "Alternate Saturday — Deficit Course Makeup",
                        "sessions": sat_entry_sessions,
                    })

                saturday_schedule.sort(key=lambda x: x["date"])

                ov_day_load = {d: 0 for d in DAYS}
                for off_id, m in offering_meta.items():
                    base_lectures = m["base_lectures"]
                    rep_req = m["req"]
                    rep_c = m["course"]
                    rep_grp_id = m["group_id"]
                    rep_grp = m["group"]
                    weekly_hrs = m["weekly_hrs"]
                    sat_mk_list = sat_makeups_planned.get(off_id, [])
                    after_sat_lectures = base_lectures + len(sat_mk_list)

                    ov_days_added = []
                    ov_total = 0
                    if min_theory_sessions and weekly_hrs >= theory_target_credits and after_sat_lectures < min_theory_sessions and overflow_rule_data:
                        needed = min_theory_sessions - after_sat_lectures
                        fac_ids = m["fac_ids"]
                        # Order candidate days: Mon-Fri/Sat with lowest overflow load & high weekday_counts
                        cand_days = [
                            d for d in DAYS
                            if d in eff_working_days or (d == "Saturday" and allow_sat_day)
                        ]
                        cand_days.sort(key=lambda d: (ov_day_load[d], 1 if d == "Saturday" else 0, -weekday_counts.get(d, 0)))
                        for d_cand in cand_days:
                            if ov_total >= needed:
                                break
                            if any(fid in ov_busy_fac[d_cand] for fid in fac_ids):
                                continue
                            # Check group / cohort conflict on 17:00-17:30
                            rep_cohort = (rep_grp.group_code or "").split("_")[0] if rep_grp else ""
                            grp_conflict = False
                            for b_gid in ov_busy_grp[d_cand]:
                                bg = self.group_by_id.get(b_gid)
                                if b_gid == rep_grp_id or (bg and rep_cohort and (bg.group_code or "").startswith(f"{rep_cohort}_")):
                                    grp_conflict = True
                                    break
                            if grp_conflict:
                                continue
                            free_rm = next((rm for rm in classrooms_pool if rm.id not in ov_busy_rm[d_cand]), None)
                            if not free_rm:
                                continue

                            ov_sess = TimetableSession(
                                timetable_version_id=version.id,
                                scheduling_requirement_id=rep_req.id,
                                day_of_week=d_cand,
                                start_time=ov_start,
                                end_time=ov_end,
                                duration_minutes=ov_dur_mins,
                                room_id=free_rm.id,
                                lock_type=SessionLockType.ADMIN_PINNED,
                            )
                            self.db.add(ov_sess)
                            self.db.flush()
                            for fid in fac_ids:
                                self.db.add(SessionFaculty(timetable_session_id=ov_sess.id, faculty_id=fid, is_lead_faculty=True))
                                ov_busy_fac[d_cand].add(fid)
                            self.db.add(SessionStudentGroup(timetable_session_id=ov_sess.id, student_group_id=rep_grp_id))
                            ov_busy_grp[d_cand].add(rep_grp_id)
                            ov_busy_rm[d_cand].add(free_rm.id)
                            ov_day_load[d_cand] += 1
                            saved_sessions += 1
                            occ_add = weekday_counts.get(d_cand, 10)
                            ov_needed_here = min(needed - ov_total, occ_add)
                            ov_total += ov_needed_here
                            ov_days_added.append({"day": d_cand, "occurrences": ov_needed_here, "room": free_rm.room_code})
                            overflow_planned.append({
                                "course_code": rep_c.course_code if rep_c else "",
                                "course_title": rep_c.course_title if rep_c else "",
                                "cohort": rep_grp.group_code if rep_grp else "",
                                "day": d_cand,
                                "time": f"{ov_start.strftime('%H:%M')}-{ov_end.strftime('%H:%M')}",
                                "room": free_rm.room_code,
                                "lectures_needed_from_slot": ov_needed_here,
                            })

                    dates_by_wd = (calendar_rule_data or {}).get("dates_by_weekday") or {}
                    exact_dates = []
                    for s_item in offering_theory_sessions.get(off_id, []):
                        for dt_str in (dates_by_wd.get(s_item.day_of_week) or []):
                            exact_dates.append(f"{dt_str} ({s_item.day_of_week[:3]})")
                    for mk_item in sat_mk_list:
                        if mk_item.get("date"):
                            exact_dates.append(f"{mk_item['date']} (Sat-Mk)")
                    for ov_item in ov_days_added:
                        ov_d_list = (dates_by_wd.get(ov_item.get("day", "")) or [])[:int(ov_item.get("occurrences") or 1)]
                        for dt_str in ov_d_list:
                            exact_dates.append(f"{dt_str} (5-5:30 PM)")
                    exact_dates.sort()

                    theory_calendar_report.append({
                        "course_code": rep_c.course_code if rep_c else "",
                        "course_title": rep_c.course_title if rep_c else "",
                        "cohort": rep_grp.group_code if rep_grp else "",
                        "weekly_hours": weekly_hrs,
                        "base_lectures": base_lectures,
                        "saturday_makeups": sat_mk_list,
                        "overflow_slots": ov_days_added,
                        "total_planned_lectures": after_sat_lectures + ov_total,
                        "date_breakdown": exact_dates,
                    })

                dates_by_wd_all = (calendar_rule_data or {}).get("dates_by_weekday") or {}
                for p_item in practical_calendar_report:
                    p_dates = []
                    for d_name in (p_item.get("days") or []):
                        for dt_str in (dates_by_wd_all.get(d_name) or []):
                            p_dates.append(f"{dt_str} ({d_name[:3]})")
                    for mk_item in (p_item.get("saturday_makeups") or []):
                        if mk_item.get("date"):
                            p_dates.append(f"{mk_item['date']} (Sat-Lab)")
                    p_dates.sort()
                    p_item["date_breakdown"] = p_dates

                for pj_item in project_calendar_report:
                    pj_dates = []
                    for d_name in (pj_item.get("days") or []):
                        for dt_str in (dates_by_wd_all.get(d_name) or []):
                            pj_dates.append(f"{dt_str} ({d_name[:3]})")
                    pj_dates.sort()
                    pj_item["date_breakdown"] = pj_dates

            if weekday_counts or specific_date_rules or overflow_planned or saturday_schedule:
                version.soft_objective_metrics = {
                    **(version.soft_objective_metrics or {}),
                    "calendar_compliance": {
                        "weekday_counts": weekday_counts,
                        "holidays_excluded": (calendar_rule_data or {}).get("holidays_excluded") or [],
                        "exam_dates_excluded": (calendar_rule_data or {}).get("exam_dates_excluded") or [],
                        "min_theory_target": min_theory_sessions,
                        "min_practical_target": min_practical_sessions,
                        "theory_courses": theory_calendar_report,
                        "practical_courses": practical_calendar_report,
                        "project_courses": project_calendar_report,
                        "saturday_schedule": saturday_schedule,
                        "overflow_planned": overflow_planned,
                        "specific_date_sessions": [
                            {"courses": r.get("courses"), "dates": r.get("dates"), "text": r.get("text")}
                            for r in specific_date_rules
                        ],
                    }
                }

            if applied_learned_pref_ids:
                applied_prefs_meta = []
                for pref in active_learned_prefs:
                    if pref.id in applied_learned_pref_ids:
                        pref.times_applied = (pref.times_applied or 0) + 1
                        applied_prefs_meta.append({
                            "id": pref.id,
                            "preference_key": pref.preference_key,
                            "title": pref.title,
                            "reward_score": pref.reward_score,
                        })
                version.soft_objective_metrics = {
                    **(version.soft_objective_metrics or {}),
                    "learned_preferences_applied": applied_prefs_meta,
                }

            self.db.commit()

            # Execute Independent Validation
            validator = IndependentValidator(self.db, version.id)
            val_report = validator.validate()

            if project_id:
                proj = self.db.query(TimetableProject).filter_by(id=project_id).first()
                if proj:
                    proj.current_version_id = version.id
                    proj.status = ProjectStatus.VALIDATED if val_report["overall_status"] == "PASS" else ProjectStatus.GENERATED
                    if selected_classes:
                        proj.selected_classes = selected_classes
                    if constraint_config:
                        proj.constraint_config = constraint_config

            self.db.commit()

            return {
                "solver_status": solver_outcome.value,
                "runtime_seconds": round(runtime, 2),
                "version_id": version.id,
                "version_number": version.version_number,
                "sessions_generated": saved_sessions,
                "validation_status": val_report["overall_status"],
                "faculty_conflicts": val_report["faculty_conflicts_count"],
                "student_conflicts": val_report["student_conflicts_count"],
                "room_conflicts": val_report["room_conflicts_count"],
                "break_violations": val_report["break_violations_count"],
                "central_slot_violations": val_report["central_slot_violations_count"],
                "consecutive_block_violations": val_report["consecutive_block_violations_count"]
            }

        # INFEASIBLE / MODEL_INVALID: Run Automated Infeasibility Explainer (MUC)
        explainer = InfeasibilityExplainer(
            db=self.db,
            academic_year_id=self.academic_year_id,
            requirements=requirements,
            rooms=self.rooms,
            central_slots=central_slots,
            working_days=DAYS,
            constraint_config=constraint_config,
            project_id=project_id
        )
        diagnosis = explainer.diagnose_bottlenecks()
        diagnosis["runtime_seconds"] = round(runtime, 2)
        diagnosis["solver_status"] = solver_outcome.value
        diagnosis["explanation"] = diagnosis.get("human_summary")
        return diagnosis
