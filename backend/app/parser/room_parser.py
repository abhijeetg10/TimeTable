import os
import re
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from app.models.infrastructure import Room

# Canonical laboratory keywords (case-insensitive)
LAB_KEYWORDS = [
    "lab", "laboratory", "practical", "workshop", "computing",
    "computer center", "server room", "programming", "software",
    "hardware", "network", "iot", "data science", "ai / ml", "aiml",
    "project lab", "research lab"
]

def is_laboratory_identifier(identifier: str, context_text: str = "", declared_type: Optional[str] = None) -> bool:
    """
    Generalized determination of whether a room is a laboratory facility.
    Supports all academic institutional conventions without hardcoding specific room instances.
    """
    if declared_type:
        dt = declared_type.upper().strip()
        if "LAB" in dt or "PRACTICAL" in dt or "WORKSHOP" in dt or "COMPUT" in dt:
            return True
        if "CLASS" in dt or "LECTURE" in dt or "THEORY" in dt:
            return False

    combined = f"{identifier} {context_text}".lower()
    
    # 1. Check keyword presence
    if any(k in combined for k in LAB_KEYWORDS):
        return True

    # 2. Check code prefixes: L1, L2, L-1, L01, IL1, IL-1, LAB1, CL1, PL1, SL1, HL1, NL1
    clean_id = re.sub(r"\(.*?\)", "", identifier).strip().upper()
    first_token = clean_id.split()[0] if clean_id else ""
    if re.match(r"^(L|IL|LAB|CL|PL|SL|HL|NL)[-_]?\d+$", first_token):
        return True

    return False

