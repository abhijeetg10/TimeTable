from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models import Department, Faculty

router = APIRouter(prefix="/departments", tags=["Department Operations"])

class DepartmentCreate(BaseModel):
    dept_code: str
    dept_name: str
    hod_name: Optional[str] = None

@router.get("")
def list_departments(db: Session = Depends(get_db)):
    """Lists all academic departments in the institution."""
    depts = db.query(Department).all()
    # If no departments exist, seed default RIT departments
    if not depts:
        default_depts = [
            ("IT", "Information Technology", "Dr. A. C. Adamuthe"),
            ("CSE", "Computer Science & Engineering", "HOD CSE"),
            ("MECH", "Mechanical Engineering", "HOD Mechanical"),
            ("ETC", "Electronics & Telecommunication", "HOD ETC"),
            ("CIVIL", "Civil Engineering", "HOD Civil"),
            ("ELECT", "Electrical Engineering", "HOD Electrical")
        ]
        for c, n, h in default_depts:
            db.add(Department(dept_code=c, dept_name=n, hod_name=h))
        db.commit()
        depts = db.query(Department).all()

    out = []
    for d in depts:
        fac_count = len(d.faculty_members)
        out.append({
            "id": d.id,
            "dept_code": d.dept_code,
            "dept_name": d.dept_name,
            "hod_name": d.hod_name,
            "faculty_count": fac_count
        })
    return {"total": len(out), "departments": out}

@router.post("")
def create_department(dept_in: DepartmentCreate, db: Session = Depends(get_db)):
    """Creates a new academic department."""
    code = dept_in.dept_code.strip().upper()
    exists = db.query(Department).filter_by(dept_code=code).first()
    if exists:
        exists.dept_name = dept_in.dept_name.strip()
        if dept_in.hod_name: exists.hod_name = dept_in.hod_name.strip()
        db.commit()
        return {"status": "UPDATED", "department": {"id": exists.id, "dept_code": exists.dept_code, "dept_name": exists.dept_name}}

    new_d = Department(dept_code=code, dept_name=dept_in.dept_name.strip(), hod_name=dept_in.hod_name)
    db.add(new_d)
    db.commit()
    db.refresh(new_d)
    return {"status": "CREATED", "department": {"id": new_d.id, "dept_code": new_d.dept_code, "dept_name": new_d.dept_name}}
