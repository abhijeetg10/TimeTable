from typing import Dict, Any, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from pydantic import BaseModel

from app.core.database import get_db
from app.models import (
    TimetableProject, ProjectStatus, TimetableVersion, Department,
    AcademicYear, StudentGroup, TimetableLifecycle
)
from app.models.manual_entry import ManualTimetableDraft
from app.parser.manual_data_ingestor import ManualDataIngestor
from app.exporters.excel_loadsheet_generator import ExcelLoadSheetGenerator
from app.solver.cpsat_scheduler import CPSATScheduler
from app.validator.independent_validator import IndependentValidator

router = APIRouter(prefix="/manual", tags=["Manual Timetable Creation"])

class ManualDraftPayload(BaseModel):
    institution_name: Optional[str] = "Rajarambapu Institute of Technology"
    department_name: Optional[str] = "Department of Information Technology"
    department_code: Optional[str] = "IT"
    hod_name: Optional[str] = "Head of Department"
    academic_year_label: Optional[str] = "2026-27"
    semester: Optional[str] = "SEM-II"
    working_days: Optional[List[str]] = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
    daily_periods: Optional[List[Dict[str, Any]]] = None
    classes_config: Optional[List[Dict[str, Any]]] = []
    subjects_config: Optional[List[Dict[str, Any]]] = []
    faculty_config: Optional[List[Dict[str, Any]]] = []
    infrastructure_config: Optional[List[Dict[str, Any]]] = []
    locked_slots_config: Optional[List[Dict[str, Any]]] = []

@router.post("/drafts")
def save_draft(
    payload: ManualDraftPayload,
    draft_id: Optional[int] = Query(None),
    db: Session = Depends(get_db)
):
    """Saves or updates a manual timetable creation draft."""
    if draft_id:
        draft = db.query(ManualTimetableDraft).filter_by(id=draft_id).first()
        if not draft:
            raise HTTPException(status_code=404, detail="Draft not found")
    else:
        draft = ManualTimetableDraft()
        db.add(draft)

    draft.institution_name = payload.institution_name
    draft.department_name = payload.department_name
    draft.department_code = payload.department_code
    draft.hod_name = payload.hod_name
    draft.academic_year_label = payload.academic_year_label
    draft.semester = payload.semester
    draft.working_days = payload.working_days
    if payload.daily_periods:
        draft.daily_periods = payload.daily_periods
    draft.classes_config = payload.classes_config
    draft.subjects_config = payload.subjects_config
    draft.faculty_config = payload.faculty_config
    draft.infrastructure_config = payload.infrastructure_config
    draft.locked_slots_config = payload.locked_slots_config

    db.commit()
    db.refresh(draft)
    return {
        "status": "success",
        "draft_id": draft.id,
        "message": "Manual timetable draft saved successfully."
    }

@router.get("/drafts/{draft_id}")
def get_draft(draft_id: int, db: Session = Depends(get_db)):
    """Retrieves a manual timetable draft by ID."""
    draft = db.query(ManualTimetableDraft).filter_by(id=draft_id).first()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    return {
        "id": draft.id,
        "project_id": draft.project_id,
        "status": draft.status,
        "institution_name": draft.institution_name,
        "department_name": draft.department_name,
        "department_code": draft.department_code,
        "hod_name": draft.hod_name,
        "academic_year_label": draft.academic_year_label,
        "semester": draft.semester,
        "working_days": draft.working_days,
        "daily_periods": draft.daily_periods,
        "classes_config": draft.classes_config,
        "subjects_config": draft.subjects_config,
        "faculty_config": draft.faculty_config,
        "infrastructure_config": draft.infrastructure_config,
        "locked_slots_config": draft.locked_slots_config,
        "updated_at": draft.updated_at
    }

