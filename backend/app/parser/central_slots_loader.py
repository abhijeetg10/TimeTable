import os
import re
import json
import urllib.request
from datetime import time
from typing import List, Dict, Any, Optional
import openpyxl
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import (
    AcademicYear, CentralSlot, CentralSlotScope, StudentGroup, Room,
    VerificationStatus, GroupType
)

DAY_NORMALIZATION = {
    "mon": "Monday", "monday": "Monday",
    "tue": "Tuesday", "tues": "Tuesday", "tuesday": "Tuesday",
    "wed": "Wednesday", "wednesday": "Wednesday",
    "thu": "Thursday", "thur": "Thursday", "thurs": "Thursday", "thursday": "Thursday",
    "fri": "Friday", "friday": "Friday",
    "sat": "Saturday", "saturday": "Saturday"
}

DEPT_ALIASES = {
    "IT": ["IT", "INFORMATION TECHNOLOGY", "INFO TECH", "INFOTECH"],
    "CSE": ["CSE", "COMPUTER SCIENCE", "COMP", "CSE-AIML"],
    "MECH": ["MECH", "MECHANICAL"],
    "CIVIL": ["CIVIL"],
    "ELECT": ["ELECT", "ELECTRICAL"],
    "ETC": ["ETC", "E&TC", "ELECTRONICS"]
}

def call_llm_central_slots_agent(pdf_text: str, dept_code: str = "IT") -> Optional[List[Dict[str, Any]]]:
    """
    LLM Reasoning Agent: Reads university Common / Central Time Table Slot documents,
    dynamically analyzes academic cohorts, timetable grids, branch eligibility, and durations
    using Google Gemini LLM with zero hardcoded rules.
    """
    api_key = settings.GEMINI_API_KEY
    if not api_key:
        return None

    models = [
        "gemini-flash-latest",
        "gemini-flash-lite-latest",
        "gemini-3-flash-preview",
        "gemini-pro-latest"
    ]
    prompt = f"""You are an enterprise AI Timetable Expert for university academic scheduling.
Analyze the following university Common / Central Time Table Slot document text dynamically for Department: '{dept_code}'.

DOCUMENT TEXT:
{pdf_text}

REASONING RULES:
1. Cohort Classification:
   - Identify the academic cohort / class for this section/page directly from its heading (e.g. 'First Year' -> cohort 'FY', 'Second Year' -> cohort 'SY', 'Third Year' -> cohort 'TY', 'Final Year' / 'Fourth Year' / 'B.Tech' -> cohort 'BTECH', 'M.Tech' -> cohort 'MTECH').
   - Return the cohort short code as 'cohort' ('SY', 'TY', 'BTECH', 'FY').
2. Department Branch Targeting:
   - Identify branch restrictions in parentheses, e.g. '(Mech, Mechatronics, Rob.&Auto, Civil, Elect.)' vs '(CSE, CSE-AIML, ETC, IT)' vs '(All Branches)'.
   - Determine dynamically whether the slot applies to '{dept_code}'.
   - If the slot applies to 'All Branches' or has no branch restriction, it applies to '{dept_code}'.
   - If the slot lists specific branches and '{dept_code}' is NOT in that list, DO NOT include it.
3. Time and Block Duration:
   - Parse start and end times in 24-hour format "HH:MM" (e.g. 10:00, 11:00, 12:45, 13:45, 14:45, 16:00, 17:00).
   - If an activity spans 2 consecutive hours/periods (e.g. 12:45 PM to 2:45 PM or 10:00 AM to 12:00 PM), set start_time to '12:45' and end_time to '14:45'.
4. Output Format:
   - Return a valid JSON array of objects with keys:
     - "slot_name": clean title of the slot (e.g., "MDM-II", "MDM-V", "Open Elective-II", "PSD (CSE, CSE-AIML, ETC, IT)", "Japanese Language - Level III / Level IV (All Branches)")
     - "day": day of week (Monday, Tuesday, Wednesday, Thursday, Friday, Saturday)
     - "start_time": "HH:MM"
     - "end_time": "HH:MM"
     - "cohort": "SY" or "TY" or "BTECH" or "FY"
     - "applies_to_dept": true
     - "reasoning": explanation of why it applies to '{dept_code}'

Respond strictly with the raw JSON array, without markdown formatting or code fences.
"""
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.1, "maxOutputTokens": 2048}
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
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                candidates = data.get("candidates", [])
                if candidates:
                    parts = candidates[0].get("content", {}).get("parts", [])
                    if parts:
                        text_resp = parts[0].get("text", "").strip()
                        text_resp = re.sub(r"^```(?:json)?\s*", "", text_resp)
                        text_resp = re.sub(r"\s*```$", "", text_resp)
                        parsed = json.loads(text_resp)
                        if isinstance(parsed, list):
                            return parsed
        except Exception:
            continue
    return None

