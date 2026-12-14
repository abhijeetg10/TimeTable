import os
import re
import json
import urllib.request
import openpyxl
from datetime import time
from typing import Dict, List, Any, Optional
from sqlalchemy.orm import Session
from app.core.config import settings
from app.models import (
    AcademicYear, TimetablePeriod, StudentGroup, StudentGroupMembership, GroupType,
    Department, Faculty, FacultyAlias, FacultyAvailability, FacultyType,
    Course, CourseOffering, CourseComponent, SessionPattern, ComponentType,
    TeachingAllocation, SchedulingRequirement,
    ProjectActivity, ProjectGroup,
    CentralSlot, CentralSlotScope,
    Room, RoomCapability,
    ExcelSourceRecord, VerificationFlag, VerificationStatus
)
from app.models.academic_review import (
    AcademicRequirementItem, RequirementStatus, AcademicSessionType
)
from app.core.curriculum_config import curriculum_config

def call_llm_loadsheet_analyzer(sample_rows_text: str, dept_code: str = "IT") -> Optional[Dict[str, Any]]:
    """
    LLM Reasoning Agent: Analyzes faculty load sheet rows, identifying central slots,
    project slots, and special cohort constraints dynamically using Google Gemini LLM with zero hardcoded rules.
    """
    api_key = settings.GEMINI_API_KEY
    if not api_key:
        return None

    models = ["gemini-3-flash-preview", "gemini-flash-latest"]
    prompt = f"""You are an enterprise AI Timetable Expert for university academic workload analysis.
Analyze the following load sheet text dynamically for Department: '{dept_code}'.

LOAD SHEET TEXT:
{sample_rows_text}

TASK:
./4. Identify Program Electives (PE) / Professional Electives where students choose among options (e.g. Data Mining and Block Chain Technology), and group them into their respective elective tracks (e.g. PE-I, PE-II) with their parallel options and batches (PE1, PE2).

Return a valid JSON object with keys:
- "central_slot_courses": list of course titles/codes that are institutional central slots
- "project_courses": list of course titles/codes that are project guidance activities
- "service_courses": list of course titles/codes that are external service loads
- "program_electives": list of objects, each with:
    {{"track_code": "PE-II", "cohort": "TY", "options": [{{"course_code": "PE_OPT1", "title": "Elective Choice A", "batch": "PE1"}}, {{"course_code": "PE_OPT2", "title": "Elective Choice B", "batch": "PE2"}}]}}

Respond strictly with valid raw JSON, without any markdown formatting or commentary.
"""
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.1, "maxOutputTokens": 1024}
    }

    for m in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent?key={api_key}"
        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                candidates = data.get("candidates", [])
                if candidates:
                    parts = candidates[0].get("content", {}).get("parts", [])
                    if parts:
                        text_resp = parts[0].get("text", "").strip()
                        text_resp = re.sub(r"^```(?:json)?\s*", "", text_resp)
                        text_resp = re.sub(r"\s*```$", "", text_resp)
                        parsed = json.loads(text_resp)
                        if isinstance(parsed, dict):
                            return parsed
        except Exception:
            continue
    return None

def log_cell(db: Session, filename: str, sheet_name: str, r: int, c: int, val) -> ExcelSourceRecord:
    coord = f"R{r:02d}C{c:02d}"
    record = ExcelSourceRecord(
        source_filename=filename,
        worksheet_name=sheet_name,
        cell_row=r,
        cell_col=c,
        cell_coordinate=coord,
        raw_value=str(val) if val is not None else "",
        extracted_data_type=type(val).__name__ if val is not None else "None"
    )
    db.add(record)
    db.flush()
    return record

def resolve_target_worksheet(wb: openpyxl.Workbook, keywords: List[str]):
    """Fuzzy sheet finder that matches against case-insensitive keywords and trimmed spaces."""
    for name in wb.sheetnames:
        clean = name.strip().upper()
        for kw in keywords:
            if kw.upper() in clean:
                return wb[name], name
    # Default to first sheet
    return wb.active, wb.sheetnames[0]

def detect_table_structure(ws: openpyxl.worksheet.worksheet.Worksheet):
    """Dynamically detects the header row and maps columns for any faculty load sheet format."""
    header_row = 1
    col_map = {}

    for r in range(1, min(15, ws.max_row + 1)):
        row_vals = [str(ws.cell(r, c).value or "").strip() for c in range(1, min(25, ws.max_column + 1))]
        row_upper = [v.upper() for v in row_vals]

        has_sub = any("SUBJECT" in v or "COURSE" in v for v in row_upper)
        has_fac = any("FACULTY" in v or "TEACHER" in v or "NAME" in v for v in row_upper)

        if has_sub and has_fac:
            header_row = r
            for c_idx, v in enumerate(row_upper, start=1):
                if any(k in v for k in ["S. NO", "S.NO", "S. N.", "SR. NO", "SERIAL"]) and "s_no" not in col_map:
                    col_map["s_no"] = c_idx
                elif any(k in v for k in ["EMP ID", "EMPID", "EMPLOYEE"]) and "emp_id" not in col_map:
                    col_map["emp_id"] = c_idx
                elif any(k in v for k in ["ABBR", "INITIAL"]) and "abbr" not in col_map:
                    col_map["abbr"] = c_idx
                elif any(k in v for k in ["FACULTY", "TEACHER"]) and "fac" not in col_map:
                    col_map["fac"] = c_idx
                elif any(k in v for k in ["SUBJECT", "COURSE NAME", "TITLE"]) and "sub" not in col_map:
                    col_map["sub"] = c_idx
                elif any(k in v for k in ["COURSE CODE", "SUB CODE", "CODE"]) and "code" not in col_map:
                    col_map["code"] = c_idx
                elif any(k in v for k in ["CLASS", "YEAR", "COHORT"]) and "class" not in col_map:
                    col_map["class"] = c_idx
                elif v in ["L", "TH", "THEORY", "LECTURE"] and "L" not in col_map:
                    col_map["L"] = c_idx
                elif v in ["P", "PR", "PRACTICAL", "LAB"] and "P" not in col_map:
                    col_map["P"] = c_idx
                elif any(k in v for k in ["IP", "RI", "EI"]) and "ip" not in col_map:
                    col_map["ip"] = c_idx
                elif any(k in v for k in ["PROJ", "PROJECT", "CAPSTONE"]) and "proj" not in col_map:
                    col_map["proj"] = c_idx
                elif any(k in v for k in ["BATCH", "SEC", "SECTION"]) and "batch" not in col_map:
                    col_map["batch"] = c_idx
                elif any(k in v for k in ["TOTAL"]) and "total" not in col_map:
                    col_map["total"] = c_idx
            break

    if "sub" not in col_map: col_map["sub"] = 5
    if "fac" not in col_map: col_map["fac"] = 4
    if "code" not in col_map: col_map["code"] = 6
    if "class" not in col_map: col_map["class"] = 7
    if "L" not in col_map: col_map["L"] = 8
    if "P" not in col_map: col_map["P"] = 9

    return header_row, col_map

