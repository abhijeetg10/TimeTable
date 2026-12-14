from fastapi import APIRouter, Depends, HTTPException, Body
from sqlalchemy.orm import Session
from typing import List, Dict, Any, Optional
from pydantic import BaseModel
import json
import re

from app.core.database import get_db
from app.models.timetable import TimetableProject
from app.models.academic_groups import AcademicYear, StudentGroup
from app.models.curriculum import Course, CourseOffering, CourseComponent, SessionPattern, ComponentType
from app.models.allocations import TeachingAllocation, SchedulingRequirement
from app.models.faculty import Faculty
from app.models.infrastructure import Room
from app.models.academic_review import (
    AcademicRequirementItem, AcademicRequirementAuditLog, AcademicRequirementSnapshot,
    RequirementStatus, AcademicSessionType
)
from app.validator.pregen_academic_validator import PreGenerationAcademicValidator

router = APIRouter(prefix="/projects/{project_id}/academic-review", tags=["Academic Load Review & Correction"])

# -------------------------------------------------------------------------
# Pydantic Schemas
# -------------------------------------------------------------------------

class RequirementItemUpdate(BaseModel):
    course_code: Optional[str] = None
    course_name: Optional[str] = None
    faculty_id: Optional[int] = None
    class_code: Optional[str] = None
    batch_code: Optional[str] = None
    session_type: Optional[str] = None
    theory_hours: Optional[int] = None
    practical_hours: Optional[int] = None
    tutorial_hours: Optional[int] = None
    total_hours: Optional[int] = None
    student_strength: Optional[int] = None
    requirement_status: Optional[str] = None
    is_active: Optional[bool] = None
    lab_requirement: Optional[str] = None
    compatible_room_id: Optional[int] = None
    compatible_room_code: Optional[str] = None
    audit_reason: Optional[str] = None

class RequirementItemCreate(BaseModel):
    course_code: str
    course_name: str
    class_code: str
    batch_code: Optional[str] = "ALL"
    faculty_id: Optional[int] = None
    session_type: Optional[str] = "THEORY"
    theory_hours: Optional[int] = 0
    practical_hours: Optional[int] = 0
    tutorial_hours: Optional[int] = 0
    student_strength: Optional[int] = 18
    requirement_status: Optional[str] = "COMPULSORY"
    is_active: Optional[bool] = True
    lab_requirement: Optional[str] = None
    compatible_room_id: Optional[int] = None

class SplitBatchesRequest(BaseModel):
    batches: List[str] # e.g. ["T1", "T2", "T3"]
    faculty_ids: Optional[List[Optional[int]]] = None
    hours_per_batch: Optional[int] = None

class ApproveSnapshotRequest(BaseModel):
    snapshot_tag: Optional[str] = "Approved Academic Requirements Snapshot"

# -------------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------------

def _detect_session_type(course_code: str, course_name: str, comp_type: Optional[ComponentType]) -> AcademicSessionType:
    raw = f"{course_code} {course_name}".upper()
    if "IIP" in raw or "IP4024" in raw:
        return AcademicSessionType.IIP
    if "URE" in raw or "RE4044" in raw or bool(re.search(r"\bRI\b", raw)) or "RESEARCH INTERNSHIP" in raw:
        return AcademicSessionType.URE
    if "OPEN ELECTIVE" in raw or raw.startswith("OE") or "OE-" in raw or "OE " in raw:
        return AcademicSessionType.OPEN_ELECTIVE
    if "PROFESSIONAL ELECTIVE" in raw or "ELECTIVE" in raw or "PE-" in raw or "PE " in raw:
        return AcademicSessionType.PROFESSIONAL_ELECTIVE
    if comp_type == ComponentType.PRACTICAL or ("LAB" in raw and comp_type != ComponentType.THEORY):
        return AcademicSessionType.PRACTICAL
    if comp_type == ComponentType.PROJECT or ("CAPSTONE" in raw or "MINI PROJECT" in raw or "MAJOR PROJECT" in raw or (raw.endswith("PROJECT") and comp_type != ComponentType.THEORY)):
        return AcademicSessionType.PROJECT
    if comp_type == ComponentType.TUTORIAL or "TUTORIAL" in raw:
        return AcademicSessionType.TUTORIAL
    return AcademicSessionType.THEORY