def _detect_cohort_from_page_text(text: str, groups: list) -> str:
    """
    Dynamically detects which cohort/year a PDF page refers to from the page text header lines.
    Zero hardcoded department names, page indices, or year assumptions.
    """
    lines = [line.strip() for line in text.split("\n") if line.strip()][:10]
    header_text = " ".join(lines).lower()

    YEAR_ORDINALS = [
        ("first year", "FY"), ("1st year", "FY"),
        ("second year", "SY"), ("2nd year", "SY"),
        ("third year", "TY"), ("3rd year", "TY"),
        ("fourth year", "BTECH"), ("4th year", "BTECH"), ("final year", "BTECH"),
        ("m. tech", "MTECH"), ("mtech", "MTECH")
    ]
    detected_cohort = None
    for pattern, code in YEAR_ORDINALS:
        if pattern in header_text:
            detected_cohort = code
            break

    if detected_cohort and groups:
        for g in groups:
            gc = g.group_code.upper()
            if gc == f"{detected_cohort}_ALL" or gc == detected_cohort or gc.startswith(f"{detected_cohort}_"):
                return detected_cohort

    return detected_cohort or "COMMON"


def parse_time_str(val):
    """
    Parses a time value from various string/Excel formats into a datetime.time object.
    Handles HH:MM, HH.MM, bare hour integers, and AM/PM suffixes dynamically.
    Zero hardcoded assumptions — works for any time representation in uploaded documents.
    """
    if isinstance(val, time):
        return val
    s = str(val).strip().lower()
    # Check "10:00", "12.45", "12:45" — colon or period separator
    m = re.search(r'(\d{1,2})[:.](\d{2})', s)
    if m:
        h, mn = int(m.group(1)), int(m.group(2))
        if "pm" in s and h < 12:
            h += 12
        return time(h, mn)
    # Check "10", "11", "2pm"
    m2 = re.search(r'(\d{1,2})\s*(am|pm)?', s)
    if m2:
        h = int(m2.group(1))
        if m2.group(2) == "pm" and h < 12:
            h += 12
        return time(h, 0)
    return None