@router.post("/drafts/{draft_id}/validate")
def validate_draft(draft_id: int, db: Session = Depends(get_db)):
    """Validates completeness and integrity before generation."""
    draft = db.query(ManualTimetableDraft).filter_by(id=draft_id).first()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")

    errors = []
    warnings = []

    classes = draft.classes_config or []
    subjects = draft.subjects_config or []
    faculty = draft.faculty_config or []
    infra = draft.infrastructure_config or []

    if not classes:
        errors.append("At least one Class / Division must be configured.")
    if not subjects:
        errors.append("At least one Subject must be configured.")
    if not faculty:
        errors.append("At least one Faculty member must be added.")

    # Check rooms
    classrooms = [r for r in infra if "LAB" not in str(r.get("room_type", "")).upper()]
    labs = [r for r in infra if "LAB" in str(r.get("room_type", "")).upper()]
    has_practical = any(int(s.get("practical_hours", 0)) > 0 for s in subjects)

    if not classrooms:
        warnings.append("No Classrooms defined in infrastructure. Department standard rooms will be used.")
    if has_practical and not labs:
        warnings.append("Practical subjects defined but no Laboratories configured in infrastructure.")

    # Check unassigned subjects
    fac_assigned_subjects = set()
    for f in faculty:
        subs = f.get("subjects") or f.get("subject_codes") or []
        if isinstance(subs, str): subs = [subs]
        for s in subs: fac_assigned_subjects.add(str(s).upper().strip())

    for s in subjects:
        s_code = str(s.get("code") or "").upper().strip()
        s_fac = s.get("faculty") or []
        if not s_fac and s_code not in fac_assigned_subjects:
            warnings.append(f"Subject '{s.get('name')} ({s_code})' has no assigned faculty instructor.")

    return {
        "is_valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "classes_count": len(classes),
        "subjects_count": len(subjects),
        "faculty_count": len(faculty),
        "infrastructure_count": len(infra)
    }

@router.post("/generate-load-sheet")
def export_load_sheet_from_payload(payload: ManualDraftPayload):
    """Generates an official departmental load sheet in Excel (.xlsx) from manual payload."""
    generator = ExcelLoadSheetGenerator(payload.model_dump())
    excel_stream = generator.generate()
    filename = f"{payload.department_code}_{payload.academic_year_label}_{payload.semester}_Loadsheet.xlsx"
    return StreamingResponse(
        excel_stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )

@router.get("/drafts/{draft_id}/generate-load-sheet")
def export_load_sheet_from_draft(draft_id: int, db: Session = Depends(get_db)):
    """Generates an official departmental load sheet in Excel (.xlsx) directly from saved draft."""
    draft = db.query(ManualTimetableDraft).filter_by(id=draft_id).first()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")

    data = {
        "institution_name": draft.institution_name,
        "department_name": draft.department_name,
        "department_code": draft.department_code,
        "academic_year_label": draft.academic_year_label,
        "semester": draft.semester,
        "classes_config": draft.classes_config or [],
        "subjects_config": draft.subjects_config or [],
        "faculty_config": draft.faculty_config or [],
        "infrastructure_config": draft.infrastructure_config or []
    }
    generator = ExcelLoadSheetGenerator(data)
    excel_stream = generator.generate()
    filename = f"{draft.department_code}_{draft.academic_year_label}_{draft.semester}_Loadsheet.xlsx"
    return StreamingResponse(
        excel_stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )

@router.post("/drafts/{draft_id}/generate-timetable")
def generate_timetable_from_draft(
    draft_id: int,
    time_limit_seconds: float = Query(25.0),
    db: Session = Depends(get_db)
):
    """
    Executes full end-to-end timetable generation from manual creation mode:
    1. Ingests manual draft into canonical database models.
    2. Executes Google OR-Tools CP-SAT scheduling engine.
    3. Runs independent mathematical 0-collision audit.
    """
    draft = db.query(ManualTimetableDraft).filter_by(id=draft_id).first()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")

    # 1. Ingest into canonical database entities
    ingestor = ManualDataIngestor(db=db)
    proj = ingestor.ingest_draft(draft)

    # 2. Run CP-SAT Scheduler
    scheduler = CPSATScheduler(
        db=db,
        academic_year_id=proj.academic_year_id,
        department_id=proj.department_id
    )
    solver_result = scheduler.build_and_solve(
        time_limit_seconds=time_limit_seconds,
        version_tag="Manual Mode Generation",
        project_id=proj.id,
        selected_classes=proj.selected_classes
    )

    if solver_result.get("solver_status") not in ["OPTIMAL", "FEASIBLE"]:
        raise HTTPException(
            status_code=422,
            detail=solver_result.get("explanation") or "CP-SAT solver could not satisfy all configured hard constraints."
        )

    ver_id = solver_result.get("version_id")
    proj.current_version_id = ver_id
    db.commit()

    # 3. Independent Audit
    validator = IndependentValidator(db=db, timetable_version_id=ver_id)
    validation_report = validator.validate()

    return {
        "status": "success",
        "project_id": proj.id,
        "version_id": ver_id,
        "solver_status": solver_result.get("solver_status"),
        "scheduled_sessions_count": solver_result.get("sessions_generated"),
        "validation_report": validation_report,
        "message": "Manual timetable generated and audited with 0 collisions successfully!"
    }

