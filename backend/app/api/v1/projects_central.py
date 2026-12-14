from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.models import ProjectActivity, ProjectGroup, CentralSlot, Room

router = APIRouter(tags=["Projects & Central Slots & Rooms"])

@router.get("/projects")
def list_projects(db: Session = Depends(get_db)):
    activities = db.query(ProjectActivity).all()
    result = []
    for a in activities:
        groups = []
        for g in a.project_groups:
            groups.append({
                "group_id": g.id,
                "group_code": g.group_student_group.group_code if g.group_student_group else None,
                "group_name": g.group_student_group.group_name if g.group_student_group else None,
                "guide_code": g.guide_faculty.primary_code if g.guide_faculty else "UNASSIGNED",
                "guide_name": g.guide_faculty.full_name if g.guide_faculty else "Unassigned",
                "assigned_hours": g.assigned_workload_hours
            })
        result.append({
            "activity_id": a.id,
            "activity_name": a.activity_name,
            "target_cohort": a.student_group.group_code if a.student_group else None,
            "is_centrally_locked": a.is_centrally_locked,
            "fixed_day": a.fixed_day,
            "fixed_start_time": a.fixed_start_time.isoformat() if a.fixed_start_time else None,
            "fixed_end_time": a.fixed_end_time.isoformat() if a.fixed_end_time else None,
            "total_groups": len(groups),
            "groups": groups
        })
    return {"total": len(result), "projects": result}

@router.get("/central-slots")
def list_central_slots(db: Session = Depends(get_db)):
    slots = db.query(CentralSlot).all()
    result = []
    for s in slots:
        scopes = []
        for sc in s.scopes:
            scopes.append({
                "restricted_student_group": sc.restricted_student_group.group_code if sc.restricted_student_group else "ALL",
                "reserved_room": sc.reserved_room.room_code if sc.reserved_room else "NONE",
                "notes": sc.notes
            })
        result.append({
            "id": s.id,
            "slot_name": s.slot_name,
            "day_of_week": s.day_of_week,
            "start_time": s.start_time.isoformat(),
            "end_time": s.end_time.isoformat(),
            "is_strictly_locked": s.is_strictly_locked,
            "scopes": scopes
        })
    return {"total": len(result), "central_slots": result}

@router.get("/rooms")
def list_rooms(db: Session = Depends(get_db)):
    rooms = db.query(Room).all()
    result = [{
        "id": r.id,
        "room_code": r.room_code,
        "room_name": r.room_name,
        "room_type": r.room_type,
        "seating_capacity": r.seating_capacity,
        "is_department_exclusive": r.is_department_exclusive
    } for r in rooms]
    return {"total": len(result), "rooms": result}