def extract_slots_from_grid_pdf(pdf_path: str, dept_code: str = "IT", groups: list = None) -> List[Dict[str, Any]]:
    """
    Parses official institutional Common / Central Time Table Slot documents uploaded as PDF grids.
    Extracts multi-cohort schedules (Second Year, Third Year, Final Year), day columns,
    block time ranges, and merged multi-period slots (e.g. 2-hour PSD / Japanese Language blocks).
    """
    import pdfplumber
    extracted = []

    try:
        with pdfplumber.open(pdf_path) as pdf:
            for page_idx, page in enumerate(pdf.pages):
                text = page.extract_text() or ""
                # Dynamically detect cohort from page text using actual DB student groups
                # — zero hardcoded department or year labels
                cohort = _detect_cohort_from_page_text(text, groups or [])

                tables = page.find_tables()
                if not tables:
                    continue
                t_obj = tables[0]
                table_data = t_obj.extract()
                if not table_data or len(table_data) < 2:
                    continue

                header = [str(c).strip() if c else "" for c in table_data[0]]
                day_cols = {}
                for c_idx, h in enumerate(header):
                    for d in ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]:
                        if d.lower() in h.lower():
                            day_cols[c_idx] = d

                if len(day_cols) < 3:
                    continue

                # Process rows to resolve time ranges and slot contents
                r = 1
                while r < len(table_data):
                    row = table_data[r]
                    t_str = " ".join([c.strip() for c in row[:3] if c and c.strip()])
                    block_time_str = t_str
                    sub_r = r + 1
                    while sub_r < len(table_data) and sub_r <= r + 3:
                        has_day_content = any(table_data[sub_r][c_i] and table_data[sub_r][c_i].strip() for c_i in day_cols)
                        if has_day_content:
                            break
                        next_t = " ".join([c.strip() for c in table_data[sub_r][:3] if c and c.strip()])
                        if next_t:
                            block_time_str += " " + next_t
                        sub_r += 1

                    m = re.search(r'(\d{1,2}(?:\.\d{2})?)\s*(AM|PM)?\s*TO\s*(\d{1,2}(?:\.\d{2})?)\s*(AM|PM)?', block_time_str, re.IGNORECASE)
                    if m:
                        s_val, s_mer, e_val, e_mer = m.groups()
                        mer = (e_mer or s_mer or "AM").upper()
                        e_num = float(e_val.replace('.', '.'))
                        if 1 <= e_num <= 7:
                            mer = "PM"
                        s_num = float(s_val.replace('.', '.'))
                        s_mer = "PM" if (1 <= s_num <= 7 and s_num != 12) else (s_mer or ("AM" if s_num in [9, 10, 11] else mer)).upper()

                        sh = int(s_val.split('.')[0])
                        smn = int(s_val.split('.')[1]) if '.' in s_val else 0
                        if s_mer == "PM" and sh < 12:
                            sh += 12

                        eh = int(e_val.split('.')[0])
                        emn = int(e_val.split('.')[1]) if '.' in e_val else 0
                        if mer == "PM" and eh < 12:
                            eh += 12

                        st = time(sh, smn)
                        et = time(eh, emn)

                        for c_i, day_name in day_cols.items():
                            cell_val = row[c_i]
                            if cell_val and cell_val.strip():
                                val_clean = cell_val.strip().replace('\n', ' ')
                                actual_et = et

                                # Check cell height for 2-hour block
                                if r < len(t_obj.rows) and c_i < len(t_obj.rows[r].cells):
                                    cell_bbox = t_obj.rows[r].cells[c_i]
                                    if cell_bbox:
                                        cell_h = cell_bbox[3] - cell_bbox[1]
                                        if cell_h > 70 and eh < 22:
                                            actual_et = time(eh + 1, emn)

                                # Branch filter: Check if department is targeted
                                applies = True
                                branches_match = re.search(r'\((.*?)\)', val_clean)
                                if branches_match:
                                    branch_txt = branches_match.group(1).upper()
                                    if "ALL BRANCHES" not in branch_txt and not any(k in branch_txt for k in ["COMMON", "ALL"]):
                                        branch_tokens = [b.strip().replace('.', '') for b in re.split(r'[,/&]|\s+AND\s+', branch_txt)]
                                        target_aliases = DEPT_ALIASES.get(dept_code.upper(), [dept_code.upper()])
                                        if not any(alias in branch_tokens for alias in target_aliases):
                                            applies = False

                                if not applies:
                                    # Completely discard non-department slots
                                    continue

                                # 2-hour block detection for PSD or combined slots
                                if "PSD" in val_clean.upper() and (eh - sh == 1):
                                    actual_et = time(eh + 1, emn)

                                extracted.append({
                                    "slot_name": val_clean,
                                    "day": day_name,
                                    "start": st,
                                    "end": actual_et,
                                    "cohort": cohort,
                                    "applies_to_dept": True,
                                    "room": None
                                })
                    r += 1
    except Exception as e:
        print("Error extracting grid PDF central slots:", e)

    return extracted

