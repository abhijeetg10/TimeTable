"""
Universal LLM Document & Constraint Analyzer.

Reads EVERY uploaded academic document (Load Sheets, Rooms/Labs lists, Central Slot charts,
Constraints documents, Academic Calendars, FY schedules, Electives, and Other Supporting Docs)
using Google Gemini so all textual notes, footnotes, fixed labs, unavailability rules,
and FY department-faculty busy slots are understood and enforced.

CRITICAL INVARIANTS:
- Never replaces deterministic faculty workload arithmetic (LLM never computes workload totals).
- Never creates departmental student sessions for First Year (FY/FE) slots:
  FY fixed slots taught by department faculty create faculty-availability blocking rules ONLY,
  preventing faculty overlap without adding FY classes or consuming department rooms.
"""
import os
import io
import re
import json
import base64
import hashlib
import zipfile
import xml.etree.ElementTree as ET
from datetime import time as dt_time
from typing import Dict, Any, List, Optional, Tuple
from sqlalchemy.orm import Session

from app.core.config import settings
from app.api.v1.ai_assistant import call_gemini_llm
from app.models import (
    Department, Faculty, Room, Course, StudentGroup, SchedulingRequirement,
    CourseComponent, CourseOffering, SchedulingRule, RuleScope, RuleCategory,
    RuleSeverity, RuleStatus, VerificationFlag, VerificationStatus
)


def extract_text_from_any_document(file_path: str, max_chars: int = 45000) -> str:
    """
    Extracts clean readable text from .pdf, .xlsx, .xlsm, .csv, .txt, .json, .md, or .docx files.
    """
    if not os.path.exists(file_path):
        return ""
    ext = os.path.splitext(file_path)[1].lower()
    chunks: List[str] = []

    try:
        if ext == ".pdf":
            import pypdf
            reader = pypdf.PdfReader(file_path)
            for idx, page in enumerate(reader.pages, start=1):
                txt = (page.extract_text() or "").strip()
                if txt:
                    chunks.append(f"--- PDF PAGE {idx} ---\n{txt}")

        elif ext in (".xlsx", ".xlsm"):
            import openpyxl
            wb = openpyxl.load_workbook(file_path, data_only=True)
            for sname in wb.sheetnames:
                ws = wb[sname]
                s_lines = [f"--- SHEET: {sname} ---"]
                merged_vals: Dict[Tuple[int, int], str] = {}
                for m_range in ws.merged_cells.ranges:
                    top_v = ws.cell(m_range.min_row, m_range.min_col).value
                    if top_v is not None and str(top_v).strip() != "":
                        top_s = str(top_v).strip()
                        for mr in range(m_range.min_row, m_range.max_row + 1):
                            for mc in range(m_range.min_col, m_range.max_col + 1):
                                if mr > m_range.min_row:
                                    merged_vals[(mr, mc)] = f"{top_s} [MERGED_CONT]"
                for r in range(1, min(200, ws.max_row + 1)):
                    row_vals = []
                    for c in range(1, min(35, ws.max_column + 1)):
                        v = ws.cell(r, c).value
                        s_v = str(v).strip() if v is not None else ""
                        if not s_v and (r, c) in merged_vals:
                            s_v = merged_vals[(r, c)]
                        row_vals.append(s_v)
                    if not any(row_vals):
                        continue
                    if len(row_vals) <= 12:
                        vals = [f"C{c}:{s_v}" for c, s_v in enumerate(row_vals, start=1)]
                    else:
                        vals = [f"C{c}:{s_v}" for c, s_v in enumerate(row_vals, start=1) if s_v]
                    if vals:
                        s_lines.append(f"R{r} -> " + " | ".join(vals))
                if len(s_lines) > 1:
                    chunks.append("\n".join(s_lines))

        elif ext == ".docx":
            with zipfile.ZipFile(file_path, "r") as zf:
                if "word/document.xml" in zf.namelist():
                    xml_bytes = zf.read("word/document.xml")
                    root = ET.fromstring(xml_bytes)
                    paras = []
                    for p in root.iter():
                        if p.tag.endswith("}p"):
                            texts = [t.text for t in p.iter() if t.tag.endswith("}t") and t.text]
                            if texts:
                                paras.append("".join(texts))
                    chunks.append("\n".join(paras))

        else:
            # .txt, .csv, .json, .md, etc.
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                chunks.append(f.read())
    except Exception as exc:
        chunks.append(f"[Extraction warning for {os.path.basename(file_path)}: {exc}]")

    combined = "\n\n".join(chunks).strip()
    if len(combined) > max_chars:
        combined = combined[:max_chars] + "\n...[truncated]..."
    return combined


