from typing import List, Dict, Any, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Body
from sqlalchemy.orm import Session
from sqlalchemy.sql import func
from pydantic import BaseModel

from app.core.database import get_db
from app.models import (
    TimetableProject, ProjectStatus, TimetableVersion, Department,
    AcademicYear, StudentGroup, GroupType, TimetableLifecycle,
    TimetableSession, SessionFaculty, SessionStudentGroup, ValidationRun
)
from app.validator.independent_validator import IndependentValidator

router = APIRouter(prefix="/projects", tags=["Multi-Department Timetable Projects"])

class ProjectCreate(BaseModel):
    name: str
    department_id: Optional[int] = None
    department_name: Optional[str] = None
    department_code: Optional[str] = None
    academic_year_id: Optional[int] = None
    semester: str
    working_days: Optional[List[str]] = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
    period_structure: Optional[Dict[str, Any]] = None
    selected_classes: Optional[List[str]] = []
    constraint_config: Optional[Dict[str, Any]] = None

class ProjectUpdate(BaseModel):
    name: Optional[str] = None
    department_id: Optional[int] = None
    academic_year_id: Optional[int] = None
    semester: Optional[str] = None
    working_days: Optional[List[str]] = None
    period_structure: Optional[Dict[str, Any]] = None
    selected_classes: Optional[List[str]] = None
    constraint_config: Optional[Dict[str, Any]] = None
    status: Optional[ProjectStatus] = None

@router.get("")
def list_projects(
    department_id: Optional[int] = None,
    status: Optional[str] = None,
    include_archived: bool = False,
    db: Session = Depends(get_db)
):
    """List all timetable projects across departments."""
    q = db.query(TimetableProject)
    if not include_archived:
        q = q.filter(TimetableProject.is_archived == False)
    if department_id is not None:
        q = q.filter(TimetableProject.department_id == department_id)
    if status is not None:
        q = q.filter(TimetableProject.status == status)

    projects = q.order_by(TimetableProject.updated_at.desc()).all()
    results = []
    for p in projects:
        dept = p.department
        ay = p.academic_year
        classes = p.selected_classes or []
        
        v = db.query(TimetableVersion).filter_by(id=p.current_version_id).first() if p.current_version_id else None
        sessions_count = 0
        faculty_count = 0
        version_num = v.version_number if v else 1
        if v:
            sessions_count = len(v.sessions)
            unique_fac = set()
            for s in v.sessions:
                for sf in s.session_faculty_members:
                    unique_fac.add(sf.faculty_id)
            faculty_count = len(unique_fac)

        results.append({
            "id": p.id,
            "name": p.name,
            "department_id": p.department_id,
            "department_code": dept.dept_code if dept else "N/A",
            "department_name": dept.dept_name if dept else "Unassigned",
            "academic_year_id": p.academic_year_id,
            "academic_year_label": ay.year_label if ay else "2026-27",
            "semester": p.semester or (ay.semester if ay else "SEM-I"),
            "status": p.status.value if hasattr(p.status, "value") else str(p.status),
            "working_days": p.working_days or ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
            "selected_classes": classes,
            "classes_count": len(classes),
            "uploaded_documents": p.uploaded_documents or {},
            "current_version_id": p.current_version_id,
            "version_number": version_num,
            "sessions_count": sessions_count,
            "faculty_count": faculty_count,
            "is_archived": p.is_archived,
            "created_at": p.created_at.isoformat() if p.created_at else None,
            "updated_at": p.updated_at.isoformat() if p.updated_at else None,
            "versions_count": len(p.versions)
        })
    return results

