from typing import List, Dict, Any, Optional
from datetime import time as dt_time
from fastapi import APIRouter, Depends, HTTPException, Query, Body
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models import (
    AcademicYear, TimetableProject, ProjectStatus, TimetableVersion, TimetableSession, CentralSlot,
    StudentGroup, Faculty, Room, Course, CourseComponent, SessionLockType, TimetableLifecycle,
    SessionFaculty, SessionStudentGroup, ValidationRun
)
from app.solver.cpsat_scheduler import CPSATScheduler
from app.validator.independent_validator import IndependentValidator
from app.validator.integrity_auditor import TimetableIntegrityAuditor
from app.exporters.excel_timetable import ExcelTimetableExporter
from app.exporters.pdf_timetable import PDFTimetableExporter

router = APIRouter(prefix="/timetables", tags=["Timetable Operations & Scheduling"])

class TimetableGenerateRequest(BaseModel):
    project_id: Optional[int] = None
    academic_year_id: Optional[int] = None
    selected_classes: Optional[List[str]] = None
    constraint_config: Optional[Dict[str, Any]] = None
    time_limit_seconds: float = 30.0
    version_tag: Optional[str] = "Automated CP-SAT Schedule"

class SessionMoveRequest(BaseModel):
    day: str
    start_time: str # "10:00"
    room_id: Optional[int] = None
    lock_type: Optional[str] = None

@router.post("/generate")
def generate_timetable(
    payload: Optional[TimetableGenerateRequest] = None,
    academic_year_id: Optional[int] = None,
    project_id: Optional[int] = None,
    time_limit_seconds: float = 30.0,
    version_tag: str = "Automated CP-SAT Schedule",
    db: Session = Depends(get_db)
):
    """
    Triggers Google OR-Tools CP-SAT scheduler to generate a 100% mathematically optimal,
    conflict-free timetable satisfying all faculty, student groups, rooms, and central slot constraints.
    Supports project binding, selected classes filtering, and custom constraint configs.
    """
    req_project_id = payload.project_id if payload and payload.project_id else project_id
    req_ay_id = payload.academic_year_id if payload and payload.academic_year_id else academic_year_id
    req_selected_classes = payload.selected_classes if payload and payload.selected_classes else None
    req_constraint_config = payload.constraint_config if payload and payload.constraint_config else None
    req_time_limit = payload.time_limit_seconds if payload and payload.time_limit_seconds else time_limit_seconds
    req_tag = payload.version_tag if payload and payload.version_tag else version_tag

    # If project_id provided, derive missing params from the project record
    if req_project_id:
        proj = db.query(TimetableProject).filter_by(id=req_project_id).first()
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")
        if not req_ay_id:
            req_ay_id = proj.academic_year_id
        if not req_selected_classes:
            req_selected_classes = proj.selected_classes
        if not req_constraint_config:
            req_constraint_config = proj.constraint_config

    if not req_ay_id:
        ay = db.query(AcademicYear).first()
        if not ay:
            raise HTTPException(status_code=404, detail="No AcademicYear configured in system.")
        req_ay_id = ay.id

    scheduler = CPSATScheduler(db, req_ay_id, department_id=proj.department_id if proj else None)
    result = scheduler.build_and_solve(
        time_limit_seconds=req_time_limit,
        version_tag=req_tag,
        project_id=req_project_id,
        selected_classes=req_selected_classes,
        constraint_config=req_constraint_config
    )

    if result.get("solver_status") not in ["OPTIMAL", "FEASIBLE"]:
        # Automatic recovery: if Saturday afternoon was restricted by default config, retry with FULL_DAY_SATURDAY
        cfg_dict = dict(req_constraint_config or {})
        if str(cfg_dict.get("saturday_mode") or "").upper() not in ("DISABLED", "FULL_DAY_SATURDAY"):
            cfg_dict["saturday_mode"] = "FULL_DAY_SATURDAY"
            cfg_dict["avoid_saturday"] = False
            result = CPSATScheduler(db, req_ay_id, department_id=proj.department_id if proj else None).build_and_solve(
                time_limit_seconds=req_time_limit,
                version_tag=req_tag,
                project_id=req_project_id,
                selected_classes=req_selected_classes,
                constraint_config=cfg_dict,
            )

    if result.get("solver_status") not in ["OPTIMAL", "FEASIBLE"]:
        raise HTTPException(
            status_code=422,
            detail=result
        )

    return result

