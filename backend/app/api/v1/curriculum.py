from typing import Optional
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.models import CourseOffering, CourseComponent, SessionPattern, TeachingAllocation

router = APIRouter(prefix="/curriculum", tags=["Curriculum"])

@router.get("/offerings")
def list_offerings(project_id: Optional[int] = None, db: Session = Depends(get_db)):
    query = db.query(CourseOffering)
    if project_id:
        query = query.filter(CourseOffering.project_id == project_id)
    offerings = query.all()
    result = []
    for o in offerings:
        comps = []
        for c in o.components:
            patterns = [{
                "id": p.id,
                "weekly_frequency": p.weekly_frequency,
                "session_duration_minutes": p.session_duration_minutes,
                "is_consecutive_block": p.is_consecutive_block,
                "required_room_category": p.required_room_category,
                "pattern_status": p.pattern_status.value
            } for p in c.patterns]

            allocs = [{
                "faculty_code": a.faculty.primary_code if a.faculty else None,
                "faculty_name": a.faculty.full_name if a.faculty else None,
                "hours": a.allocated_weekly_hours
            } for a in c.allocations]

            comps.append({
                "id": c.id,
                "component_type": c.component_type.value,
                "total_component_hours": c.total_component_hours,
                "patterns": patterns,
                "allocations": allocs
            })

        result.append({
            "offering_id": o.id,
            "cohort": o.student_group.group_code if o.student_group else None,
            "course_code": o.course.course_code,
            "course_title": o.course.course_title,
            "syllabus_lecture": o.syllabus_weekly_lecture_hours,
            "syllabus_practical": o.syllabus_weekly_practical_hours,
            "components": comps
        })
    return {"total": len(result), "offerings": result}