def build_multimodal_attachments(file_path: str, extracted_text: str = "") -> List[Dict[str, str]]:
    """
    Returns inline Gemini multimodal attachments when a file is an image (.png/.jpg/.jpeg/.webp)
    or a scanned/image-only PDF whose embedded text is sparse (<100 chars).
    """
    if not os.path.exists(file_path):
        return []
    ext = os.path.splitext(file_path)[1].lower()
    mime_map = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }
    target_mime: Optional[str] = mime_map.get(ext)
    if ext == ".pdf" and len((extracted_text or "").strip()) < 100:
        target_mime = "application/pdf"

    if not target_mime:
        return []

    # For large scanned PDFs (e.g. 200-page curriculum booklets), extract first 12 pages
    # (TOC and semester scheme tables) into memory so payload stays well within Gemini inline limits.
    if target_mime == "application/pdf":
        try:
            from pypdf import PdfReader, PdfWriter
            reader = PdfReader(file_path)
            if len(reader.pages) > 12 or os.path.getsize(file_path) > 6 * 1024 * 1024:
                writer = PdfWriter()
                for page in reader.pages[:12]:
                    writer.add_page(page)
                buf = io.BytesIO()
                writer.write(buf)
                raw_bytes = buf.getvalue()
                if len(raw_bytes) <= 15 * 1024 * 1024:
                    return [{"mime_type": "application/pdf", "data": base64.b64encode(raw_bytes).decode("ascii")}]
        except Exception:
            pass

    # Cap inline payload to 15 MB
    if os.path.getsize(file_path) > 15 * 1024 * 1024:
        return []

    with open(file_path, "rb") as f:
        b64_data = base64.b64encode(f.read()).decode("ascii")
    return [{"mime_type": target_mime, "data": b64_data}]


def _parse_iso_date(val: Any):
    if not val:
        return None
    from datetime import date, datetime
    if isinstance(val, date):
        return val
    s = str(val).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def compute_instructional_weekday_counts(cal: Dict[str, Any]) -> Dict[str, Any]:
    """
    Computes exact available instructional days per weekday (Monday..Saturday)
    between semester_start and instructional_end/semester_end, excluding Sundays,
    holidays, and exam_windows.
    """
    from datetime import timedelta
    start_d = _parse_iso_date(cal.get("semester_start"))
    end_d = _parse_iso_date(cal.get("instructional_end") or cal.get("semester_end"))
    if not start_d or not end_d or end_d < start_d:
        return {}

    holiday_dates = set()
    exam_dates = set()
    off_dates = set()
    for h in (cal.get("holidays") or []):
        hd = _parse_iso_date(h)
        if hd and start_d <= hd <= end_d:
            holiday_dates.add(hd)
            off_dates.add(hd)
    for ew in (cal.get("exam_windows") or []):
        if isinstance(ew, dict):
            s_e = _parse_iso_date(ew.get("start"))
            e_e = _parse_iso_date(ew.get("end"))
            if s_e and e_e:
                cur_d = s_e
                while cur_d <= e_e:
                    if start_d <= cur_d <= end_d:
                        exam_dates.add(cur_d)
                    off_dates.add(cur_d)
                    cur_d += timedelta(days=1)

    wd_counts = {d: 0 for d in ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]}
    dates_by_weekday: Dict[str, List[str]] = {d: [] for d in wd_counts}
    working_saturdays = []
    cur_d = start_d
    while cur_d <= end_d:
        wname = cur_d.strftime("%A")
        if wname in wd_counts and cur_d not in off_dates:
            wd_counts[wname] += 1
            dates_by_weekday[wname].append(cur_d.isoformat())
            if wname == "Saturday":
                working_saturdays.append(cur_d.isoformat())
        cur_d += timedelta(days=1)
    return {
        "semester_start": start_d.isoformat(),
        "instructional_end": end_d.isoformat(),
        "weekday_counts": wd_counts,
        "dates_by_weekday": dates_by_weekday,
        "working_saturdays": working_saturdays,
        "holidays_excluded": sorted(d.isoformat() for d in holiday_dates),
        "exam_dates_excluded": sorted(d.isoformat() for d in exam_dates),
        "total_instructional_days": sum(wd_counts.values()),
    }


def parse_time_str(t_str: Optional[str]) -> Optional[dt_time]:
    """Parses strings like '10:00', '10:00 AM', '2:45 PM', '14.45', '15:00' into datetime.time."""
    if not t_str:
        return None
    s = str(t_str).strip().upper().replace(".", ":")
    m = re.search(r"(\d{1,2}):(\d{2})\s*(AM|PM)?", s)
    if m:
        h, mn, mer = int(m.group(1)), int(m.group(2)), m.group(3)
        if mer == "PM" and h < 12:
            h += 12
        elif mer == "AM" and h == 12:
            h = 0
        if 0 <= h <= 23 and 0 <= mn <= 59:
            return dt_time(h, mn)
    m2 = re.search(r"(\d{1,2})\s*(AM|PM)?", s)
    if m2:
        h, mer = int(m2.group(1)), m2.group(2)
        if mer == "PM" and h < 12:
            h += 12
        elif mer == "AM" and h == 12:
            h = 0
        if 0 <= h <= 23:
            return dt_time(h, 0)
    return None