@router.post("", status_code=201)
def create_project(payload: ProjectCreate, db: Session = Depends(get_db)):
    """Creates a new timetable project (Step 1 Basic Details). Supports typing department name directly."""
    dept = None
    if payload.department_id:
        dept = db.query(Department).filter_by(id=payload.department_id).first()

    raw_dept = (payload.department_name or payload.department_code or "").strip()
    if not dept and raw_dept:
        # Match existing department by code or name
        dept = db.query(Department).filter(
            (func.upper(Department.dept_code) == raw_dept.upper()) |
            (func.upper(Department.dept_name) == raw_dept.upper()) |
            (Department.dept_name.ilike(f"%{raw_dept}%"))
        ).first()

        # If not found, dynamically create the department
        if not dept:
            code = raw_dept.split()[0][:10].upper()
            dept = Department(dept_code=code, dept_name=raw_dept, hod_name=f"HOD {code}")
            db.add(dept)
            db.commit()
            db.refresh(dept)

    if not dept:
        # Fallback to first existing department in database
        dept = db.query(Department).first()
        if not dept:
            dept = Department(dept_code="IT", dept_name="Information Technology", hod_name="HOD")
            db.add(dept)
            db.commit()
            db.refresh(dept)

    ay_id = payload.academic_year_id
    if not ay_id:
        ay = db.query(AcademicYear).first()
        if ay:
            ay_id = ay.id

    dept_code = (dept.dept_code if dept else "IT").upper()
    default_classes = ["SY", "TY", "BTECH"] if dept_code != "SH" else ["FY"]
    selected = payload.selected_classes if (payload.selected_classes and len(payload.selected_classes) > 0) else default_classes
    if dept_code != "SH":
        selected = [c for c in selected if c.upper() not in ["FY", "FE", "SH"]]

    project = TimetableProject(
        name=payload.name,
        department_id=dept.id,
        academic_year_id=ay_id,
        semester=payload.semester,
        status=ProjectStatus.DRAFT,
        working_days=payload.working_days or ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
        period_structure=payload.period_structure or {},
        selected_classes=selected,
        constraint_config=payload.constraint_config or {
            "max_theory_daily": 4,
            "max_periods_daily": 6,
            "practical_block_duration": 2
        },
        uploaded_documents={},
        is_archived=False
    )
    db.add(project)
    db.commit()
    db.refresh(project)

    return {
        "id": project.id,
        "name": project.name,
        "status": project.status.value,
        "department_code": dept.dept_code,
        "department_name": dept.dept_name,
        "semester": project.semester,
        "message": "Project initialized successfully"
    }

