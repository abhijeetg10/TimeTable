import re
from typing import List, Dict, Any, Optional
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified
from pydantic import BaseModel

from app.core.database import get_db
from app.models import (
    TimetableProject, VerificationFlag, VerificationStatus,
    SchedulingRule, RuleScope, RuleCategory, RuleSeverity, RuleStatus,
    Room, Course, CourseComponent, SchedulingRequirement,
    AcademicRequirementItem, RequirementStatus
)

router = APIRouter(prefix="/projects", tags=["AI Document Clarifications & Ambiguity Resolution"])

class ResolveClarificationRequest(BaseModel):
    selected_option: str
    custom_resolution: Optional[str] = None

class ResolveAllRequest(BaseModel):
    use_recommended: bool = True

@router.get("/{project_id}/clarifications")
def get_project_clarifications(project_id: int, db: Session = Depends(get_db)):
    """
    Returns all AI-extracted ambiguities and clarification questions
    for the uploaded document (PDF or Excel).
    """
    proj = db.query(TimetableProject).filter_by(id=project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    docs = dict(proj.uploaded_documents or {})
    clarifs = list(docs.get("clarifications") or [])

    # If no stored clarifications yet, inspect VerificationFlag for pending items
    if not clarifs:
        flags = db.query(VerificationFlag).filter_by(verification_status="NEEDS_CONFIRMATION").all()
        for idx, flg in enumerate(flags, start=1):
            opts = ["Confirm System Extraction (Recommended)", "Modify Value", "Ignore Flag"]
            clarifs.append({
                "id": f"flag_{flg.id}",
                "category": flg.flag_type or "GENERAL",
                "title": f"Verify {flg.field_name or 'Curriculum Entity'} ({flg.entity_table})",
                "question": flg.system_notes or "Please confirm this extracted academic information.",
                "context": f"Entity ID: {flg.entity_id}, Table: {flg.entity_table}",
                "options": opts,
                "recommended_option": opts[0],
                "target_entity": flg.field_name,
                "status": "PENDING"
            })

    pending_count = sum(1 for c in clarifs if c.get("status") != "RESOLVED")

    return {
        "project_id": project_id,
        "project_name": proj.name,
        "total": len(clarifs),
        "pending": pending_count,
        "resolved": len(clarifs) - pending_count,
        "clarifications": clarifs
    }

@router.post("/{project_id}/clarifications/{clarification_id}/resolve")
def resolve_clarification(
    project_id: int,
    clarification_id: str,
    payload: ResolveClarificationRequest,
    db: Session = Depends(get_db)
):
    """
    Resolves an AI-detected ambiguity or clarification question and
    applies the chosen resolution to rooms, requirements, or constraints.
    """
    proj = db.query(TimetableProject).filter_by(id=project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    docs = dict(proj.uploaded_documents or {})
    clarifs = list(docs.get("clarifications") or [])

    target_item = None
    for c in clarifs:
        if c.get("id") == clarification_id:
            target_item = c
            break

    if not target_item:
        raise HTTPException(status_code=404, detail=f"Clarification '{clarification_id}' not found")

    choice = payload.custom_resolution.strip() if payload.custom_resolution else payload.selected_option
    target_item["status"] = "RESOLVED"
    target_item["resolved_choice"] = choice
    target_item["resolved_at"] = datetime.now(timezone.utc).isoformat()

    cat = (target_item.get("category") or "").upper()
    entity_ref = target_item.get("target_entity") or ""

    # 1. Handle Room Allocation Clarifications (e.g. "Assign to Lab L1", "Lab L2")
    m_room = re.search(r'\b(L\d+|CR\d+|CR-\d+|Room\s*\d+|\d{3})\b', choice, re.IGNORECASE)
    if m_room or "ROOM" in cat or "LAB" in cat:
        room_code = m_room.group(1).upper() if m_room else "L1"
        room = db.query(Room).filter(Room.room_code.ilike(room_code)).first()
        if not room:
            room = Room(
                room_code=room_code,
                room_name=f"Laboratory {room_code}",
                room_type="LABORATORY",
                seating_capacity=25,
                is_department_exclusive=True
            )
            db.add(room)
            db.flush()

        # Find matching course/component by target entity or question keywords
        if entity_ref:
            course = db.query(Course).filter(
                (Course.course_title.ilike(f"%{entity_ref}%")) |
                (Course.course_code.ilike(f"%{entity_ref}%"))
            ).first()
            if course:
                comps = db.query(CourseComponent).join(CourseComponent.course_offering).filter(
                    CourseComponent.course_offering.has(course_id=course.id)
                ).all()
                for comp in comps:
                    for req in comp.scheduling_requirements:
                        req.preferred_room_id = room.id

        # Record as active SchedulingRule
        rule_code = f"RULE_ROOM_{clarification_id}"
        rule = db.query(SchedulingRule).filter_by(rule_code=rule_code).first()
        if not rule:
            rule = SchedulingRule(
                rule_code=rule_code,
                title=f"User Clarified Room: {entity_ref or 'Course'} -> {room.room_code}",
                description=f"Administrative clarification resolved: {choice}",
                category=RuleCategory.ROOM_CAPACITY_SUITABILITY,
                scope=RuleScope.DATASET_SPECIFIC,
                severity=RuleSeverity.HARD_CONSTRAINT,
                project_id=project_id,
                is_active=True,
                rule_logic={"type": "pin_room", "subject": entity_ref, "room_id": room.id, "room_code": room.room_code}
            )
            db.add(rule)

    # 2. Handle Floating Track Clarifications (IIP / URE / ED)
    elif "FLOATING" in cat or "IIP" in choice.upper() or "URE" in choice.upper():
        is_schedule_slot = ("SCHEDULE" in choice.upper() and "NOT" not in choice.upper())
        items = db.query(AcademicRequirementItem).filter_by(project_id=project_id).all()
        for it in items:
            raw = f"{it.course_code} {it.course_name}".upper()
            if any(k in raw for k in ["IIP", "URE", "ED"]):
                if is_schedule_slot:
                    it.requirement_status = RequirementStatus.COMPULSORY
                    it.is_active = True
                else:
                    it.requirement_status = RequirementStatus.REVIEW_REQUIRED
                    it.is_active = False

    # 3. Update corresponding VerificationFlag if one exists
    if clarification_id.startswith("flag_"):
        try:
            flg_id = int(clarification_id.replace("flag_", ""))
            flg = db.query(VerificationFlag).filter_by(id=flg_id).first()
            if flg:
                flg.verification_status = "VERIFIED"
                flg.admin_resolution = choice
                flg.resolved_at = datetime.now(timezone.utc)
        except Exception:
            pass

    docs["clarifications"] = clarifs
    proj.uploaded_documents = dict(docs)
    flag_modified(proj, "uploaded_documents")
    db.commit()

    return {
        "status": "SUCCESS",
        "message": f"Clarification '{clarification_id}' resolved successfully.",
        "clarification": target_item
    }

@router.post("/{project_id}/clarifications/resolve-all")
def resolve_all_clarifications(
    project_id: int,
    payload: ResolveAllRequest,
    db: Session = Depends(get_db)
):
    """
    Batch resolves all pending clarifications using their recommended options.
    """
    proj = db.query(TimetableProject).filter_by(id=project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    docs = dict(proj.uploaded_documents or {})
    clarifs = list(docs.get("clarifications") or [])
    resolved_count = 0

    for c in clarifs:
        if c.get("status") != "RESOLVED":
            rec = c.get("recommended_option") or (c.get("options") or ["Confirm"])[0]
            c["status"] = "RESOLVED"
            c["resolved_choice"] = rec
            c["resolved_at"] = datetime.now(timezone.utc).isoformat()
            resolved_count += 1

            # Pin room if room allocation
            cat = (c.get("category") or "").upper()
            entity_ref = c.get("target_entity") or ""
            m_room = re.search(r'\b(L\d+|CR\d+|CR-\d+|Room\s*\d+|\d{3})\b', rec, re.IGNORECASE)
            if m_room or "ROOM" in cat or "LAB" in cat:
                r_code = m_room.group(1).upper() if m_room else "L1"
                room = db.query(Room).filter(Room.room_code.ilike(r_code)).first()
                if not room:
                    room = Room(room_code=r_code, room_name=f"Laboratory {r_code}", room_type="LABORATORY", seating_capacity=25, is_department_exclusive=True)
                    db.add(room)
                    db.flush()
                if entity_ref:
                    course = db.query(Course).filter((Course.course_title.ilike(f"%{entity_ref}%")) | (Course.course_code.ilike(f"%{entity_ref}%"))).first()
                    if course:
                        for comp in course.offerings[0].components if course.offerings else []:
                            for req in comp.scheduling_requirements:
                                req.preferred_room_id = room.id

    docs["clarifications"] = clarifs
    proj.uploaded_documents = dict(docs)
    flag_modified(proj, "uploaded_documents")
    db.commit()

    return {
        "status": "SUCCESS",
        "message": f"{resolved_count} clarifications resolved successfully.",
        "resolved_count": resolved_count,
        "total": len(clarifs)
    }