def _normalize_day_name(day_raw: Optional[str]) -> Optional[str]:
    if not day_raw:
        return None
    d = str(day_raw).strip().lower()
    mapping = {
        "mon": "Monday", "monday": "Monday",
        "tue": "Tuesday", "tues": "Tuesday", "tuesday": "Tuesday",
        "wed": "Wednesday", "wednesday": "Wednesday",
        "thu": "Thursday", "thur": "Thursday", "thurs": "Thursday", "thursday": "Thursday",
        "fri": "Friday", "friday": "Friday",
        "sat": "Saturday", "saturday": "Saturday",
        "all": "ALL"
    }
    for k, v in mapping.items():
        if d == k or d.startswith(k):
            return v
    return None


def _resolve_faculty(db: Session, code_or_name: Optional[str], fac_list: List[Faculty]) -> Optional[Faculty]:
    if not code_or_name:
        return None
    q = str(code_or_name).strip().upper()
    for f in fac_list:
        if (f.primary_code or "").strip().upper() == q:
            return f
    q_clean = re.sub(r"[^A-Z0-9 ]+", " ", q).strip()
    for f in fac_list:
        fn_clean = re.sub(r"[^A-Z0-9 ]+", " ", (f.full_name or "").upper()).strip()
        if q_clean and (q_clean == fn_clean or (len(q_clean) >= 4 and q_clean in fn_clean)):
            return f
        # Surname / token match
        q_tokens = [t for t in q_clean.split() if len(t) >= 4 and t not in ("PROF", "DR", "MR", "MRS", "MS")]
        if q_tokens and all(t in fn_clean for t in q_tokens):
            return f
    return None


def _upsert_rule(
    db: Session,
    rule_code: str,
    title: str,
    description: str,
    category: RuleCategory,
    severity: RuleSeverity,
    project_id: Optional[int],
    department_id: Optional[int],
    academic_year_id: Optional[int],
    affected_entities: Dict[str, Any],
    rule_logic: Dict[str, Any],
    source_doc: str
) -> SchedulingRule:
    existing = db.query(SchedulingRule).filter_by(rule_code=rule_code).first()
    if existing:
        existing.title = title[:200]
        existing.description = description
        existing.category = category
        existing.severity = severity
        existing.project_id = project_id
        existing.department_id = department_id
        existing.academic_year_id = academic_year_id
        existing.affected_entities = affected_entities
        existing.rule_logic = rule_logic
        existing.is_active = True
        existing.status = RuleStatus.ACTIVE
        existing.source_feedback = f"Document: {source_doc}"
        return existing

    rule = SchedulingRule(
        rule_code=rule_code[:50],
        title=title[:200],
        description=description,
        category=category,
        scope=RuleScope.DATASET_SPECIFIC if project_id else RuleScope.GLOBAL,
        severity=severity,
        status=RuleStatus.ACTIVE,
        academic_year_id=academic_year_id,
        department_id=department_id,
        project_id=project_id,
        source_feedback=f"Document: {source_doc}",
        root_cause_analysis=f"Extracted by Gemini LLM Document Analyzer from '{source_doc}'.",
        affected_entities=affected_entities,
        rule_logic=rule_logic,
        is_active=True,
        validation_status="VALIDATED"
    )
    db.add(rule)
    return rule