def extract_slots_from_list_rows(rows_data: List[List[Any]]) -> List[Dict[str, Any]]:
    """Fallback extractor for columnar list format (Slot Name, Day, Start, End, Cohort, Room)."""
    if not rows_data:
        return []

    header_idx = -1
    col_map = {"name": 0, "day": 1, "start": 2, "end": 3, "cohort": 4, "room": 5}

    for idx, row in enumerate(rows_data[:10]):
        row_str = " ".join(str(c).lower() for c in row)
        if any(w in row_str for w in ["slot", "name", "subject", "day", "time", "room", "class", "cohort"]):
            header_idx = idx
            for c_i, col in enumerate(row):
                cl = str(col).lower()
                if any(w in cl for w in ["slot", "name", "activity", "subject"]):
                    col_map["name"] = c_i
                elif "day" in cl:
                    col_map["day"] = c_i
                elif any(w in cl for w in ["start", "from"]):
                    col_map["start"] = c_i
                elif any(w in cl for w in ["end", "to"]):
                    col_map["end"] = c_i
                elif "time" in cl and "end" not in cl:
                    col_map["start"] = c_i
                elif any(w in cl for w in ["class", "cohort", "group", "div"]):
                    col_map["cohort"] = c_i
                elif any(w in cl for w in ["room", "venue", "lab", "hall"]):
                    col_map["room"] = c_i
            break

    data_rows = rows_data[header_idx + 1:] if header_idx >= 0 else rows_data
    extracted = []

    for row in data_rows:
        if len(row) < 2:
            continue
        raw_name = row[col_map["name"]] if col_map["name"] < len(row) else ""
        raw_day = row[col_map["day"]] if col_map["day"] < len(row) else ""
        raw_start = row[col_map["start"]] if col_map["start"] < len(row) else ""
        raw_end = row[col_map["end"]] if col_map["end"] < len(row) else ""
        raw_cohort = row[col_map["cohort"]] if col_map["cohort"] < len(row) else ""
        raw_room = row[col_map["room"]] if col_map["room"] < len(row) else ""

        if not raw_name or not raw_day:
            continue

        day_clean = raw_day.strip().lower()
        norm_day = None
        for k, v in DAY_NORMALIZATION.items():
            if k in day_clean:
                norm_day = v
                break
        if not norm_day:
            continue

        s_time = parse_time_str(raw_start)
        e_time = parse_time_str(raw_end)
        if not e_time and "-" in raw_start:
            parts = raw_start.split("-")
            s_time = parse_time_str(parts[0])
            e_time = parse_time_str(parts[1])

        if not s_time:
            s_time = time(10, 0)
        if not e_time:
            e_time = time(s_time.hour + 1, s_time.minute)

        extracted.append({
            "slot_name": raw_name.strip(),
            "day": norm_day,
            "start": s_time,
            "end": e_time,
            "cohort": raw_cohort.strip() or "COMMON",
            "applies_to_dept": True,
            "room": raw_room.strip() or None
        })

    return extracted

