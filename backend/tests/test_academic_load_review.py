import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from app.core.database import SessionLocal
from app.models.timetable import TimetableProject
from app.models.academic_review import (
    AcademicRequirementItem, AcademicRequirementAuditLog, AcademicRequirementSnapshot,
    RequirementStatus, AcademicSessionType
)
from app.models.faculty import Faculty
from app.models.infrastructure import Room
from app.models.curriculum import ComponentType
from app.validator.pregen_academic_validator import PreGenerationAcademicValidator
from app.api.v1.academic_review import (
    get_academic_review, update_requirement_item, RequirementItemUpdate,
    create_custom_requirement_item, RequirementItemCreate,
    split_requirement_batches, SplitBatchesRequest,
    toggle_item_active, reset_item_to_original, approve_and_snapshot, ApproveSnapshotRequest,
    delete_requirement_item, auto_fix_academic_hours
)
from app.solver.cpsat_scheduler import CPSATScheduler

@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()

def test_1_subject_faculty_mapping_corrected_and_original_preserved(db):
    """
    Scenario 1 & 14:
    User corrects an incorrect faculty assignment on a subject.
    System records audit log and preserves original extraction data.
    """
    proj = db.query(TimetableProject).filter_by(id=1).first()
    assert proj is not None

    # Retrieve or create a test item
    item = db.query(AcademicRequirementItem).filter_by(project_id=proj.id).first()
    if not item:
        get_academic_review(project_id=proj.id, db=db)
        item = db.query(AcademicRequirementItem).filter_by(project_id=proj.id).first()

    orig_faculty_id = item.faculty_id
    orig_data = dict(item.original_data or {})

    # Assign to another faculty
    other_fac = db.query(Faculty).filter(Faculty.id != orig_faculty_id).first()
    assert other_fac is not None

    update_res = update_requirement_item(
        project_id=proj.id,
        item_id=item.id,
        payload=RequirementItemUpdate(faculty_id=other_fac.id),
        db=db
    )
    assert update_res["status"] == "SUCCESS"
    assert update_res["item"]["faculty_name"] == other_fac.full_name

    # Verify audit log was recorded
    audit = (
        db.query(AcademicRequirementAuditLog)
        .filter_by(project_id=proj.id, requirement_item_id=item.id, field_name="faculty_id")
        .order_by(AcademicRequirementAuditLog.id.desc())
        .first()
    )
    assert audit is not None
    assert audit.original_value == str(orig_faculty_id)
    assert audit.corrected_value == str(other_fac.id)

    # Verify original extraction data was NOT overwritten
    db.refresh(item)
    assert item.original_data["faculty_id"] == orig_data.get("faculty_id")

def test_2_class_and_batch_mapping_corrected(db):
    """
    Scenario 2, 3, 6:
    User corrects class mapping (e.g. SY to TY), batch mapping, and weekly hours.
    Workload recalculates automatically.
    """
    proj = db.query(TimetableProject).filter_by(id=1).first()
    item = db.query(AcademicRequirementItem).filter_by(project_id=proj.id).first()

    update_res = update_requirement_item(
        project_id=proj.id,
        item_id=item.id,
        payload=RequirementItemUpdate(
            class_code="TY",
            batch_code="B1",
            theory_hours=3,
            practical_hours=0,
            tutorial_hours=1
        ),
        db=db
    )
    assert update_res["status"] == "SUCCESS"
    assert update_res["item"]["class_code"] == "TY"
    assert update_res["item"]["batch_code"] == "B1"
    assert update_res["item"]["total_hours"] == 4 # 3 theory + 1 tutorial

def test_3_theory_to_practical_and_practical_to_theory(db):
    """
    Scenario 4 & 5:
    Converting a theory session to practical and practical to theory.
    """
    proj = db.query(TimetableProject).filter_by(id=1).first()
    item = db.query(AcademicRequirementItem).filter_by(project_id=proj.id).first()

    # Convert to Practical
    update_res1 = update_requirement_item(
        project_id=proj.id,
        item_id=item.id,
        payload=RequirementItemUpdate(
            session_type="PRACTICAL",
            practical_hours=2,
            theory_hours=0
        ),
        db=db
    )
    assert update_res1["status"] == "SUCCESS"
    db.refresh(item)
    assert item.session_type == AcademicSessionType.PRACTICAL
    assert item.practical_hours == 2
    assert item.theory_hours == 0

    # Convert back to Theory
    update_res2 = update_requirement_item(
        project_id=proj.id,
        item_id=item.id,
        payload=RequirementItemUpdate(
            session_type="THEORY",
            practical_hours=0,
            theory_hours=3
        ),
        db=db
    )
    assert update_res2["status"] == "SUCCESS"
    db.refresh(item)
    assert item.session_type == AcademicSessionType.THEORY
    assert item.theory_hours == 3