def _init_review_items_from_db(db: Session, project: TimetableProject) -> List[AcademicRequirementItem]:
    """
    Populates initial AcademicRequirementItem records from the normalized curriculum
    and allocations for this project's academic cycle.
    Preserves original data permanently and sets IIP/URE to REVIEW_REQUIRED.
    """
    ay_id = project.academic_year_id
    if not ay_id:
        ay = db.query(AcademicYear).first()
        if not ay:
            return []
        ay_id = ay.id

    # Query all course offerings for this project / academic year
    off_query = db.query(CourseOffering)
    if project and project.id:
        offerings = off_query.filter(CourseOffering.project_id == project.id).all()
    else:
        offerings = off_query.filter_by(academic_year_id=ay_id).all()
    created_items = []

    for off in offerings:
        course = off.course
        sg = off.student_group
        class_code = "OTHER"
        if sg:
            g_code = sg.group_code.upper()
            if "SY" in g_code: class_code = "SY"
            elif "TY" in g_code: class_code = "TY"
            elif "BTECH" in g_code or "FINAL" in g_code or "B.TECH" in g_code: class_code = "BTECH"
            elif "FY" in g_code: class_code = "FY"
            elif "MTECH" in g_code or "M.TECH" in g_code: class_code = "MTECH"
            else: class_code = g_code.split("_")[0] if "_" in g_code else g_code

        for comp in off.components:
            allocs = comp.allocations
            st = _detect_session_type(course.course_code, course.course_title, comp.component_type)
            
            # Check if IIP/URE
            is_optional_uncertain = (st in [AcademicSessionType.IIP, AcademicSessionType.URE])
            req_status = RequirementStatus.REVIEW_REQUIRED if is_optional_uncertain else RequirementStatus.COMPULSORY

            th_hrs = comp.total_component_hours if st in [AcademicSessionType.THEORY, AcademicSessionType.PROFESSIONAL_ELECTIVE, AcademicSessionType.OPEN_ELECTIVE] else 0
            pr_hrs = comp.total_component_hours if st == AcademicSessionType.PRACTICAL else 0
            tut_hrs = comp.total_component_hours if st == AcademicSessionType.TUTORIAL else 0
            proj_hrs = comp.total_component_hours if st in [AcademicSessionType.PROJECT, AcademicSessionType.IIP, AcademicSessionType.URE] else 0

            # If there are specific batch allocations
            if allocs:
                for a in allocs:
                    batch_c = "ALL"
                    if a.target_student_group:
                        bg_code = a.target_student_group.group_code
                        if "_" in bg_code:
                            batch_c = bg_code.split("_")[-1]
                        else:
                            batch_c = bg_code

                    f_obj = a.faculty
                    if st == AcademicSessionType.PRACTICAL and batch_c != "ALL":
                        # Standard practical session duration per individual batch is 2h
                        p_calc_hrs = 2 if (a.allocated_weekly_hours and a.allocated_weekly_hours >= 2) else (a.allocated_weekly_hours or 2)
                        tot_calc_hrs = p_calc_hrs
                    else:
                        p_calc_hrs = a.allocated_weekly_hours if st == AcademicSessionType.PRACTICAL else pr_hrs
                        tot_calc_hrs = a.allocated_weekly_hours if a.allocated_weekly_hours > 0 else comp.total_component_hours

                    item = AcademicRequirementItem(
                        project_id=project.id,
                        academic_year_id=ay_id,
                        course_code=course.course_code,
                        course_name=course.course_title,
                        faculty_id=a.faculty_id if a else None,
                        faculty_name=f_obj.full_name if f_obj else None,
                        faculty_code=f_obj.primary_code if f_obj else None,
                        class_code=class_code,
                        batch_code=batch_c,
                        student_group_id=a.target_student_group_id,
                        student_strength=a.target_student_group.estimated_size if a.target_student_group else 18,
                        session_type=st,
                        theory_hours=th_hrs,
                        practical_hours=p_calc_hrs,
                        tutorial_hours=tut_hrs,
                        total_hours=tot_calc_hrs,
                        requirement_status=req_status,
                        is_active=not is_optional_uncertain, # Inactive by default until confirmed
                        extraction_confidence="REVIEW_REQUIRED" if is_optional_uncertain else "HIGH",
                        is_approved=False,
                        source_offering_id=off.id,
                        source_component_id=comp.id,
                        source_allocation_id=a.id,
                        original_data={
                            "course_code": course.course_code,
                            "course_name": course.course_title,
                            "faculty_id": a.faculty_id,
                            "class_code": class_code,
                            "batch_code": batch_c,
                            "session_type": st.value,
                            "allocated_hours": a.allocated_weekly_hours,
                            "requirement_status": req_status.value
                        }
                    )
                    db.add(item)
                    created_items.append(item)
            else:
                # Component with no explicit individual faculty allocations
                item = AcademicRequirementItem(
                    project_id=project.id,
                    academic_year_id=ay_id,
                    course_code=course.course_code,
                    course_name=course.course_title,
                    faculty_id=None,
                    faculty_name=None,
                    faculty_code=None,
                    class_code=class_code,
                    batch_code="ALL",
                    student_group_id=off.student_group_id,
                    student_strength=sg.estimated_size if sg else 72,
                    session_type=st,
                    theory_hours=th_hrs,
                    practical_hours=pr_hrs,
                    tutorial_hours=tut_hrs,
                    total_hours=comp.total_component_hours,
                    requirement_status=req_status,
                    is_active=not is_optional_uncertain,
                    extraction_confidence="REVIEW_REQUIRED" if is_optional_uncertain else "HIGH",
                    is_approved=False,
                    source_offering_id=off.id,
                    source_component_id=comp.id,
                    original_data={
                        "course_code": course.course_code,
                        "course_name": course.course_title,
                        "faculty_id": None,
                        "class_code": class_code,
                        "batch_code": "ALL",
                        "session_type": st.value,
                        "allocated_hours": comp.total_component_hours,
                        "requirement_status": req_status.value
                    }
                )
                db.add(item)
                created_items.append(item)

    db.commit()
    return created_items

