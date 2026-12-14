from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import Optional
from app.core.database import get_db
from app.models import Faculty, FacultyAlias, FacultyAvailability

router = APIRouter(prefix="/faculty", tags=["Faculty"])

class FacultyUpdateRequest(BaseModel):
    is_on_leave: Optional[bool] = None
    max_weekly_load_hours: Optional[int] = None

@router.get("")
def list_faculty(db: Session = Depends(get_db)):
    faculty_list = db.query(Faculty).all()
    result = []
    for f in faculty_list:
        aliases = [a.alias_string for a in f.aliases]
        result.append({
            "id": f.id,
            "primary_code": f.primary_code,
            "full_name": f.full_name,
            "faculty_type": f.faculty_type.value,
            "is_on_leave": f.is_on_leave,
            "max_weekly_load_hours": f.max_weekly_load_hours,
            "aliases": aliases
        })
    return {"total": len(result), "faculty": result}

@router.put("/{faculty_id}")
def update_faculty(faculty_id: int, req: FacultyUpdateRequest, db: Session = Depends(get_db)):
    f = db.query(Faculty).filter_by(id=faculty_id).first()
    if not f:
        raise HTTPException(status_code=404, detail="Faculty not found")

    if req.is_on_leave is not None:
        f.is_on_leave = req.is_on_leave
        if req.is_on_leave:
            f.max_weekly_load_hours = 0
    if req.max_weekly_load_hours is not None:
        f.max_weekly_load_hours = req.max_weekly_load_hours

    db.commit()
    return {
        "status": "SUCCESS",
        "faculty_id": f.id,
        "primary_code": f.primary_code,
        "is_on_leave": f.is_on_leave,
        "max_weekly_load_hours": f.max_weekly_load_hours
    }