def extract_room_tokens_from_line(line: str) -> List[Dict[str, Any]]:
    """
    Extracts individual room specifications from a single line of text or table row.
    Handles comma/semicolon separation, section headers (e.g. 'Classrooms:', 'Labs:'),
    and inline capacity annotations (e.g. '(capacity -25)', '25 seats').
    """
    line = line.strip()
    if not line:
        return []

    # Ignore timestamp strings (e.g. '11:00 AM - 12:00 PM', '11 AM')
    if re.search(r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b", line, re.IGNORECASE):
        return []

    # Check line-level section header prefix
    prefix_type = None
    if re.match(r"^(?:labs?|laboratories?|practical\s*rooms?)\s*[:\-–]\s*", line, re.IGNORECASE):
        prefix_type = "LABORATORY"
        line = re.sub(r"^(?:labs?|laboratories?|practical\s*rooms?)\s*[:\-–]\s*", "", line, flags=re.IGNORECASE)
    elif re.match(r"^(?:classrooms?|classes|lecture\s*halls?|theory\s*rooms?)\s*[:\-–]\s*", line, re.IGNORECASE):
        prefix_type = "CLASSROOM"
        line = re.sub(r"^(?:classrooms?|classes|lecture\s*halls?|theory\s*rooms?)\s*[:\-–]\s*", "", line, flags=re.IGNORECASE)

    # Split on comma, semicolon, or slash when listing multiple room codes
    # Avoid splitting 'AI / ML'
    protected_line = re.sub(r"AI\s*/\s*ML", "AI_ML", line, flags=re.IGNORECASE)
    raw_items = [it.strip().replace("AI_ML", "AI/ML") for it in re.split(r"[,;]+", protected_line) if it.strip()]

    extracted = []
    for item in raw_items:
        if not item or item.lower() in ["classroom", "laboratory", "labs", "rooms", "room"]:
            continue

        # Extract explicit capacity if present
        paren_cap = re.search(r"\(\s*(?:capacity|cap|seats)?\s*[-–:]?\s*(\d{2,3})\s*(?:seats|capacity)?\s*\)", item, re.IGNORECASE)
        clean_for_cap = re.sub(r"\b(?:CR|IL|LAB|LABORATORY|LH|L)[-_]?\s*\d+\b", "", item, flags=re.IGNORECASE)
        cap_match = re.search(r"(?:capacity|cap|seats)\s*[:\-–]?\s*(\d{2,3})", clean_for_cap, re.IGNORECASE)
        
        cap = 0
        if paren_cap:
            cap = int(paren_cap.group(1))
        elif cap_match:
            cap = int(cap_match.group(1))

        # Check room type
        is_lab = is_laboratory_identifier(item, context_text=line, declared_type=prefix_type)
        room_type = "LABORATORY" if is_lab else "CLASSROOM"
        if cap == 0:
            cap = 25 if is_lab else 70

        # Clean display name
        display_name = re.sub(r"\(.*?\)", "", item).strip(" -–:,")

        # Derive normalized room code
        code_match = re.search(
            r"\b(CR\s*[-_]?\s*\d+|IL\s*[-_]?\s*\d+|LAB\s*[-_]?\s*\d+|LH\s*[-_]?\s*\d+|L[-_]?\d+|[A-Z]{1,4}[-_]?\d{1,4})\b",
            display_name,
            re.IGNORECASE
        )
        if code_match:
            raw_code = code_match.group(1).upper().replace(" ", "")
            if raw_code.startswith("CR") and not raw_code.startswith("CR-") and raw_code[2:].isdigit():
                clean_code = "CR-" + raw_code[2:]
            elif raw_code.startswith("IL-") and raw_code[3:].isdigit():
                clean_code = "IL" + raw_code[3:]
            elif raw_code.startswith("L-") and raw_code[2:].isdigit():
                clean_code = "L" + raw_code[2:]
            elif raw_code.startswith("LAB") and raw_code[3:].isdigit():
                clean_code = "LAB-" + raw_code[3:]
            else:
                clean_code = raw_code
        else:
            # Descriptive room names: e.g. 'Programming Lab', 'Computer Laboratory 2'
            words = display_name.split()
            slug = "-".join(w[:4].upper() for w in words[:3])
            clean_code = slug or "RM-" + str(abs(hash(display_name)) % 1000)

        extracted.append({
            "room_code": clean_code,
            "room_name": display_name or clean_code,
            "room_type": room_type,
            "seating_capacity": cap
        })

    return extracted

def parse_rooms_from_file(file_path: str) -> List[Dict[str, Any]]:
    """
    Parses classrooms and laboratories from an uploaded file (PDF, Excel, or CSV).
    Extracts all declared facilities and returns normalized room dictionaries.
    """
    ext = os.path.splitext(file_path)[1].lower()
    extracted_rooms = []
    seen_codes = set()

    def _add_room(r: Dict[str, Any]):
        code = r["room_code"]
        if code not in seen_codes:
            seen_codes.add(code)
            extracted_rooms.append(r)

    if ext == ".pdf":
        import pypdf
        try:
            reader = pypdf.PdfReader(file_path)
            for page in reader.pages:
                text = page.extract_text() or ""
                for line in text.splitlines():
                    for r in extract_room_tokens_from_line(line):
                        _add_room(r)
        except Exception as e:
            print(f"Error parsing rooms PDF '{file_path}':", e)

    elif ext in [".xlsx", ".xlsm", ".xls", ".csv"]:
        import openpyxl
        try:
            wb = openpyxl.load_workbook(file_path, data_only=True)
            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                for row in ws.iter_rows(values_only=True):
                    if not row or not any(row):
                        continue
                    row_str = " ".join([str(c) for c in row if c is not None])
                    for r in extract_room_tokens_from_line(row_str):
                        _add_room(r)
        except Exception as e:
            print(f"Error parsing rooms Excel '{file_path}':", e)

    return extracted_rooms

def sync_extracted_rooms_to_db(
    db: Session,
    extracted_rooms: List[Dict[str, Any]],
    purge_unlisted: bool = False
) -> Dict[str, Any]:
    """
    Safely synchronizes extracted rooms into the database:
    - Never deletes system-reserved rooms (e.g. CENTRAL, CAMPUS).
    - Idempotently adds or updates rooms.
    - If purge_unlisted=False (standard for Document B uploads), existing rooms are preserved
      so that uploading labs does not delete classrooms, and vice versa.
    """
    if not extracted_rooms:
        return {
            "status": "NOOP",
            "message": "No valid rooms extracted.",
            "total_rooms": db.query(Room).count(),
            "created": 0,
            "updated": 0,
            "laboratories": db.query(Room).filter(Room.room_type == "LABORATORY").count(),
            "classrooms": db.query(Room).filter(Room.room_type == "CLASSROOM").count()
        }

    uploaded_codes = set(r["room_code"] for r in extracted_rooms)
    created_count = 0
    updated_count = 0

    if purge_unlisted:
        existing = {r.room_code: r for r in db.query(Room).all()}
        for code, r_obj in existing.items():
            if code not in uploaded_codes and code not in ["CENTRAL", "CAMPUS"]:
                try:
                    db.delete(r_obj)
                except Exception:
                    pass
        db.flush()

    for r_info in extracted_rooms:
        r_obj = db.query(Room).filter_by(room_code=r_info["room_code"]).first()
        if r_obj:
            r_obj.room_name = r_info["room_name"]
            r_obj.room_type = r_info["room_type"]
            r_obj.seating_capacity = r_info["seating_capacity"]
            updated_count += 1
        else:
            db.add(Room(
                room_code=r_info["room_code"],
                room_name=r_info["room_name"],
                room_type=r_info["room_type"],
                seating_capacity=r_info["seating_capacity"],
                is_department_exclusive=True
            ))
            created_count += 1

    db.commit()

    total_rooms = db.query(Room).count()
    labs_count = db.query(Room).filter(Room.room_type == "LABORATORY").count()
    classrooms_count = db.query(Room).filter(Room.room_type == "CLASSROOM").count()

    return {
        "status": "SUCCESS",
        "message": f"Successfully synchronized {len(extracted_rooms)} rooms ({created_count} created, {updated_count} updated). Total active: {total_rooms} ({labs_count} Labs, {classrooms_count} Classrooms).",
        "created": created_count,
        "updated": updated_count,
        "total_rooms": total_rooms,
        "laboratories": labs_count,
        "classrooms": classrooms_count,
        "rooms": extracted_rooms
    }
