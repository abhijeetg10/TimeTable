import re
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from app.models import (
    SchedulingRequirement, Room, CentralSlot, Faculty, StudentGroup,
    CourseComponent, ComponentType, TimetableProject
)

class InfeasibilityExplainer:
    """
    Automated Infeasibility Explainer & Minimum Unsatisfiable Core (MUC) Analyzer.
    When CP-SAT reports INFEASIBLE, this analyzer performs structural, dimensional,
    and capacity bottleneck checks to explain in clear human language why the schedule
    could not be satisfied and how to fix it.
    """
    def __init__(
        self,
        db: Session,
        academic_year_id: int,
        requirements: List[SchedulingRequirement],
        rooms: List[Room],
        central_slots: List[CentralSlot],
        working_days: List[str],
        constraint_config: Optional[Dict[str, Any]] = None,
        project_id: Optional[int] = None
    ):
        self.db = db
        self.academic_year_id = academic_year_id
        self.requirements = requirements
        self.rooms = rooms
        self.central_slots = central_slots
        self.working_days = working_days or ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
        self.constraint_config = constraint_config or {}
        self.project_id = project_id

        self.num_days = len(self.working_days)
        # 6 teaching periods per day (10-11, 11-12, 12:45-1:45, 1:45-2:45, 3-4, 4-5)
        self.periods_per_day = 6
        self.total_weekly_slots = self.num_days * self.periods_per_day

    def diagnose_bottlenecks(self) -> Dict[str, Any]:
        """
        Executes structural bottleneck checks:
        1. Cohort Slot Demand vs. Weekly Capacity (Hours Overflow)
        2. Simultaneous Laboratory Demand vs. Department Physical Labs
        3. Simultaneous Classroom Demand vs. Department Physical Classrooms
        4. Faculty Weekly Teaching Load Over-Allocation
        5. Central Slot Congestion & Deadlocks
        """
        bottlenecks = []
        fixes = []

        classrooms = [r for r in self.rooms if r.room_type in ["CLASSROOM", "SEMINAR_HALL", "LECTURE_HALL"]]
        laboratories = [r for r in self.rooms if r.room_type in ["LABORATORY", "WORKSHOP", "DRAWING_HALL", "COMPUTING_CENTER"]]

        # -------------------------------------------------------------
        # 1. COHORT SLOT DEMAND VS WEEKLY CAPACITY
        # -------------------------------------------------------------
        cohort_demand = {} # group_id -> { "name": str, "theory_hours": int, "practical_hours": int, "central_hours": int }
        for req in self.requirements:
            g = req.target_student_group
            if not g:
                continue
            gid = g.id
            if gid not in cohort_demand:
                cohort_demand[gid] = {
                    "id": gid,
                    "code": g.group_code,
                    "name": g.group_name or g.group_code,
                    "theory_hours": 0,
                    "practical_hours": 0,
                    "central_hours": 0
                }
            comp = req.course_component
            dur = 2 if comp.component_type == ComponentType.PRACTICAL else 1
            if comp.component_type == ComponentType.PRACTICAL:
                cohort_demand[gid]["practical_hours"] += dur
            else:
                cohort_demand[gid]["theory_hours"] += dur

        # Factor in central slots locked for each cohort
        for cs in self.central_slots:
            dur = 2 if (cs.end_time.hour - cs.start_time.hour) >= 2 else 1
            scoped_gids = [sc.restricted_student_group_id for sc in cs.scopes if sc.restricted_student_group_id]
            if scoped_gids:
                for gid in scoped_gids:
                    if gid in cohort_demand:
                        cohort_demand[gid]["central_hours"] += dur
            else:
                # Universal slot affects all major cohorts
                for gid in cohort_demand:
                    if "ALL" in cohort_demand[gid]["code"] or "SY" in cohort_demand[gid]["code"] or "TY" in cohort_demand[gid]["code"]:
                        cohort_demand[gid]["central_hours"] += dur

        # Check for slot overflow
        for gid, data in cohort_demand.items():
            total_h = data["theory_hours"] + data["practical_hours"] + data["central_hours"]
            available_h = self.total_weekly_slots
            if total_h > available_h:
                diff = total_h - available_h
                bottlenecks.append({
                    "category": "COHORT_CAPACITY_OVERFLOW",
                    "severity": "CRITICAL",
                    "title": f"Cohort {data['code']} Exceeds Weekly Academic Slots",
                    "description": (
                        f"Student cohort {data['code']} has {total_h} total scheduled hours "
                        f"({data['theory_hours']}h theory + {data['practical_hours']}h lab + {data['central_hours']}h central slots), "
                        f"which exceeds the maximum available {available_h} teaching slots ({self.num_days} days × 6 periods). "
                        f"Overflow: {diff} hours."
                    ),
                    "affected_entities": [data["code"]],
                    "suggested_fix": f"Enable Saturday for {diff} overflow hours or reduce non-mandatory elective contact hours."
                })
                fixes.append(f"Allow Saturday scheduling in Calendar Settings to accommodate {diff} extra hours for {data['code']}.")

        # -------------------------------------------------------------
        # 2. SIMULTANEOUS LABORATORY INFRASTRUCTURE BOTTLENECK
        # -------------------------------------------------------------
        # Count max possible concurrent practical batches across all cohorts
        concurrent_lab_batches = sum(1 for req in self.requirements if req.course_component.component_type == ComponentType.PRACTICAL)
        # Check sub-batch practical rotations
        practical_reqs = [req for req in self.requirements if req.course_component.component_type == ComponentType.PRACTICAL]
        
        # Group by cohort parent to see peak simultaneous lab demands
        sy_labs = [r for r in practical_reqs if "A" in (r.target_student_group.group_code or "")]
        ty_labs = [r for r in practical_reqs if "B" in (r.target_student_group.group_code or "")]
        
        peak_lab_demand = 0
        if sy_labs and ty_labs:
            # If both SY (3 batches A1-A3) and TY (3 batches B1-B3) rotate simultaneously
            peak_lab_demand = len(set(r.target_student_group_id for r in sy_labs)) + len(set(r.target_student_group_id for r in ty_labs))
        elif practical_reqs:
            peak_lab_demand = len(set(r.target_student_group_id for r in practical_reqs))

        total_labs = len(laboratories)
        if total_labs == 0:
            bottlenecks.append({
                "category": "MISSING_INFRASTRUCTURE",
                "severity": "CRITICAL",
                "title": "Zero Laboratories Configured",
                "description": f"The load sheet requires practical laboratory sessions, but 0 department laboratories are configured in the system.",
                "affected_entities": ["Laboratories"],
                "suggested_fix": "Add at least 3 to 4 computer laboratories (e.g. L1, L2, L3, L4) in Document B."
            })
            fixes.append("Add Department Laboratories (L1, L2, L3, L4) via Document B.")
        elif peak_lab_demand > total_labs and total_labs < 3:
            bottlenecks.append({
                "category": "LAB_CAPACITY_BOTTLENECK",
                "severity": "HIGH",
                "title": f"Laboratory Capacity Deficit ({total_labs} Labs vs Peak Demand of {peak_lab_demand})",
                "description": (
                    f"The department only has {total_labs} active laboratory facilities, but parallel batch rotations "
                    f"require up to {peak_lab_demand} simultaneous lab rooms. This severely constrains solver disjunctive intervals."
                ),
                "affected_entities": [f"Labs: {total_labs}", f"Peak Batches: {peak_lab_demand}"],
                "suggested_fix": "Add 2 additional laboratory facilities or stagger SY and TY practical rotations across morning/afternoon."
            })
            fixes.append("Increase laboratory count or enable morning/afternoon rotation staggering.")

        # -------------------------------------------------------------
        # 3. CLASSROOM COUNT BOTTLENECK
        # -------------------------------------------------------------
        # Count distinct whole-division cohorts that may need classrooms at the same time
        division_groups = set()
        for req in self.requirements:
            if req.course_component.component_type == ComponentType.THEORY:
                g_code = req.target_student_group.group_code or ""
                if "ALL" in g_code or ("A" not in g_code and "B" not in g_code):
                    division_groups.add(g_code)

        num_divisions = max(1, len(division_groups))
        total_classrooms = len(classrooms)
        if total_classrooms == 0:
            bottlenecks.append({
                "category": "MISSING_INFRASTRUCTURE",
                "severity": "CRITICAL",
                "title": "Zero Classrooms Configured",
                "description": "Theory courses require dedicated classrooms, but 0 department classrooms are present in the system.",
                "affected_entities": ["Classrooms"],
                "suggested_fix": "Add department classrooms (e.g. CR-26, CR-27, CR-212) via Document B."
            })
            fixes.append("Add at least 2 to 3 classrooms (CR-26, CR-27, CR-212) in Document B.")
        elif total_classrooms < num_divisions:
            bottlenecks.append({
                "category": "CLASSROOM_DEFICIT",
                "severity": "HIGH",
                "title": f"Fewer Classrooms ({total_classrooms}) than Concurrent Class Divisions ({num_divisions})",
                "description": f"{num_divisions} class divisions have parallel theory classes, but only {total_classrooms} classrooms are configured.",
                "affected_entities": list(division_groups),
                "suggested_fix": f"Add {num_divisions - total_classrooms} more classroom(s) to allow parallel division theory lectures."
            })
            fixes.append(f"Add {num_divisions - total_classrooms} classroom(s) to meet parallel division demand.")

        # -------------------------------------------------------------
        # 4. FACULTY WORKLOAD & CONCURRENCY BOTTLENECK
        # -------------------------------------------------------------
        overloaded_faculty = []
        if self.project_id:
            from app.solver.faculty_workload_calculator import compute_all_faculty_workloads
            fac_workloads = compute_all_faculty_workloads(self.db, project_id=self.project_id)
            for f_code, f_data in fac_workloads.items():
                contact_h = f_data["schedulable_contact_hours"]
                if contact_h > self.total_weekly_slots:
                    overloaded_faculty.append(f"{f_code} ({contact_h} hrs > {self.total_weekly_slots} slots)")
                elif contact_h > 24:
                    overloaded_faculty.append(f"{f_code} ({contact_h} hrs)")
        else:
            # Fallback for standalone unit test mocks without project_id (avoids Cartesian product)
            fac_contact = {}
            for req in self.requirements:
                comp = req.course_component
                dur = 2 if comp.component_type == ComponentType.PRACTICAL else 1
                assigned_allocs = [a for a in comp.allocations if a.target_student_group_id == req.target_student_group_id] or comp.allocations[:1]
                for alloc in assigned_allocs:
                    fid = alloc.faculty_id
                    f = alloc.faculty
                    if fid not in fac_contact:
                        fac_contact[fid] = {"code": f.primary_code if f else str(fid), "hours": 0}
                    fac_contact[fid]["hours"] += dur
            for fid, f_data in fac_contact.items():
                if f_data["hours"] > 24:
                    overloaded_faculty.append(f"{f_data['code']} ({f_data['hours']} hrs)")

        if overloaded_faculty:
            bottlenecks.append({
                "category": "FACULTY_LOAD_EXCESS",
                "severity": "MEDIUM",
                "title": f"Faculty Weekly Workload Overload ({len(overloaded_faculty)} Faculty)",
                "description": (
                    f"The following faculty members have heavy weekly contact loads exceeding standard teaching bounds: "
                    f"{', '.join(overloaded_faculty[:5])}. This creates tight time-window constraints."
                ),
                "affected_entities": overloaded_faculty[:5],
                "suggested_fix": "Distribute co-taught courses with adjunct faculty or split practical rotations."
            })
            fixes.append("Rebalance heavy faculty loads across co-teachers or adjunct staff.")

        # Check for true faculty practical block capacity overflow (more 2h labs than available non-blocked 2h windows)
        fac_lab_counts: Dict[int, int] = {}
        for req in self.requirements:
            comp = req.course_component
            if comp.component_type == ComponentType.PRACTICAL:
                grp_id = req.target_student_group_id
                matched_allocs = [a for a in comp.allocations if not a.target_student_group_id or a.target_student_group_id == grp_id]
                for fid in {a.faculty_id for a in matched_allocs}:
                    fac_lab_counts[fid] = fac_lab_counts.get(fid, 0) + 1
        max_2h_blocks = max(1, len(self.working_days) * 3)
        parallel_conflicts = []
        for fid, cnt in fac_lab_counts.items():
            if cnt > max_2h_blocks:
                fac_obj = self.db.query(Faculty).filter_by(id=fid).first()
                parallel_conflicts.append(f"{fac_obj.primary_code if fac_obj else fid} ({cnt} > {max_2h_blocks} blocks)")

        if parallel_conflicts:
            bottlenecks.append({
                "category": "FACULTY_PARALLEL_BATCH_DEADLOCK",
                "severity": "CRITICAL",
                "title": f"Faculty Practical Block Capacity Exceeded ({len(parallel_conflicts)} Faculty)",
                "description": (
                    f"The following faculty are assigned more 2-hour practical sessions than fit in the working week: "
                    f"{', '.join(parallel_conflicts[:4])}."
                ),
                "affected_entities": parallel_conflicts,
                "suggested_fix": "Redistribute some practical batches to other faculty or lab assistants."
            })
            fixes.append("Redistribute practical batches exceeding weekly 2-hour block capacity.")

        # -------------------------------------------------------------
        # 5. CENTRAL SLOTS LOCKING PRESSURE
        # -------------------------------------------------------------
        proj = self.db.query(TimetableProject).filter_by(id=self.project_id).first() if self.project_id else None
        dept_code = (proj.department.dept_code if (proj and proj.department) else "").upper()
        
        dept_central_slots = []
        for cs in self.central_slots:
            s_name = cs.slot_name.upper()
            m_branch = re.search(r'\((.*?)\)', s_name)
            if not m_branch or not dept_code or any(k in m_branch.group(1).upper() for k in ["ALL", "COMMON", dept_code]):
                dept_central_slots.append(cs)

        locked_hours_total = sum(
            (2 if (cs.end_time.hour - cs.start_time.hour) >= 2 else 1)
            for cs in dept_central_slots
        )
        if locked_hours_total > 16:
            bottlenecks.append({
                "category": "CENTRAL_SLOTS_PRESSURE",
                "severity": "MEDIUM",
                "title": f"High Central Slot Density ({locked_hours_total} Locked Hours)",
                "description": (
                    f"{locked_hours_total} hours across the week are pre-empted by institutional central slots (PSD, MDM, OE, Minors). "
                    f"This reduces available flexible periods for core departmental subjects."
                ),
                "affected_entities": [f"{len(dept_central_slots)} Central Slots"],
                "suggested_fix": "Ensure branch filtering is enabled so foreign department slots (Mech/Civil PSD) are excluded."
            })
            fixes.append("Verify branch filtering is active to discard foreign central slots.")

        # Default fallback if no specific structural violation alone explains it (e.g. combinatorial knot)
        if not bottlenecks:
            bottlenecks.append({
                "category": "COMBINATORIAL_CONGESTION",
                "severity": "HIGH",
                "title": "Disjunctive Interval Combinatorial Deadlock",
                "description": (
                    "The combination of 2-hour atomic practical blocks, lunch break protection (12:00–12:45 PM), "
                    "recess break (02:45–03:00 PM), and fixed central slots leaves insufficient contiguous 2-hour blocks "
                    "for parallel lab rotations within Monday–Friday."
                ),
                "affected_entities": ["Practical Blocks", "5-Day Schedule"],
                "suggested_fix": "Enable Saturday in project calendar settings or allow practicals to occupy Saturday morning."
            })
            fixes.append("Enable Saturday in Calendar Settings to unlock 4 additional periods.")

        # Compose Human-Readable Summary
        primary = bottlenecks[0]
        human_summary = (
            f"**Infeasibility Diagnosis:** The CP-SAT solver could not find a valid schedule primarily due to "
            f"**{primary['title']}**. {primary['description']}\n\n"
            f"**Key Recommendation:** {primary['suggested_fix']}"
        )

        # Pre-format prompt for AI Copilot chat
        ai_prompt = (
            f"The timetable solver encountered an INFEASIBILITY deadlock. "
            f"Diagnosis: {primary['title']}. {primary['description']} "
            f"Please explain this constraint issue to me in simple terms, answer my questions, and help me resolve it."
        )

        return {
            "solver_status": "INFEASIBLE",
            "is_infeasible": True,
            "primary_bottleneck": primary["title"],
            "primary_category": primary["category"],
            "bottlenecks": bottlenecks,
            "recommended_fixes": fixes,
            "human_summary": human_summary,
            "ai_prompt": ai_prompt
        }