def apply_llm_document_extractions(
    db: Session,
    parsed: Dict[str, Any],
    file_path: str,
    doc_type: str,
    dept_code: str,
    project_id: Optional[int] = None
) -> Dict[str, Any]:
    """
    Persists LLM-extracted constraints, fixed rooms, fixed slots, and FY faculty busy slots
    into database SchedulingRule / VerificationFlag records.
    """
    filename = os.path.basename(file_path)
    dept = db.query(Department).filter_by(dept_code=dept_code).first()
    dept_id = dept.id if dept else None

    ay_id = None
    if project_id:
        from app.models import TimetableProject
        proj = db.query(TimetableProject).filter_by(id=project_id).first()
        if proj:
            ay_id = proj.academic_year_id
            if not dept_id and proj.department_id:
                dept_id = proj.department_id

    all_fac = db.query(Faculty).all()
    all_rooms = db.query(Room).all()
    room_by_code = {(r.room_code or "").strip().upper(): r for r in all_rooms}

    counts = {
        "fy_faculty_busy_slots": 0,
        "faculty_unavailability_rules": 0,
        "fixed_room_rules": 0,
        "fixed_slot_rules": 0,
        "compiled_constraint_rules": 0,
        "rooms_synced": 0,
        "other_rules": 0,
        "ambiguities_flagged": 0
    }

    slug_hash = hashlib.sha1(f"{doc_type}:{filename}".encode("utf-8")).hexdigest()[:8].upper()
    slug_file = f"{re.sub(r'[^A-Z0-9]+', '', filename.upper())[:6] or 'DOC'}_{slug_hash}"
    p_tag = f"P{project_id or 0}"

    # 1. FY Fixed Slots Taught by Department Faculty (AVOID FACULTY OVERLAP ONLY)
    for idx, item in enumerate(parsed.get("fy_faculty_fixed_slots") or [], start=1):
        raw_fc = (item.get("faculty_code") or "").strip().upper()
        raw_fn = (item.get("faculty_name") or "").strip()
        if raw_fc in ("FAC1", "FAC2", "UNKNOWN", "NONE", "N/A", "TBD", ""):
            raw_fc = ""
        f_obj = _resolve_faculty(db, raw_fc or raw_fn, all_fac)
        if not f_obj:
            continue
        f_code = f_obj.primary_code
        day_name = _normalize_day_name(item.get("day"))
        st_str = str(item.get("start_time") or "").strip()
        et_str = str(item.get("end_time") or "").strip()
        note = str(item.get("course_or_note") or "FY Fixed Slot").strip()

        if not day_name or day_name == "ALL":
            continue

        r_code = f"FYBUSY_{p_tag}_{slug_file}_{idx}"
        _upsert_rule(
            db=db,
            rule_code=r_code,
            title=f"FY Faculty Busy Block: {f_code} ({day_name} {st_str}-{et_str})".strip(),
            description=(
                f"Faculty {f_code} teaches a fixed First Year (FY) slot ({note}) on {day_name} "
                f"from {st_str or 'day start'} to {et_str or 'day end'}. Blocked solely to prevent faculty overlap."
            ),
            category=RuleCategory.FACULTY_AVAILABILITY,
            severity=RuleSeverity.HARD_CONSTRAINT,
            project_id=project_id,
            department_id=dept_id,
            academic_year_id=ay_id,
            affected_entities={"faculty": [f_code], "cohorts": ["FY_OVERLAP_GUARD"]},
            rule_logic={
                "type": "fy_faculty_busy",
                "faculty_code": f_code,
                "faculty_id": f_obj.id if f_obj else None,
                "day": day_name,
                "start_time": st_str or None,
                "end_time": et_str or None,
                "overlap_only": True,
                "note": note
            },
            source_doc=filename
        )
        counts["fy_faculty_busy_slots"] += 1

    # 2. Faculty / Cohort / Component Unavailability or Time-Window Rules (ban_slot)
    for idx, item in enumerate(parsed.get("faculty_unavailability") or [], start=1):
        raw_fc = (item.get("faculty_code") or "").strip().upper()
        raw_fn = (item.get("faculty_name") or "").strip()
        if raw_fc in ("FAC1", "FAC2", "UNKNOWN", "NONE", "N/A", "TBD", ""):
            raw_fc = ""
        f_obj = _resolve_faculty(db, raw_fc or raw_fn, all_fac) if (raw_fc or raw_fn) else None
        cls_code = (str(item.get("class_code") or "").strip().upper() or None)
        comp_type = (str(item.get("component_type") or "").strip().upper() or None)
        course_ref = (str(item.get("course") or "").strip() or None)

        if not f_obj and not cls_code and not course_ref:
            continue
        f_code = f_obj.primary_code if f_obj else None
        day_name = _normalize_day_name(item.get("day")) or "ALL"
        st_str = str(item.get("start_time") or "").strip() or None
        et_str = str(item.get("end_time") or "").strip() or None
        periods = item.get("periods")
        before_hr = item.get("before_hour")
        after_hr = item.get("after_hour")
        reason = str(item.get("reason") or "Time-window restriction per uploaded document").strip()

        # Prevent accidental unconstrained all-week bans unless a specific window/day is given
        if day_name == "ALL" and not st_str and not et_str and not periods and before_hr is None and after_hr is None:
            continue

        r_code = f"FACBAN_{p_tag}_{slug_file}_{idx}"
        _upsert_rule(
            db=db,
            rule_code=r_code,
            title=f"Restriction: {f_code or cls_code or course_ref} on {day_name}",
            description=reason,
            category=RuleCategory.FACULTY_AVAILABILITY if f_code else RuleCategory.CUSTOM_CONSTRAINT,
            severity=RuleSeverity.HARD_CONSTRAINT,
            project_id=project_id,
            department_id=dept_id,
            academic_year_id=ay_id,
            affected_entities={"faculty": [f_code] if f_code else [], "cohorts": [cls_code] if cls_code else []},
            rule_logic={
                "type": "ban_slot",
                "faculty_code": f_code,
                "faculty_id": f_obj.id if f_obj else None,
                "class_code": cls_code,
                "component_type": comp_type,
                "course": course_ref,
                "day": day_name,
                "start_time": st_str,
                "end_time": et_str,
                "periods": periods if isinstance(periods, list) else None,
                "before_hour": before_hr,
                "after_hour": after_hr
            },
            source_doc=filename
        )
        counts["faculty_unavailability_rules"] += 1

    # 3. Fixed Room Assignments (pin_room + SchedulingRequirement.preferred_room_id)
    for idx, item in enumerate(parsed.get("fixed_room_assignments") or [], start=1):
        rm_raw = str(item.get("room_code") or "").strip().upper()
        subj_ref = str(item.get("course_code_or_title") or "").strip()
        cls_code = str(item.get("class_code") or "").strip().upper() or None
        reason = str(item.get("reason") or "Pinned room per uploaded document").strip()

        # Skip FY / external division room pins for engineering departments (FY only guards faculty overlap)
        comb_ref = f"{subj_ref} {cls_code or ''}".upper()
        if dept_code.upper() != "SH" and any(k in comb_ref for k in ["FY", "FE", "DIV M", "DIV I", "DIV J", "M2/", "M3/", "PPSL", "UHVPE", "M.TECH"]):
            continue

        rm_obj = room_by_code.get(rm_raw)
        if not rm_obj:
            clean_rm = rm_raw.replace("-", "").replace(" ", "")
            rm_obj = next((r for r in all_rooms if r.room_code.upper().replace("-", "").replace(" ", "") == clean_rm), None)

        if not subj_ref or not rm_obj:
            continue

        # Also update SchedulingRequirement.preferred_room_id when project_id is provided
        if project_id:
            reqs = (
                db.query(SchedulingRequirement)
                .join(CourseComponent)
                .join(CourseOffering)
                .filter((SchedulingRequirement.project_id == project_id) | (CourseOffering.project_id == project_id))
                .all()
            )
            s_clean = re.sub(r"[^A-Z0-9]+", "", subj_ref.upper())
            for req in reqs:
                c = req.course_component.course_offering.course
                c_code_clean = re.sub(r"[^A-Z0-9]+", "", (c.course_code or "").upper())
                c_title_clean = re.sub(r"[^A-Z0-9]+", "", (c.course_title or "").upper())
                grp_code = (req.target_student_group.group_code or "").upper() if req.target_student_group else ""
                if s_clean and (s_clean in c_code_clean or s_clean in c_title_clean or c_title_clean in s_clean):
                    if not cls_code or cls_code in grp_code:
                        req.preferred_room_id = rm_obj.id

        r_code = f"PINRM_{p_tag}_{slug_file}_{idx}"
        _upsert_rule(
            db=db,
            rule_code=r_code,
            title=f"Fixed Room: {subj_ref} -> {rm_obj.room_code}",
            description=reason,
            category=RuleCategory.ROOM_CAPACITY_SUITABILITY,
            severity=RuleSeverity.HARD_CONSTRAINT,
            project_id=project_id,
            department_id=dept_id,
            academic_year_id=ay_id,
            affected_entities={"courses": [subj_ref], "rooms": [rm_obj.room_code]},
            rule_logic={
                "type": "pin_room",
                "course": subj_ref,
                "class_code": cls_code,
                "room_code": rm_obj.room_code,
                "room_id": rm_obj.id
            },
            source_doc=filename
        )
        counts["fixed_room_rules"] += 1

    # 4. Fixed Course Slots (pin_slot)
    for idx, item in enumerate(parsed.get("fixed_course_slots") or [], start=1):
        subj_ref = str(item.get("course_code_or_title") or "").strip()
        cls_code = str(item.get("class_code") or "").strip().upper() or None
        day_name = _normalize_day_name(item.get("day"))
        st_str = str(item.get("start_time") or "").strip()
        et_str = str(item.get("end_time") or "").strip()
        rm_raw = str(item.get("room_code") or "").strip().upper()
        rm_obj = room_by_code.get(rm_raw) if rm_raw else None
        reason = str(item.get("reason") or "Fixed slot per uploaded document").strip()

        comb_ref = f"{subj_ref} {cls_code or ''}".upper()
        if dept_code.upper() != "SH" and any(k in comb_ref for k in ["FY", "FE", "DIV M", "DIV I", "DIV J", "M2/", "M3/", "PPSL", "UHVPE"]):
            continue

        if not subj_ref or not day_name or not st_str:
            continue

        r_code = f"PINSLT_{p_tag}_{slug_file}_{idx}"
        _upsert_rule(
            db=db,
            rule_code=r_code,
            title=f"Fixed Slot: {subj_ref} ({day_name} {st_str})",
            description=reason,
            category=RuleCategory.CENTRAL_SLOT_PROTECTION,
            severity=RuleSeverity.HARD_CONSTRAINT,
            project_id=project_id,
            department_id=dept_id,
            academic_year_id=ay_id,
            affected_entities={"courses": [subj_ref], "cohorts": [cls_code] if cls_code else []},
            rule_logic={
                "type": "pin_slot",
                "course": subj_ref,
                "class_code": cls_code,
                "day": day_name,
                "start_time": st_str,
                "end_time": et_str or None,
                "room_code": rm_obj.room_code if rm_obj else (rm_raw or None),
                "room_id": rm_obj.id if rm_obj else None
            },
            source_doc=filename
        )
        counts["fixed_slot_rules"] += 1

    # 5. Compiled & Custom Constraints (executable primitives: ban_slot, max_daily_hours, same_time_sync, etc.)
    for idx, item in enumerate(parsed.get("other_constraints") or [], start=1):
        title = str(item.get("title") or f"Document Constraint {idx}").strip()
        desc = str(item.get("description") or title).strip()
        cat_raw = str(item.get("category") or "CUSTOM_CONSTRAINT").upper()
        sev_raw = str(item.get("severity") or "HARD_CONSTRAINT").upper()
        cat = getattr(RuleCategory, cat_raw, RuleCategory.CUSTOM_CONSTRAINT)
        sev = getattr(RuleSeverity, sev_raw, RuleSeverity.HARD_CONSTRAINT)
        params = dict(item.get("params")) if isinstance(item.get("params"), dict) else {}
        r_type = str(item.get("rule_type") or params.get("type") or "custom").strip()

        # Resolve faculty reference if present
        if params.get("faculty_code") or params.get("faculty_name"):
            f_obj = _resolve_faculty(db, params.get("faculty_code") or params.get("faculty_name"), all_fac)
            if f_obj:
                params["faculty_code"] = f_obj.primary_code
                params["faculty_id"] = f_obj.id
        if params.get("day"):
            params["day"] = _normalize_day_name(params.get("day")) or params.get("day")

        logic_payload = {"type": r_type, **params, "text": desc}
        if r_type in (
            "ban_slot", "max_daily_hours", "same_time_sync", "pin_room", "pin_slot",
            "fy_faculty_busy", "min_total_sessions", "overflow_slot", "specific_date_sessions"
        ):
            counts["compiled_constraint_rules"] += 1

        r_code = f"DOCCON_{p_tag}_{slug_file}_{idx}"
        _upsert_rule(
            db=db,
            rule_code=r_code,
            title=title,
            description=desc,
            category=cat,
            severity=sev,
            project_id=project_id,
            department_id=dept_id,
            academic_year_id=ay_id,
            affected_entities={},
            rule_logic=logic_payload,
            source_doc=filename
        )
        counts["other_rules"] += 1

    # 6. Academic Calendar Extraction (Instructional start/end, exam windows, holidays -> weekday_counts)
    cal_raw = parsed.get("academic_calendar")
    if isinstance(cal_raw, dict) and (cal_raw.get("semester_start") or cal_raw.get("instructional_end") or cal_raw.get("semester_end")):
        cal_summary = compute_instructional_weekday_counts(cal_raw)
        if cal_summary.get("weekday_counts"):
            _upsert_rule(
                db=db,
                rule_code=f"CALENDAR_{p_tag}_{slug_file}",
                title=f"Academic Calendar: {cal_summary['semester_start']} to {cal_summary['instructional_end']}",
                description=(
                    f"Instructional days ({cal_summary['total_instructional_days']} total): "
                    + ", ".join(f"{k[:3]}={v}" for k, v in cal_summary["weekday_counts"].items())
                ),
                category=RuleCategory.CUSTOM_CONSTRAINT,
                severity=RuleSeverity.HARD_CONSTRAINT,
                project_id=project_id,
                department_id=dept_id,
                academic_year_id=ay_id,
                affected_entities={},
                rule_logic={"type": "academic_calendar", **cal_summary},
                source_doc=filename,
            )
            counts["compiled_constraint_rules"] += 1

    # 7. Ambiguities -> VerificationFlag
    for idx, amb in enumerate(parsed.get("ambiguities") or [], start=1):
        q_txt = str(amb.get("question") or amb.get("description") or amb).strip()
        if not q_txt:
            continue
        db.add(VerificationFlag(
            entity_table="uploaded_documents",
            entity_id=project_id or 0,
            field_name=f"{doc_type}:{filename}",
            flag_type="LLM_DOCUMENT_CLARIFICATION",
            verification_status=VerificationStatus.NEEDS_CONFIRMATION,
            system_notes=q_txt
        ))
        counts["ambiguities_flagged"] += 1

    # 7. Rooms fallback when doc_type == 'rooms' (useful for scanned PDFs / photos / custom room tables)
    rooms_list = parsed.get("rooms_found") or []
    if doc_type == "rooms" and isinstance(rooms_list, list) and rooms_list:
        from app.parser.room_parser import sync_extracted_rooms_to_db
        norm_rooms = []
        for rm in rooms_list:
            if not isinstance(rm, dict) or not rm.get("room_code"):
                continue
            r_type = str(rm.get("room_type") or "CLASSROOM").upper()
            norm_rooms.append({
                "room_code": str(rm["room_code"]).strip().upper(),
                "room_name": str(rm.get("room_name") or rm["room_code"]).strip(),
                "room_type": "LABORATORY" if "LAB" in r_type else "CLASSROOM",
                "seating_capacity": int(rm.get("seating_capacity") or (25 if "LAB" in r_type else 70))
            })
        if norm_rooms:
            sync_extracted_rooms_to_db(db, norm_rooms, purge_unlisted=False)
            counts["rooms_synced"] = len(norm_rooms)

    db.commit()
    return {
        "status": "ANALYZED",
        "filename": filename,
        "doc_type": doc_type,
        "summary": parsed.get("summary") or f"Analyzed {filename} with Gemini LLM.",
        "counts": counts
    }


