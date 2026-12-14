import openpyxl
import io
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models import Room, RoomCapability

router = APIRouter(prefix="/rooms", tags=["Classrooms & Laboratories Management"])

class RoomCreate(BaseModel):
    room_code: str
    room_name: str
    room_type: str = "CLASSROOM" # 'CLASSROOM', 'LABORATORY', 'SEMINAR_HALL'
    seating_capacity: int = 70
    is_department_exclusive: bool = True

class RoomTextSync(BaseModel):
    text: str
    project_id: Optional[int] = None

@router.get("")
def get_rooms(db: Session = Depends(get_db)):
    """Lists all classrooms and laboratories configured in the system."""
    rooms = db.query(Room).order_by(Room.room_code).all()
    out = []
    for r in rooms:
        out.append({
            "id": r.id,
            "room_code": r.room_code,
            "room_name": r.room_name,
            "room_type": r.room_type,
            "seating_capacity": r.seating_capacity,
            "is_department_exclusive": r.is_department_exclusive
        })
    return {"total": len(out), "rooms": out}

@router.post("")
def create_room(room_in: RoomCreate, db: Session = Depends(get_db)):
    """Creates a new classroom or laboratory with capacity and type."""
    code = room_in.room_code.strip()
    exists = db.query(Room).filter_by(room_code=code).first()
    if exists:
        # Update existing
        exists.room_name = room_in.room_name.strip()
        exists.room_type = room_in.room_type.upper().strip()
        exists.seating_capacity = room_in.seating_capacity
        exists.is_department_exclusive = room_in.is_department_exclusive
        db.commit()
        db.refresh(exists)
        return {"status": "UPDATED", "room": {
            "id": exists.id, "room_code": exists.room_code, "room_type": exists.room_type,
            "seating_capacity": exists.seating_capacity
        }}

    new_room = Room(
        room_code=code,
        room_name=room_in.room_name.strip(),
        room_type=room_in.room_type.upper().strip(),
        seating_capacity=room_in.seating_capacity,
        is_department_exclusive=room_in.is_department_exclusive
    )
    db.add(new_room)
    db.commit()
    db.refresh(new_room)
    return {"status": "CREATED", "room": {
        "id": new_room.id, "room_code": new_room.room_code, "room_type": new_room.room_type,
        "seating_capacity": new_room.seating_capacity
    }}

@router.delete("/{room_id}")
def delete_room(room_id: int, db: Session = Depends(get_db)):
    """Deletes a classroom or laboratory."""
    room = db.query(Room).filter_by(id=room_id).first()
    if not room:
        raise HTTPException(status_code=404, detail="Room not found")
    db.delete(room)
    db.commit()
    return {"status": "DELETED", "room_id": room_id}

@router.post("/upload")
async def upload_rooms_file(
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    """
    Upload an Excel file (.xlsx) or CSV containing classrooms and laboratories.
    Supports all academic formats and automatically categorizes rooms.
    """
    if not file.filename.endswith((".xlsx", ".xlsm", ".csv", ".pdf")):
        raise HTTPException(status_code=400, detail="Only Excel, CSV, or PDF files are supported.")

    import tempfile
    from app.parser.room_parser import parse_rooms_from_file, sync_extracted_rooms_to_db

    content = await file.read()
    suffix = os.path.splitext(file.filename)[1]
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(content)
        tmp_path = tmp.name

    try:
        extracted = parse_rooms_from_file(tmp_path)
        sync_res = sync_extracted_rooms_to_db(db, extracted, purge_unlisted=False)
        return sync_res
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)

@router.post("/sync-text")
def sync_rooms_from_text(payload: RoomTextSync, db: Session = Depends(get_db)):
    """
    Parses plain text room listings and synchronizes department rooms.
    Supports formats like:
      CR-26: Classroom (72 seats)
      L1: Laboratory (25 seats)
      CR-26, CR-27, CR-212, L1, L2, L3, L4, L5
      Labs: L1, L2, L3, L4, L5
      Classrooms: CR-26, CR-27, CR-212
    """
    from app.models import TimetableProject
    from app.parser.room_parser import extract_room_tokens_from_line, sync_extracted_rooms_to_db

    raw_text = (payload.text or "").strip()
    if not raw_text:
        raise HTTPException(status_code=400, detail="Room text input cannot be empty.")

    extracted = []
    seen = set()
    for line in raw_text.splitlines():
        line = line.strip()
        if not line:
            continue
        for r in extract_room_tokens_from_line(line):
            if r["room_code"] not in seen:
                seen.add(r["room_code"])
                extracted.append(r)

    if not extracted:
        raise HTTPException(status_code=400, detail="Could not parse any valid room codes from text.")

    sync_res = sync_extracted_rooms_to_db(db, extracted, purge_unlisted=False)

    if payload.project_id:
        proj = db.query(TimetableProject).filter_by(id=payload.project_id).first()
        if proj:
            uploaded = dict(proj.uploaded_documents or {})
            uploaded["rooms"] = {
                "source": "text_input",
                "items_extracted": len(extracted),
                "room_codes": [r["room_code"] for r in extracted]
            }
            proj.uploaded_documents = uploaded
            db.commit()

    return sync_res
