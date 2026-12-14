import os
import re
import json
from typing import Dict, Any, List, Optional
from datetime import time, datetime, timezone
import openpyxl
from openpyxl.styles import Font, PatternFill
import pdfplumber
from sqlalchemy.orm import Session

from app.core.config import settings
from app.api.v1.ai_assistant import call_gemini_llm
from app.models import (
    Department, AcademicYear, Faculty, StudentGroup, GroupType,
    StudentGroupMembership, Course, CourseOffering, CourseComponent,
    ComponentType, SessionPattern, SchedulingRequirement, TeachingAllocation,
    VerificationStatus, VerificationFlag, Room, SchedulingRule,
    RuleScope, RuleCategory, RuleSeverity, TimetablePeriod, TimetableProject
)
from app.parser.excel_loader import run_normalization_pipeline

class LLMPDFLoadSheetExtractor:
    """
    Intelligent LLM-powered PDF academic load sheet parser.
    Reads multi-page PDFs (tables, headers, text notes, footnotes, written constraints).
    Uses Google Gemini LLM to comprehend the entire document:
    - Faculty roster & workloads
    - Classes & constituent batches
    - Courses & syllabi (L, P, T, Project)
    - Batchwise lab matrices & parallel project allocations
    - Written constraints, fixed labs, and faculty preferences
    - Ambiguities / Questions requiring user clarification
    """

    def __init__(self, db: Session, pdf_path: str):
        self.db = db
        self.pdf_path = pdf_path

    def _pdf_to_text_representation(self) -> str:
        """Extracts complete text, table grids, footnotes, and side remarks across all pages."""
        pages_content = []
        try:
            with pdfplumber.open(self.pdf_path) as pdf:
                for p_idx, page in enumerate(pdf.pages):
                    p_num = p_idx + 1
                    raw_text = page.extract_text(layout=False) or ""
                    
                    tables_text = []
                    tables = page.extract_tables()
                    if tables:
                        for t_idx, table in enumerate(tables):
                            t_rows = []
                            for row in table:
                                if row and any(row):
                                    t_rows.append(" | ".join(str(c).strip() if c is not None else "" for c in row))
                            if t_rows:
                                tables_text.append(f"[Table {t_idx+1}]\n" + "\n".join(t_rows[:60]))

                    page_str = f"=== PAGE {p_num} ===\n"
                    if tables_text:
                        page_str += "\n".join(tables_text) + "\n\n"
                    if raw_text:
                        page_str += "[Page Text & Written Material / Notes]\n" + raw_text.strip()
                    pages_content.append(page_str)
        except Exception as e:
            print(f"[PDF Loader] Error reading PDF layout: {e}")
            return ""

        return "\n\n".join(pages_content)

    def extract_with_llm(self) -> Optional[Dict[str, Any]]:
        """Sends comprehensive PDF representation (plus multimodal PDF bytes if scanned) to Gemini."""
        doc_text = self._pdf_to_text_representation()
        from app.parser.llm_document_analyzer import build_multimodal_attachments
        attachments = build_multimodal_attachments(self.pdf_path, doc_text)
        if (not doc_text or len(doc_text.strip()) < 20) and not attachments:
            return None

        prompt = """
You are an expert university academic timetable administrator analyzing an official academic load sheet or curriculum document uploaded as a PDF for Rajarambapu Institute of Technology (RIT).
Read and comprehend the entire document, including all tables, course allocations, faculty listings, written constraints, footnotes, remarks, and side notes.

CRITICAL EXTRACTION REQUIREMENTS:
1. Basic Department & Term Info:
   - Institute name, department name, department code (e.g. IT, CSE, MECH), academic year (e.g. 2026-27), semester (e.g. SEM-II).
2. Faculty Roster:
   - Identify every faculty member: full name, abbreviation/code (e.g. FAC1, FAC2, FAC3), employee ID, designation, and max weekly workload hours.
3. Classes & Batches:
   - Identify cohorts (e.g. FY, SY, TY, BTECH) and constituent practical batches (e.g. B1, B2, B3, B4).
4. Courses & Syllabi:
   - Course code, course title, class, syllabus hours (Lecture L, Practical P, Tutorial T, Project).
5. Batchwise Lab & Project Allocation Matrix:
   - Regular labs: which faculty teaches which batch.
   - Projects (e.g. Major Project, Capstone):
     * Detect total weekly sessions and duration (e.g. 5 sessions of 2 hours = 10 hours).
     * Detect constituent batches running in parallel (e.g. B1, B2, B3, B4).
     * For each batch, extract the faculty split (e.g. 3 sessions / 6 hours by Faculty 1, 2 sessions / 4 hours by Faculty 2).
6. Written Constraints, Fixed Labs, and Faculty Notes:
   - Extract any explicit fixed labs or room assignments (e.g. "Machine Learning Lab in Lab L2", "Python Lab in Lab L1", "Room 407").
   - Extract faculty availability preferences or time constraints (e.g. "Prof X unavailable on Monday morning", "Faculty Y only available after 2 PM").
   - Extract special departmental rules (e.g. "Do not schedule project practical on Saturday").
7. Floating / Unscheduled Tracks:
   - Identify tracks like IIP, ED, URE that represent faculty workload but should NOT be scheduled into physical timetable slots.
8. Ambiguities & Clarifications Required:
   - Identify any missing details, ambiguous room/batch assignments, uncertain hours, or notes that require human administrative clarification before finalizing the timetable.
   - For EACH ambiguity, formulate a clear, actionable question with suggested options and a recommended answer.

Return ONLY a valid JSON object matching this schema:
{
  "department_name": "Information Technology",
  "department_code": "IT",
  "academic_year": "2026-27",
  "semester": "SEM-II",
  "faculty": [
    {"code": "ACA", "name": "Dr. A. C. Adamuthe", "employee_id": "E00569", "max_workload": 18}
  ],
  "classes": [
    {"name": "TY", "batches": ["B1", "B2", "B3", "B4"], "student_count": 72}
  ],
  "courses": [
    {"code": "CRS301", "name": "Research Methodology", "class_name": "TY", "theory_hours": 2, "practical_hours": 0, "tutorial_hours": 0, "project_hours": 0}
  ],
  "batchwise_allocations": [
    {
      "class_name": "TY",
      "batches": ["B1", "B2", "B3", "B4"],
      "subject_name": "Major Project",
      "subject_code": "PRJ301",
      "is_project": true,
      "total_hours_per_batch": 10,
      "total_sessions": 5,
      "session_duration_hours": 2,
      "batches_run_in_parallel": true,
      "faculty_split_per_batch": {
        "B1": [{"faculty_code": "FAC1", "sessions": 3, "hours": 6}, {"faculty_code": "FAC2", "sessions": 2, "hours": 4}]
      }
    }
  ],
  "fixed_labs_and_rooms": [
    {"subject_code_or_name": "Machine Learning Lab", "room_code": "L2", "room_type": "LABORATORY", "reason": "Explicit note in document"}
  ],
  "written_constraints": [
    {"title": "Faculty Day Unavailability", "category": "FACULTY_AVAILABILITY", "faculty_code": "FAC3", "rule_type": "ban_slot", "day": "Saturday", "description": "Footnote indicates Prof FAC3 off-campus on Saturday"}
  ],
  "floating_tracks": [
    {"name": "ED", "hours": 18},
    {"name": "URE", "hours": 24},
    {"name": "IIP", "hours": 16}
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
"""
        context = "Academic Timetable System - Comprehensive LLM PDF Parser"
        raw_response = call_gemini_llm(
            user_prompt=prompt,
            context_summary=doc_text or "[Scanned PDF Attached]",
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

        try:
            return json.loads(clean_json)
        except Exception as e:
            print(f"[LLM PDF Parser] JSON parse error: {e}")
            return None

    def apply_pdf_llm_extractions(
        self,
        ay: AcademicYear,
        dept: Department,
        llm_data: Dict[str, Any],
        project_id: Optional[int] = None
    ) -> Dict[str, int]:
        """
        Translates LLM PDF extractions into canonical database entities,
        sets fixed labs and constraints, and registers ambiguities for user confirmation.
        """
        counts = {
            "faculty": 0,
            "courses": 0,
            "allocations": 0,
            "fixed_rooms": 0,
            "constraints": 0,
            "ambiguities": 0
        }

        # 1. Faculty
        fac_by_code = {}
        for f_dict in llm_data.get("faculty", []):
            f_code = (f_dict.get("code") or "").strip().upper()
            f_name = (f_dict.get("name") or "").strip()
            emp_id = (f_dict.get("employee_id") or "").strip()
            max_w = int(f_dict.get("max_workload") or 18)

            if not f_code and f_name:
                f_code = "".join([w[0] for w in f_name.replace("Dr.", "").replace("Prof.", "").split() if w]).upper()[:4]

            if f_code:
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
                counts["faculty"] += 1
                fac_by_code[f_code] = fac

        # 2. Student Groups & Batches
        groups_by_code = {g.group_code: g for g in self.db.query(StudentGroup).filter_by(academic_year_id=ay.id).all()}
        for cl_item in llm_data.get("classes", []):
            cl_name = str(cl_item.get("name") or "TY").strip().upper()
            cohort_code = f"{cl_name}_ALL"
            cohort_grp = groups_by_code.get(cohort_code)
            if not cohort_grp:
                cohort_grp = StudentGroup(
                    academic_year_id=ay.id,
                    group_type=GroupType.FULL_COHORT,
                    group_code=cohort_code,
                    group_name=f"{cl_name} All Students",
                    estimated_size=int(cl_item.get("student_count") or 72)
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

        # 3. Courses
        for c_dict in llm_data.get("courses", []):
            c_code = (c_dict.get("code") or "").strip().upper()
            c_name = (c_dict.get("name") or "").strip()
            c_class = str(c_dict.get("class_name") or "TY").strip().upper()
            th_hrs = int(c_dict.get("theory_hours") or 0)
            pr_hrs = int(c_dict.get("practical_hours") or 0)
            tut_hrs = int(c_dict.get("tutorial_hours") or 0)
            proj_hrs = int(c_dict.get("project_hours") or 0)

            if not c_code and c_name:
                c_code = "".join([w[0] for w in c_name.split() if w]).upper()[:6]

            if c_code:
                course = self.db.query(Course).filter_by(course_code=c_code).first()
                if not course:
                    course = Course(course_code=c_code, course_title=c_name or c_code, verification_status=VerificationStatus.VERIFIED)
                    self.db.add(course)
                    self.db.flush()
                counts["courses"] += 1

                cohort_grp = groups_by_code.get(f"{c_class}_ALL")
                offering = self.db.query(CourseOffering).filter_by(academic_year_id=ay.id, course_id=course.id).first()
                if not offering:
                    offering = CourseOffering(
                        academic_year_id=ay.id,
                        course_id=course.id,
                        student_group_id=cohort_grp.id if cohort_grp else None,
                        syllabus_weekly_lecture_hours=th_hrs,
                        syllabus_weekly_practical_hours=pr_hrs,
                        syllabus_weekly_project_hours=proj_hrs
                    )
                    self.db.add(offering)
                    self.db.flush()

                # Add Theory Component
                if th_hrs > 0:
                    th_comp = self.db.query(CourseComponent).filter_by(course_offering_id=offering.id, component_type=ComponentType.THEORY).first()
                    if not th_comp:
                        th_comp = CourseComponent(course_offering_id=offering.id, component_type=ComponentType.THEORY, total_component_hours=th_hrs)
                        self.db.add(th_comp)
                        self.db.flush()
                        pat = SessionPattern(course_component_id=th_comp.id, weekly_frequency=th_hrs, session_duration_minutes=60, is_consecutive_block=False)
                        self.db.add(pat)
                        self.db.flush()
                        for s_idx in range(1, th_hrs + 1):
                            self.db.add(SchedulingRequirement(
                                course_component_id=th_comp.id,
                                session_pattern_id=pat.id,
                                target_student_group_id=cohort_grp.id if cohort_grp else None,
                                session_index_in_week=s_idx,
                                verification_status=VerificationStatus.VERIFIED
                            ))

        # 4. Batchwise Lab & Project Allocations
        for item in llm_data.get("batchwise_allocations", []):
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
            offering = self.db.query(CourseOffering).filter_by(academic_year_id=ay.id, course_id=course.id).first()
            if not offering:
                offering = CourseOffering(
                    academic_year_id=ay.id,
                    course_id=course.id,
                    student_group_id=cohort_grp.id if cohort_grp else None,
                    syllabus_weekly_lecture_hours=0,
                    syllabus_weekly_practical_hours=10 if not is_proj else 0,
                    syllabus_weekly_project_hours=10 if is_proj else 0
                )
                self.db.add(offering)
                self.db.flush()

            splits = item.get("faculty_split_per_batch") or {}
            max_batch_hrs = 0
            for b_lbl, f_list in splits.items():
                if isinstance(f_list, list):
                    max_batch_hrs = max(max_batch_hrs, sum(int(f.get("hours", 0)) for f in f_list))
            if not max_batch_hrs:
                max_batch_hrs = 10 if is_proj else 2

            tot_hrs = int(item.get("total_hours_per_batch") or max_batch_hrs)
            duration_hrs = int(item.get("session_duration_hours") or (2 if tot_hrs >= 2 else tot_hrs))
            dur_mins = duration_hrs * 60
            num_sessions = int(item.get("total_sessions") or (tot_hrs // duration_hrs if duration_hrs > 0 else 1) or 1)

            comp_type = ComponentType.PROJECT if is_proj else ComponentType.PRACTICAL
            comp = self.db.query(CourseComponent).filter_by(course_offering_id=offering.id, component_type=comp_type).first()
            if not comp:
                comp = CourseComponent(course_offering_id=offering.id, component_type=comp_type, total_component_hours=tot_hrs)
                self.db.add(comp)
                self.db.flush()

            pat = self.db.query(SessionPattern).filter_by(course_component_id=comp.id).first()
            if not pat:
                pat = SessionPattern(course_component_id=comp.id, weekly_frequency=num_sessions, session_duration_minutes=dur_mins, is_consecutive_block=True)
                self.db.add(pat)
                self.db.flush()

            self.db.query(SchedulingRequirement).filter_by(course_component_id=comp.id).delete()
            self.db.query(TeachingAllocation).filter_by(course_component_id=comp.id).delete()
            self.db.flush()

            batch_labels = item.get("batches") or ["B1", "B2", "B3", "B4"]
            for s_idx in range(1, num_sessions + 1):
                for b_lbl in batch_labels:
                    b_grp = groups_by_code.get(f"{c_name}_{b_lbl}")
                    if b_grp:
                        self.db.add(SchedulingRequirement(
                            course_component_id=comp.id,
                            session_pattern_id=pat.id,
                            target_student_group_id=b_grp.id,
                            session_index_in_week=s_idx,
                            verification_status=VerificationStatus.VERIFIED
                        ))

            for b_lbl, f_list in splits.items():
                b_grp = groups_by_code.get(f"{c_name}_{b_lbl}")
                if b_grp and isinstance(f_list, list):
                    for f_entry in f_list:
                        f_code = (f_entry.get("faculty_code") or "").strip().upper()
                        f_hrs = int(f_entry.get("hours", duration_hrs))
                        f_obj = fac_by_code.get(f_code) or self.db.query(Faculty).filter_by(primary_code=f_code).first()
                        if f_obj:
                            self.db.add(TeachingAllocation(
                                course_component_id=comp.id,
                                faculty_id=f_obj.id,
                                target_student_group_id=b_grp.id,
                                allocated_weekly_hours=f_hrs,
                                is_primary_instructor=(f_hrs >= (tot_hrs / 2))
                            ))
                            counts["allocations"] += 1

        self.db.flush()

        # 5. Fixed Labs and Rooms
        for r_entry in llm_data.get("fixed_labs_and_rooms", []):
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

                # Find all matching courses and pin preferred_room_id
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
                if matched_courses:
                    counts["fixed_rooms"] += 1

                # Register SchedulingRule
                rule_code = f"FIXED_ROOM_{r_code}_{re.sub(r'[^A-Za-z0-9]', '', s_ref)[:8]}"
                rule = self.db.query(SchedulingRule).filter_by(rule_code=rule_code).first()
                if not rule:
                    rule = SchedulingRule(
                        rule_code=rule_code,
                        title=f"Fixed Laboratory: {s_ref} in {r_code}",
                        description=str(r_entry.get("reason") or f"Fixed room extracted from load sheet: {s_ref} -> {r_code}"),
                        category=RuleCategory.ROOM_CAPACITY_SUITABILITY,
                        scope=RuleScope.DATASET_SPECIFIC if project_id else RuleScope.GLOBAL,
                        severity=RuleSeverity.HARD_CONSTRAINT,
                        project_id=project_id,
                        is_active=True,
                        rule_logic={"type": "pin_room", "subject": s_ref, "room_code": r_code, "room_id": room.id}
                    )
                    self.db.add(rule)

        # 6. Written Constraints & Preferences
        for c_rule in llm_data.get("written_constraints", []):
            r_title = str(c_rule.get("title") or "Document Constraint").strip()
            r_type = str(c_rule.get("rule_type") or "general").strip()
            r_desc = str(c_rule.get("description") or "").strip()
            f_code = (c_rule.get("faculty_code") or "").strip().upper()
            day_val = (c_rule.get("day") or "").strip()

            rule_slug = re.sub(r'[^A-Za-z0-9]', '', r_title)[:12].upper()
            rule_code = f"DOC_RULE_{rule_slug}"
            s_rule = self.db.query(SchedulingRule).filter_by(rule_code=rule_code).first()
            if not s_rule:
                s_rule = SchedulingRule(
                    rule_code=rule_code,
                    title=r_title,
                    description=r_desc,
                    category=RuleCategory.FACULTY_AVAILABILITY if f_code else RuleCategory.CUSTOM_CONSTRAINT,
                    scope=RuleScope.DATASET_SPECIFIC if project_id else RuleScope.GLOBAL,
                    severity=RuleSeverity.SOFT_PREFERENCE,
                    project_id=project_id,
                    is_active=True,
                    rule_logic={"type": r_type, "faculty_code": f_code, "day": day_val, "raw_desc": r_desc}
                )
                self.db.add(s_rule)
                counts["constraints"] += 1

        # 7. Ambiguities & Clarifications
        ambiguities = llm_data.get("ambiguities") or []
        counts["ambiguities"] = len(ambiguities)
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

        self.db.commit()
        return counts

def convert_pdf_to_excel_load_sheet(pdf_path: str, output_excel_path: str) -> str:
    """Fallback: Transcribes PDF tables into an Excel staging sheet using pdfplumber."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Load Sheet"

    all_rows: List[List[Any]] = []

    with pdfplumber.open(pdf_path) as pdf:
        for page_idx, page in enumerate(pdf.pages):
            tables = page.extract_tables()
            if tables:
                for table in tables:
                    for row in table:
                        if not row:
                            continue
                        cleaned = [str(c).strip() if c is not None else "" for c in row]
                        if any(cleaned):
                            all_rows.append(cleaned)
            else:
                text = page.extract_text()
                if text:
                    for line in text.split("\n"):
                        parts = [p.strip() for p in re.split(r'\t|\s{2,}', line.strip()) if p.strip()]
                        if len(parts) >= 3:
                            all_rows.append(parts)

    if not all_rows:
        raise ValueError(f"No tabular academic load data could be extracted from PDF: '{os.path.basename(pdf_path)}'.")

    header_fill = PatternFill(start_color="1A365D", end_color="1A365D", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    for r_idx, row_data in enumerate(all_rows, start=1):
        for c_idx, val in enumerate(row_data, start=1):
            cell = ws.cell(row=r_idx, column=c_idx, value=val)
            if r_idx == 1:
                cell.fill = header_fill
                cell.font = header_font

    wb.save(output_excel_path)
    return output_excel_path

def run_pdf_normalization_pipeline(
    db: Session,
    pdf_path: str,
    year_label: str = "2026-27",
    semester: str = "SEM-I",
    dept_code: str = "IT",
    project_id: Optional[int] = None,
    append_mode: bool = False
) -> Dict[str, Any]:
    """
    Ingests and normalizes an official academic load sheet uploaded as a PDF (.pdf).
    Primary Engine: Google Gemini LLM via LLMPDFLoadSheetExtractor to comprehend the
    entire document, text notes, written constraints, fixed labs, and ambiguities.
    Fallback Engine: Table extraction and cell-by-cell normalization.
    """
    # 1. Department and Academic Year
    dept = db.query(Department).filter_by(dept_code=dept_code).first()
    if not dept:
        dept = Department(dept_code=dept_code, dept_name=f"Department of {dept_code}", hod_name="Head of Department")
        db.add(dept)
        db.flush()

    ay = db.query(AcademicYear).filter_by(year_label=year_label, semester=semester).first()
    if not ay:
        db.query(AcademicYear).update({"is_active": False})
        ay = AcademicYear(year_label=year_label, semester=semester, is_active=True)
        db.add(ay)
        db.flush()

    # 2. Primary: Full LLM PDF Comprehension
    llm_counts = None
    try:
        extractor = LLMPDFLoadSheetExtractor(db, pdf_path)
        llm_data = extractor.extract_with_llm()
        if llm_data:
            llm_counts = extractor.apply_pdf_llm_extractions(ay, dept, llm_data, project_id=project_id)
            print(f"[PDF Normalization] LLM successfully comprehended PDF: {llm_counts}")
    except Exception as e:
        print(f"[PDF Normalization] LLM comprehension notice (falling back to table staging): {e}")

    # 3. Fallback if LLM extraction did not apply
    if not llm_counts or (llm_counts.get("faculty", 0) == 0 and llm_counts.get("allocations", 0) == 0):
        staging_excel_path = pdf_path.rsplit(".", 1)[0] + "_staged_from_pdf.xlsx"
        convert_pdf_to_excel_load_sheet(pdf_path, staging_excel_path)
        result = run_normalization_pipeline(
            db=db,
            excel_path=staging_excel_path,
            year_label=year_label,
            semester=semester,
            dept_code=dept_code,
            project_id=project_id,
            append_mode=append_mode
        )
        result["pdf_source_path"] = pdf_path
        result["staged_excel_path"] = staging_excel_path
        return result

    return {
        "status": "SUCCESS",
        "academic_year": f"{year_label} {semester}",
        "engine": "GOOGLE_GEMINI_LLM_PDF_COMPREHENSION",
        "pdf_source_path": pdf_path,
        "faculty_loaded": llm_counts.get("faculty", 0),
        "teaching_allocations_extracted": llm_counts.get("allocations", 0),
        "fixed_rooms_assigned": llm_counts.get("fixed_rooms", 0),
        "constraints_extracted": llm_counts.get("constraints", 0),
        "ambiguities_raised": llm_counts.get("ambiguities", 0)
    }
