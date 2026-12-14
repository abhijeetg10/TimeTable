import os
import re
import json
import openpyxl
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session

from app.core.config import settings
from app.api.v1.ai_assistant import call_gemini_llm
from app.models import (
    Department, AcademicYear, Faculty, StudentGroup, GroupType,
    StudentGroupMembership, Course, CourseOffering, CourseComponent,
    ComponentType, SessionPattern, SchedulingRequirement, TeachingAllocation,
    VerificationStatus, VerificationFlag, Room, SchedulingRule,
    RuleScope, RuleCategory, RuleSeverity, TimetableProject
)

class LLMLoadSheetExtractor:
    """
    Intelligent LLM-powered academic load sheet parser and extractor.
    Uses Google Gemini to comprehend complex departmental load sheets:
    - Faculty roster with Employee IDs and Max Contact Hours
    - Classes & practical sub-batch divisions (B1, B2, B3, B4)
    - Theory courses with syllabus lecture hours and assigned faculty
    - Multi-batch laboratory allocations (normalized 2h per batch)
    - Major Project 4-batch parallel allocation and 6h/4h faculty load splits
    - Floating unscheduled tracks (IIP, ED, URE)
    - Footnotes, remarks, fixed labs, and written constraints
    - Ambiguities and clarifications for interactive user resolution
    """

    def __init__(self, db: Session, excel_path: str):
        self.db = db
        self.excel_path = excel_path
        self.ext = os.path.splitext(excel_path)[1].lower()
        self.wb = None
        self.ws = None
        if self.ext in (".xlsx", ".xlsm"):
            self.wb = openpyxl.load_workbook(excel_path, data_only=True)
            self.ws = self._select_workload_sheet()

    def _select_workload_sheet(self):
        for name in self.wb.sheetnames:
            n_clean = name.strip().lower()
            if any(k in n_clean for k in ["load", "workload", "faculty", "allocation"]):
                return self.wb[name]
        return self.wb.active

    def _sheet_to_text_representation(self, max_rows: int = 160, max_cols: int = 35) -> str:
        """Converts all non-empty sheets, rows, and columns into a clean grid for LLM analysis."""
        if not self.wb:
            return ""
        all_lines = []
        for sname in self.wb.sheetnames:
            ws = self.wb[sname]
            sheet_lines = [f"=== SHEET: {sname} ==="]
            for r in range(1, min(max_rows + 1, ws.max_row + 1)):
                row_vals = []
                for c in range(1, min(max_cols + 1, ws.max_column + 1)):
                    val = ws.cell(r, c).value
                    if val is not None and str(val).strip() != "":
                        row_vals.append(f"C{c}:{str(val).strip()}")
                if row_vals:
                    sheet_lines.append(f"R{r} -> " + " | ".join(row_vals))
            if len(sheet_lines) > 1:
                all_lines.append("\n".join(sheet_lines))
        return "\n\n".join(all_lines)

    def extract_with_llm(self) -> Optional[Dict[str, Any]]:
        """
        Calls Gemini LLM with the complete spreadsheet (or multimodal image) representation
        to extract academic load, course roster, batchwise lab matrix, and constraints
        regardless of institutional format.
        """
        from app.parser.llm_document_analyzer import build_multimodal_attachments
        sheet_text = self._sheet_to_text_representation()
        attachments = build_multimodal_attachments(self.excel_path, sheet_text)
        if not sheet_text and not attachments:
            return None

        prompt = """
You are an expert university academic timetable administrator analyzing an academic load sheet (any institutional table format, column order, or image).
Read each and every sheet, row, column, and footnote carefully.
Do NOT assume fixed column numbers — dynamically understand whatever layout is used.
Do NOT compute or sum weekly totals yourself; report only explicit stated totals (or null if unstated) and per-row course/batch allocations accurately.

Extract the complete academic configuration into clean, strictly valid JSON matching this schema:
{
  "institution_name": "Rajarambapu Institute of Technology",
  "department_name": "Information Technology",
  "department_code": "IT",
  "academic_year": "2026-27",
  "semester": "SEM-II",
  "faculty": [
    {"emp_id": "E00569", "code": "ACA", "name": "Dr. A. C. Adamuthe", "max_workload": 18}
  ],
  "classes": [
    {"name": "SY", "batches": ["B1", "B2", "B3", "B4"]},
    {"name": "TY", "batches": ["B1", "B2", "B3", "B4"]}
  ],
  "courses": [
    {
      "code": "CRS301",
      "title": "Research Methodology",
      "class_name": "TY",
      "theory_hours": 2,
      "practical_hours": 0,
      "project_hours": 0,
      "is_floating": false,
      "theory_faculty_code": "ACA"
    }
  ],
  "batchwise_lab_allocations": [
    {
      "subject_name": "Machine Learning Lab",
      "subject_code": "LAB301",
      "class_name": "TY",
      "is_project": false,
      "total_hours_per_batch": 2,
      "sessions_per_week": 1,
      "session_duration_hours": 2,
      "batches": ["B1", "B2", "B3", "B4"],
      "batch_faculty_matrix": {
        "B1": [{"faculty_code": "FAC1", "sessions": 1, "hours": 2}],
        "B2": [{"faculty_code": "FAC1", "sessions": 1, "hours": 2}],
        "B3": [{"faculty_code": "FAC2", "sessions": 1, "hours": 2}],
        "B4": [{"faculty_code": "FAC2", "sessions": 1, "hours": 2}]
      }
    },
    {
      "subject_name": "Major Project",
      "subject_code": "PRJ301",
      "class_name": "TY",
      "is_project": true,
      "total_hours_per_batch": 10,
      "sessions_per_week": 5,
      "session_duration_hours": 2,
      "batches": ["B1", "B2", "B3", "B4"],
      "batch_faculty_matrix": {
        "B1": [{"faculty_code": "FAC3", "sessions": 3, "hours": 6}, {"faculty_code": "FAC4", "sessions": 2, "hours": 4}],
        "B2": [{"faculty_code": "FAC5", "sessions": 3, "hours": 6}, {"faculty_code": "FAC6", "sessions": 2, "hours": 4}],
        "B3": [{"faculty_code": "FAC7", "sessions": 3, "hours": 6}, {"faculty_code": "FAC1", "sessions": 2, "hours": 4}],
        "B4": [{"faculty_code": "FAC8", "sessions": 3, "hours": 6}, {"faculty_code": "FAC9", "sessions": 2, "hours": 4}]
      }
    }
  ],
  "floating_tracks": [
    {"code": "RE4044", "name": "URE/RI", "class_name": "BTECH", "hours": 8},
    {"code": "IP4024", "name": "IIP", "class_name": "BTECH", "hours": 3},
    {"code": "ED4084", "name": "ED", "class_name": "BTECH", "hours": 4}
  ],
  "fixed_labs_and_rooms": [
    {"subject_code_or_name": "Machine Learning Lab", "room_code": "L2", "room_type": "LABORATORY", "reason": "Footnote in load sheet"}
  ],
  "written_constraints": [
    {"title": "Faculty Day Unavailability", "category": "FACULTY_AVAILABILITY", "faculty_code": "FAC1", "rule_type": "ban_slot", "day": "Saturday", "description": "Footnote indicates Prof FAC1 off-campus on Saturday"}
  ],
  "ambiguities": [
    {
      "id": "clarif_1",
      "category": "ROOM_ALLOCATION",
      "title": "Laboratory Allocation for Python Lab",
      "question": "Python Lab for SY has no explicit room specified in the notes. Should it be allocated to Lab L1 (Software Lab)?",
      "context": "SY Python Lab listed with 4 batches but no room number.",
      "options": ["Assign to Lab L1 (Recommended)", "Assign to Lab L2", "Allow any available computer lab"],
      "recommended_option": "Assign to Lab L1 (Recommended)",
      "target_entity": "Python Lab",
      "status": "PENDING"
    }
  ]
}

CRITICAL RULES:
1. For every regular Practical Lab, each batch (B1, B2, etc.) runs for 2 hours (1 session of 2 hours per week). DO NOT assign 4h to an individual batch!
2. For Major Project, read columns 18-22: 4 batches run in parallel for 5 sessions of 2 hours (10 hours total), with 3 sessions (6h) by Faculty 1 and 2 sessions (4h) by Faculty 2.
3. Identify all non-classroom tracks (ED, URE, IIP, etc.) and mark them as floating tracks.
4. Output STRICT raw JSON only, no markdown commentary.
"""
        context = "Universal Academic Timetable System - Format-Agnostic LLM Load Sheet Parser"
        raw_response = call_gemini_llm(
            user_prompt=prompt,
            context_summary=sheet_text or "[Image Load Sheet Attached]",
            json_mode=True,
            attachments=attachments
        )
        if not raw_response:
            return None

        clean_json = raw_response.strip()
        if "```json" in clean_json:
            clean_json = clean_json.split("```json")[1].split("```")[0].strip()
        elif "```" in clean_json:
            clean_json = clean_json.split("```")[1].split("```")[0].strip()

        # Find first '{' and last '}'
        start_idx = clean_json.find('{')
        end_idx = clean_json.rfind('}')
        if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
            clean_json = clean_json[start_idx:end_idx + 1]

        try:
            return json.loads(clean_json)
        except Exception as e:
            # Fallback regex cleaner for unescaped control chars
            try:
                sanitized = re.sub(r'[\x00-\x1f]+', ' ', clean_json)
                return json.loads(sanitized)
            except Exception as e2:
                print(f"[LLM Parser] JSON decode warning: {e} / {e2}")
                return None

    def apply_full_llm_extractions(
        self,
        ay: AcademicYear,
        dept: Department,
        llm_data: Dict[str, Any],
        project_id: Optional[int] = None
    ) -> Dict[str, int]:
        """
        Authoritatively translates the complete LLM extraction into canonical database models:
        Faculty, Classes/Batches, Courses, Theory & Practical Allocations, Major Project,
        Fixed Labs, Written Constraints, and Clarifications.
        """
        counts = {
            "faculty": 0,
            "courses": 0,
            "allocations": 0,
            "fixed_rooms": 0,
            "constraints": 0,
            "ambiguities": 0
        }

        # 1. Faculty Roster Ingestion
        fac_by_code = {}
        for f_dict in llm_data.get("faculty", []):
            f_code = (f_dict.get("code") or "").strip().upper()
            f_name = (f_dict.get("name") or "").strip()
            emp_id = (f_dict.get("emp_id") or f_dict.get("employee_id") or "").strip()
            raw_max = f_dict.get("max_workload")
            try:
                max_w = int(float(raw_max)) if raw_max is not None else 0
            except (ValueError, TypeError):
                max_w = 0

            if not f_code and f_name:
                f_code = "".join([w[0] for w in f_name.replace("Dr.", "").replace("Prof.", "").split() if w]).upper()[:4]

            if f_code:
                if max_w == 0:
                    self.db.add(VerificationFlag(
                        entity_table="faculty",
                        entity_id=0,
                        field_name="max_weekly_load_hours",
                        flag_type="FACULTY_WORKLOAD_UNSPECIFIED",
                        verification_status=VerificationStatus.NEEDS_CONFIRMATION,
                        system_notes=f"Faculty {f_code} ({f_name}) has no explicit workload target in uploaded sheet."
                    ))
                fac = self.db.query(Faculty).filter_by(primary_code=f_code).first()
                if not fac:
                    fac = Faculty(
                        department_id=dept.id,
                        primary_code=f_code,
                        full_name=f_name or f_code,
                        max_weekly_load_hours=max_w,
                        verification_status=VerificationStatus.VERIFIED
                    )
                    self.db.add(fac)
                    self.db.flush()
                else:
                    if f_name and fac.full_name != f_name:
                        fac.full_name = f_name
                    if max_w > 0:
                        fac.max_weekly_load_hours = max_w
                fac_by_code[f_code] = fac
                counts["faculty"] += 1

        # 2. Student Groups & Practical Batches
        groups_by_code = {g.group_code: g for g in self.db.query(StudentGroup).filter_by(academic_year_id=ay.id).all()}
        classes_data = llm_data.get("classes") or [
            {"name": "SY", "batches": ["B1", "B2", "B3", "B4"]},
            {"name": "TY", "batches": ["B1", "B2", "B3", "B4"]}
        ]

        for cl_item in classes_data:
            cl_name = str(cl_item.get("name") or "TY").strip().upper()
            cohort_code = f"{cl_name}_ALL"
            cohort_grp = groups_by_code.get(cohort_code)
            if not cohort_grp:
                cohort_grp = StudentGroup(
                    academic_year_id=ay.id,
                    group_type=GroupType.FULL_COHORT,
                    group_code=cohort_code,
                    group_name=f"{cl_name} All Students",
                    estimated_size=int(cl_item.get("student_count") or 60)
                )
                self.db.add(cohort_grp)
                self.db.flush()
                groups_by_code[cohort_code] = cohort_grp

            for b_lbl in cl_item.get("batches", ["B1", "B2", "B3", "B4"]):
                b_code = f"{cl_name}_{b_lbl}"
                b_grp = groups_by_code.get(b_code)
                if not b_grp:
                    b_grp = StudentGroup(
                        academic_year_id=ay.id,
                        group_type=GroupType.PRACTICAL_BATCH,
                        group_code=b_code,
                        group_name=f"{cl_name} Batch {b_lbl}",
                        estimated_size=18
                    )
                    self.db.add(b_grp)
                    self.db.flush()
                    self.db.add(StudentGroupMembership(parent_group_id=cohort_grp.id, child_group_id=b_grp.id))
                    groups_by_code[b_code] = b_grp

        # Floating track course names to avoid creating scheduled room slots for them
        floating_names = set()
        for fl_item in llm_data.get("floating_tracks", []):
            fn = fl_item.get("name") or fl_item.get("title") or fl_item.get("code")
            if fn:
                floating_names.add(str(fn).strip().upper())
                floating_names.add(re.sub(r'[^A-Z0-9]', '', str(fn).upper()))

        # 3. Courses & Theory Component Scheduling
        for c_dict in llm_data.get("courses", []):
            c_code = (c_dict.get("code") or "").strip().upper()
            c_name = (c_dict.get("title") or c_dict.get("name") or "").strip()
            c_class = str(c_dict.get("class_name") or "TY").strip().upper()
            th_hrs = int(c_dict.get("theory_hours") or 0)
            pr_hrs = int(c_dict.get("practical_hours") or 0)
            proj_hrs = int(c_dict.get("project_hours") or 0)
            is_fl = bool(c_dict.get("is_floating", False))

            clean_cname = re.sub(r'[^A-Z0-9]', '', c_name.upper())
            if is_fl or clean_cname in floating_names:
                continue

            if not c_code and c_name:
                c_code = "".join([w[0] for w in c_name.split() if w]).upper()[:6]

            if c_code:
                course = self.db.query(Course).filter_by(course_code=c_code).first()
                if not course:
                    course = Course(
                        course_code=c_code,
                        course_title=c_name or c_code,
                        verification_status=VerificationStatus.VERIFIED
                    )
                    self.db.add(course)
                    self.db.flush()
                counts["courses"] += 1

                cohort_grp = groups_by_code.get(f"{c_class}_ALL")
                offering = (
                    self.db.query(CourseOffering).filter_by(project_id=project_id, course_id=course.id).first()
                    if project_id else
                    self.db.query(CourseOffering).filter_by(academic_year_id=ay.id, course_id=course.id).first()
                )
                if not offering:
                    offering = CourseOffering(
                        project_id=project_id,
                        academic_year_id=ay.id,
                        course_id=course.id,
                        student_group_id=cohort_grp.id if cohort_grp else None,
                        syllabus_weekly_lecture_hours=th_hrs,
                        syllabus_weekly_practical_hours=pr_hrs,
                        syllabus_weekly_project_hours=proj_hrs
                    )
                    self.db.add(offering)
                    self.db.flush()

                # Add Theory Component and Scheduling Requirements
                if th_hrs > 0:
                    th_comp = self.db.query(CourseComponent).filter_by(
                        course_offering_id=offering.id,
                        component_type=ComponentType.THEORY
                    ).first()
                    if not th_comp:
                        th_comp = CourseComponent(
                            course_offering_id=offering.id,
                            component_type=ComponentType.THEORY,
                            total_component_hours=th_hrs
                        )
                        self.db.add(th_comp)
                        self.db.flush()

                    pat = self.db.query(SessionPattern).filter_by(course_component_id=th_comp.id).first()
                    if not pat:
                        pat = SessionPattern(
                            course_component_id=th_comp.id,
                            weekly_frequency=th_hrs,
                            session_duration_minutes=60,
                            is_consecutive_block=False
                        )
                        self.db.add(pat)
                        self.db.flush()

                    self.db.query(SchedulingRequirement).filter_by(course_component_id=th_comp.id).delete()
                    for s_idx in range(1, th_hrs + 1):
                        self.db.add(SchedulingRequirement(
                            project_id=project_id,
                            course_component_id=th_comp.id,
                            session_pattern_id=pat.id,
                            target_student_group_id=cohort_grp.id if cohort_grp else None,
                            session_index_in_week=s_idx,
                            verification_status=VerificationStatus.VERIFIED
                        ))

                    # Theory Faculty Allocation
                    th_fac_code = (c_dict.get("theory_faculty_code") or "").strip().upper()
                    if th_fac_code:
                        f_obj = fac_by_code.get(th_fac_code) or self.db.query(Faculty).filter_by(primary_code=th_fac_code).first()
                        if f_obj:
                            existing_th_alloc = self.db.query(TeachingAllocation).filter_by(
                                course_component_id=th_comp.id,
                                faculty_id=f_obj.id
                            ).first()
                            if not existing_th_alloc:
                                self.db.add(TeachingAllocation(
                                    project_id=project_id,
                                    course_component_id=th_comp.id,
                                    faculty_id=f_obj.id,
                                    target_student_group_id=cohort_grp.id if cohort_grp else None,
                                    allocated_weekly_hours=th_hrs,
                                    is_primary_instructor=True
                                ))
                                counts["allocations"] += 1

        # 4. Batchwise Lab & Major Project Allocations
        batchwise_list = llm_data.get("batchwise_lab_allocations") or llm_data.get("batchwise_allocations") or []
        for item in batchwise_list:
            c_name = str(item.get("class_name") or "TY").strip().upper()
            s_name = str(item.get("subject_name") or "Lab").strip()
            s_code = item.get("subject_code")
            is_proj = bool(item.get("is_project", False) or "PROJECT" in s_name.upper())

            if not s_code:
                matched_c = self.db.query(Course).filter(Course.course_title.ilike(f"%{s_name}%")).first()
                s_code = matched_c.course_code if matched_c else f"{c_name}_{s_name[:4].upper()}"

            course = self.db.query(Course).filter_by(course_code=s_code).first()
            if not course:
                course = Course(course_code=s_code, course_title=s_name, verification_status=VerificationStatus.VERIFIED)
                self.db.add(course)
                self.db.flush()

            cohort_grp = groups_by_code.get(f"{c_name}_ALL")
            offering = (
                self.db.query(CourseOffering).filter_by(project_id=project_id, course_id=course.id).first()
                if project_id else
                self.db.query(CourseOffering).filter_by(academic_year_id=ay.id, course_id=course.id).first()
            )
            if not offering:
                offering = CourseOffering(
                    project_id=project_id,
                    academic_year_id=ay.id,
                    course_id=course.id,
                    student_group_id=cohort_grp.id if cohort_grp else None,
                    syllabus_weekly_lecture_hours=0,
                    syllabus_weekly_practical_hours=2 if not is_proj else 0,
                    syllabus_weekly_project_hours=10 if is_proj else 0
                )
                self.db.add(offering)
                self.db.flush()

            matrix = item.get("batch_faculty_matrix") or item.get("faculty_split_per_batch") or {}
            duration_hrs = int(item.get("session_duration_hours") or 2)
            dur_mins = duration_hrs * 60
            num_sessions = int(item.get("sessions_per_week") or item.get("total_sessions") or (5 if is_proj else 1))

            comp_type = ComponentType.PROJECT if is_proj else ComponentType.PRACTICAL
            comp = self.db.query(CourseComponent).filter_by(course_offering_id=offering.id, component_type=comp_type).first()
            if not comp:
                comp = CourseComponent(
                    course_offering_id=offering.id,
                    component_type=comp_type,
                    total_component_hours=(num_sessions * duration_hrs)
                )
                self.db.add(comp)
                self.db.flush()

            pat = self.db.query(SessionPattern).filter_by(course_component_id=comp.id).first()
            if not pat:
                pat = SessionPattern(
                    course_component_id=comp.id,
                    weekly_frequency=num_sessions,
                    session_duration_minutes=dur_mins,
                    is_consecutive_block=True
                )
                self.db.add(pat)
                self.db.flush()
            else:
                pat.weekly_frequency = num_sessions
                pat.session_duration_minutes = dur_mins
                pat.is_consecutive_block = True

            self.db.query(SchedulingRequirement).filter_by(course_component_id=comp.id).delete()
            self.db.query(TeachingAllocation).filter_by(course_component_id=comp.id).delete()
            self.db.flush()

            batch_labels = item.get("batches") or ["B1", "B2", "B3", "B4"]
            for s_idx in range(1, num_sessions + 1):
                for b_lbl in batch_labels:
                    b_grp = groups_by_code.get(f"{c_name}_{b_lbl}")
                    if b_grp:
                        self.db.add(SchedulingRequirement(
                            project_id=project_id,
                            course_component_id=comp.id,
                            session_pattern_id=pat.id,
                            target_student_group_id=b_grp.id,
                            session_index_in_week=s_idx,
                            verification_status=VerificationStatus.VERIFIED
                        ))

            # Teaching Allocations per Batch
            for b_lbl, f_list in matrix.items():
                b_grp = groups_by_code.get(f"{c_name}_{b_lbl}")
                if b_grp and isinstance(f_list, list):
                    for f_entry in f_list:
                        f_code = (f_entry.get("faculty_code") or "").strip().upper()
                        f_hrs = int(f_entry.get("hours", duration_hrs))
                        f_obj = fac_by_code.get(f_code) or self.db.query(Faculty).filter_by(primary_code=f_code).first()
                        if f_obj:
                            self.db.add(TeachingAllocation(
                                project_id=project_id,
                                course_component_id=comp.id,
                                faculty_id=f_obj.id,
                                target_student_group_id=b_grp.id,
                                allocated_weekly_hours=f_hrs,
                                is_primary_instructor=(f_hrs >= 4 if is_proj else True)
                            ))
                            counts["allocations"] += 1

        self.db.flush()

        # 5. Fixed Laboratories & Classrooms
        for idx, r_entry in enumerate(llm_data.get("fixed_labs_and_rooms", []), start=1):
            s_ref = str(r_entry.get("subject_code_or_name") or "").strip()
            r_code = str(r_entry.get("room_code") or "").strip().upper()
            if s_ref and r_code:
                room = self.db.query(Room).filter(Room.room_code.ilike(r_code)).first()
                if not room:
                    room = Room(
                        room_code=r_code,
                        room_name=f"Laboratory {r_code}",
                        room_type="LABORATORY",
                        seating_capacity=25,
                        is_department_exclusive=True
                    )
                    self.db.add(room)
                    self.db.flush()

                matched_courses = self.db.query(Course).filter(
                    (Course.course_title.ilike(f"%{s_ref}%")) | (Course.course_code.ilike(f"%{s_ref}%"))
                ).all()
                for matched_c in matched_courses:
                    comps = self.db.query(CourseComponent).join(CourseOffering).filter(
                        CourseOffering.course_id == matched_c.id
                    ).all()
                    for cp in comps:
                        reqs = self.db.query(SchedulingRequirement).filter_by(course_component_id=cp.id).all()
                        for req in reqs:
                            req.preferred_room_id = room.id
                counts["fixed_rooms"] += 1

        # 6. Written Constraints
        for idx, c_rule in enumerate(llm_data.get("written_constraints", []), start=1):
            r_title = str(c_rule.get("title") or "Document Constraint").strip()
            r_type = str(c_rule.get("rule_type") or "general").strip()
            r_desc = str(c_rule.get("description") or "").strip()
            f_code = (c_rule.get("faculty_code") or "").strip().upper()
            day_val = (c_rule.get("day") or "").strip()
            rule_slug = re.sub(r'[^A-Za-z0-9]', '', r_title)[:10].upper()
            rule_code = f"DOC_RULE_{rule_slug}_{idx}"
            if not self.db.query(SchedulingRule).filter_by(rule_code=rule_code).first():
                self.db.add(SchedulingRule(
                    rule_code=rule_code,
                    title=r_title,
                    description=r_desc,
                    category=RuleCategory.FACULTY_AVAILABILITY if f_code else RuleCategory.CUSTOM_CONSTRAINT,
                    scope=RuleScope.DATASET_SPECIFIC if project_id else RuleScope.GLOBAL,
                    severity=RuleSeverity.SOFT_PREFERENCE,
                    project_id=project_id,
                    is_active=True,
                    rule_logic={"type": r_type, "faculty_code": f_code, "day": day_val, "raw_desc": r_desc}
                ))
                counts["constraints"] += 1

        # 7. Ambiguities & Clarifications
        ambiguities = llm_data.get("ambiguities") or []
        if project_id and ambiguities:
            proj = self.db.query(TimetableProject).filter_by(id=project_id).first()
            if proj:
                docs = dict(proj.uploaded_documents or {})
                docs["clarifications"] = ambiguities
                proj.uploaded_documents = docs

            for amb in ambiguities:
                self.db.add(VerificationFlag(
                    entity_table="academic_load_document",
                    entity_id=project_id,
                    field_name=amb.get("target_entity") or amb.get("title"),
                    flag_type=amb.get("category") or "AMBIGUITY",
                    verification_status="NEEDS_CONFIRMATION",
                    system_notes=f"{amb.get('question')} (Context: {amb.get('context')})"
                ))
                counts["ambiguities"] += 1

        self.db.commit()
        return counts