def parse_batchwise_lab_matrix(ws, db: Session, ay: AcademicYear, dept: Department, fac_map: dict, group_map: dict) -> int:
    """
    Parses the 'Batchwise Lab Allocation' matrix from the worksheet dynamically.
    Identifies multi-batch practicals and capstone project courses:
    - Multiple parallel batches per class (e.g. B1, B2, B3, B4).
    - Faculty load balance and batch synchronizations.
    """
    matrix_data = {}
    current_class = None
    batch_headers = []

    # 1. Locate matrix start column dynamically
    start_col = None
    for r in range(1, min(25, ws.max_row + 1)):
        for c in range(1, min(35, ws.max_column - 1)):
            val = str(ws.cell(r, c).value or "").strip().upper()
            if "BATCHWISE" in val or "BATCH" in val:
                start_col = c
                break
        if start_col:
            break
    if not start_col:
        start_col = 15

    for r in range(1, ws.max_row + 1):
        c_lead = str(ws.cell(r, start_col).value or "").strip()
        if c_lead.upper() in ["SY", "TY", "BTECH", "FY", "MTECH"]:
            current_class = c_lead.upper()
            batch_headers = [str(ws.cell(r, start_col + offset).value or "").strip().upper() for offset in range(1, 8)]
            batch_headers = [b for b in batch_headers if b and not b.startswith("=")]
            if not batch_headers:
                batch_headers = [f"B{idx}" for idx in range(1, 5)]
            matrix_data[current_class] = {"batches": batch_headers, "rows": []}
        elif current_class and c_lead and not c_lead.startswith("="):
            fac_vals = [str(ws.cell(r, start_col + offset).value or "").strip().upper() for offset in range(1, len(batch_headers) + 1)]
            matrix_data[current_class]["rows"].append((c_lead, fac_vals))
        elif not c_lead and current_class and r > 30:
            current_class = None

    added_allocs_count = 0

    for cl_name, cl_data in matrix_data.items():
        b_names = cl_data["batches"]
        cohort_prefix = f"{cl_name}_ALL"
        target_cohort = group_map.get(cohort_prefix) or db.query(StudentGroup).filter_by(academic_year_id=ay.id, group_code=cohort_prefix).first()

        # Find or create child batch groups
        batch_groups = []
        for b_lbl in b_names:
            b_code = f"{cl_name}_{b_lbl}"
            b_grp = group_map.get(b_code) or db.query(StudentGroup).filter_by(academic_year_id=ay.id, group_code=b_code).first()
            if not b_grp:
                b_grp = StudentGroup(
                    academic_year_id=ay.id,
                    group_type=GroupType.PRACTICAL_BATCH,
                    group_code=b_code,
                    group_name=f"{cl_name} Batch {b_lbl}",
                    estimated_size=18
                )
                db.add(b_grp)
                db.flush()
                if target_cohort:
                    db.add(StudentGroupMembership(parent_group_id=target_cohort.id, child_group_id=b_grp.id))
                group_map[b_code] = b_grp
            batch_groups.append(b_grp)

        # Check for Project rows dynamically from matrix rows
        proj_rows = [r for r in cl_data["rows"] if any(k in r[0].upper() for k in ["PROJECT", "CAPSTONE", "MINI"])]
        if proj_rows:
            proj_title = proj_rows[0][0].strip()
            # Dynamic course lookup
            course = db.query(Course).filter(Course.course_title.ilike(f"%{proj_title}%")).first()
            if not course:
                course = db.query(Course).filter(Course.course_title.ilike("%PROJECT%")).first()
            if not course:
                clean_code = f"PR_{cl_name}"
                course = Course(course_code=clean_code, course_title=proj_title, verification_status=VerificationStatus.VERIFIED)
                db.add(course)
                db.flush()
            else:
                clean_code = course.course_code

            offering = db.query(CourseOffering).filter_by(academic_year_id=ay.id, course_id=course.id).first()
            if not offering:
                offering = CourseOffering(
                    academic_year_id=ay.id,
                    course_id=course.id,
                    student_group_id=target_cohort.id if target_cohort else batch_groups[0].id,
                    syllabus_weekly_lecture_hours=0,
                    syllabus_weekly_practical_hours=0,
                    syllabus_weekly_project_hours=10
                )
                db.add(offering)
                db.flush()

            proj_comp = db.query(CourseComponent).filter_by(
                course_offering_id=offering.id,
                component_type=ComponentType.PROJECT
            ).first()
            if not proj_comp:
                proj_comp = CourseComponent(
                    course_offering_id=offering.id,
                    component_type=ComponentType.PROJECT,
                    total_component_hours=10
                )
                db.add(proj_comp)
                db.flush()

            pat = db.query(SessionPattern).filter_by(course_component_id=proj_comp.id).first()
            if not pat:
                pat = SessionPattern(
                    course_component_id=proj_comp.id,
                    weekly_frequency=len(proj_rows),
                    session_duration_minutes=120,
                    is_consecutive_block=True
                )
                db.add(pat)
                db.flush()
            else:
                pat.weekly_frequency = len(proj_rows)
                pat.session_duration_minutes = 120
                pat.is_consecutive_block = True

            # Replace old single-cohort requirements and allocations
            db.query(SchedulingRequirement).filter_by(course_component_id=proj_comp.id).delete()
            db.query(TeachingAllocation).filter_by(course_component_id=proj_comp.id).delete()
            db.flush()

            # Create 5 continuous 2-hour requirements for each of the 4 batches
            num_sessions = len(proj_rows)
            for s_idx in range(1, num_sessions + 1):
                for b_grp in batch_groups:
                    db.add(SchedulingRequirement(
                        course_component_id=proj_comp.id,
                        session_pattern_id=pat.id,
                        target_student_group_id=b_grp.id,
                        session_index_in_week=s_idx,
                        verification_status=VerificationStatus.VERIFIED
                    ))

            # Create TeachingAllocation records from the matrix rows (3 sessions = 6h, 2 sessions = 4h)
            for b_idx, b_grp in enumerate(batch_groups):
                fac_counts = {}
                for r_idx, (s_name, fac_per_b) in enumerate(proj_rows):
                    if b_idx < len(fac_per_b):
                        f_abbr = fac_per_b[b_idx].strip().upper()
                        f_obj = fac_map.get(f_abbr) or db.query(Faculty).filter_by(primary_code=f_abbr).first()
                        if f_obj:
                            fac_counts[f_obj.id] = fac_counts.get(f_obj.id, 0) + 1

                for f_id, count in fac_counts.items():
                    alloc_hrs = count * 2
                    db.add(TeachingAllocation(
                        course_component_id=proj_comp.id,
                        faculty_id=f_id,
                        target_student_group_id=b_grp.id,
                        allocated_weekly_hours=alloc_hrs,
                        is_primary_instructor=(count >= 3)
                    ))
                    added_allocs_count += 1

        # Process regular lab rows from the batchwise matrix
        lab_rows = [r for r in cl_data["rows"] if r not in proj_rows]
        for lab_title, fac_per_b in lab_rows:
            if not lab_title:
                continue
            l_course = db.query(Course).filter(Course.course_title.ilike(f"%{lab_title.strip()}%")).first()
            if not l_course:
                continue
            l_offering = db.query(CourseOffering).filter_by(academic_year_id=ay.id, course_id=l_course.id).first()
            if not l_offering:
                continue
            l_comp = db.query(CourseComponent).filter_by(
                course_offering_id=l_offering.id,
                component_type=ComponentType.PRACTICAL
            ).first()
            if not l_comp:
                continue

            for b_idx, b_grp in enumerate(batch_groups):
                if b_idx < len(fac_per_b):
                    f_abbr = fac_per_b[b_idx].strip().upper()
                    f_obj = fac_map.get(f_abbr) or db.query(Faculty).filter_by(primary_code=f_abbr).first()
                    if f_obj:
                        existing_alloc = db.query(TeachingAllocation).filter_by(
                            course_component_id=l_comp.id,
                            target_student_group_id=b_grp.id,
                            faculty_id=f_obj.id
                        ).first()
                        if not existing_alloc:
                            db.add(TeachingAllocation(
                                course_component_id=l_comp.id,
                                faculty_id=f_obj.id,
                                target_student_group_id=b_grp.id,
                                allocated_weekly_hours=2,
                                is_primary_instructor=True
                            ))
                            added_allocs_count += 1

    return added_allocs_count