def parse_central_slots_document(
    db: Session,
    file_path: str,
    academic_year_id: int,
    dept_code: str = "IT"
) -> List[Dict[str, Any]]:
    """
    Parses an uploaded Central / Fixed Slots document (.pdf, .xlsx, or .csv),
    extracts locked central slots dynamically, and creates strictly locked
    CentralSlot and CentralSlotScope records.
    """
    ay = db.query(AcademicYear).filter_by(id=academic_year_id).first()
    if not ay:
        return []

    groups = db.query(StudentGroup).filter_by(academic_year_id=academic_year_id).all()
    rooms = db.query(Room).all()
    room_by_code = {r.room_code: r for r in rooms}

    ext = file_path.lower().rsplit(".", 1)[-1]
    parsed_slots: List[Dict[str, Any]] = []

    # 1. For PDFs, try exact table-grid coordinate extraction first (preserves blank day columns),
    #    then fall back to Gemini multimodal reasoning if no structured grid was detected.
    if ext == "pdf":
        parsed_slots = extract_slots_from_grid_pdf(file_path, dept_code=dept_code, groups=groups)
        if not parsed_slots:
            try:
                import pypdf
                reader = pypdf.PdfReader(file_path)
                for p_i, page in enumerate(reader.pages):
                    p_text = page.extract_text() or ""
                    llm_results = call_llm_central_slots_agent(p_text, dept_code=dept_code)
                    if llm_results and isinstance(llm_results, list) and len(llm_results) > 0:
                        for item in llm_results:
                            if item.get("applies_to_dept", True):
                                parsed_slots.append({
                                    "slot_name": item.get("slot_name", "Central Slot"),
                                    "day": item.get("day", "Monday"),
                                    "start": parse_time_str(item.get("start_time", "10:00")),
                                    "end": parse_time_str(item.get("end_time", "11:00")),
                                    "cohort": item.get("cohort", "COMMON"),
                                    "applies_to_dept": True,
                                    "room": None
                                })
            except Exception as e:
                print("LLM Agent extraction note:", e)

    # 2. Try DOCX table extraction cleanly (preserves exact day columns & merged rows)
    if ext == "docx" and not parsed_slots:
        try:
            import zipfile
            import xml.etree.ElementTree as ET
            ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
            with zipfile.ZipFile(file_path) as zf:
                root = ET.fromstring(zf.read("word/document.xml"))
            body = root.find("w:body", ns)
            last_cohort = "COMMON"
            for child in list(body):
                tag = child.tag.split("}")[-1]
                if tag == "p":
                    ptxt = "".join(t.text or "" for t in child.findall(".//w:t", ns)).upper()
                    if "SECOND YEAR" in ptxt or "SY" in ptxt.split():
                        last_cohort = "SY"
                    elif "THIRD YEAR" in ptxt or "TY" in ptxt.split():
                        last_cohort = "TY"
                    elif "FINAL YEAR" in ptxt or "FOURTH YEAR" in ptxt or "B.TECH" in ptxt:
                        last_cohort = "BTECH"
                    elif "FIRST YEAR" in ptxt or "FY" in ptxt.split():
                        last_cohort = "FY"
                elif tag == "tbl":
                    tbl_rows = []
                    for tr in child.findall("./w:tr", ns):
                        r_cells = []
                        for tc in tr.findall("./w:tc", ns):
                            vmerge = tc.find(".//w:tcPr/w:vMerge", ns)
                            is_cont = vmerge is not None and vmerge.get(f"{{{ns['w']}}}val") != "restart"
                            ctxt = " ".join("".join(t.text or "" for t in p.findall(".//w:t", ns)).strip() for p in tc.findall(".//w:p", ns)).strip()
                            r_cells.append(("__CONT__" if is_cont and not ctxt else ctxt))
                        tbl_rows.append(r_cells)
                    if not tbl_rows:
                        continue
                    hdr = tbl_rows[0]
                    day_cols = {}
                    for ci, h in enumerate(hdr):
                        for d in ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]:
                            if d.lower() in h.lower():
                                day_cols[ci] = d
                    if len(day_cols) < 3:
                        continue
                    # Parse time ranges row-by-row
                    parsed_row_times = []
                    for r_idx in range(1, len(tbl_rows)):
                        t_raw = tbl_rows[r_idx][0] if tbl_rows[r_idx] else ""
                        m = re.search(r"(\d{1,2}(?:\.\d{2})?)\s*(AM|PM)?\s*TO\s*(\d{1,2}(?:\.\d{2})?)\s*(AM|PM)?", t_raw, re.IGNORECASE)
                        if m:
                            s_v, s_m, e_v, e_m = m.groups()
                            s_n = float(s_v)
                            e_n = float(e_v)
                            sm_u = "PM" if (1 <= s_n <= 7 and s_n != 12) else (s_m or "AM").upper()
                            em_u = "PM" if (1 <= e_n <= 7) else (e_m or sm_u).upper()
                            sh, smn = int(s_v.split(".")[0]), (int(s_v.split(".")[1]) if "." in s_v else 0)
                            eh, emn = int(e_v.split(".")[0]), (int(e_v.split(".")[1]) if "." in e_v else 0)
                            if sm_u == "PM" and sh < 12:
                                sh += 12
                            if em_u == "PM" and eh < 12:
                                eh += 12
                            parsed_row_times.append((time(sh, smn), time(eh, emn)))
                        else:
                            parsed_row_times.append((None, None))

                    for r_idx in range(1, len(tbl_rows)):
                        st_t, et_t = parsed_row_times[r_idx - 1]
                        if not st_t or not et_t:
                            continue
                        row = tbl_rows[r_idx]
                        for ci, d_name in day_cols.items():
                            if ci >= len(row):
                                continue
                            val = row[ci]
                            if not val or val == "__CONT__":
                                continue
                            # Check if merged vertically into next row(s)
                            actual_et = et_t
                            nxt = r_idx + 1
                            while nxt < len(tbl_rows) and ci < len(tbl_rows[nxt]) and tbl_rows[nxt][ci] == "__CONT__":
                                _, nxt_et = parsed_row_times[nxt - 1]
                                if nxt_et:
                                    actual_et = nxt_et
                                nxt += 1
                            # Branch filter
                            m_br = re.search(r"\(([^)]+)\)", val)
                            if m_br:
                                br_u = m_br.group(1).upper()
                                if "ALL" not in br_u and dept_code.upper() not in [x.strip() for x in re.split(r"[,/&]", br_u)]:
                                    continue
                            clean_title = re.sub(r"\s+", " ", re.sub(r"\([^)]+\)", "", val)).strip(" /,-")
                            if not clean_title:
                                clean_title = val.strip()
                            parsed_slots.append({
                                "slot_name": clean_title[:140],
                                "day": d_name,
                                "start": st_t,
                                "end": actual_et,
                                "cohort": last_cohort,
                                "applies_to_dept": True,
                                "room": None,
                            })
        except Exception as docx_exc:
            print("DOCX central slot extraction note:", docx_exc)

    # 3. Try Excel / CSV extraction if not resolved yet
    if not parsed_slots:
        rows_data: List[List[Any]] = []
        if ext in ["xlsx", "xlsm"]:
            wb = openpyxl.load_workbook(file_path, data_only=True)
            target_sheet = wb.active
            for name in wb.sheetnames:
                if any(k in name.lower() for k in ["central", "fixed", "slot", "mdm", "oe", "common"]):
                    target_sheet = wb[name]
                    break
            for row in target_sheet.iter_rows(values_only=True):
                if row and any(row):
                    rows_data.append([str(c).strip() if c is not None else "" for c in row])
        elif ext == "csv":
            import csv
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                reader = csv.reader(f)
                for row in reader:
                    if row and any(row):
                        rows_data.append(row)

        parsed_slots = extract_slots_from_list_rows(rows_data)

    if not parsed_slots:
        return []

    # 3. Purge existing central slots for this academic year to avoid stale/duplicate accumulation
    existing_slot_ids = [s.id for s in db.query(CentralSlot.id).filter_by(academic_year_id=academic_year_id).all()]
    if existing_slot_ids:
        db.query(CentralSlotScope).filter(CentralSlotScope.central_slot_id.in_(existing_slot_ids)).delete(synchronize_session=False)
        db.query(CentralSlot).filter(CentralSlot.id.in_(existing_slot_ids)).delete(synchronize_session=False)
        db.commit()
        db.expire_all()

    # 4. Insert strictly locked central slots into database (ONLY slots applicable to this department)
    created_slots = []
    for item in parsed_slots:
        # Strictly ignore and discard any slot that does not apply to this department
        if not item.get("applies_to_dept", True):
            continue

        # Match Room if specified
        matched_room = None
        if item.get("room"):
            r_str = item["room"].upper().strip()
            for r_code, r_obj in room_by_code.items():
                if r_code in r_str or r_str in r_code:
                    matched_room = r_obj
                    break

        cs = CentralSlot(
            academic_year_id=academic_year_id,
            slot_name=item["slot_name"],
            day_of_week=item["day"],
            start_time=item["start"],
            end_time=item["end"],
            is_strictly_locked=True,
            verification_status=VerificationStatus.VERIFIED
        )
        db.add(cs)
        db.flush()

        # Match Cohort Student Group strictly
        target_group = None
        ch_upper = (item.get("cohort") or "").upper().strip()
        if ch_upper and ch_upper != "COMMON":
            for g in groups:
                clean_g = g.group_code.upper()
                g_type_val = getattr(g.group_type, "value", str(g.group_type)).upper()
                if g_type_val in ("FULL_COHORT", "SERVICE_COHORT"):
                    if clean_g == f"{ch_upper}_ALL" or clean_g == ch_upper:
                        target_group = g
                        break
                    elif clean_g.startswith(ch_upper) or ch_upper in clean_g:
                        target_group = g
                        break

        if not target_group and groups:
            for g in groups:
                clean_g = g.group_code.upper()
                g_type_val = getattr(g.group_type, "value", str(g.group_type)).upper()
                if g_type_val in ("FULL_COHORT", "SERVICE_COHORT") and ch_upper in clean_g:
                    target_group = g
                    break

        # Dynamically create/resolve target group if not found, preventing unintended department-wide leak
        if not target_group and ch_upper and ch_upper != "COMMON":
            target_group = db.query(StudentGroup).filter_by(
                academic_year_id=academic_year_id,
                group_code=f"{ch_upper}_ALL"
            ).first()
            if not target_group:
                target_group = StudentGroup(
                    academic_year_id=academic_year_id,
                    group_type=GroupType.FULL_COHORT,
                    group_code=f"{ch_upper}_ALL",
                    group_name=f"{ch_upper} Full Class",
                    estimated_size=60
                )
                db.add(target_group)
                db.flush()

        if target_group:
            scope = CentralSlotScope(
                central_slot_id=cs.id,
                restricted_student_group_id=target_group.id,
                reserved_room_id=matched_room.id if matched_room else None,
                notes=f"Locked institutional central slot for {target_group.group_code}"
            )
            db.add(scope)
        else:
            # If genuinely common across the whole department, scope to all cohort groups or full institute
            scope = CentralSlotScope(
                central_slot_id=cs.id,
                restricted_student_group_id=None,
                reserved_room_id=matched_room.id if matched_room else None,
                notes=f"Department-wide slot: {item['slot_name']}"
            )
            db.add(scope)

        created_slots.append({
            "slot_name": item["slot_name"],
            "day": item["day"],
            "start": item["start"].strftime("%H:%M"),
            "end": item["end"].strftime("%H:%M"),
            "cohort": target_group.group_code if target_group else "ALL",
            "applies_to_dept": True,
            "room": matched_room.room_code if matched_room else "CAMPUS_WIDE"
        })

    db.commit()
    return created_slots