def test_4_iip_ure_optional_and_inactive_handling(db):
    """
    Scenario 7, 8, 9, 16:
    IIP / URE items default to REVIEW_REQUIRED or OPTIONAL.
    Deactivating them excludes them from the generation schedule without deleting records.
    """
    proj = db.query(TimetableProject).filter_by(id=1).first()

    # Create a test IIP requirement item
    item_res = create_custom_requirement_item(
        project_id=proj.id,
        payload=RequirementItemCreate(
            course_code="IP4024",
            course_name="Industry Internship Project (IIP)",
            class_code="TY",
            batch_code="ALL",
            session_type="IIP",
            theory_hours=0,
            practical_hours=0,
            tutorial_hours=0,
            requirement_status="REVIEW_REQUIRED",
            is_active=False
        ),
        db=db
    )
    iip_item_id = item_res["item_id"]
    iip_item = db.query(AcademicRequirementItem).filter_by(id=iip_item_id).first()
    assert iip_item is not None
    assert iip_item.requirement_status == RequirementStatus.REVIEW_REQUIRED
    assert iip_item.is_active is False

    # Deactivating toggles state
    deact_res = toggle_item_active(project_id=proj.id, item_id=iip_item_id, db=db)
    assert deact_res["status"] == "SUCCESS"

    # Toggle back to inactive
    toggle_item_active(project_id=proj.id, item_id=iip_item_id, db=db)
    db.refresh(iip_item)
    assert iip_item.is_active is False
    assert iip_item.requirement_status == RequirementStatus.INACTIVE

def test_5_custom_batch_and_split_practical(db):
    """
    Scenario 10 & 11:
    User splits a practical into custom batches (e.g. T1, T2, T3).
    """
    proj = db.query(TimetableProject).filter_by(id=1).first()

    # Create a practical item
    fac = db.query(Faculty).first()
    parent_res = create_custom_requirement_item(
        project_id=proj.id,
        payload=RequirementItemCreate(
            course_code="TEST-LAB",
            course_name="Advanced Computing Lab",
            class_code="SY",
            batch_code="ALL",
            faculty_id=fac.id,
            session_type="PRACTICAL",
            practical_hours=6,
            student_strength=60
        ),
        db=db
    )
    parent_id = parent_res["item_id"]

    # Split across T1, T2, T3
    split_res = split_requirement_batches(
        project_id=proj.id,
        item_id=parent_id,
        payload=SplitBatchesRequest(
            batches=["T1", "T2", "T3"],
            hours_per_batch=2
        ),
        db=db
    )
    assert split_res["status"] == "SUCCESS"
    assert len(split_res["new_item_ids"]) == 3

    # Parent is deactivated (archived)
    parent = db.query(AcademicRequirementItem).filter_by(id=parent_id).first()
    assert parent.is_active is False
    assert parent.requirement_status == RequirementStatus.INACTIVE

    # Sub-items are active with batch codes T1, T2, T3
    sub_items = db.query(AcademicRequirementItem).filter(AcademicRequirementItem.id.in_(split_res["new_item_ids"])).all()
    batches = [si.batch_code for si in sub_items]
    assert set(batches) == {"T1", "T2", "T3"}
    for si in sub_items:
        assert si.practical_hours == 2
        assert si.is_active is True

def test_6_faculty_workload_recalculation(db):
    """
    Scenario 13:
    When faculty or hours change, faculty total hours recalculate cleanly.
    """
    proj = db.query(TimetableProject).filter_by(id=1).first()
    fac = db.query(Faculty).first()

    rev_before = get_academic_review(project_id=proj.id, db=db)
    fac_entry = next((f for f in rev_before["faculty_summary"] if f["faculty_id"] == fac.id), None)
    initial_hours = fac_entry["total_hours"] if fac_entry else 0

    # Add a 3-hour course assigned to this faculty
    c_res = create_custom_requirement_item(
        project_id=proj.id,
        payload=RequirementItemCreate(
            course_code="NEW-TH",
            course_name="New Theory Course",
            class_code="TY",
            batch_code="ALL",
            faculty_id=fac.id,
            session_type="THEORY",
            theory_hours=3
        ),
        db=db
    )

    rev_after = get_academic_review(project_id=proj.id, db=db)
    fac_after = next((f for f in rev_after["faculty_summary"] if f["faculty_id"] == fac.id), None)
    assert fac_after is not None
    assert fac_after["total_hours"] == initial_hours + 3