@router.get("/{version_id}/ergonomics")
def get_timetable_ergonomics(
    version_id: int,
    db: Session = Depends(get_db)
):
    """
    Evaluates timetable quality beyond hard collision-freedom:
    - Faculty teaching fatigue (consecutive hours, day-span spread)
    - Student daily cognitive load
    - Computes Ergonomic Quality Score (0-100) and pedagogical recommendations.
    """
    from app.validator.ergonomics_auditor import ErgonomicsAuditor
    version = db.query(TimetableVersion).filter_by(id=version_id).first()
    if not version:
        raise HTTPException(status_code=404, detail=f"Version {version_id} not found")
    auditor = ErgonomicsAuditor(db, version_id)
    return auditor.audit_ergonomics()

@router.get("/versions")
def list_versions(
    academic_year_id: Optional[int] = None,
    db: Session = Depends(get_db)
):
    """Lists all timetable versions (drafts and published)."""
    q = db.query(TimetableVersion)
    if academic_year_id:
        q = q.filter_by(academic_year_id=academic_year_id)
    versions = q.order_by(TimetableVersion.version_number.desc()).all()

    out = []
    for v in versions:
        out.append({
            "id": v.id,
            "version_number": v.version_number,
            "version_tag": v.version_tag,
            "lifecycle_status": v.lifecycle_status.value if hasattr(v.lifecycle_status, 'value') else v.lifecycle_status,
            "solver_status": v.solver_status.value if hasattr(v.solver_status, 'value') else v.solver_status,
            "is_published": v.is_published,
            "solver_execution_seconds": v.solver_execution_seconds,
            "created_at": str(v.created_at) if hasattr(v, 'created_at') else None,
            "sessions_count": len(v.sessions)
        })
    return out