# -------------------------------------------------------------------------
# API Endpoints
# -------------------------------------------------------------------------

@router.get("")
def get_academic_review(project_id: int, db: Session = Depends(get_db)):
    """
    Retrieves full academic load review data:
    - Class-wise items
    - Faculty workload summary
    - Optional activities (IIP/URE)
    - Pre-generation validation
    - Latest snapshot status
    """
    proj = db.query(TimetableProject).filter_by(id=project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    items = db.query(AcademicRequirementItem).filter_by(project_id=project_id).all()
    if not items:
        # Auto-initialize from database
        items = _init_review_items_from_db(db, proj)

    # Group items by class
    classes_map: Dict[str, List[Dict[str, Any]]] = {}
    classes_detected = set()
    for it in items:
        c_code = it.class_code or "OTHER"
        classes_detected.add(c_code)
        classes_map.setdefault(c_code, []).append({
            "id": it.id,
            "course_code": it.course_code,
            "course_name": it.course_name,
            "faculty_id": it.faculty_id,
            "faculty_name": it.faculty_name,
            "faculty_code": it.faculty_code,
            "class_code": it.class_code,
            "batch_code": it.batch_code,
            "session_type": it.session_type.value if hasattr(it.session_type, 'value') else it.session_type,
            "theory_hours": it.theory_hours,
            "practical_hours": it.practical_hours,
            "tutorial_hours": it.tutorial_hours,
            "total_hours": it.total_hours,
            "student_strength": it.student_strength,
            "requirement_status": it.requirement_status.value if hasattr(it.requirement_status, 'value') else it.requirement_status,
            "is_active": it.is_active,
            "lab_requirement": it.lab_requirement,
            "compatible_room_id": it.compatible_room_id,
            "extraction_confidence": it.extraction_confidence,
            "is_approved": it.is_approved,
            "original_data": it.original_data
        })

    # Faculty Workload Summary via Unified Authoritative Calculator
    from app.solver.faculty_workload_calculator import compute_all_faculty_workloads
    fac_loads = compute_all_faculty_workloads(db, project_id=project_id)
    fac_summary: Dict[int, Dict[str, Any]] = {}
    unassigned_hours = sum(
        it.total_hours for it in items
        if not it.faculty_id and it.is_active and it.requirement_status != RequirementStatus.INACTIVE
    )

    for f_code, d in fac_loads.items():
        fid = d.get("faculty_id") or 0
        fac_summary[fid] = {
            "faculty_id": fid,
            "faculty_name": d.get("faculty_name"),
            "primary_code": f_code,
            "theory_hours": d.get("theory_hours", 0),
            "practical_hours": d.get("practical_hours", 0),
            "tutorial_hours": d.get("tutorial_hours", 0),
            "project_hours": d.get("project_hours", 0),
            "ip_hours": d.get("ip_hours", 0),
            "ure_hours": d.get("ure_hours", 0),
            "ed_hours": d.get("ed_hours", 0),
            "total_workload": d.get("total_workload", 0),
            "total_hours": d.get("total_workload", 0),
            "schedulable_contact_hours": d.get("schedulable_contact_hours", 0),
            "sheet_stated_load": d.get("sheet_stated_load", 0),
            "reconciled": d.get("reconciled", True),
            "discrepancy": d.get("discrepancy", 0),
            "courses": [f"{it.course_code} ({it.class_code} {it.batch_code})" for it in d.get("items", [])]
        }

    # Optional Activities Breakdown (IIP & URE)
    optional_items = [
        it for it in items 
        if it.session_type in [AcademicSessionType.IIP, AcademicSessionType.URE]
        or any(k in (it.course_code + " " + it.course_name).upper() for k in ["IIP", "URE", "RE4044", "IP4024"])
    ]
    opt_summary = {
        "total_optional_entries": len(optional_items),
        "confirmed_active": sum(1 for it in optional_items if it.is_active and it.requirement_status == RequirementStatus.COMPULSORY),
        "inactive": sum(1 for it in optional_items if not it.is_active or it.requirement_status == RequirementStatus.INACTIVE),
        "awaiting_review": sum(1 for it in optional_items if it.requirement_status == RequirementStatus.REVIEW_REQUIRED),
        "items": [
            {
                "id": it.id,
                "course_code": it.course_code,
                "course_name": it.course_name,
                "class_code": it.class_code,
                "batch_code": it.batch_code,
                "faculty_name": it.faculty_name,
                "total_hours": it.total_hours,
                "status": it.requirement_status.value if hasattr(it.requirement_status, 'value') else it.requirement_status,
                "is_active": it.is_active
            }
            for it in optional_items
        ]
    }

    # Laboratory Requirements
    active_items = [it for it in items if it.is_active and it.requirement_status != RequirementStatus.INACTIVE]
    configured_labs = db.query(Room).filter(Room.room_type.in_(["LABORATORY", "WORKSHOP", "COMPUTING_CENTER"])).all()
    lab_summary = {
        "configured_laboratories_count": len(configured_labs),
        "configured_laboratories": [
            {"id": r.id, "room_code": r.room_code, "room_name": r.room_name, "capacity": r.seating_capacity}
            for r in configured_labs
        ],
        "required_practical_sessions": sum(1 for it in active_items if it.session_type == AcademicSessionType.PRACTICAL)
    }

    # Pre-Generation Validation
    validator = PreGenerationAcademicValidator(db=db, project_id=project_id, items=items)
    val_report = validator.validate()

    # Latest Snapshot
    latest_snap = (
        db.query(AcademicRequirementSnapshot)
        .filter_by(project_id=project_id)
        .order_by(AcademicRequirementSnapshot.version_number.desc())
        .first()
    )

    return {
        "project_id": project_id,
        "project_name": proj.name,
        "classes_list": sorted(list(classes_detected)),
        "classes": classes_map,
        "items_by_class": classes_map,
        "total_items_count": len(items),
        "active_items_count": len(active_items),
        "faculty_summary": list(fac_summary.values()),
        "unassigned_hours": unassigned_hours,
        "optional_summary": opt_summary,
        "laboratory_summary": lab_summary,
        "validation": val_report,
        "latest_snapshot": {
            "version_number": latest_snap.version_number,
            "snapshot_tag": latest_snap.snapshot_tag,
            "created_at": str(latest_snap.created_at),
            "total_requirements": latest_snap.total_requirements,
            "active_requirements": latest_snap.active_requirements_count
        } if latest_snap else None
    }

@router.post("/init")
def reinitialize_review_items(project_id: int, db: Session = Depends(get_db)):
    """Re-syncs academic requirement items from normalized curriculum."""
    proj = db.query(TimetableProject).filter_by(id=project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    # Clear existing unapproved items
    db.query(AcademicRequirementItem).filter_by(project_id=project_id, is_approved=False).delete()
    db.commit()

    created = _init_review_items_from_db(db, proj)
    return {
        "status": "SUCCESS",
        "message": f"Initialized {len(created)} academic requirement items for review.",
        "count": len(created)
    }

@router.put("/items/{item_id}")
@router.put("/item/{item_id}")
def update_requirement_item(
    project_id: int,
    item_id: int,
    payload: RequirementItemUpdate,
    db: Session = Depends(get_db)
):
    """Updates an academic requirement item, syncs allocations, and logs an audit record."""
    item = db.query(AcademicRequirementItem).filter_by(id=item_id, project_id=project_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Requirement item not found")

    update_dict = payload.model_dump(exclude_unset=True) if hasattr(payload, "model_dump") else payload.dict(exclude_unset=True)
    for field, new_val in update_dict.items():
        if field in ["audit_reason"]:
            continue
        old_val = getattr(item, field, None)
        if str(old_val) != str(new_val):
            # Special handling for faculty_id
            if field == "faculty_id":
                if new_val:
                    f_obj = db.query(Faculty).filter_by(id=new_val).first()
                    item.faculty_id = new_val
                    item.faculty_name = f_obj.full_name if f_obj else item.faculty_name
                    item.faculty_code = f_obj.primary_code if f_obj else item.faculty_code
                else:
                    item.faculty_id = None
                    item.faculty_name = None
                    item.faculty_code = None
            elif field == "requirement_status":
                item.requirement_status = RequirementStatus(new_val)
                if new_val == "INACTIVE":
                    item.is_active = False
                elif new_val in ["COMPULSORY", "OPTIONAL"]:
                    item.is_active = True
            elif field == "session_type":
                item.session_type = AcademicSessionType(new_val)
            elif field == "compatible_room_code":
                if new_val:
                    r_obj = db.query(Room).filter(Room.room_code.ilike(new_val)).first()
                    if r_obj:
                        item.compatible_room_id = r_obj.id
            else:
                setattr(item, field, new_val)

            # Audit Log
            db.add(AcademicRequirementAuditLog(
                project_id=project_id,
                requirement_item_id=item.id,
                action="UPDATE",
                field_name=field,
                original_value=str(old_val),
                corrected_value=str(new_val)
            ))

    # Recalculate total hours
    if payload.total_hours is not None:
        item.total_hours = payload.total_hours
    else:
        item.total_hours = (item.theory_hours or 0) + (item.practical_hours or 0) + (item.tutorial_hours or 0)

    # Sync back to underlying TeachingAllocation if linked
    if item.source_allocation_id:
        alloc = db.query(TeachingAllocation).filter_by(id=item.source_allocation_id).first()
        if alloc:
            if item.faculty_id:
                alloc.faculty_id = item.faculty_id
            target_hrs = item.practical_hours if item.session_type == AcademicSessionType.PRACTICAL else (item.theory_hours or item.total_hours)
            if target_hrs > 0:
                alloc.allocated_weekly_hours = target_hrs

    # Also update any CourseComponent hours
    if item.source_component_id:
        comp = db.query(CourseComponent).filter_by(id=item.source_component_id).first()
        if comp and item.batch_code == "ALL":
            comp.total_component_hours = item.total_hours

    db.commit()
    db.refresh(item)

    return {
        "status": "SUCCESS",
        "message": f"Updated requirement '{item.course_code}' successfully.",
        "item": {
            "id": item.id,
            "course_code": item.course_code,
            "course_name": item.course_name,
            "class_code": item.class_code,
            "batch_code": item.batch_code,
            "faculty_name": item.faculty_name,
            "total_hours": item.total_hours,
            "requirement_status": item.requirement_status.value,
            "is_active": item.is_active
        }
    }

@router.delete("/items/{item_id}")
@router.delete("/item/{item_id}")
def delete_requirement_item(
    project_id: int,
    item_id: int,
    db: Session = Depends(get_db)
):
    """Permanently deletes an academic requirement item and unlinks its allocations."""
    item = db.query(AcademicRequirementItem).filter_by(id=item_id, project_id=project_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Requirement item not found")

    # If linked to TeachingAllocation, delete that allocation too
    if item.source_allocation_id:
        alloc = db.query(TeachingAllocation).filter_by(id=item.source_allocation_id).first()
        if alloc:
            db.delete(alloc)

    # If this was a practical batch requirement, remove corresponding SchedulingRequirement
    if item.source_component_id and item.batch_code and item.batch_code != "ALL":
        b_code = f"{item.class_code}_{item.batch_code}"
        grp = db.query(StudentGroup).filter_by(group_code=b_code).first()
        if grp:
            req_q = db.query(SchedulingRequirement).filter_by(
                course_component_id=item.source_component_id,
                target_student_group_id=grp.id
            )
            if project_id:
                req_q = req_q.filter(
                    (SchedulingRequirement.project_id == project_id) |
                    (SchedulingRequirement.project_id.is_(None))
                )
            req_q.delete(synchronize_session=False)

    db.add(AcademicRequirementAuditLog(
        project_id=project_id,
        requirement_item_id=item.id,
        action="DELETE",
        field_name="ALL",
        original_value=f"{item.course_code} ({item.class_code} {item.batch_code})",
        corrected_value="DELETED"
    ))

    c_code = item.course_code
    cl_code = item.class_code
    b_code = item.batch_code

    db.delete(item)
    db.commit()

    return {
        "status": "SUCCESS",
        "message": f"Successfully deleted requirement item '{c_code}' for {cl_code} {b_code}."
    }

@router.post("/auto-fix-hours")
def auto_fix_academic_hours(
    project_id: int,
    db: Session = Depends(get_db)
):
    """
    Auto-corrects mis-extracted practical hours.
    Clamps any practical batch items that were extracted as 4h, 6h, or 8h down to standard 2h per batch.
    Updates TeachingAllocations and recalculates total hours.
    """
    items = db.query(AcademicRequirementItem).filter_by(project_id=project_id).all()
    fixed_count = 0
    for it in items:
        # If it's a practical session for an individual batch and hours > 2:
        if it.session_type == AcademicSessionType.PRACTICAL and it.batch_code != "ALL":
            if (it.practical_hours or 0) > 2 or (it.total_hours or 0) > 2:
                it.practical_hours = 2
                it.total_hours = (it.theory_hours or 0) + 2 + (it.tutorial_hours or 0)
                if it.source_allocation_id:
                    alloc = db.query(TeachingAllocation).filter_by(id=it.source_allocation_id).first()
                    if alloc:
                        alloc.allocated_weekly_hours = 2
                fixed_count += 1

    db.commit()
    return {
        "status": "SUCCESS",
        "message": f"Successfully normalized {fixed_count} batch requirement hours to standard 2-hour duration.",
        "fixed_count": fixed_count
    }

@router.post("/items")
def create_custom_requirement_item(
    project_id: int,
    payload: RequirementItemCreate,
    db: Session = Depends(get_db)
):
    """Creates a new manual academic requirement item."""
    proj = db.query(TimetableProject).filter_by(id=project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    fac_obj = db.query(Faculty).filter_by(id=payload.faculty_id).first() if payload.faculty_id else None
    tot_h = (payload.theory_hours or 0) + (payload.practical_hours or 0) + (payload.tutorial_hours or 0)

    item = AcademicRequirementItem(
        project_id=project_id,
        academic_year_id=proj.academic_year_id or 1,
        course_code=payload.course_code.strip(),
        course_name=payload.course_name.strip(),
        faculty_id=payload.faculty_id,
        faculty_name=fac_obj.full_name if fac_obj else None,
        faculty_code=fac_obj.primary_code if fac_obj else None,
        class_code=payload.class_code.strip().upper(),
        batch_code=payload.batch_code.strip().upper() if payload.batch_code else "ALL",
        session_type=AcademicSessionType(payload.session_type) if payload.session_type else AcademicSessionType.THEORY,
        theory_hours=payload.theory_hours or 0,
        practical_hours=payload.practical_hours or 0,
        tutorial_hours=payload.tutorial_hours or 0,
        total_hours=tot_h,
        student_strength=payload.student_strength or 18,
        requirement_status=RequirementStatus(payload.requirement_status) if payload.requirement_status else RequirementStatus.COMPULSORY,
        is_active=payload.is_active if payload.is_active is not None else True,
        lab_requirement=payload.lab_requirement,
        compatible_room_id=payload.compatible_room_id,
        extraction_confidence="MANUAL",
        is_approved=False
    )
    db.add(item)
    db.flush()

    db.add(AcademicRequirementAuditLog(
        project_id=project_id,
        requirement_item_id=item.id,
        action="CREATE",
        field_name="ALL",
        original_value=None,
        corrected_value=f"Created custom item {item.course_code} for {item.class_code} {item.batch_code}"
    ))
    db.commit()

    return {
        "status": "SUCCESS",
        "message": f"Created custom requirement item '{item.course_code}'.",
        "item_id": item.id
    }

@router.post("/items/{item_id}/split")
def split_requirement_batches(
    project_id: int,
    item_id: int,
    payload: SplitBatchesRequest,
    db: Session = Depends(get_db)
):
    """
    Splits a requirement (typically a practical session) into atomic batches (e.g. T1, T2, T3).
    Preserves original extraction and generates distinct sub-batch requirements.
    """
    parent = db.query(AcademicRequirementItem).filter_by(id=item_id, project_id=project_id).first()
    if not parent:
        raise HTTPException(status_code=404, detail="Requirement item not found")

    batches = payload.batches
    if not batches or len(batches) < 2:
        raise HTTPException(status_code=400, detail="Provide at least 2 distinct target batches to split.")

    fac_ids = payload.faculty_ids or [parent.faculty_id] * len(batches)
    while len(fac_ids) < len(batches):
        fac_ids.append(parent.faculty_id)

    hrs_per_b = payload.hours_per_batch or (parent.practical_hours if parent.practical_hours > 0 else 2)

    created_sub_items = []
    for idx, b_name in enumerate(batches):
        f_id = fac_ids[idx]
        f_obj = db.query(Faculty).filter_by(id=f_id).first() if f_id else None

        sub_item = AcademicRequirementItem(
            project_id=project_id,
            academic_year_id=parent.academic_year_id,
            course_code=parent.course_code,
            course_name=parent.course_name,
            faculty_id=f_id,
            faculty_name=f_obj.full_name if f_obj else parent.faculty_name,
            faculty_code=f_obj.primary_code if f_obj else parent.faculty_code,
            class_code=parent.class_code,
            batch_code=b_name.strip().upper(),
            session_type=parent.session_type,
            theory_hours=0,
            practical_hours=hrs_per_b,
            tutorial_hours=0,
            total_hours=hrs_per_b,
            student_strength=max(15, parent.student_strength // len(batches)),
            requirement_status=parent.requirement_status,
            is_active=True,
            lab_requirement=parent.lab_requirement,
            compatible_room_id=parent.compatible_room_id,
            extraction_confidence="MANUAL",
            is_approved=False,
            source_offering_id=parent.source_offering_id,
            source_component_id=parent.source_component_id,
            original_data=parent.original_data
        )
        db.add(sub_item)
        created_sub_items.append(sub_item)

    # Deactivate the parent item since it has been divided into sub-batches
    parent.is_active = False
    parent.requirement_status = RequirementStatus.INACTIVE

    db.add(AcademicRequirementAuditLog(
        project_id=project_id,
        requirement_item_id=parent.id,
        action="SPLIT",
        field_name="batch_code",
        original_value=parent.batch_code,
        corrected_value=f"Split into {len(batches)} batches: {', '.join(batches)}"
    ))
    db.commit()

    return {
        "status": "SUCCESS",
        "message": f"Successfully split '{parent.course_code}' into {len(batches)} batches: {', '.join(batches)}.",
        "parent_id": parent.id,
        "new_item_ids": [it.id for it in created_sub_items]
    }

@router.post("/items/{item_id}/deactivate")
def toggle_item_active(project_id: int, item_id: int, db: Session = Depends(get_db)):
    """Toggles active/inactive state of a requirement item without deleting it."""
    item = db.query(AcademicRequirementItem).filter_by(id=item_id, project_id=project_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Requirement item not found")

    new_active = not item.is_active
    item.is_active = new_active
    if not new_active:
        item.requirement_status = RequirementStatus.INACTIVE
    else:
        item.requirement_status = RequirementStatus.COMPULSORY

    db.add(AcademicRequirementAuditLog(
        project_id=project_id,
        requirement_item_id=item.id,
        action="DEACTIVATE" if not new_active else "ACTIVATE",
        field_name="is_active",
        original_value=str(not new_active),
        corrected_value=str(new_active)
    ))
    db.commit()

    return {
        "status": "SUCCESS",
        "message": f"Item '{item.course_code}' is now {'ACTIVE' if new_active else 'INACTIVE'}.",
        "is_active": new_active,
        "requirement_status": item.requirement_status.value
    }

@router.post("/items/{item_id}/reset")
def reset_item_to_original(project_id: int, item_id: int, db: Session = Depends(get_db)):
    """Resets an edited item back to its original extracted state."""
    item = db.query(AcademicRequirementItem).filter_by(id=item_id, project_id=project_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Requirement item not found")

    orig = item.original_data
    if not orig:
        raise HTTPException(status_code=400, detail="No original extraction data found for this item.")

    item.course_code = orig.get("course_code", item.course_code)
    item.course_name = orig.get("course_name", item.course_name)
    item.faculty_id = orig.get("faculty_id")
    if item.faculty_id:
        f_obj = db.query(Faculty).filter_by(id=item.faculty_id).first()
        item.faculty_name = f_obj.full_name if f_obj else None
        item.faculty_code = f_obj.primary_code if f_obj else None
    else:
        item.faculty_name = None
        item.faculty_code = None

    item.class_code = orig.get("class_code", item.class_code)
    item.batch_code = orig.get("batch_code", "ALL")
    st_val = orig.get("session_type", "THEORY")
    item.session_type = AcademicSessionType(st_val) if st_val in AcademicSessionType.__members__ else AcademicSessionType.THEORY
    alloc_h = orig.get("allocated_hours", 2)
    if item.session_type == AcademicSessionType.PRACTICAL:
        item.practical_hours = alloc_h
        item.theory_hours = 0
    else:
        item.theory_hours = alloc_h
        item.practical_hours = 0
    item.total_hours = alloc_h
    req_st = orig.get("requirement_status", "COMPULSORY")
    item.requirement_status = RequirementStatus(req_st) if req_st in RequirementStatus.__members__ else RequirementStatus.COMPULSORY
    item.is_active = (item.requirement_status != RequirementStatus.INACTIVE)

    db.add(AcademicRequirementAuditLog(
        project_id=project_id,
        requirement_item_id=item.id,
        action="RESET",
        field_name="ALL",
        original_value="MODIFIED",
        corrected_value="RESET_TO_EXTRACTED"
    ))
    db.commit()

    return {
        "status": "SUCCESS",
        "message": f"Successfully reset '{item.course_code}' to extracted values."
    }

@router.get("/validate")
def validate_academic_requirements(project_id: int, db: Session = Depends(get_db)):
    """Runs pre-generation academic validation on current project requirements."""
    validator = PreGenerationAcademicValidator(db=db, project_id=project_id)
    return validator.validate()

@router.post("/approve")
@router.post("/snapshot/confirm")
def approve_and_snapshot(
    project_id: int,
    payload: Optional[ApproveSnapshotRequest] = None,
    db: Session = Depends(get_db)
):
    """
    Approves the reviewed academic load:
    1. Validates zero blocking errors.
    2. Creates a versioned AcademicRequirementSnapshot.
    3. Locks the snapshot as the authoritative input for CP-SAT solver.
    """
    proj = db.query(TimetableProject).filter_by(id=project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    items = db.query(AcademicRequirementItem).filter_by(project_id=project_id).all()
    if not items:
        raise HTTPException(status_code=400, detail="No academic requirement items found to approve.")

    # Run validation
    validator = PreGenerationAcademicValidator(db=db, project_id=project_id, items=items)
    val_report = validator.validate()
    if not val_report["is_valid_for_generation"]:
        errors_desc = [f"• {e['title']}: {e['description']}" for e in val_report["issues"] if e["severity"] == "ERROR"]
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Cannot approve academic load: Blocking validation errors detected.",
                "error_count": val_report["error_count"],
                "errors": errors_desc
            }
        )

    # Next version number
    last_snap = (
        db.query(AcademicRequirementSnapshot)
        .filter_by(project_id=project_id)
        .order_by(AcademicRequirementSnapshot.version_number.desc())
        .first()
    )
    next_ver = (last_snap.version_number + 1) if last_snap else 1

    active_items = [it for it in items if it.is_active and it.requirement_status != RequirementStatus.INACTIVE]
    serialized_items = [
        {
            "id": it.id,
            "course_code": it.course_code,
            "course_name": it.course_name,
            "faculty_id": it.faculty_id,
            "faculty_name": it.faculty_name,
            "faculty_code": it.faculty_code,
            "class_code": it.class_code,
            "batch_code": it.batch_code,
            "session_type": it.session_type.value,
            "theory_hours": it.theory_hours,
            "practical_hours": it.practical_hours,
            "tutorial_hours": it.tutorial_hours,
            "total_hours": it.total_hours,
            "student_strength": it.student_strength,
            "requirement_status": it.requirement_status.value,
            "lab_requirement": it.lab_requirement,
            "compatible_room_id": it.compatible_room_id
        }
        for it in active_items
    ]

    tag = payload.snapshot_tag if (payload and payload.snapshot_tag) else f"Approved Snapshot v{next_ver}"
    snap = AcademicRequirementSnapshot(
        project_id=project_id,
        academic_year_id=proj.academic_year_id,
        version_number=next_ver,
        snapshot_tag=tag,
        total_requirements=len(items),
        active_requirements_count=len(active_items),
        total_teaching_hours=sum(it.total_hours for it in active_items),
        total_practical_hours=sum(it.practical_hours for it in active_items),
        requirements_data=serialized_items,
        validation_summary=val_report,
        is_locked=True
    )
    db.add(snap)

    # Mark items as approved
    for it in items:
        it.is_approved = True

    # Audit Log
    db.add(AcademicRequirementAuditLog(
        project_id=project_id,
        action="CONFIRM_ALL",
        field_name="ALL",
        original_value=None,
        corrected_value=f"Approved Snapshot v{next_ver} ({len(active_items)} active requirements)"
    ))

    db.commit()
    db.refresh(snap)

    return {
        "status": "SUCCESS",
        "message": f"Academic load successfully approved and saved as Snapshot v{next_ver}.",
        "snapshot": {
            "id": snap.id,
            "version_number": snap.version_number,
            "snapshot_tag": snap.snapshot_tag,
            "active_requirements_count": snap.active_requirements_count,
            "total_teaching_hours": snap.total_teaching_hours,
            "total_practical_hours": snap.total_practical_hours,
            "created_at": str(snap.created_at)
        }
    }

@router.get("/snapshots")
def get_snapshots(project_id: int, db: Session = Depends(get_db)):
    """Lists all approved versioned snapshots for this project."""
    snaps = (
        db.query(AcademicRequirementSnapshot)
        .filter_by(project_id=project_id)
        .order_by(AcademicRequirementSnapshot.version_number.desc())
        .all()
    )
    return {
        "total": len(snaps),
        "snapshots": [
            {
                "id": s.id,
                "version_number": s.version_number,
                "snapshot_tag": s.snapshot_tag,
                "active_requirements_count": s.active_requirements_count,
                "total_teaching_hours": s.total_teaching_hours,
                "total_practical_hours": s.total_practical_hours,
                "created_at": str(s.created_at),
                "is_locked": s.is_locked
            }
            for s in snaps
        ]
    }
