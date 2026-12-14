from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from app.models.academic_review import AcademicRequirementItem, RequirementStatus, AcademicSessionType
from app.models.faculty import Faculty
from app.models.infrastructure import Room
from app.models.academic_groups import StudentGroup

class PreGenerationAcademicValidator:
    """
    Pre-Generation Academic Requirement Validation Engine.
    Executes deep structural, pedogogic, and constraint integrity checks
    before the academic load is passed to the CP-SAT solver.
    """

    def __init__(self, db: Session, project_id: int, items: Optional[List[AcademicRequirementItem]] = None):
        self.db = db
        self.project_id = project_id
        if items is not None:
            self.items = items
        else:
            self.items = db.query(AcademicRequirementItem).filter_by(project_id=project_id).all()
        
        # Cache available rooms & laboratories
        self.rooms = db.query(Room).all()
        self.laboratories = [
            r for r in self.rooms 
            if r.room_type in ["LABORATORY", "WORKSHOP", "DRAWING_HALL", "COMPUTING_CENTER"]
        ]
        self.faculty_members = {f.id: f for f in db.query(Faculty).all()}
        self.faculty_by_code = {f.primary_code.upper(): f for f in db.query(Faculty).all() if f.primary_code}

    def validate(self, practical_block_duration: int = 2) -> Dict[str, Any]:
        """
        Executes all validation rules and categorizes findings into ERROR, WARNING, and INFORMATION.
        """
        issues = []
        
        active_items = [it for it in self.items if it.is_active and it.requirement_status != RequirementStatus.INACTIVE]
        
        # -----------------------------------------------------------------
        # 1. SUBJECT CHECKS
        # -----------------------------------------------------------------
        seen_course_classes = set()
        for it in active_items:
            # Missing subject name
            if not it.course_name or not it.course_name.strip():
                issues.append({
                    "category": "SUBJECT",
                    "severity": "ERROR",
                    "item_id": it.id,
                    "title": "Missing Subject Name",
                    "description": f"Subject code '{it.course_code}' does not have a valid academic course title.",
                    "affected_entity": it.course_code or "Unknown Code",
                    "suggested_action": "Provide a descriptive course title."
                })

            # Missing subject code
            if not it.course_code or not it.course_code.strip():
                issues.append({
                    "category": "SUBJECT",
                    "severity": "ERROR",
                    "item_id": it.id,
                    "title": "Missing Subject Code",
                    "description": f"Course '{it.course_name}' is missing an official subject identifier/code.",
                    "affected_entity": it.course_name or "Unknown Title",
                    "suggested_action": "Assign an official course code (e.g. SUB101)."
                })

            # Zero weekly hours for an active requirement
            if it.total_hours <= 0 and it.theory_hours <= 0 and it.practical_hours <= 0 and it.tutorial_hours <= 0:
                issues.append({
                    "category": "SUBJECT",
                    "severity": "ERROR",
                    "item_id": it.id,
                    "title": "Zero Weekly Hours",
                    "description": f"Subject '{it.course_name}' ({it.course_code}) has 0 weekly contact hours specified.",
                    "affected_entity": f"{it.course_code} - {it.course_name}",
                    "suggested_action": "Set appropriate theory or practical weekly hours, or deactivate this item."
                })

            # Check for duplicate identical subject allocations
            alloc_key = (it.course_code, it.class_code, it.batch_code, it.session_type, it.faculty_id)
            if alloc_key in seen_course_classes:
                issues.append({
                    "category": "SUBJECT",
                    "severity": "WARNING",
                    "item_id": it.id,
                    "title": "Duplicate Subject Allocation",
                    "description": f"Multiple identical records exist for {it.course_code} in class {it.class_code} (Batch {it.batch_code}).",
                    "affected_entity": f"{it.course_code} ({it.class_code})",
                    "suggested_action": "Merge duplicate records or specify distinct batches."
                })
            else:
                seen_course_classes.add(alloc_key)

        # -----------------------------------------------------------------
        # 2. FACULTY CHECKS
        # -----------------------------------------------------------------
        # 2. FACULTY CHECKS
        # -----------------------------------------------------------------
        for it in active_items:
            # Missing faculty assignment (for non-central / non-elective courses)
            if not it.faculty_id and not it.faculty_name:
                is_oe_or_central = it.session_type in [AcademicSessionType.OPEN_ELECTIVE] or "OPEN ELECTIVE" in (it.course_name or "").upper()
                issues.append({
                    "category": "FACULTY",
                    "severity": "WARNING" if is_oe_or_central else "ERROR",
                    "item_id": it.id,
                    "title": "Unassigned Faculty Instructor",
                    "description": f"Subject '{it.course_name}' for {it.class_code} has no instructor assigned.",
                    "affected_entity": f"{it.course_code} ({it.class_code})",
                    "suggested_action": "Assign an instructor from the departmental faculty roster."
                })
            elif it.faculty_id and it.faculty_id not in self.faculty_members:
                issues.append({
                    "category": "FACULTY",
                    "severity": "ERROR",
                    "item_id": it.id,
                    "title": "Unknown Faculty Reference",
                    "description": f"Assigned faculty ID {it.faculty_id} is not registered in the database.",
                    "affected_entity": f"Faculty ID {it.faculty_id}",
                    "suggested_action": "Reassign to an active faculty member."
                })

        # Faculty Workload & Contact Hour Guards via Unified Calculator
        from app.solver.faculty_workload_calculator import compute_all_faculty_workloads
        fac_workloads = compute_all_faculty_workloads(self.db, project_id=self.project_id)
        
        contact_hours_list = [d["schedulable_contact_hours"] for d in fac_workloads.values() if d["schedulable_contact_hours"] > 0]
        dept_avg_contact = (sum(contact_hours_list) / len(contact_hours_list)) if contact_hours_list else 12.0

        for f_code, d in fac_workloads.items():
            sched_h = d["schedulable_contact_hours"]
            tot_w = d["total_workload"]
            col_l = d["sheet_stated_load"]
            fac_name = d["faculty_name"]

            # 1. Load > available weekly periods (36 periods) = BLOCKING ERROR
            if sched_h > 36:
                issues.append({
                    "category": "FACULTY",
                    "severity": "ERROR",
                    "item_id": None,
                    "title": f"Excessive Schedulable Contact Load: {f_code} ({sched_h} hrs/week)",
                    "description": f"Instructor '{fac_name}' has {sched_h} schedulable contact hours, which exceeds the absolute weekly period capacity (36 hours).",
                    "affected_entity": f"{f_code} ({sched_h} hrs)",
                    "suggested_action": "Reassign courses or lab rotations to another instructor."
                })
            # 2. Load > 1.5x department average = WARNING
            elif sched_h > 1.5 * dept_avg_contact and sched_h > 18:
                issues.append({
                    "category": "FACULTY",
                    "severity": "WARNING",
                    "item_id": None,
                    "title": f"Heavy Faculty Contact Load: {f_code} ({sched_h} hrs/week)",
                    "description": f"Instructor '{fac_name}' has {sched_h} schedulable contact hours, which is >1.5x department average ({dept_avg_contact:.1f} hrs).",
                    "affected_entity": f"{f_code} ({sched_h} hrs)",
                    "suggested_action": "Rebalance hours with co-teachers or adjunct faculty."
                })

            # 3. Mismatch between computed total workload and Column L = WARNING
            if col_l > 0 and tot_w != col_l:
                issues.append({
                    "category": "FACULTY",
                    "severity": "WARNING",
                    "item_id": None,
                    "title": f"Column L Workload Discrepancy: {f_code}",
                    "description": f"Computed total workload for '{fac_name}' is {tot_w} hrs, which differs from Column L stated total ({col_l} hrs).",
                    "affected_entity": f"{f_code} (Computed {tot_w}h vs Sheet {col_l}h)",
                    "suggested_action": "Review row allocations in Academic Load Review."
                })

        # 4. Check for rows without source reference = WARNING
        for it in active_items:
            orig = it.original_data or {}
            if not orig.get("source_cell") and not orig.get("source_matrix") and not orig.get("sheet_row"):
                issues.append({
                    "category": "SUBJECT",
                    "severity": "WARNING",
                    "item_id": it.id,
                    "title": "Missing Source Cell Reference",
                    "description": f"Requirement for '{it.course_name}' ({it.course_code}) has no recorded spreadsheet source coordinate.",
                    "affected_entity": f"{it.course_code} ({it.class_code})",
                    "suggested_action": "Verify the source cell in original load sheet."
                })

        # -----------------------------------------------------------------
        # 3. CLASS AND BATCH CHECKS
        # -----------------------------------------------------------------
        for it in active_items:
            # Missing class
            if not it.class_code or not it.class_code.strip():
                issues.append({
                    "category": "CLASS_BATCH",
                    "severity": "ERROR",
                    "item_id": it.id,
                    "title": "Missing Student Class/Cohort",
                    "description": f"Subject '{it.course_name}' does not specify a target class cohort.",
                    "affected_entity": it.course_code,
                    "suggested_action": "Assign to a target class (e.g. SY, TY, BTECH)."
                })

            # Practical without a valid batch
            if it.session_type == AcademicSessionType.PRACTICAL and it.batch_code in ["ALL", "WHOLE", ""]:
                issues.append({
                    "category": "CLASS_BATCH",
                    "severity": "WARNING",
                    "item_id": it.id,
                    "title": "Practical Assigned to Whole Cohort",
                    "description": f"Practical session for '{it.course_name}' is mapped to batch '{it.batch_code}' rather than a sub-batch (e.g. B1, B2).",
                    "affected_entity": f"{it.course_code} ({it.class_code} {it.batch_code})",
                    "suggested_action": "Split the practical session across distinct atomic laboratory batches."
                })

        # -----------------------------------------------------------------
        # 4. PRACTICAL & LABORATORY CHECKS
        # -----------------------------------------------------------------
        total_practical_reqs = sum(1 for it in active_items if it.session_type == AcademicSessionType.PRACTICAL)
        total_available_labs = len(self.laboratories)

        if total_practical_reqs > 0 and total_available_labs == 0:
            issues.append({
                "category": "PRACTICAL",
                "severity": "ERROR",
                "item_id": None,
                "title": "Zero Laboratories Configured",
                "description": f"The curriculum requires {total_practical_reqs} practical laboratory requirements, but 0 department laboratories are configured.",
                "affected_entity": "Department Laboratories",
                "suggested_action": "Add at least 3 to 4 computer laboratories in Document B or the Rooms tab."
            })

        for it in active_items:
            if it.session_type == AcademicSessionType.PRACTICAL:
                # Practical block duration check
                if it.practical_hours > 0 and it.practical_hours % practical_block_duration != 0:
                    issues.append({
                        "category": "PRACTICAL",
                        "severity": "WARNING",
                        "item_id": it.id,
                        "title": "Inconsistent Practical Block Duration",
                        "description": f"Practical for '{it.course_name}' has {it.practical_hours}h which is not a multiple of block duration ({practical_block_duration}h).",
                        "affected_entity": f"{it.course_code} ({it.practical_hours}h)",
                        "suggested_action": f"Adjust practical duration to a multiple of {practical_block_duration} hours."
                    })

                # Check if specific lab requested and if it exists
                if it.compatible_room_id:
                    room_obj = next((r for r in self.rooms if r.id == it.compatible_room_id), None)
                    if not room_obj:
                        issues.append({
                            "category": "PRACTICAL",
                            "severity": "ERROR",
                            "item_id": it.id,
                            "title": "Configured Laboratory Does Not Exist",
                            "description": f"Assigned room ID {it.compatible_room_id} for '{it.course_name}' does not exist in rooms database.",
                            "affected_entity": f"Room ID {it.compatible_room_id}",
                            "suggested_action": "Select a valid active laboratory from the rooms list."
                        })
                    elif it.student_strength > room_obj.seating_capacity:
                        issues.append({
                            "category": "PRACTICAL",
                            "severity": "WARNING",
                            "item_id": it.id,
                            "title": f"Student Strength Exceeds Lab Capacity in {room_obj.room_code}",
                            "description": f"Batch strength ({it.student_strength}) exceeds capacity ({room_obj.seating_capacity}) of {room_obj.room_code}.",
                            "affected_entity": f"{it.course_code} in {room_obj.room_code}",
                            "suggested_action": "Assign to a larger laboratory or divide the batch size."
                        })

        # -----------------------------------------------------------------
        # 5. ELECTIVE CHECKS
        # -----------------------------------------------------------------
        elective_items = [
            it for it in active_items 
            if it.session_type in [AcademicSessionType.PROFESSIONAL_ELECTIVE, AcademicSessionType.OPEN_ELECTIVE]
            or "ELECTIVE" in (it.course_name or "").upper()
        ]
        # Group electives by class
        class_electives: Dict[str, List[AcademicRequirementItem]] = {}
        for el in elective_items:
            class_electives.setdefault(el.class_code, []).append(el)

        for c_code, el_list in class_electives.items():
            if len(el_list) == 1:
                issues.append({
                    "category": "ELECTIVE",
                    "severity": "INFORMATION",
                    "item_id": el_list[0].id,
                    "title": f"Single Elective Option in {c_code}",
                    "description": f"Only one elective course '{el_list[0].course_name}' is declared for {c_code}. Elective tracks typically offer 2 or more parallel choices.",
                    "affected_entity": f"{el_list[0].course_code} ({c_code})",
                    "suggested_action": "Confirm if parallel elective choices exist or if this is a single track."
                })

        # -----------------------------------------------------------------
        # 6. OPTIONAL ACTIVITIES (IIP / URE) CHECKS
        # -----------------------------------------------------------------
        for it in self.items:
            is_iip_or_ure = it.session_type in [AcademicSessionType.IIP, AcademicSessionType.URE] or any(
                k in (it.course_code + " " + it.course_name).upper() for k in ["IIP", "URE", "RE4044", "IP4024"]
            )
            if is_iip_or_ure:
                if it.requirement_status == RequirementStatus.REVIEW_REQUIRED:
                    issues.append({
                        "category": "OPTIONAL_ACTIVITY",
                        "severity": "WARNING",
                        "item_id": it.id,
                        "title": f"Optional Activity Awaiting Confirmation: {it.course_name}",
                        "description": f"Previous-year activity '{it.course_name}' ({it.course_code}) requires administrative confirmation for the current academic year.",
                        "affected_entity": f"{it.course_code} ({it.class_code})",
                        "suggested_action": "Set requirement status to COMPULSORY to schedule it, or INACTIVE to exclude it."
                    })
                elif it.requirement_status == RequirementStatus.CONDITIONAL:
                    issues.append({
                        "category": "OPTIONAL_ACTIVITY",
                        "severity": "INFORMATION",
                        "item_id": it.id,
                        "title": f"Conditional Activity: {it.course_name}",
                        "description": f"Requirement '{it.course_name}' is marked as CONDITIONAL and will only be scheduled if student enrollment is confirmed.",
                        "affected_entity": f"{it.course_code} ({it.class_code})",
                        "suggested_action": "Review student enrollment status before finalizing."
                    })

        # -----------------------------------------------------------------
        # AGGREGATE SUMMARY METRICS
        # -----------------------------------------------------------------
        errors = [iss for iss in issues if iss["severity"] == "ERROR"]
        warnings = [iss for iss in issues if iss["severity"] == "WARNING"]
        infos = [iss for iss in issues if iss["severity"] == "INFORMATION"]

        classes_detected = sorted(list(set(it.class_code for it in self.items if it.class_code)))
        unique_faculty = set(it.faculty_id for it in active_items if it.faculty_id)

        total_th = sum(it.theory_hours for it in active_items)
        total_pr = sum(it.practical_hours for it in active_items)
        total_tut = sum(it.tutorial_hours for it in active_items)

        return {
            "is_valid_for_generation": len(errors) == 0,
            "error_count": len(errors),
            "warning_count": len(warnings),
            "info_count": len(infos),
            "issues": issues,
            "metrics": {
                "total_items": len(self.items),
                "active_items": len(active_items),
                "inactive_items": len(self.items) - len(active_items),
                "review_required_items": sum(1 for it in self.items if it.requirement_status == RequirementStatus.REVIEW_REQUIRED),
                "classes_detected": classes_detected,
                "faculty_count": len(unique_faculty),
                "total_theory_hours": total_th,
                "total_practical_hours": total_pr,
                "total_tutorial_hours": total_tut,
                "total_teaching_hours": total_th + total_pr + total_tut
            }
        }