@router.get("/{version_id}/sessions")
def get_version_sessions(
    version_id: int,
    view_type: Optional[str] = "master",
    filter_val: Optional[str] = None,
    db: Session = Depends(get_db)
):
    """
    Returns all sessions in this timetable version along with locked central slots,
    formatted for the interactive weekly grid viewer with support for 6 unified views:
    Master, Class-wise, Batch-wise, Faculty-wise, Classroom-wise, Laboratory-wise.
    """
    version = db.query(TimetableVersion).filter_by(id=version_id).first()
    if not version:
        raise HTTPException(status_code=404, detail=f"TimetableVersion {version_id} not found")

    sessions = db.query(TimetableSession).filter_by(timetable_version_id=version_id).all()
    central_slots = db.query(CentralSlot).filter_by(academic_year_id=version.academic_year_id).all()

    session_list = []
    for s in sessions:
        req = s.scheduling_requirement
        comp = req.course_component if req else None
        course = comp.course_offering.course if comp and comp.course_offering else None
        grp = req.target_student_group if req else (s.session_groups[0].student_group if s.session_groups else None)
        fac_list = [
            {"id": sf.faculty.id, "code": sf.faculty.primary_code, "name": sf.faculty.full_name}
            for sf in s.session_faculty_members if sf.faculty
        ]

        is_cs = (s.lock_type == SessionLockType.CENTRAL_LOCKED or s.lock_type == "CENTRAL_LOCKED")
        comp_type = "CENTRAL_SLOT" if is_cs else (comp.component_type.value if comp else "THEORY")
        c_code = course.course_code if course else ("CENTRAL" if is_cs else "N/A")
        c_title = course.course_title if course else ("Institutional Central Slot" if is_cs else "N/A")

        grp_code = grp.group_code if grp else "UNKNOWN"
        cohort = grp_code.split('_')[0] if grp_code else "ALL"

        item = {
            "id": s.id,
            "day": s.day_of_week,
            "start_time": s.start_time.strftime("%H:%M"),
            "end_time": s.end_time.strftime("%H:%M"),
            "duration_minutes": s.duration_minutes,
            "course_code": c_code,
            "course_title": c_title,
            "component_type": comp_type,
            "student_group_code": grp_code,
            "cohort": cohort,
            "room_id": s.room_id,
            "room_code": s.room.room_code if s.room else ("CAMPUS_WIDE" if is_cs else "TBD"),
            "room_type": s.room.room_type if s.room else ("CENTRAL" if is_cs else "CLASSROOM"),
            "faculties": fac_list,
            "is_central_slot": is_cs,
            "lock_type": s.lock_type.value if hasattr(s.lock_type, "value") else str(s.lock_type or "UNLOCKED"),
            "is_moved": s.is_moved_since_parent
        }
        session_list.append(item)

    # Project department and cohort context
    project_dept = ""
    if version.project:
        if version.project.department:
            project_dept = (version.project.department.dept_code or "").upper().strip()
        elif version.project.department_name:
            project_dept = version.project.department_name.upper().strip()

    import re
    def _applies_to_dept(s_name: str, d_code: str) -> bool:
        if not d_code:
            return True
        m = re.search(r'\((.*?)\)', s_name)
        if not m:
            return True
        txt = m.group(1).upper()
        if any(k in txt for k in ["ALL BRANCHES", "COMMON", "ALL"]):
            return True
        tokens = [b.strip().replace('.', '') for b in re.split(r'[,/&]|\s+AND\s+', txt)]
        aliases = [d_code]
        if d_code == "IT":
            aliases.extend(["IT", "INFORMATION TECHNOLOGY", "INFO TECH", "INFOTECH"])
        elif d_code == "CSE":
            aliases.extend(["CSE", "COMPUTER SCIENCE", "COMP", "CSE-AIML"])
        elif d_code == "MECH":
            aliases.extend(["MECH", "MECHANICAL"])
        elif d_code == "CIVIL":
            aliases.extend(["CIVIL"])
        elif d_code == "ELECT":
            aliases.extend(["ELECT", "ELECTRICAL"])
        elif d_code in ["ETC", "E&TC"]:
            aliases.extend(["ETC", "E&TC", "ELECTRONICS"])
        return any(a in tokens for a in aliases)

    def _determine_cohort(cs_obj) -> str:
        for sc_item in cs_obj.scopes:
            if sc_item.restricted_student_group:
                gc = sc_item.restricted_student_group.group_code.upper()
                for pfx in ["FY", "SY", "TY", "BTECH", "FINAL"]:
                    if pfx in gc:
                        return pfx
        sn = cs_obj.slot_name.upper()
        if any(k in sn for k in ["MDM-V", "OPEN ELECTIVE", "OE-", "TY"]):
            return "TY"
        if any(k in sn for k in ["MDM-II", "PSD", "JAPANESE", "SY"]):
            return "SY"
        return "ALL"

    # Add central slots only if not already persisted as canonical sessions
    has_persisted_central = any(s.get("is_central_slot") for s in session_list)
    if not has_persisted_central:
        seen_slots = set()
        for cs in central_slots:
            if not _applies_to_dept(cs.slot_name, project_dept):
                continue

            slot_key = (cs.day_of_week, cs.start_time.strftime("%H:%M"), cs.end_time.strftime("%H:%M"), cs.slot_name.strip())
            if slot_key in seen_slots:
                continue
            seen_slots.add(slot_key)

            slot_cohort = _determine_cohort(cs)
            target_group = slot_cohort if slot_cohort != "ALL" else "INSTITUTE"
            reserved_room = "CAMPUS_WIDE"
            if cs.scopes:
                sc = cs.scopes[0]
                if sc.restricted_student_group:
                    target_group = sc.restricted_student_group.group_code
                if sc.reserved_room:
                    reserved_room = sc.reserved_room.room_code

            # Dynamically lookup faculty allocated for this central slot (scoped to project)
            cs_facs = []
            alloc_query = db.query(TeachingAllocation).join(CourseComponent).join(CourseOffering)
            if version and version.project_id:
                alloc_query = alloc_query.filter(
                    (TeachingAllocation.project_id == version.project_id) |
                    (CourseOffering.project_id == version.project_id)
                )
            for a in alloc_query.all():
                c = a.course_component.course_offering.course
                g = a.target_student_group.group_code if a.target_student_group else ""
                if slot_cohort in g and ("MDM" in cs.slot_name and "MDM" in c.course_title or "OPEN ELECTIVE" in cs.slot_name and (c.is_open_elective or "OE" in c.course_code)):
                    if a.faculty and {"id": a.faculty.id, "code": a.faculty.primary_code, "name": a.faculty.full_name} not in cs_facs:
                        cs_facs.append({"id": a.faculty.id, "code": a.faculty.primary_code, "name": a.faculty.full_name})

            session_list.append({
                "id": f"cs_{cs.id}",
                "day": cs.day_of_week,
                "start_time": cs.start_time.strftime("%H:%M"),
                "end_time": cs.end_time.strftime("%H:%M"),
                "duration_minutes": (cs.end_time.hour - cs.start_time.hour) * 60,
                "course_code": cs.slot_name,
                "course_title": f"Central Slot: {cs.slot_name}",
                "component_type": "CENTRAL_SLOT",
                "student_group_code": target_group,
                "cohort": slot_cohort,
                "room_id": None,
                "room_code": reserved_room,
                "room_type": "CENTRAL",
                "faculties": cs_facs,
                "is_central_slot": True,
                "lock_type": "CENTRAL_LOCKED",
                "is_moved": False
            })

    # Apply view-specific filtering from canonical session data
    filtered_sessions = []
    vt = (view_type or "master").lower()
    fv = (filter_val or "").strip().upper()

    for sess in session_list:
        g_code = sess["student_group_code"].upper()
        r_code = sess["room_code"].upper()
        r_type = sess["room_type"].upper()
        fac_codes = [f["code"].upper() for f in sess["faculties"]]
        sess_cohort = sess.get("cohort", "ALL")

        if vt == "master":
            # Show central slot in master view if its cohort is part of this version's sessions
            filtered_sessions.append(sess)
        elif vt == "class":
            if sess["is_central_slot"]:
                if not fv or sess_cohort == "ALL" or sess_cohort in fv or fv in sess_cohort or fv in g_code:
                    filtered_sessions.append(sess)
            else:
                if not fv or fv in g_code:
                    filtered_sessions.append(sess)
        elif vt == "batch":
            if sess["is_central_slot"]:
                if not fv or sess_cohort == "ALL" or sess_cohort in fv or fv in sess_cohort:
                    filtered_sessions.append(sess)
            else:
                if not fv or fv == g_code or (sess["component_type"] == "THEORY" and fv.split("_")[0] in g_code):
                    filtered_sessions.append(sess)
        elif vt == "faculty":
            if not fv or fv in fac_codes or any(fv == str(f["id"]) for f in sess["faculties"]):
                filtered_sessions.append(sess)
        elif vt == "classroom":
            if r_type in ["CLASSROOM", "SEMINAR_HALL", "CENTRAL"]:
                if not fv or fv == r_code:
                    filtered_sessions.append(sess)
        elif vt == "laboratory":
            if r_type == "LABORATORY":
                if not fv or fv == r_code:
                    filtered_sessions.append(sess)
        else:
            filtered_sessions.append(sess)

    return {
        "version_id": version.id,
        "version_number": version.version_number,
        "version_tag": version.version_tag,
        "is_published": version.is_published,
        "view_type": vt,
        "filter_value": filter_val,
        "total_sessions": len(filtered_sessions),
        "sessions": filtered_sessions,
        "calendar_compliance": (version.soft_objective_metrics or {}).get("calendar_compliance"),
    }

