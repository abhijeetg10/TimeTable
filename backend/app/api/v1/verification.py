from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List, Optional
from pydantic import BaseModel
from datetime import datetime
from app.core.database import get_db
from app.models import VerificationFlag, VerificationStatus

router = APIRouter(prefix="/verification", tags=["Verification Flags"])

class FlagResolveRequest(BaseModel):
    verification_status: str # 'VERIFIED' or 'NEEDS_CONFIRMATION'
    admin_resolution: str
    resolved_by: str

@router.get("/flags")
def list_flags(
    status: Optional[str] = None,
    db: Session = Depends(get_db)
):
    query = db.query(VerificationFlag)
    if status:
        query = query.filter(VerificationFlag.verification_status == status)
    flags = query.all()

    result = []
    for f in flags:
        src = f.source_record
        cell_coord = src.cell_coordinate if src else (f.field_name or "SHEET")
        raw_val = src.raw_value if src else "-"
        notes = f.system_notes or "Discrepancy detected during ingestion"

        result.append({
            "id": f.id,
            "entity_table": f.entity_table,
            "entity_id": f.entity_id,
            "field_name": f.field_name,
            "flag_type": f.flag_type,
            "verification_status": f.verification_status.value if hasattr(f.verification_status, "value") else str(f.verification_status),
            "system_notes": notes,
            "message": notes,
            "cell_address": cell_coord,
            "raw_value": raw_val,
            "admin_resolution": f.admin_resolution,
            "resolved_by": f.resolved_by,
            "resolved_at": f.resolved_at.isoformat() if f.resolved_at else None,
            "source_provenance": {
                "source_filename": src.source_filename if src else None,
                "worksheet_name": src.worksheet_name if src else None,
                "cell_coordinate": cell_coord,
                "raw_value": raw_val
            } if src else None
        })
    return {"total": len(result), "flags": result}

@router.put("/flags/{flag_id}/resolve")
def resolve_flag(
    flag_id: int,
    req: FlagResolveRequest,
    db: Session = Depends(get_db)
):
    flag = db.query(VerificationFlag).filter_by(id=flag_id).first()
    if not flag:
        raise HTTPException(status_code=404, detail="Flag not found")

    try:
        new_status = VerificationStatus(req.verification_status)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid verification status")

    flag.verification_status = new_status
    flag.admin_resolution = req.admin_resolution
    flag.resolved_by = req.resolved_by
    flag.resolved_at = datetime.now()
    db.commit()

    return {
        "status": "SUCCESS",
        "flag_id": flag.id,
        "new_status": flag.verification_status.value,
        "resolved_at": flag.resolved_at.isoformat()
    }