def test_7_pregeneration_validation_engine(db):
    """
    Phase 7:
    Validation engine surfaces ERRORs, WARNINGs, and INFORMATION without silent changes.
    """
    proj = db.query(TimetableProject).filter_by(id=1).first()

    # Create an invalid item with 0 weekly hours and missing subject code
    invalid_res = create_custom_requirement_item(
        project_id=proj.id,
        payload=RequirementItemCreate(
            course_code="",
            course_name="",
            class_code="TY",
            batch_code="ALL",
            theory_hours=0,
            practical_hours=0
        ),
        db=db
    )
    inv_id = invalid_res["item_id"]

    validator = PreGenerationAcademicValidator(db=db, project_id=proj.id)
    report = validator.validate()

    assert report["is_valid_for_generation"] is False
    assert report["error_count"] >= 1
    err_titles = [iss["title"] for iss in report["issues"] if iss["severity"] == "ERROR"]
    assert any("Missing Subject" in t or "Zero Weekly Hours" in t for t in err_titles)

    # Deactivate the invalid item and verify validation clears
    toggle_item_active(project_id=proj.id, item_id=inv_id, db=db)
    clean_report = validator.validate()
    # No blocking errors from our test item
    test_errs = [iss for iss in clean_report["issues"] if iss["severity"] == "ERROR" and iss.get("item_id") == inv_id]
    assert len(test_errs) == 0

def test_8_versioned_snapshot_and_solver_integration(db):
    """
    Scenario 15, 17, 18:
    Approve academic load creates versioned snapshot.
    CP-SAT solver consumes approved requirements and produces optimal schedule.
    """
    proj = db.query(TimetableProject).filter_by(id=1).first()

    # Re-initialize clean review items for testing solver integration
    from app.api.v1.academic_review import _init_review_items_from_db
    db.query(AcademicRequirementItem).filter_by(project_id=proj.id).delete()
    db.query(AcademicRequirementSnapshot).filter_by(project_id=proj.id).delete()
    db.commit()
    _init_review_items_from_db(db, proj)

    # Approve and create snapshot
    appr_res = approve_and_snapshot(
        project_id=proj.id,
        payload=ApproveSnapshotRequest(snapshot_tag="Regression Verified Snapshot"),
        db=db
    )
    assert appr_res["status"] == "SUCCESS"
    snap_ver = appr_res["snapshot"]["version_number"]
    assert snap_ver >= 1

    # Verify snapshot persisted in DB
    snap = db.query(AcademicRequirementSnapshot).filter_by(project_id=proj.id, version_number=snap_ver).first()
    assert snap is not None
    assert snap.is_locked is True
    assert snap.active_requirements_count > 0

    # Execute CP-SAT solver
    scheduler = CPSATScheduler(db=db, academic_year_id=proj.academic_year_id, department_id=proj.department_id)
    solve_res = scheduler.build_and_solve(
        time_limit_seconds=15.0,
        project_id=proj.id,
        selected_classes=["SY", "TY", "BTECH"]
    )
    assert solve_res["solver_status"] in ["OPTIMAL", "FEASIBLE"]
    assert solve_res["sessions_generated"] > 0
    assert solve_res["faculty_conflicts"] == 0
    assert solve_res["room_conflicts"] == 0

def test_9_delete_and_auto_fix_practical_hours(db):
    """
    Verifies user can delete an erroneous requirement item,
    and auto-fix clamps mis-extracted practical hours down to standard 2-hour duration.
    """
    proj = db.query(TimetableProject).filter_by(id=1).first()

    # 1. Create a mis-extracted practical item with 6 hours
    add_res = create_custom_requirement_item(
        project_id=proj.id,
        payload=RequirementItemCreate(
            course_code="TEST-ERR-LAB",
            course_name="Erroneous Lab Extract",
            class_code="TY",
            batch_code="I1",
            session_type="PRACTICAL",
            practical_hours=6,
            student_strength=18
        ),
        db=db
    )
    err_id = add_res["item_id"]
    item = db.query(AcademicRequirementItem).filter_by(id=err_id).first()
    assert item.practical_hours == 6

    # 2. Test auto_fix_academic_hours clamps it to 2h
    fix_res = auto_fix_academic_hours(project_id=proj.id, db=db)
    assert fix_res["status"] == "SUCCESS"
    db.refresh(item)
    assert item.practical_hours == 2
    assert item.total_hours == 2

    # 3. Test delete_requirement_item removes it permanently
    del_res = delete_requirement_item(project_id=proj.id, item_id=err_id, db=db)
    assert del_res["status"] == "SUCCESS"
    deleted_item = db.query(AcademicRequirementItem).filter_by(id=err_id).first()
    assert deleted_item is None