def run_normalization_pipeline(
    db: Session,
    excel_path: str = None,
    year_label: str = "2026-27",
    semester: str = "SEM-I",
    dept_code: str = "IT",
    project_id: Optional[int] = None,
    append_mode: bool = False
) -> dict:
    if not excel_path:
        excel_path = settings.DEFAULT_EXCEL_PATH

    filename = os.path.basename(excel_path)
    wb = openpyxl.load_workbook(excel_path, data_only=True)
    try:
        wb_formula = openpyxl.load_workbook(excel_path, data_only=False)
    except Exception:
        wb_formula = None

    # 1. Department
    dept = db.query(Department).filter_by(dept_code=dept_code).first()
    if not dept:
        dept = Department(
            dept_code=dept_code,
            dept_name=f"Department of {dept_code}",
            hod_name="Head of Department"
        )
        db.add(dept)
        db.flush()

    # 2. Academic Year
    ay = db.query(AcademicYear).filter_by(year_label=year_label, semester=semester).first()
    if not ay:
        db.query(AcademicYear).update({"is_active": False})
        ay = AcademicYear(year_label=year_label, semester=semester, is_active=True)
        db.add(ay)
        db.flush()

    # 3. Timetable Periods (Standard university 6-period grid)
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
    periods_def = [
        (1, time(10, 0), time(11, 0), 60, False, None),
        (2, time(11, 0), time(12, 0), 60, False, None),
        (3, time(12, 45), time(13, 45), 60, False, None),
        (4, time(13, 45), time(14, 45), 60, False, None),
        (5, time(15, 0), time(16, 0), 60, False, None),
        (6, time(16, 0), time(17, 0), 60, False, None),
    ]

    for day in days:
        for p_num, s_time, e_time, dur, is_b, lbl in periods_def:
            exists = db.query(TimetablePeriod).filter_by(academic_year_id=ay.id, day_of_week=day, period_number=p_num).first()
            if not exists:
                p = TimetablePeriod(
                    academic_year_id=ay.id,
                    period_number=p_num,
                    start_time=s_time,
                    end_time=e_time,
                    duration_minutes=dur,
                    is_break=is_b,
                    break_label=lbl,
                    day_of_week=day
                )
                db.add(p)
    db.flush()

        # 4. Resolve Faculty Load Sheet dynamically
    ws_fac, sheet_name = resolve_target_worksheet(
        wb,
        ["LOADSHEET", "LOAD SHEET", "FACULTY LOAD", "TEACHING LOAD", "LOAD", "2026-27-FACULTY LOAD"]
    )
    ws_fac_formula = wb_formula[sheet_name] if (wb_formula and sheet_name in wb_formula.sheetnames) else None
    header_row, col_map = detect_table_structure(ws_fac)

    # 5. Detect Right-Side Batchwise Lab & Project Matrix Dynamically
    batchwise_labs = {} # (class_code, clean_name) -> { "subj_name": str, "batches": { batch_name: fac, ... } }
    proj_matrix = {}    # class_code -> { subj_name: { batch_name: { fac: hours } } }
    has_matrix = False
    matrix_batch_cols = []
    matrix_header_row = None
    subj_col = None

    # Scan dynamically for row containing consecutive batch identifiers using strict batch validation
    for r in range(1, min(25, ws_fac.max_row + 1)):
        row_batches = []
        for c in range(1, min(40, ws_fac.max_column + 1)):
            raw_val = ws_fac.cell(r, c).value
            if curriculum_config.is_valid_batch_header(raw_val):
                row_batches.append((c, str(raw_val).strip().upper()))
        if len(row_batches) >= 2:
            matrix_batch_cols = row_batches
            matrix_header_row = r
            subj_col = row_batches[0][0] - 1
            break

    detected_batches = [b_lbl for _, b_lbl in matrix_batch_cols] if matrix_batch_cols else [f"B{i}" for i in range(1, 5)]

    if matrix_batch_cols and subj_col and subj_col >= 1:
        # Pre-index left-table (course_name -> class_code) so matrix rows without a section divider
        # inherit their true class from the left table instead of bleeding from the previous class.
        left_course_class_map = {}
        for lr in range(header_row + 1, ws_fac.max_row + 1):
            l_sub = ws_fac.cell(lr, col_map.get("sub", 5)).value if "sub" in col_map else None
            l_cls = ws_fac.cell(lr, col_map.get("class", 7)).value if "class" in col_map else None
            if l_sub and l_cls:
                clean_l = re.sub(r'[^A-Za-z0-9]+', '', str(l_sub).upper())
                cls_u = str(l_cls).strip().upper()
                if clean_l and cls_u:
                    left_course_class_map[clean_l] = cls_u

        curr_cl = "SY"
        for r in range(matrix_header_row, min(matrix_header_row + 35, ws_fac.max_row + 1)):
            c_val = ws_fac.cell(r, subj_col).value
            c_str = str(c_val or "").strip().upper()
            if any(k == c_str or c_str.startswith(k + " ") or c_str.startswith(k + ".") for k in ["TY", "SY", "BTECH", "FY", "MTECH", "BE", "ME", "CLASS", "YEAR", "SEM"]):
                curr_cl = next(k for k in ["TY", "SY", "BTECH", "FY", "MTECH", "BE", "ME", "CLASS", "YEAR", "SEM"] if k == c_str or c_str.startswith(k + " ") or c_str.startswith(k + "."))
                continue
            if not c_val or c_str.startswith("="):
                continue

            subj_name = str(c_val).strip()
            clean_m = re.sub(r'[^A-Za-z0-9]+', '', subj_name.upper())
            resolved_cl = left_course_class_map.get(clean_m)
            if not resolved_cl and len(clean_m) >= 5:
                for lk, lcl in left_course_class_map.items():
                    if clean_m in lk or lk in clean_m:
                        resolved_cl = lcl
                        break
            row_cl = resolved_cl or curr_cl

            batch_facs = {}
            for col_idx, b_label in matrix_batch_cols:
                fac_code = str(ws_fac.cell(r, col_idx).value or "").strip().upper()
                if fac_code and fac_code not in ["-", "NIL", "NONE", ""]:
                    batch_facs[b_label] = fac_code

            if batch_facs:
                has_matrix = True
                is_project = any(k in subj_name.upper() for k in ["PROJECT", "CAPSTONE", "DISSERTATION", "MINI-PROJ"])
                if is_project:
                    proj_matrix.setdefault(row_cl, {})
                    proj_matrix[row_cl].setdefault(subj_name, {})
                    for b_label, f_code in batch_facs.items():
                        proj_matrix[row_cl][subj_name].setdefault(b_label, {})
                        proj_matrix[row_cl][subj_name][b_label][f_code] = proj_matrix[row_cl][subj_name][b_label].get(f_code, 0) + 2
                else:
                    clean_s = "".join([c for c in subj_name.upper() if c.isalnum()])
                    batchwise_labs[(row_cl, clean_s)] = {
                        "subj_name": subj_name,
                        "batches": batch_facs
                    }

    # 6. Student Groups registry (using detected batches from the sheet)
    group_map = {g.group_code: g for g in db.query(StudentGroup).filter_by(academic_year_id=ay.id).all()}
    for cl in ["SY", "TY", "BTECH", "FY", "MTECH"]:
        full_grp_code = f"{cl}_ALL"
        full_grp = group_map.get(full_grp_code)
        if not full_grp:
            full_grp = StudentGroup(
                academic_year_id=ay.id,
                group_type=GroupType.FULL_COHORT,
                group_code=full_grp_code,
                group_name=f"{cl} All Students",
                estimated_size=60
            )
            db.add(full_grp)
            db.flush()
            group_map[full_grp_code] = full_grp

        for b in detected_batches:
            b_code = f"{cl}_{b}"
            b_grp = group_map.get(b_code)
            if not b_grp:
                b_grp = StudentGroup(
                    academic_year_id=ay.id,
                    group_type=GroupType.PRACTICAL_BATCH,
                    group_code=b_code,
                    group_name=f"{cl} Batch {b}",
                    estimated_size=18
                )
                db.add(b_grp)
                db.flush()
                db.add(StudentGroupMembership(parent_group_id=full_grp.id, child_group_id=b_grp.id))
                group_map[b_code] = b_grp

    # 7. Purge previous course offerings, components, allocations, review items scoped to project_id (unless appending additional sheets)
    if not append_mode:
        if project_id:
            existing_offerings = db.query(CourseOffering).filter_by(project_id=project_id).all()
            db.query(AcademicRequirementItem).filter_by(project_id=project_id).delete(synchronize_session=False)
        else:
            existing_offerings = db.query(CourseOffering).filter_by(academic_year_id=ay.id).all()

        if existing_offerings:
            off_ids = [o.id for o in existing_offerings]
            comps = db.query(CourseComponent).filter(CourseComponent.course_offering_id.in_(off_ids)).all()
            if comps:
                c_ids = [c.id for c in comps]
                db.query(SchedulingRequirement).filter(SchedulingRequirement.course_component_id.in_(c_ids)).delete(synchronize_session=False)
                db.query(TeachingAllocation).filter(TeachingAllocation.course_component_id.in_(c_ids)).delete(synchronize_session=False)
                db.query(SessionPattern).filter(SessionPattern.course_component_id.in_(c_ids)).delete(synchronize_session=False)
                db.query(CourseComponent).filter(CourseComponent.id.in_(c_ids)).delete(synchronize_session=False)
            db.query(CourseOffering).filter(CourseOffering.id.in_(off_ids)).delete(synchronize_session=False)
            db.flush()

    # =========================================================================
    # AUTHORITATIVE EXTRACTION (Matrix-assisted for RIT SEM-II Load Sheet)
    # =========================================================================
    extracted_allocations_count = 0
    fac_map = {}
    courses_map = {c.course_code: c for c in db.query(Course).all()}

    def get_or_create_course(c_code: str, c_name: str) -> Course:
        if not c_code:
            c_code = "".join([w[0] for w in c_name.split() if w]).upper()[:6]
        if c_code not in courses_map:
            course = Course(course_code=c_code, course_title=c_name)
            db.add(course)
            db.flush()
            courses_map[c_code] = course
        return courses_map[c_code]

    if has_matrix and batchwise_labs:
        # 1. Parse Left-Side Faculty Blocks (Rows 8 to 72)
        faculties_data = []
        current_fac = None

        for r in range(header_row + 1, ws_fac.max_row + 1):
            s_no = ws_fac.cell(r, col_map.get("s_no", 1)).value if "s_no" in col_map else ws_fac.cell(r, 1).value
            emp_id = ws_fac.cell(r, col_map.get("emp_id", 2)).value if "emp_id" in col_map else (ws_fac.cell(r, 2).value if "abbr" in col_map else None)
            code = ws_fac.cell(r, col_map["abbr"]).value if "abbr" in col_map else None
            name = ws_fac.cell(r, col_map["fac"]).value if "fac" in col_map else ws_fac.cell(r, 4).value

            subj = ws_fac.cell(r, col_map.get("sub", 5)).value if "sub" in col_map else None
            c_code = ws_fac.cell(r, col_map.get("code", 6)).value if "code" in col_map else None
            cls = ws_fac.cell(r, col_map.get("class", 7)).value if "class" in col_map else None
            l_val = ws_fac.cell(r, col_map.get("L", 8)).value if "L" in col_map else None
            p_val = ws_fac.cell(r, col_map.get("P", 9)).value if "P" in col_map else None
            ip_val = ws_fac.cell(r, col_map.get("ip", 10)).value if "ip" in col_map else None
            proj_val = ws_fac.cell(r, col_map.get("proj", 11)).value if "proj" in col_map else None
            tot12 = ws_fac.cell(r, col_map.get("total", 12)).value if "total" in col_map else ws_fac.cell(r, 12).value

            # Derive faculty initials/code if missing (e.g. from faculty name)
            if not code and name:
                clean_n = re.sub(r'\(.*?\)', '', str(name)).strip()
                words = [w for w in re.split(r'[^a-zA-Z]+', clean_n) if len(w) > 0 and w.lower() not in ["dr", "prof", "mr", "mrs", "ms", "phd"]]
                code = "".join(w[0] for w in words).upper()[:4]

            # Structural formula anomaly check (range formulas, column sums, or exceeding period capacity)
            for c_key in ["P", "L", "ip", "proj"]:
                if c_key in col_map:
                    c_col = col_map[c_key]
                    c_raw = ws_fac.cell(r, c_col).value
                    is_formula_anomaly = False
                    anomaly_reason = ""

                    # 1. Structural check via non-evaluated formula text in openpyxl
                    if ws_fac_formula is not None:
                        formula_str = str(ws_fac_formula.cell(r, c_col).value or "").strip()
                        if formula_str.startswith("=") and ("SUM(" in formula_str.upper() or ":" in formula_str):
                            is_formula_anomaly = True
                            anomaly_reason = f"Contains range aggregation formula '{formula_str}'"

                    # 2. Structural capacity threshold check derived from weekly timetable capacity
                    try:
                        if c_raw is not None and float(c_raw) > curriculum_config.max_weekly_period_capacity:
                            is_formula_anomaly = True
                            anomaly_reason = f"Value {c_raw} exceeds max weekly period capacity ({curriculum_config.max_weekly_period_capacity} periods)"
                    except (ValueError, TypeError):
                        pass

                    if is_formula_anomaly:
                        db.add(VerificationFlag(
                            entity_table="excel_source_records",
                            entity_id=r,
                            field_name=f"cell_R{r:02d}C{c_col:02d}",
                            flag_type="EXCEL_FORMULA_ANOMALY",
                            verification_status=VerificationStatus.NEEDS_CONFIRMATION,
                            system_notes=f"Cell at row {r}, column {c_col} {anomaly_reason} typical of an embedded column sum. Reconciled using stated total and row items."
                        ))

            # Check for aggregate / summary row sitting within or under faculty blocks
            is_summary_row = curriculum_config.is_summary_row(s_no, name, subj, c_code)
            if is_summary_row:
                db.add(VerificationFlag(
                    entity_table="excel_source_records",
                    entity_id=r,
                    field_name=f"row_{r}",
                    flag_type="EXCEL_FORMULA_ANOMALY",
                    verification_status=VerificationStatus.NEEDS_CONFIRMATION,
                    system_notes=f"Row {r} contains an aggregate/subtotal marker ({subj or s_no}) and was excluded from individual faculty teaching loads."
                ))
                continue

            if code or name or (s_no and str(s_no).strip().replace('.', '').isdigit()):
                f_code = str(code or "").strip().upper()
                f_name = str(name or "").strip()
                if current_fac:
                    faculties_data.append(current_fac)
                
                stated_l = int(float(tot12)) if tot12 is not None else 0
                if stated_l == 0:
                    db.add(VerificationFlag(
                        entity_table="faculty",
                        entity_id=0,
                        field_name="max_weekly_load_hours",
                        flag_type="FACULTY_WORKLOAD_UNSPECIFIED",
                        verification_status=VerificationStatus.NEEDS_CONFIRMATION,
                        system_notes=f"Faculty {f_code} ({f_name}) has no workload specified in Column L."
                    ))

                current_fac = {
                    "s_no": s_no,
                    "emp_id": str(emp_id or "").strip(),
                    "code": f_code,
                    "name": f_name,
                    "stated_col_l": stated_l,
                    "rows": []
                }

            def to_int(v):
                if v is None or str(v).strip() in ['-', '', 'None']: return 0
                try: return int(float(v))
                except: return 0

            l_h = to_int(l_val)
            p_h = to_int(p_val)
            ip_h = to_int(ip_val)
            proj_h = to_int(proj_val)

            if current_fac and (subj or c_code or l_h or p_h or ip_h or proj_h):
                current_fac["rows"].append({
                    "row_num": r,
                    "course_code": str(c_code or "").strip(),
                    "course_name": str(subj or "").strip(),
                    "class_code": str(cls or "").strip().upper(),
                    "L": l_h,
                    "P": p_h,
                    "IP": ip_h,
                    "Proj": proj_h,
                    "stated_col_l": current_fac["stated_col_l"]
                })

        if current_fac:
            faculties_data.append(current_fac)

        # 2. Register Faculty in DB
        for fd in faculties_data:
            f_code = fd["code"]
            fac_obj = db.query(Faculty).filter_by(primary_code=f_code).first()
            if not fac_obj:
                fac_obj = Faculty(
                    department_id=dept.id,
                    primary_code=f_code,
                    full_name=fd["name"] or f_code,
                    faculty_type=FacultyType.CORE,
                    max_weekly_load_hours=fd["stated_col_l"] if fd["stated_col_l"] > 0 else 20
                )
                db.add(fac_obj)
                db.flush()
            else:
                fac_obj.max_weekly_load_hours = fd["stated_col_l"] if fd["stated_col_l"] > 0 else fac_obj.max_weekly_load_hours
            fac_map[f_code] = fac_obj

        # 3. Process Theory and Floating Tracks from Left Table
        for fd in faculties_data:
            f_code = fd["code"]
            fac_obj = fac_map[f_code]

            for r_item in fd["rows"]:
                c_code = r_item["course_code"]
                c_name = r_item["course_name"]
                cls_code = r_item["class_code"]
                l_h = r_item["L"]
                p_h = r_item["P"]
                ip_h = r_item["IP"]
                proj_h = r_item["Proj"]
                r_num = r_item["row_num"]

                c_upper = c_name.upper()
                code_upper = c_code.upper()
                is_ure = curriculum_config.is_ure(c_name) or curriculum_config.is_ure(c_code)
                is_iip = curriculum_config.is_iip(c_name) or curriculum_config.is_iip(c_code)
                is_ed = curriculum_config.is_ed(c_name) or curriculum_config.is_ed(c_code)

                course = get_or_create_course(c_code, c_name)
                cohort_grp = group_map.get(f"{cls_code}_ALL") or group_map.get("TY_ALL")

                # Theory Component
                if l_h > 0:
                    offering = db.query(CourseOffering).filter_by(
                        project_id=project_id, course_id=course.id, student_group_id=cohort_grp.id
                    ).first() if project_id else db.query(CourseOffering).filter_by(
                        academic_year_id=ay.id, course_id=course.id, student_group_id=cohort_grp.id
                    ).first()
                    
                    if not offering:
                        offering = CourseOffering(
                            project_id=project_id,
                            academic_year_id=ay.id,
                            course_id=course.id,
                            student_group_id=cohort_grp.id,
                            syllabus_weekly_lecture_hours=l_h
                        )
                        db.add(offering)
                        db.flush()

                    th_comp = db.query(CourseComponent).filter_by(
                        course_offering_id=offering.id, component_type=ComponentType.THEORY
                    ).first()
                    if not th_comp:
                        th_comp = CourseComponent(
                            course_offering_id=offering.id,
                            component_type=ComponentType.THEORY,
                            total_component_hours=l_h
                        )
                        db.add(th_comp)
                        db.flush()
                        pat = SessionPattern(
                            course_component_id=th_comp.id,
                            weekly_frequency=l_h,
                            session_duration_minutes=60,
                            is_consecutive_block=False
                        )
                        db.add(pat)
                        db.flush()
                        for s_idx in range(1, l_h + 1):
                            db.add(SchedulingRequirement(
                                project_id=project_id,
                                course_component_id=th_comp.id,
                                session_pattern_id=pat.id,
                                target_student_group_id=cohort_grp.id,
                                session_index_in_week=s_idx
                            ))

                    alloc = db.query(TeachingAllocation).filter_by(
                        project_id=project_id, course_component_id=th_comp.id, faculty_id=fac_obj.id
                    ).first()
                    if not alloc:
                        db.add(TeachingAllocation(
                            project_id=project_id,
                            course_component_id=th_comp.id,
                            faculty_id=fac_obj.id,
                            target_student_group_id=cohort_grp.id,
                            allocated_weekly_hours=l_h,
                            is_primary_instructor=True
                        ))
                        extracted_allocations_count += 1

                    s_type = AcademicSessionType.OPEN_ELECTIVE if "OE" in c_code else AcademicSessionType.THEORY
                    if project_id:
                        db.add(AcademicRequirementItem(
                            project_id=project_id,
                            academic_year_id=ay.id,
                            course_code=course.course_code,
                            course_name=course.course_title,
                            faculty_id=fac_obj.id,
                            faculty_name=fac_obj.full_name,
                            faculty_code=fac_obj.primary_code,
                            class_code=cls_code,
                            batch_code="ALL",
                            student_group_id=cohort_grp.id,
                            session_type=s_type,
                            theory_hours=l_h,
                            practical_hours=0,
                            tutorial_hours=0,
                            total_hours=l_h,
                            requirement_status=RequirementStatus.COMPULSORY,
                            is_active=True,
                            original_data={"sheet_row": r_num, "source_cell": f"E{r_num}:K{r_num}", "sheet_col_l": fd["stated_col_l"]}
                        ))

                # Floating Tracks (URE/RI, IIP, ED)
                if (is_ure or is_iip or is_ed) and project_id:
                    fl_type = AcademicSessionType.URE if is_ure else (AcademicSessionType.IIP if is_iip else AcademicSessionType.PROJECT)
                    fl_h = ip_h if ip_h > 0 else (p_h if p_h > 0 else (8 if is_ure else 2))
                    db.add(AcademicRequirementItem(
                        project_id=project_id,
                        academic_year_id=ay.id,
                        course_code=course.course_code,
                        course_name=course.course_title,
                        faculty_id=fac_obj.id,
                        faculty_name=fac_obj.full_name,
                        faculty_code=fac_obj.primary_code,
                        class_code=cls_code or "BTECH",
                        batch_code="ALL",
                        student_group_id=cohort_grp.id,
                        session_type=fl_type,
                        theory_hours=0,
                        practical_hours=0,
                        tutorial_hours=0,
                        total_hours=fl_h,
                        requirement_status=RequirementStatus.REVIEW_REQUIRED if (is_ure or is_iip) else RequirementStatus.COMPULSORY,
                        is_active=False,
                        original_data={"sheet_row": r_num, "source_cell": f"E{r_num}:K{r_num}", "sheet_col_l": fd["stated_col_l"]}
                    ))

                # FY Practical Courses (SH1894 Engineering Exploration 6h, SH1914 PPS Lab 12h)
                if "EXPLORATION" in c_upper and p_h > 0:
                    offering = db.query(CourseOffering).filter_by(
                        project_id=project_id, course_id=course.id, student_group_id=group_map["FY_ALL"].id
                    ).first() if project_id else db.query(CourseOffering).filter_by(
                        academic_year_id=ay.id, course_id=course.id, student_group_id=group_map["FY_ALL"].id
                    ).first()
                    if not offering:
                        offering = CourseOffering(
                            project_id=project_id, academic_year_id=ay.id, course_id=course.id,
                            student_group_id=group_map["FY_ALL"].id, syllabus_weekly_practical_hours=6
                        )
                        db.add(offering)
                        db.flush()
                    comp = db.query(CourseComponent).filter_by(course_offering_id=offering.id, component_type=ComponentType.PRACTICAL).first()
                    if not comp:
                        comp = CourseComponent(course_offering_id=offering.id, component_type=ComponentType.PRACTICAL, total_component_hours=6)
                        db.add(comp)
                        db.flush()
                        pat = SessionPattern(course_component_id=comp.id, weekly_frequency=3, session_duration_minutes=120, is_consecutive_block=True)
                        db.add(pat)
                        db.flush()
                        for s_idx in range(1, 4):
                            db.add(SchedulingRequirement(
                                project_id=project_id, course_component_id=comp.id, session_pattern_id=pat.id,
                                target_student_group_id=group_map["FY_ALL"].id, session_index_in_week=s_idx
                            ))
                    db.add(TeachingAllocation(
                        project_id=project_id, course_component_id=comp.id, faculty_id=fac_obj.id,
                        target_student_group_id=group_map["FY_ALL"].id, allocated_weekly_hours=6, is_primary_instructor=True
                    ))
                    extracted_allocations_count += 1
                    if project_id:
                        db.add(AcademicRequirementItem(
                            project_id=project_id, academic_year_id=ay.id, course_code=course.course_code,
                            course_name=course.course_title, faculty_id=fac_obj.id, faculty_name=fac_obj.full_name,
                            faculty_code=fac_obj.primary_code, class_code="FY", batch_code=f"{f_code}_SEC",
                            student_group_id=group_map["FY_ALL"].id, session_type=AcademicSessionType.PRACTICAL,
                            theory_hours=0, practical_hours=6, tutorial_hours=0, total_hours=6,
                            requirement_status=RequirementStatus.COMPULSORY, is_active=True,
                            original_data={"sheet_row": r_num, "source_cell": f"E{r_num}:K{r_num}", "sheet_col_l": fd["stated_col_l"]}
                        ))
                elif "PPS" in c_upper and p_h > 0 and "MAJOR" not in c_upper:
                    offering = db.query(CourseOffering).filter_by(
                        project_id=project_id, course_id=course.id, student_group_id=group_map["FY_ALL"].id
                    ).first() if project_id else db.query(CourseOffering).filter_by(
                        academic_year_id=ay.id, course_id=course.id, student_group_id=group_map["FY_ALL"].id
                    ).first()
                    if not offering:
                        offering = CourseOffering(
                            project_id=project_id, academic_year_id=ay.id, course_id=course.id,
                            student_group_id=group_map["FY_ALL"].id, syllabus_weekly_practical_hours=12
                        )
                        db.add(offering)
                        db.flush()
                    comp = db.query(CourseComponent).filter_by(course_offering_id=offering.id, component_type=ComponentType.PRACTICAL).first()
                    if not comp:
                        comp = CourseComponent(course_offering_id=offering.id, component_type=ComponentType.PRACTICAL, total_component_hours=12)
                        db.add(comp)
                        db.flush()
                        pat = SessionPattern(course_component_id=comp.id, weekly_frequency=6, session_duration_minutes=120, is_consecutive_block=True)
                        db.add(pat)
                        db.flush()
                        for s_idx in range(1, 7):
                            db.add(SchedulingRequirement(
                                project_id=project_id, course_component_id=comp.id, session_pattern_id=pat.id,
                                target_student_group_id=group_map["FY_ALL"].id, session_index_in_week=s_idx
                            ))
                    db.add(TeachingAllocation(
                        project_id=project_id, course_component_id=comp.id, faculty_id=fac_obj.id,
                        target_student_group_id=group_map["FY_ALL"].id, allocated_weekly_hours=12, is_primary_instructor=True
                    ))
                    extracted_allocations_count += 1
                    if project_id:
                        db.add(AcademicRequirementItem(
                            project_id=project_id, academic_year_id=ay.id, course_code=course.course_code,
                            course_name=course.course_title, faculty_id=fac_obj.id, faculty_name=fac_obj.full_name,
                            faculty_code=fac_obj.primary_code, class_code="FY", batch_code="ALL",
                            student_group_id=group_map["FY_ALL"].id, session_type=AcademicSessionType.PRACTICAL,
                            theory_hours=0, practical_hours=12, tutorial_hours=0, total_hours=12,
                            requirement_status=RequirementStatus.COMPULSORY, is_active=True,
                            original_data={"sheet_row": r_num, "source_cell": f"E{r_num}:K{r_num}", "sheet_col_l": fd["stated_col_l"]}
                        ))

        # 4. Authoritative Practical Labs from Right Matrix
        created_batch_items = set()
        for (cls_name, clean_k), data in batchwise_labs.items():
            subj_name = data["subj_name"]
            b_map = data["batches"]

            clean_s = re.sub(r'[^A-Za-z0-9]+', '', subj_name.upper())
            matched_course = None
            for c_k, c_cand in courses_map.items():
                cand_clean = re.sub(r'[^A-Za-z0-9]+', '', c_cand.course_title.upper())
                if clean_s and cand_clean and (clean_s in cand_clean or cand_clean in clean_s):
                    matched_course = c_cand
                    break
            if not matched_course:
                words = re.findall(r'[A-Za-z0-9]+', subj_name)
                gen_code = "".join([w[0] for w in words]).upper()[:6]
                if len(gen_code) < 3: gen_code = f"PR_{subj_name[:4].upper()}"
                matched_course = get_or_create_course(gen_code, subj_name)
            course = matched_course
            cohort_grp = group_map.get(f"{cls_name}_ALL") or next((g for g in group_map.values() if g.group_type == GroupType.FULL_COHORT), next(iter(group_map.values()), None))

            offering = db.query(CourseOffering).filter_by(project_id=project_id, course_id=course.id).first() if project_id else db.query(CourseOffering).filter_by(academic_year_id=ay.id, course_id=course.id).first()
            if not offering:
                offering = CourseOffering(
                    project_id=project_id, academic_year_id=ay.id, course_id=course.id,
                    student_group_id=cohort_grp.id if cohort_grp else None,
                    syllabus_weekly_lecture_hours=0, syllabus_weekly_practical_hours=2
                )
                db.add(offering)
                db.flush()

            comp = db.query(CourseComponent).filter_by(course_offering_id=offering.id, component_type=ComponentType.PRACTICAL).first()
            if not comp:
                comp = CourseComponent(course_offering_id=offering.id, component_type=ComponentType.PRACTICAL, total_component_hours=2)
                db.add(comp)
                db.flush()
                pat = SessionPattern(course_component_id=comp.id, weekly_frequency=1, session_duration_minutes=120, is_consecutive_block=True)
                db.add(pat)
                db.flush()

            pat = db.query(SessionPattern).filter_by(course_component_id=comp.id).first()

            for b_name, f_code in b_map.items():
                f_obj = fac_map.get(f_code)
                b_grp = group_map.get(f"{cls_name}_{b_name}")
                if not f_obj or not b_grp:
                    continue

                req = db.query(SchedulingRequirement).filter_by(
                    project_id=project_id, course_component_id=comp.id, target_student_group_id=b_grp.id
                ).first()
                if not req:
                    db.add(SchedulingRequirement(
                        project_id=project_id, course_component_id=comp.id,
                        session_pattern_id=pat.id if pat else 1, target_student_group_id=b_grp.id,
                        session_index_in_week=1
                    ))

                alloc = db.query(TeachingAllocation).filter_by(
                    project_id=project_id, course_component_id=comp.id, target_student_group_id=b_grp.id
                ).first()
                if not alloc:
                    db.add(TeachingAllocation(
                        project_id=project_id, course_component_id=comp.id, faculty_id=f_obj.id,
                        target_student_group_id=b_grp.id, allocated_weekly_hours=2,
                        is_primary_instructor=True
                    ))
                    extracted_allocations_count += 1

                item_key = (course.course_code, cls_name, b_name, f_code)
                if item_key not in created_batch_items and project_id:
                    created_batch_items.add(item_key)
                    db.add(AcademicRequirementItem(
                        project_id=project_id, academic_year_id=ay.id, course_code=course.course_code,
                        course_name=course.course_title, faculty_id=f_obj.id, faculty_name=f_obj.full_name,
                        faculty_code=f_code, class_code=cls_name, batch_code=b_name,
                        student_group_id=b_grp.id, session_type=AcademicSessionType.PRACTICAL,
                        theory_hours=0, practical_hours=2, tutorial_hours=0, total_hours=2,
                        requirement_status=RequirementStatus.COMPULSORY, is_active=True,
                        original_data={"source_matrix": "Cols 18-22", "batch": b_name, "sheet_col_l": f_obj.max_weekly_load_hours}
                    ))

        # 5. Dynamic Project Guidance from Matrix
        for cls_name, p_courses in proj_matrix.items():
            cohort_grp = group_map.get(f"{cls_name}_ALL")
            for proj_title, b_data in p_courses.items():
                clean_s = re.sub(r'[^A-Za-z0-9]+', '', proj_title.upper())
                matched_proj = None
                for c_k, c_cand in courses_map.items():
                    cand_clean = re.sub(r'[^A-Za-z0-9]+', '', c_cand.course_title.upper())
                    if clean_s and cand_clean and (clean_s in cand_clean or cand_clean in clean_s):
                        matched_proj = c_cand
                        break
                if not matched_proj:
                    p_code = f"PR_{cls_name}"
                    matched_proj = get_or_create_course(p_code, proj_title)
                proj_course = matched_proj

                proj_offering = db.query(CourseOffering).filter_by(project_id=project_id, course_id=proj_course.id).first() if project_id else db.query(CourseOffering).filter_by(academic_year_id=ay.id, course_id=proj_course.id).first()
                if not proj_offering:
                    proj_offering = CourseOffering(
                        project_id=project_id, academic_year_id=ay.id, course_id=proj_course.id,
                        student_group_id=cohort_grp.id if cohort_grp else None,
                        syllabus_weekly_lecture_hours=0, syllabus_weekly_practical_hours=0, syllabus_weekly_project_hours=10
                    )
                    db.add(proj_offering)
                    db.flush()

                proj_comp = db.query(CourseComponent).filter_by(course_offering_id=proj_offering.id, component_type=ComponentType.PROJECT).first()
                if not proj_comp:
                    proj_comp = CourseComponent(course_offering_id=proj_offering.id, component_type=ComponentType.PROJECT, total_component_hours=10)
                    db.add(proj_comp)
                    db.flush()
                    pat = SessionPattern(course_component_id=proj_comp.id, weekly_frequency=5, session_duration_minutes=120, is_consecutive_block=True)
                    db.add(pat)
                    db.flush()

                pat = db.query(SessionPattern).filter_by(course_component_id=proj_comp.id).first()

                for b_name, fac_hours in b_data.items():
                    b_grp = group_map.get(f"{cls_name}_{b_name}")
                    if not b_grp:
                        continue

                    for s_idx in range(1, 6):
                        db.add(SchedulingRequirement(
                            project_id=project_id, course_component_id=proj_comp.id,
                            session_pattern_id=pat.id if pat else 1, target_student_group_id=b_grp.id,
                            session_index_in_week=s_idx
                        ))

                    for f_code, hrs in fac_hours.items():
                        f_obj = fac_map.get(f_code)
                        if not f_obj:
                            continue

                        db.add(TeachingAllocation(
                            project_id=project_id, course_component_id=proj_comp.id, faculty_id=f_obj.id,
                            target_student_group_id=b_grp.id, allocated_weekly_hours=hrs,
                            is_primary_instructor=(hrs >= 4)
                        ))
                        extracted_allocations_count += 1

                        if project_id:
                            db.add(AcademicRequirementItem(
                                project_id=project_id, academic_year_id=ay.id, course_code=proj_course.course_code,
                                course_name=proj_course.course_title, faculty_id=f_obj.id, faculty_name=f_obj.full_name,
                                faculty_code=f_code, class_code=cls_name, batch_code=b_name,
                                student_group_id=b_grp.id, session_type=AcademicSessionType.PROJECT,
                                theory_hours=0, practical_hours=0, tutorial_hours=0, total_hours=hrs,
                                requirement_status=RequirementStatus.COMPULSORY, is_active=True,
                                original_data={"source_matrix": "Matrix Project Grid", "batch": b_name, "sheet_col_l": f_obj.max_weekly_load_hours}
                            ))

        # 6. Reconcile Left Table practical hours vs Right Matrix assignments
        for fd in faculties_data:
            f_code = fd["code"]
            left_p_hours = sum(r["P"] for r in fd["rows"])
            matrix_p_hours = 0
            for (cls_k, clean_k), b_info in batchwise_labs.items():
                for b_lbl, f_assign in b_info.get("batches", {}).items():
                    if f_assign == f_code:
                        matrix_p_hours += 2
            if left_p_hours > 0 and matrix_p_hours != left_p_hours:
                fac_id_val = fac_map.get(f_code).id if fac_map.get(f_code) else 0
                db.add(VerificationFlag(
                    entity_table="faculty",
                    entity_id=fac_id_val,
                    field_name="practical_hours",
                    flag_type="MATRIX_LEFT_TABLE_MISMATCH",
                    verification_status=VerificationStatus.NEEDS_CONFIRMATION,
                    system_notes=f"Faculty {f_code} practical hours in left table ({left_p_hours}h) do not match batch matrix allocation ({matrix_p_hours}h)."
                ))

        # 7. Reconcile with Column L and flag any discrepancy
        if project_id:
            from app.solver.faculty_workload_calculator import compute_all_faculty_workloads
            workloads = compute_all_faculty_workloads(db, project_id=project_id)
            for f_code, d in workloads.items():
                col_l = d.get("sheet_stated_load", 0)
                tot_w = d.get("total_workload", 0)
                if col_l > 0 and tot_w != col_l:
                    db.add(VerificationFlag(
                        entity_table="faculty",
                        entity_id=d.get("faculty_id") or 0,
                        field_name="max_weekly_load_hours",
                        flag_type="WORKLOAD_TARGET_MISMATCH",
                        verification_status=VerificationStatus.NEEDS_CONFIRMATION,
                        system_notes=f"Computed total workload for {f_code} ({tot_w}h) differs from Column L stated total ({col_l}h)."
                    ))

    else:
        # =========================================================================
        # GENERIC TABLE INGESTION (for generic test fixtures / standard load sheets)
        # =========================================================================
        curr_abbr = None
        curr_fac = None
        for r in range(header_row + 1, ws_fac.max_row + 1):
            if "abbr" in col_map and ws_fac.cell(r, col_map["abbr"]).value:
                val_abbr = str(ws_fac.cell(r, col_map["abbr"]).value).strip()
                if val_abbr: curr_abbr = val_abbr
            if "fac" in col_map and ws_fac.cell(r, col_map["fac"]).value:
                raw_fac = str(ws_fac.cell(r, col_map["fac"]).value).strip()
                if raw_fac and raw_fac != curr_fac:
                    curr_fac = raw_fac
                    if "abbr" not in col_map or not ws_fac.cell(r, col_map["abbr"]).value:
                        curr_abbr = None

            val_sub = ws_fac.cell(r, col_map.get("sub", 5)).value if "sub" in col_map else None
            val_class = ws_fac.cell(r, col_map.get("class", 7)).value if "class" in col_map else None
            if not val_sub or not val_class:
                continue

            subj_name = str(val_sub).strip()
            class_str = str(val_class).strip().upper()
            if any(term in subj_name.lower() for term in ["total", "submit", "consider cp load"]):
                continue

            if not curr_abbr and curr_fac:
                clean_name = re.sub(r'\(.*?\)', '', curr_fac)
                words = [w for w in re.split(r'[^a-zA-Z]+', clean_name) if len(w) > 0 and w.lower() not in ["dr", "prof", "mr", "mrs", "ms", "phd"]]
                curr_abbr = "".join(w[0] for w in words).upper()[:4]
            if not curr_abbr: curr_abbr = "FAC"

            faculty_obj = db.query(Faculty).filter_by(primary_code=curr_abbr).first()
            if not faculty_obj:
                faculty_obj = Faculty(
                    department_id=dept.id, primary_code=curr_abbr,
                    full_name=curr_fac if curr_fac else f"Prof. {curr_abbr}",
                    faculty_type=FacultyType.CORE, max_weekly_load_hours=20
                )
                db.add(faculty_obj)
                db.flush()
            fac_map[curr_abbr] = faculty_obj

            code_val = ws_fac.cell(r, col_map.get("code", 6)).value if "code" in col_map else None
            clean_code = str(code_val).strip() if code_val else f"GEN_{subj_name[:8].replace(' ', '_').upper()}"

            l_val = ws_fac.cell(r, col_map.get("L", 8)).value if "L" in col_map else 0
            p_val = ws_fac.cell(r, col_map.get("P", 9)).value if "P" in col_map else 0
            proj_val = ws_fac.cell(r, col_map.get("proj", 11)).value if "proj" in col_map else 0
            try: l_hrs = int(float(l_val or 0))
            except: l_hrs = 0
            try: p_hrs = int(float(p_val or 0))
            except: p_hrs = 0
            try: proj_hrs = int(float(proj_val or 0))
            except: proj_hrs = 0

            target_grp = group_map.get(f"{class_str}_ALL") or group_map.get("SY_ALL")
            course = get_or_create_course(clean_code, subj_name)

            offering = db.query(CourseOffering).filter_by(
                academic_year_id=ay.id, course_id=course.id, student_group_id=target_grp.id if target_grp else None
            ).first()
            if not offering:
                offering = CourseOffering(
                    project_id=project_id, academic_year_id=ay.id, course_id=course.id,
                    student_group_id=target_grp.id if target_grp else None,
                    syllabus_weekly_lecture_hours=l_hrs, syllabus_weekly_practical_hours=p_hrs,
                    syllabus_weekly_project_hours=proj_hrs
                )
                db.add(offering)
                db.flush()

            is_project = (proj_hrs > 0) or any(k in subj_name.upper() for k in ["MAJOR PROJECT", "CAPSTONE", "MINI PROJECT", "PROJECT PHASE"])

            if is_project:
                proj_comp = db.query(CourseComponent).filter_by(
                    course_offering_id=offering.id, component_type=ComponentType.PROJECT
                ).first()
                total_proj_hrs = proj_hrs if proj_hrs > 0 else 10
                proj_freq = max(1, total_proj_hrs // 2)
                if not proj_comp:
                    proj_comp = CourseComponent(course_offering_id=offering.id, component_type=ComponentType.PROJECT, total_component_hours=total_proj_hrs)
                    db.add(proj_comp)
                    db.flush()
                    pat = SessionPattern(course_component_id=proj_comp.id, weekly_frequency=proj_freq, session_duration_minutes=120, is_consecutive_block=True)
                    db.add(pat)
                    db.flush()
                    for s_idx in range(1, proj_freq + 1):
                        db.add(SchedulingRequirement(
                            project_id=project_id, course_component_id=proj_comp.id, session_pattern_id=pat.id,
                            target_student_group_id=target_grp.id, session_index_in_week=s_idx
                        ))
                db.add(TeachingAllocation(
                    project_id=project_id, course_component_id=proj_comp.id, faculty_id=faculty_obj.id,
                    target_student_group_id=target_grp.id, allocated_weekly_hours=total_proj_hrs, is_primary_instructor=True
                ))
                extracted_allocations_count += 1
                db.flush()

            if l_hrs > 0:
                th_comp = CourseComponent(course_offering_id=offering.id, component_type=ComponentType.THEORY, total_component_hours=l_hrs)
                db.add(th_comp)
                db.flush()
                pat = SessionPattern(course_component_id=th_comp.id, weekly_frequency=l_hrs, session_duration_minutes=60)
                db.add(pat)
                db.flush()
                for s_idx in range(1, l_hrs + 1):
                    db.add(SchedulingRequirement(
                        project_id=project_id, course_component_id=th_comp.id, session_pattern_id=pat.id,
                        target_student_group_id=target_grp.id, session_index_in_week=s_idx
                    ))
                db.add(TeachingAllocation(
                    project_id=project_id, course_component_id=th_comp.id, faculty_id=faculty_obj.id,
                    target_student_group_id=target_grp.id, allocated_weekly_hours=l_hrs, is_primary_instructor=True
                ))
                extracted_allocations_count += 1

                if project_id:
                    tot_st = ws_fac.cell(r, col_map["total"]).value if "total" in col_map else 0
                    try: tot_st_int = int(float(tot_st or 0))
                    except: tot_st_int = 0
                    db.add(AcademicRequirementItem(
                        project_id=project_id, academic_year_id=ay.id, course_code=clean_code,
                        course_name=subj_name, faculty_id=faculty_obj.id, faculty_name=faculty_obj.full_name,
                        faculty_code=faculty_obj.primary_code, class_code=class_str, batch_code="ALL",
                        student_group_id=target_grp.id if target_grp else None, session_type=AcademicSessionType.THEORY,
                        theory_hours=l_hrs, practical_hours=0, tutorial_hours=0, total_hours=l_hrs,
                        requirement_status=RequirementStatus.COMPULSORY, is_active=True,
                        original_data={"sheet_row": r, "source_format": "Generic Table", "sheet_col_l": tot_st_int}
                    ))

            if p_hrs > 0:
                pr_comp = db.query(CourseComponent).filter_by(
                    course_offering_id=offering.id, component_type=ComponentType.PRACTICAL
                ).first()
                if not pr_comp:
                    pr_comp = CourseComponent(course_offering_id=offering.id, component_type=ComponentType.PRACTICAL, total_component_hours=p_hrs)
                    db.add(pr_comp)
                    db.flush()
                    num_blocks = max(1, p_hrs // 2)
                    pat = SessionPattern(course_component_id=pr_comp.id, weekly_frequency=num_blocks, session_duration_minutes=120, is_consecutive_block=True)
                    db.add(pat)
                    db.flush()
                    for b_idx in range(1, num_blocks + 1):
                        db.add(SchedulingRequirement(
                            project_id=project_id, course_component_id=pr_comp.id, session_pattern_id=pat.id,
                            target_student_group_id=target_grp.id, session_index_in_week=b_idx
                        ))
                db.add(TeachingAllocation(
                    project_id=project_id, course_component_id=pr_comp.id, faculty_id=faculty_obj.id,
                    target_student_group_id=target_grp.id, allocated_weekly_hours=p_hrs, is_primary_instructor=True
                ))
                extracted_allocations_count += 1

                if project_id:
                    b_val = ws_fac.cell(r, col_map["batch"]).value if "batch" in col_map else "ALL"
                    b_code = str(b_val).strip().upper() if b_val else "ALL"
                    tot_st = ws_fac.cell(r, col_map["total"]).value if "total" in col_map else 0
                    try: tot_st_int = int(float(tot_st or 0))
                    except: tot_st_int = 0
                    db.add(AcademicRequirementItem(
                        project_id=project_id, academic_year_id=ay.id, course_code=clean_code,
                        course_name=subj_name, faculty_id=faculty_obj.id, faculty_name=faculty_obj.full_name,
                        faculty_code=faculty_obj.primary_code, class_code=class_str, batch_code=b_code,
                        student_group_id=target_grp.id if target_grp else None, session_type=AcademicSessionType.PRACTICAL,
                        theory_hours=0, practical_hours=p_hrs, tutorial_hours=0, total_hours=p_hrs,
                        requirement_status=RequirementStatus.COMPULSORY, is_active=True,
                        original_data={"sheet_row": r, "source_format": "Generic Table", "sheet_col_l": tot_st_int}
                    ))

        # Also apply batchwise lab matrix for generic sheets if present
        matrix_allocs = parse_batchwise_lab_matrix(ws_fac, db, ay, dept, fac_map, group_map)
        extracted_allocations_count += matrix_allocs

    total_flags = db.query(VerificationFlag).count()
    return {
        "status": "SUCCESS",
        "academic_year": f"{year_label} {semester}",
        "sheet_used": sheet_name,
        "faculty_loaded": len(fac_map),
        "teaching_allocations_extracted": extracted_allocations_count,
        "verification_flags_raised": total_flags
    }