@router.get("/{project_id}")
def get_project(project_id: int, db: Session = Depends(get_db)):
    """Fetch complete project workspace details and versions history."""
    proj = db.query(TimetableProject).filter_by(id=project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    dept = proj.department
    ay = proj.academic_year

    versions = []
    for v in proj.versions:
        val_run = v.validation_runs[0] if v.validation_runs else None
        versions.append({
            "id": v.id,
            "version_number": v.version_number,
            "version_tag": v.version_tag,
            "lifecycle_status": v.lifecycle_status.value if hasattr(v.lifecycle_status, "value") else str(v.lifecycle_status),
            "solver_status": v.solver_status.value if hasattr(v.solver_status, "value") else str(v.solver_status),
            "is_published": v.is_published,
            "validation_status": val_run.overall_status if val_run else "PENDING",
            "solver_execution_seconds": v.solver_execution_seconds,
            "created_at": v.created_at.isoformat() if v.created_at else None,
            "sessions_count": len(v.sessions)
        })

    return {
        "id": proj.id,
        "name": proj.name,
        "department_id": proj.department_id,
        "department_code": dept.dept_code if dept else "N/A",
        "department_name": dept.dept_name if dept else "Unassigned",
        "academic_year_id": proj.academic_year_id,
        "academic_year_label": ay.year_label if ay else "2026-27",
        "semester": proj.semester,
        "status": proj.status.value if hasattr(proj.status, "value") else str(proj.status),
        "working_days": proj.working_days,
        "period_structure": proj.period_structure,
        "selected_classes": proj.selected_classes or [],
        "constraint_config": proj.constraint_config or {},
        "uploaded_documents": proj.uploaded_documents or {},
        "current_version_id": proj.current_version_id,
        "is_archived": proj.is_archived,
        "created_at": proj.created_at.isoformat() if proj.created_at else None,
        "updated_at": proj.updated_at.isoformat() if proj.updated_at else None,
        "versions": sorted(versions, key=lambda x: x["version_number"], reverse=True)
    }

@router.put("/{project_id}")
def update_project(project_id: int, payload: ProjectUpdate, db: Session = Depends(get_db)):
    """Update project configuration, selected classes, or constraints."""
    proj = db.query(TimetableProject).filter_by(id=project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    if payload.name is not None:
        proj.name = payload.name
    if payload.department_id is not None:
        proj.department_id = payload.department_id
    if payload.academic_year_id is not None:
        proj.academic_year_id = payload.academic_year_id
    if payload.semester is not None:
        proj.semester = payload.semester
    if payload.working_days is not None:
        proj.working_days = payload.working_days
    if payload.period_structure is not None:
        proj.period_structure = payload.period_structure
    if payload.selected_classes is not None:
        proj.selected_classes = payload.selected_classes
    if payload.constraint_config is not None:
        proj.constraint_config = payload.constraint_config
    if payload.status is not None:
        proj.status = payload.status

    db.commit()
    db.refresh(proj)
    return {"message": "Project updated successfully", "id": proj.id, "status": proj.status.value}

@router.post("/{project_id}/duplicate")
def duplicate_project(project_id: int, db: Session = Depends(get_db)):
    """Duplicates an existing project and its configuration into a new draft project."""
    source = db.query(TimetableProject).filter_by(id=project_id).first()
    if not source:
        raise HTTPException(status_code=404, detail="Source project not found")

    new_proj = TimetableProject(
        name=f"Copy of {source.name}",
        department_id=source.department_id,
        academic_year_id=source.academic_year_id,
        semester=source.semester,
        status=ProjectStatus.DRAFT,
        working_days=list(source.working_days or []),
        period_structure=dict(source.period_structure or {}),
        selected_classes=list(source.selected_classes or []),
        constraint_config=dict(source.constraint_config or {}),
        uploaded_documents=dict(source.uploaded_documents or {}),
        is_archived=False
    )
    db.add(new_proj)
    db.commit()
    db.refresh(new_proj)
    return {"message": "Project duplicated successfully", "new_project_id": new_proj.id, "name": new_proj.name}

@router.post("/{project_id}/archive")
def toggle_archive(project_id: int, db: Session = Depends(get_db)):
    """Toggle project archived status."""
    proj = db.query(TimetableProject).filter_by(id=project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    proj.is_archived = not proj.is_archived
    proj.status = ProjectStatus.ARCHIVED if proj.is_archived else (
        ProjectStatus.VALIDATED if proj.current_version_id else ProjectStatus.DRAFT
    )
    db.commit()
    return {"id": proj.id, "is_archived": proj.is_archived, "status": proj.status.value}

@router.get("/{project_id}/detected-classes")
def get_detected_classes(project_id: int, db: Session = Depends(get_db)):
    """
    Returns detected academic classes and practical batches for this project.
    Inspects student groups belonging to the project's academic year.
    """
    proj = db.query(TimetableProject).filter_by(id=project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    ay_id = proj.academic_year_id
    groups = db.query(StudentGroup).filter_by(academic_year_id=ay_id).all() if ay_id else []

    # Dynamically discover all cohorts and batches from the uploaded data
    cohort_groups = [g for g in groups if g.group_type == GroupType.FULL_COHORT]
    batch_groups = [g for g in groups if g.group_type == GroupType.PRACTICAL_BATCH]

    # If group_type was unclassified, classify by naming conventions
    if not cohort_groups:
        cohort_groups = [g for g in groups if "_ALL" in g.group_code or not any(k in g.group_code for k in ["_I", "_B", "_G", "-B", "-I"])]
        batch_groups = [g for g in groups if g not in cohort_groups]

    classes_detected = []
    seen_codes = set()

    dept_code = (proj.department.dept_code if proj.department else "IT").upper()

    for c_grp in cohort_groups:
        prefix = c_grp.group_code.replace("_ALL", "").replace("-ALL", "").split("_")[0]
        if prefix in seen_codes:
            continue

        # Strict Department Boundary:
        # FY belongs strictly to Sciences & Humanities (SH).
        # Do not include FY under IT or other engineering departments.
        if dept_code != "SH" and any(k in prefix.upper() for k in ["FY", "FE", "SH", "MTECH"]):
            continue
        if dept_code == "SH" and not any(k in prefix.upper() for k in ["FY", "FE", "SH"]):
            continue

        seen_codes.add(prefix)

        # Dynamically find matching child practical batches
        child_batches = [
            b.group_code for b in batch_groups
            if b.group_code.startswith(prefix)
        ]
        label = c_grp.group_name or f"Class {prefix}"
        is_service = (
            c_grp.group_type == GroupType.SERVICE_COHORT
            or any(k in prefix for k in ["FY", "FE", "SH", "MTECH"])
            or "SERVICE" in (c_grp.group_name or "").upper()
        )
        is_core = not is_service
        is_sel = prefix in proj.selected_classes if proj.selected_classes else is_core

        classes_detected.append({
            "code": prefix,
            "label": label,
            "division_code": c_grp.group_code,
            "batches": child_batches,
            "is_core": is_core,
            "is_service": is_service,
            "is_selected": is_sel
        })

    # Group any standalone batches whose prefix wasn't covered by a full cohort
    for b in batch_groups:
        pfx = b.group_code.split("_")[0]
        if pfx not in seen_codes:
            if dept_code != "SH" and any(k in pfx.upper() for k in ["FY", "FE", "SH", "MTECH"]):
                continue
            if dept_code == "SH" and not any(k in pfx.upper() for k in ["FY", "FE", "SH"]):
                continue

            seen_codes.add(pfx)
            matching = [x.group_code for x in batch_groups if x.group_code.startswith(pfx)]
            is_service = any(k in pfx for k in ["FY", "FE", "SH", "MTECH"])
            is_core = not is_service
            is_sel = pfx in proj.selected_classes if proj.selected_classes else is_core
            classes_detected.append({
                "code": pfx,
                "label": f"Class {pfx}",
                "division_code": f"{pfx}_ALL",
                "batches": matching,
                "is_core": is_core,
                "is_service": is_service,
                "is_selected": is_sel
            })

    return {
        "project_id": proj.id,
        "classes": classes_detected,
        "selected_classes": proj.selected_classes or []
    }

@router.post("/{project_id}/publish")
def publish_project(project_id: int, db: Session = Depends(get_db)):
    """Publishes current validated version of timetable."""
    proj = db.query(TimetableProject).filter_by(id=project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    if not proj.current_version_id:
        raise HTTPException(status_code=400, detail="Project has no generated timetable version to publish.")

    version = db.query(TimetableVersion).filter_by(id=proj.current_version_id).first()
    if not version:
        raise HTTPException(status_code=404, detail="Current timetable version not found.")

    validator = IndependentValidator(db, version.id)
    val_report = validator.validate()

    if val_report["overall_status"] != "PASS":
        raise HTTPException(
            status_code=422,
            detail=f"Cannot publish an invalid timetable. Detected conflicts: "
                   f"Faculty={val_report['faculty_conflicts_count']}, "
                   f"Student={val_report['student_conflicts_count']}, "
                   f"Room={val_report['room_conflicts_count']}."
        )

    version.is_published = True
    version.lifecycle_status = TimetableLifecycle.PUBLISHED
    version.published_at = func.now()
    version.published_by = "Administrator"

    proj.status = ProjectStatus.PUBLISHED
    db.commit()

    return {
        "message": "Timetable version successfully published and sealed.",
        "project_id": proj.id,
        "version_id": version.id,
        "status": proj.status.value
    }

@router.delete("/{project_id}")
def delete_project(project_id: int, db: Session = Depends(get_db)):
    """Permanently deletes a timetable project, its versions, sessions, and validation runs."""
    proj = db.query(TimetableProject).filter_by(id=project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    proj_name = proj.name
    versions = db.query(TimetableVersion).filter_by(project_id=project_id).all()
    for v in versions:
        sessions = db.query(TimetableSession).filter_by(timetable_version_id=v.id).all()
        for s in sessions:
            db.query(SessionFaculty).filter_by(timetable_session_id=s.id).delete(synchronize_session=False)
            db.query(SessionStudentGroup).filter_by(timetable_session_id=s.id).delete(synchronize_session=False)
            db.delete(s)
        db.query(ValidationRun).filter_by(timetable_version_id=v.id).delete(synchronize_session=False)
        db.delete(v)

    db.delete(proj)
    db.commit()
    return {"message": f"Project '{proj_name}' and all associated versions were deleted successfully.", "id": project_id}