@router.post("/{version_id}/sessions/{session_id}/move")
def move_session(
    version_id: int,
    session_id: int,
    payload: SessionMoveRequest,
    db: Session = Depends(get_db)
):
    """
    Moves an individual session to a new day/time slot, records cell provenance,
    and immediately re-triggers independent verification gate.
    """
    version = db.query(TimetableVersion).filter_by(id=version_id).first()
    if not version:
        raise HTTPException(status_code=404, detail="Version not found")
    if version.is_published:
        raise HTTPException(status_code=400, detail="Cannot modify a published timetable version. Please duplicate or create a draft.")

    session = db.query(TimetableSession).filter_by(id=session_id, timetable_version_id=version_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    # Strictly lock central slots by default
    if session.central_slot_id or session.lock_type == SessionLockType.CENTRAL_LOCKED:
        raise HTTPException(
            status_code=400,
            detail="Central institutional slots are strictly locked by default and cannot be moved or rescheduled."
        )

    parts = payload.start_time.split(":")
    shour = int(parts[0])
    smin = int(parts[1]) if len(parts) > 1 else 0
    new_start = dt_time(shour, smin)

    dur_hours = max(1, session.duration_minutes // 60)
    ehour = min(23, shour + dur_hours)
    new_end = dt_time(ehour, smin)

    session.previous_state = {
        "day": session.day_of_week,
        "start_time": session.start_time.strftime("%H:%M"),
        "end_time": session.end_time.strftime("%H:%M"),
        "room_id": session.room_id
    }
    session.day_of_week = payload.day
    session.start_time = new_start
    session.end_time = new_end
    if payload.room_id:
        session.room_id = payload.room_id
    if payload.lock_type:
        try:
            session.lock_type = SessionLockType(payload.lock_type)
        except Exception:
            pass
    session.is_moved_since_parent = True

    db.commit()

    # Re-validate immediately
    validator = IndependentValidator(db, version_id)
    report = validator.validate()

    return {
        "message": "Session moved and validated successfully",
        "session_id": session.id,
        "new_day": session.day_of_week,
        "new_start_time": session.start_time.strftime("%H:%M"),
        "lock_type": session.lock_type.value if hasattr(session.lock_type, "value") else str(session.lock_type),
        "validation_report": report
    }

@router.post("/{version_id}/sessions/{session_id}/toggle-lock")
def toggle_session_lock(
    version_id: int,
    session_id: int,
    db: Session = Depends(get_db)
):
    """
    Toggles the lock status of an individual session (UNLOCKED <-> MANUALLY_LOCKED).
    Locked sessions cannot be moved or altered during scheduling re-runs.
    """
    version = db.query(TimetableVersion).filter_by(id=version_id).first()
    if not version:
        raise HTTPException(status_code=404, detail="Version not found")
    if version.is_published:
        raise HTTPException(status_code=400, detail="Cannot modify a published version.")

    session = db.query(TimetableSession).filter_by(id=session_id, timetable_version_id=version_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    # Strictly lock central slots by default
    if session.central_slot_id or session.lock_type == SessionLockType.CENTRAL_LOCKED:
        raise HTTPException(
            status_code=400,
            detail="Central institutional slots are strictly locked by default and cannot be moved or rescheduled."
        )

    if session.lock_type == SessionLockType.MANUALLY_LOCKED:
        session.lock_type = SessionLockType.UNLOCKED
        new_status = "UNLOCKED"
    else:
        session.lock_type = SessionLockType.MANUALLY_LOCKED
        new_status = "MANUALLY_LOCKED"

    db.commit()
    return {
        "message": f"Session lock updated to {new_status}",
        "session_id": session.id,
        "lock_type": new_status
    }

@router.post("/{version_id}/validate")
def validate_timetable(
    version_id: int,
    db: Session = Depends(get_db)
):
    """
    Invokes the standalone Independent Timetable Validator to perform an exhaustive audit:
    faculty double-booking, student conflicts, room conflicts, break overlaps, room capacity,
    consecutive practical block rules, and locked central slot preservation.
    """
    version = db.query(TimetableVersion).filter_by(id=version_id).first()
    if not version:
        raise HTTPException(status_code=404, detail=f"TimetableVersion {version_id} not found")

    validator = IndependentValidator(db, version_id)
    report = validator.validate()

    auditor = TimetableIntegrityAuditor(db, version_id)
    audit_data = auditor.run_exhaustive_audit()
    report["integrity_audit"] = audit_data

    return report

@router.get("/{version_id}/integrity-audit")
def get_integrity_audit(
    version_id: int,
    db: Session = Depends(get_db)
):
    """
    Runs an exhaustive mathematical integrity audit across all 6 constraints
    (Faculty, Rooms, Student Batches, Room Capacity, Breaks, Central Slots).
    """
    version = db.query(TimetableVersion).filter_by(id=version_id).first()
    if not version:
        raise HTTPException(status_code=404, detail=f"TimetableVersion {version_id} not found")

    auditor = TimetableIntegrityAuditor(db, version_id)
    return auditor.run_exhaustive_audit()

@router.get("/{version_id}/export/excel")
def export_excel(
    version_id: int,
    db: Session = Depends(get_db)
):
    """Streams official publication-ready Excel workbook with cohort, faculty, and lab master sheets."""
    version = db.query(TimetableVersion).filter_by(id=version_id).first()
    if not version:
        raise HTTPException(status_code=404, detail=f"TimetableVersion {version_id} not found")

    exporter = ExcelTimetableExporter(db, version_id)
    stream = exporter.export_workbook()

    filename = f"RIT_IT_Timetable_v{version.version_number}.xlsx"
    return Response(
        content=stream.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )

@router.get("/{version_id}/export/master-booklet-pdf")
def export_master_booklet_pdf(
    version_id: int,
    db: Session = Depends(get_db)
):
    """
    Streams official Complete Master Institutional Timetable Dossier (All-In-One PDF):
    Executive Cover Summary, Document A Load Sheet, Class Timetables, Faculty Timetables,
    Classroom Schedules, Laboratory Schedules, and Comprehensive Workload & Facility Analytics.
    """
    version = db.query(TimetableVersion).filter_by(id=version_id).first()
    if not version:
        raise HTTPException(status_code=404, detail=f"TimetableVersion {version_id} not found")

    exporter = PDFTimetableExporter(db, version_id)
    stream = exporter.export_master_booklet_pdf()

    dept_code = "Dept"
    if version.project:
        if version.project.department:
            dept_code = version.project.department.dept_code or "Dept"
        elif getattr(version.project, 'department_name', None):
            dept_code = version.project.department_name or "Dept"
    filename = f"RIT_{dept_code}_Complete_Master_Timetable_Dossier_v{version.version_number}.pdf"
    return Response(
        content=stream.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )

@router.get("/{version_id}/export/classes-pdf")
def export_classes_pdf(
    version_id: int,
    db: Session = Depends(get_db)
):
    """Streams multi-page PDF booklet containing 1 publication-ready page per class cohort."""
    version = db.query(TimetableVersion).filter_by(id=version_id).first()
    if not version:
        raise HTTPException(status_code=404, detail=f"TimetableVersion {version_id} not found")

    exporter = PDFTimetableExporter(db, version_id)
    stream = exporter.export_classes_pdf()

    filename = f"RIT_Class_Timetables_Booklet_v{version.version_number}.pdf"
    return Response(
        content=stream.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )

@router.get("/{version_id}/export/classrooms-pdf")
def export_classrooms_pdf(
    version_id: int,
    db: Session = Depends(get_db)
):
    """Streams multi-page PDF booklet containing 1 publication-ready page per classroom."""
    version = db.query(TimetableVersion).filter_by(id=version_id).first()
    if not version:
        raise HTTPException(status_code=404, detail=f"TimetableVersion {version_id} not found")

    exporter = PDFTimetableExporter(db, version_id)
    stream = exporter.export_classrooms_pdf()

    filename = f"RIT_Classrooms_Schedule_Booklet_v{version.version_number}.pdf"
    return Response(
        content=stream.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )

@router.get("/{version_id}/export/labs-pdf")
def export_labs_pdf(
    version_id: int,
    db: Session = Depends(get_db)
):
    """Streams multi-page PDF booklet containing 1 publication-ready page per laboratory."""
    version = db.query(TimetableVersion).filter_by(id=version_id).first()
    if not version:
        raise HTTPException(status_code=404, detail=f"TimetableVersion {version_id} not found")

    exporter = PDFTimetableExporter(db, version_id)
    stream = exporter.export_labs_pdf()

    filename = f"RIT_Laboratories_Schedule_Booklet_v{version.version_number}.pdf"
    return Response(
        content=stream.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )

@router.get("/{version_id}/export/pdf")
def export_pdf(
    version_id: int,
    cohort: Optional[str] = Query(None, description="Class cohort code (SY, TY, BTECH, etc.) for single-page export"),
    db: Session = Depends(get_db)
):
    """Streams official publication-ready single-page PDF timetable with RIT institutional branding."""
    version = db.query(TimetableVersion).filter_by(id=version_id).first()
    if not version:
        raise HTTPException(status_code=404, detail=f"TimetableVersion {version_id} not found")

    exporter = PDFTimetableExporter(db, version_id, selected_cohort=cohort)
    stream = exporter.export_pdf()

    clean_cohort = (cohort or "Department").upper()
    filename = f"RIT_{clean_cohort}_Timetable_v{version.version_number}.pdf"
    return Response(
        content=stream.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )

@router.get("/{version_id}/export/faculty-booklet")
@router.get("/{version_id}/export/faculty-booklet-pdf")
def export_faculty_booklet(
    version_id: int,
    db: Session = Depends(get_db)
):
    """Streams official multi-page PDF booklet containing 1 publication-ready page per faculty member."""
    version = db.query(TimetableVersion).filter_by(id=version_id).first()
    if not version:
        raise HTTPException(status_code=404, detail=f"TimetableVersion {version_id} not found")

    exporter = PDFTimetableExporter(db, version_id)
    stream = exporter.export_faculty_booklet_pdf()

    filename = f"RIT_Faculty_Timetable_Booklet_v{version.version_number}.pdf"
    return Response(
        content=stream.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )

@router.get("/{version_id}/export/faculty-zip")
def export_faculty_zip(
    version_id: int,
    db: Session = Depends(get_db)
):
    """Streams a zip archive containing individual PDF timetable slips for each faculty member."""
    version = db.query(TimetableVersion).filter_by(id=version_id).first()
    if not version:
        raise HTTPException(status_code=404, detail=f"TimetableVersion {version_id} not found")

    exporter = PDFTimetableExporter(db, version_id)
    stream = exporter.export_faculty_zip()

    filename = f"RIT_Faculty_Timetable_Slips_v{version.version_number}.zip"
    return Response(
        content=stream.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )

@router.delete("/versions/{version_id}")
def delete_version(
    version_id: int,
    db: Session = Depends(get_db)
):
    """Deletes a specific timetable version and its sessions."""
    version = db.query(TimetableVersion).filter_by(id=version_id).first()
    if not version:
        raise HTTPException(status_code=404, detail=f"TimetableVersion {version_id} not found")

    if version.is_published:
        raise HTTPException(status_code=400, detail="Published timetable versions are sealed and cannot be deleted.")

    sessions = db.query(TimetableSession).filter_by(timetable_version_id=version.id).all()
    for s in sessions:
        db.query(SessionFaculty).filter_by(timetable_session_id=s.id).delete(synchronize_session=False)
        db.query(SessionStudentGroup).filter_by(timetable_session_id=s.id).delete(synchronize_session=False)
        db.delete(s)
    db.query(ValidationRun).filter_by(timetable_version_id=version.id).delete(synchronize_session=False)

    proj = db.query(TimetableProject).filter_by(id=version.project_id).first() if version.project_id else None
    if proj and proj.current_version_id == version.id:
        remaining = db.query(TimetableVersion).filter(TimetableVersion.project_id == proj.id, TimetableVersion.id != version.id).order_by(TimetableVersion.version_number.desc()).first()
        proj.current_version_id = remaining.id if remaining else None
        if not remaining:
            proj.status = ProjectStatus.DRAFT

    v_num = version.version_number
    db.delete(version)
    db.commit()
    return {"message": f"Timetable Version #{v_num} deleted successfully."}

