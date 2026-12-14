"""
Authoritative Unified Faculty Workload Calculator.

This is the SINGLE canonical source of truth for faculty workload calculations across
the entire system:
1. Academic Load Review & Correction API
2. Solver Capacity & Workload Guards
3. Infeasibility Explainer Bottleneck Diagnostics
4. Export Integrity & Provenance Audits

Returns two unambiguous metrics per faculty:
- total_workload: Stated official university workload (MUST match Column L in source sheet).
- schedulable_contact_hours: Actual weekly timetable contact hours scheduled by the solver.
"""
import re
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session
from app.models.faculty import Faculty
from app.models.academic_review import (
    AcademicRequirementItem, RequirementStatus, AcademicSessionType
)
from app.core.curriculum_config import curriculum_config

def compute_all_faculty_workloads(
    db: Session,
    project_id: int
) -> Dict[str, Dict[str, Any]]:
    """
    Computes precise, cell-reconciled faculty workloads for all instructors in a project.
    Filtered strictly by project_id to prevent multi-project bleed.
    """
    # 1. Fetch all items for this project
    items = (
        db.query(AcademicRequirementItem)
        .filter_by(project_id=project_id)
        .all()
    )
    
    # Group items by faculty
    fac_map: Dict[str, Dict[str, Any]] = {}
    
    # Pre-populate all faculty members assigned in this project
    for it in items:
        f_code = (it.faculty_code or "").strip().upper()
        if not f_code:
            continue
            
        if f_code not in fac_map:
            fac_obj = db.query(Faculty).filter_by(primary_code=f_code).first() if not it.faculty_id else db.query(Faculty).filter_by(id=it.faculty_id).first()
            fac_map[f_code] = {
                "faculty_id": it.faculty_id or (fac_obj.id if fac_obj else None),
                "faculty_code": f_code,
                "faculty_name": it.faculty_name or (fac_obj.full_name if fac_obj else f_code),
                "max_target": fac_obj.max_weekly_load_hours if fac_obj else 20,
                "theory_hours": 0,
                "practical_hours": 0,
                "tutorial_hours": 0,
                "project_hours": 0,
                "ip_hours": 0,
                "ure_hours": 0,
                "ed_hours": 0,
                "total_workload": 0,
                "schedulable_contact_hours": 0,
                "sheet_stated_load": 0,
                "reconciled": True,
                "discrepancy": 0,
                "items": []
            }
            
        f_entry = fac_map[f_code]
        f_entry["items"].append(it)
        
        # Extract source cell and sheet stated total if present in original_data
        orig = it.original_data or {}
        st_tot = orig.get("sheet_col_l") or orig.get("sheet_total") or orig.get("stated_total")
        if st_tot is not None and f_entry["sheet_stated_load"] == 0:
            try:
                f_entry["sheet_stated_load"] = int(float(st_tot))
            except (ValueError, TypeError):
                pass
                
        # Classify and accumulate component hours using vocabulary configuration
        s_type = it.session_type
        c_code = (it.course_code or "").upper()
        c_name = (it.course_name or "").upper()

        is_ure = (s_type == AcademicSessionType.URE) or curriculum_config.is_ure(c_name) or curriculum_config.is_ure(c_code)
        is_iip = (s_type == AcademicSessionType.IIP) or curriculum_config.is_iip(c_name) or curriculum_config.is_iip(c_code)
        is_ed = (s_type == AcademicSessionType.PROJECT and curriculum_config.is_ed(c_name)) or curriculum_config.is_ed(c_name) or curriculum_config.is_ed(c_code)
        is_proj = (s_type == AcademicSessionType.PROJECT) or curriculum_config.is_project(c_code + " " + c_name)
        
        h = it.total_hours if it.total_hours > 0 else (it.theory_hours + it.practical_hours + it.tutorial_hours)
        
        if is_ure:
            ure_h = h if h > 0 else (it.practical_hours or it.theory_hours or 8)
            f_entry["ure_hours"] += ure_h
            f_entry["total_workload"] += ure_h
        elif is_iip:
            iip_h = h if h > 0 else (it.practical_hours or it.theory_hours or 2)
            f_entry["ip_hours"] += iip_h
            f_entry["total_workload"] += iip_h
        elif is_ed:
            ed_h = h if h > 0 else (it.practical_hours or it.theory_hours or 4)
            f_entry["ed_hours"] += ed_h
            f_entry["total_workload"] += ed_h
        elif is_proj:
            proj_h = h if h > 0 else (it.practical_hours or it.theory_hours or 4)
            f_entry["project_hours"] += proj_h
            f_entry["total_workload"] += proj_h
            f_entry["schedulable_contact_hours"] += proj_h
        elif s_type == AcademicSessionType.PRACTICAL:
            pr_h = it.practical_hours if it.practical_hours > 0 else h
            f_entry["practical_hours"] += pr_h
            f_entry["total_workload"] += pr_h
            f_entry["schedulable_contact_hours"] += pr_h
        elif s_type == AcademicSessionType.TUTORIAL:
            tut_h = it.tutorial_hours if it.tutorial_hours > 0 else h
            f_entry["tutorial_hours"] += tut_h
            f_entry["total_workload"] += tut_h
            f_entry["schedulable_contact_hours"] += tut_h
        else: # THEORY, PROFESSIONAL_ELECTIVE, OPEN_ELECTIVE
            th_h = it.theory_hours if it.theory_hours > 0 else h
            f_entry["theory_hours"] += th_h
            f_entry["total_workload"] += th_h
            f_entry["schedulable_contact_hours"] += th_h
            
    # Reconcile against sheet stated total
    for f_code, f_entry in fac_map.items():
        if f_entry["sheet_stated_load"] > 0:
            f_entry["reconciled"] = (f_entry["total_workload"] == f_entry["sheet_stated_load"])
            f_entry["discrepancy"] = f_entry["total_workload"] - f_entry["sheet_stated_load"]
        else:
            f_entry["reconciled"] = True
            f_entry["discrepancy"] = 0
            
    return fac_map

def compute_faculty_workload(
    db: Session,
    project_id: int,
    faculty_id: int
) -> Optional[Dict[str, Any]]:
    """Fetches workload metrics for an individual faculty member within a project."""
    all_loads = compute_all_faculty_workloads(db, project_id)
    for f_code, d in all_loads.items():
        if d.get("faculty_id") == faculty_id:
            return d
    return None