def analyze_document_with_llm(
    db: Session,
    file_path: str,
    doc_type: str,
    dept_code: str = "IT",
    project_id: Optional[int] = None,
    doc_label: Optional[str] = None
) -> Dict[str, Any]:
    """
    Reads an uploaded document (Excel, PDF, CSV, TXT, JSON, DOCX) with Gemini LLM
    and persists all understood constraints, fixed rooms, fixed slots, and FY faculty
    overlap-protection busy slots into the database.
    """
    if not settings.GEMINI_API_KEY:
        return {"status": "SKIPPED", "reason": "GEMINI_API_KEY not configured", "counts": {}}

    doc_text = extract_text_from_any_document(file_path)
    attachments = build_multimodal_attachments(file_path, doc_text)
    if not doc_text and not attachments:
        return {"status": "SKIPPED", "reason": "No readable text or visual attachment in document", "counts": {}}

    fac_list = db.query(Faculty).all()
    room_list = db.query(Room).all()
    course_list = db.query(Course).all()

    fac_ctx = ", ".join([f"{f.primary_code} ({f.full_name})" for f in fac_list[:60]]) or "None yet"
    room_ctx = ", ".join([f"{r.room_code} [{r.room_type}]" for r in room_list[:60]]) or "None yet"
    course_ctx = ", ".join([f"{c.course_code}: {c.course_title}" for c in course_list[:80]]) or "None yet"

    context_summary = (
        f"Department: {dept_code}\n"
        f"Document Type: {doc_type} | Label: {doc_label or doc_type}\n"
        f"Filename: {os.path.basename(file_path)}\n"
        f"Known Faculty Roster: {fac_ctx}\n"
        f"Known Rooms/Labs: {room_ctx}\n"
        f"Known Courses: {course_ctx}\n"
        f"Standard Periods: 10:00-11:00, 11:00-12:00, 12:45-13:45, 13:45-14:45, 15:00-16:00, 16:00-17:00 (Monday to Saturday)."
    )

    slot_rule_line = (
        "Do NOT put institutional SY/TY Central Slots (MDM/OE/PSD/Japanese) into fixed_course_slots — those are already loaded separately."
        if doc_type == "central_slots"
        else "Extract any non-FY subject/session locked to a specific day and time into fixed_course_slots."
    )
    prompt = f"""
Carefully read EVERY section, row, table, note, and footnote of the provided document (Document Type: {doc_type}).
Extract ONLY constraints, schedules, room pins, faculty unavailability, and First Year (FY/FE) fixed slots
so that ALL institutional constraints are fulfilled by the timetable solver.

CRITICAL RULES:
1. DO NOT compute or sum faculty workload hours — workload totals are computed deterministically elsewhere.
2. NEVER invent, guess, or copy placeholder faculty codes. Only include a slot if an explicit faculty abbreviation/code or real name from the Known Faculty Roster actually appears in that cell or note.
3. EXCEL / GRID TIMETABLE INTERPRETATION:
   - ALWAYS match each cell by its exact column prefix C1, C2, C3, ... to the header row's C1, C2, C3, ...! Never shift columns when earlier cells are blank.
   - Column headers M, T, W, T, F, S (or Mon..Sat) stand for Monday, Tuesday, Wednesday, Thursday, Friday, Saturday in order.
   - College timetable afternoon hours like '1.45 to 2.45', '3.00 to 4.00', '4.00 to 5.00' mean 13:45 to 14:45, 15:00 to 16:00, 16:00 to 17:00 in 24-hour format.
   - Merged 2-row slots (e.g. a value in row '10.00 to 11.00' followed by empty '11.00 to 12.00') are 2-hour sessions (10:00 to 12:00).
4. FIRST YEAR (FY / FE) FIXED SLOTS FOR DEPARTMENT FACULTY:
   - If the document mentions fixed time slots (day & time) where a real department faculty member teaches First Year (FY / FE),
     extract each such slot into "fy_faculty_fixed_slots".
   - These will ONLY be used to block that faculty member at that day/time so they have ZERO faculty overlap.
5. {slot_rule_line}
6. EXECUTABLE CONSTRAINT COMPILATION:
   Whenever a scheduling restriction specifies time windows, day bans, lab/theory timing rules, daily hour limits, course synchronization, semester session counts, overflow slots, or specific calendar dates, compile it into 'other_constraints' with rule_type and params using one of these exact solver primitives:
   - rule_type='ban_slot', params: {{faculty_code, class_code, component_type ('THEORY'|'PRACTICAL'|'PROJECT'), course, day ('Monday'..'Saturday'|'ALL'), start_time, end_time, before_hour, after_hour, periods}}
   - rule_type='max_daily_hours', params: {{faculty_code, class_code, max_hours}}
   - rule_type='same_time_sync', params: {{courses: ['C1','C2'], class_code}}
   - rule_type='min_total_sessions', params: {{component_type: 'THEORY'|'PRACTICAL', credits: 3|1|null, min_sessions: 36|10, max_sessions: null|12}}
   - rule_type='overflow_slot', params: {{start_time: '17:00', end_time: '17:30', applicable_credits: 3, trigger: 'below_min_sessions'}}
   - rule_type='specific_date_sessions', params: {{courses: ['MDM', 'Open Elective'], dates: ['YYYY-MM-DD'], use_common_slot: true}}
7. ACADEMIC CALENDAR EXTRACTION:
   If the document contains an Academic Calendar (semester start/end dates, exam dates, holidays), fill the 'academic_calendar' object with ISO dates ('YYYY-MM-DD') so the solver can count exact available instructional Mondays..Saturdays. Treat green-marked dates as holidays and orange-marked dates as non-working days (including non-working Saturdays), and use the regular instructional end date for 'instructional_end'.
8. Return STRICT valid JSON only matching this schema:
""" + """{
  "summary": "1-2 sentence summary of constraints/schedules found in this document",
  "fy_faculty_fixed_slots": [
    {
      "faculty_code": "FAC_CODE_OR_NAME",
      "faculty_name": "Full Name if shown",
      "day": "Monday",
      "start_time": "10:00",
      "end_time": "12:00",
      "course_or_note": "FY PPS Lab / FY Engineering Exploration"
    }
  ],
  "faculty_unavailability": [
    {
      "faculty_code": "FAC_CODE_OR_NAME",
      "day": "Saturday",
      "start_time": null,
      "end_time": null,
      "periods": null,
      "after_hour": null,
      "reason": "Exact reason from document"
    }
  ],
  "fixed_room_assignments": [
    {
      "course_code_or_title": "Course code or title",
      "class_code": "TY",
      "room_code": "L2",
      "reason": "Exact note from document"
    }
  ],
  "fixed_course_slots": [
    {
      "course_code_or_title": "Course code or title",
      "class_code": "TY",
      "day": "Wednesday",
      "start_time": "15:00",
      "end_time": "17:00",
      "room_code": null,
      "reason": "Fixed slot note"
    }
  ],
  "other_constraints": [
    {
      "title": "Short rule title",
      "category": "CUSTOM_CONSTRAINT",
      "severity": "HARD_CONSTRAINT",
      "rule_type": "ban_slot | max_daily_hours | same_time_sync | custom",
      "description": "Full explanation of constraint",
      "params": {}
    }
  ],
  "rooms_found": [
    {
      "room_code": "CR-101",
      "room_name": "Classroom 101",
      "room_type": "CLASSROOM",
      "seating_capacity": 70
    }
  ],
  "academic_calendar": {
    "semester_start": null,
    "instructional_end": null,
    "semester_end": null,
    "exam_windows": [
      {"name": "Mid-Semester Examination", "start": "YYYY-MM-DD", "end": "YYYY-MM-DD"}
    ],
    "holidays": ["YYYY-MM-DD"]
  },
  "ambiguities": [
    {
      "question": "Clear question about any unclear instruction"
    }
  ]
}
"""
    raw = call_gemini_llm(
        user_prompt=prompt,
        context_summary=f"{context_summary}\n\nDOCUMENT CONTENT:\n{doc_text or '[Visual / Scanned Document Attached]'}",
        json_mode=True,
        attachments=attachments
    )
    if not raw:
        return {"status": "NO_LLM_RESPONSE", "reason": "Gemini API returned empty or failed", "counts": {}}

    def _try_parse_json(raw_txt: str) -> Optional[Dict[str, Any]]:
        clean = (raw_txt or "").strip()
        if "```json" in clean:
            clean = clean.split("```json")[1].split("```")[0].strip()
        elif "```" in clean:
            clean = clean.split("```")[1].split("```")[0].strip()
        s_i, e_i = clean.find("{"), clean.rfind("}")
        if s_i != -1 and e_i > s_i:
            clean = clean[s_i:e_i + 1]
        for candidate in (
            clean,
            re.sub(r"[\x00-\x1f]+", " ", clean),
            re.sub(r",\s*([}\]])", r"\1", re.sub(r"[\x00-\x1f]+", " ", clean))
        ):
            try:
                obj = json.loads(candidate)
                if isinstance(obj, dict):
                    return obj
            except Exception:
                continue
        return None

    parsed = _try_parse_json(raw)
    if parsed is None:
        # One concise JSON-repair retry via Gemini before failing
        repair_raw = call_gemini_llm(
            user_prompt="Fix the syntax of the following malformed JSON and return ONLY valid JSON matching the object schema, with no trailing commas or unescaped quotes.",
            context_summary=raw[:16000],
            json_mode=True
        )
        if repair_raw:
            parsed = _try_parse_json(repair_raw)

    if parsed is None:
        return {"status": "JSON_PARSE_ERROR", "reason": "Failed to parse Gemini JSON output after repair retry", "counts": {}}

    return apply_llm_document_extractions(
        db=db,
        parsed=parsed,
        file_path=file_path,
        doc_type=doc_type,
        dept_code=dept_code,
        project_id=project_id
    )
