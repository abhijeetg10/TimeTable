import os
import shutil
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.models import AcademicYear, CourseOffering, Faculty, CentralSlot, VerificationFlag, TimetableProject, Room
from app.parser.excel_loader import run_normalization_pipeline
from app.parser.pdf_loader import run_pdf_normalization_pipeline

router = APIRouter(prefix="/ingestion", tags=["Load Sheet Ingestion & Academic Years"])

def get_upload_dir() -> str:
    d = str(settings.UPLOAD_DIR)
    os.makedirs(d, exist_ok=True)
    return d

UPLOAD_DIR = get_upload_dir()

@router.post("/upload-load-sheet")
async def upload_load_sheet(
    file: UploadFile = File(...),
    year_label: str = Form("2026-27"),
    semester: str = Form("SEM-II"),
    project_id: Optional[int] = Form(None),
    append_mode: bool = Form(False),
    db: Session = Depends(get_db)
):
    """
    Upload an official academic load sheet document (.xlsx, .xlsm, or .pdf) for any semester.
    Executes full normalization, logs cell-by-cell provenance, populates academic entities,
    and surfaces discrepancies for administrative verification before scheduling.
    """
    fn_lower = file.filename.lower()
    if not (fn_lower.endswith((".xlsx", ".xlsm", ".pdf", ".png", ".jpg", ".jpeg", ".webp"))):
        raise HTTPException(
            status_code=400,
            detail="Supported load sheet formats: .xlsx, .xlsm, .pdf (including scanned PDFs), and images (.png, .jpg, .jpeg, .webp)."
        )

    sanitized_filename = f"{year_label.replace('/', '_')}_{semester}_{file.filename}"
    file_path = os.path.join(get_upload_dir(), sanitized_filename)

    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    d_code = "IT"
    if project_id:
        p_tmp = db.query(TimetableProject).filter_by(id=project_id).first()
        if p_tmp and p_tmp.department:
            d_code = p_tmp.department.dept_code

    def _run_llm_loadsheet_fallback() -> dict:
        from app.parser.llm_loadsheet_extractor import LLMLoadSheetExtractor
        from app.models import Department
        dept_obj = db.query(Department).filter_by(dept_code=d_code).first()
        if not dept_obj:
            dept_obj = Department(dept_code=d_code, dept_name=f"Department of {d_code}", hod_name="Head of Department")
            db.add(dept_obj)
            db.flush()
        ay_obj = db.query(AcademicYear).filter_by(year_label=year_label, semester=semester).first()
        if not ay_obj:
            db.query(AcademicYear).update({"is_active": False})
            ay_obj = AcademicYear(year_label=year_label, semester=semester, is_active=True)
            db.add(ay_obj)
            db.flush()
        extractor = LLMLoadSheetExtractor(db, file_path)
        llm_data = extractor.extract_with_llm()
        if llm_data:
            counts = extractor.apply_full_llm_extractions(ay_obj, dept_obj, llm_data, project_id=project_id)
            return {"status": "SUCCESS", "engine": "GEMINI_LLM_UNIVERSAL", "teaching_allocations_extracted": counts.get("allocations", 0), "counts": counts}
        return {"status": "NO_LLM_DATA", "teaching_allocations_extracted": 0}

    try:
        if fn_lower.endswith(".pdf"):
            pipeline_result = run_pdf_normalization_pipeline(
                db=db,
                pdf_path=file_path,
                year_label=year_label,
                semester=semester,
                dept_code=d_code,
                project_id=project_id,
                append_mode=append_mode
            )
        elif fn_lower.endswith((".png", ".jpg", ".jpeg", ".webp")):
            pipeline_result = _run_llm_loadsheet_fallback()
        else:
            pipeline_result = run_normalization_pipeline(
                db=db,
                excel_path=file_path,
                year_label=year_label,
                semester=semester,
                dept_code=d_code,
                project_id=project_id,
                append_mode=append_mode
            )
            # Universal LLM fallback for unseen/foreign Excel table formats
            if pipeline_result.get("teaching_allocations_extracted", 0) == 0:
                llm_fb = _run_llm_loadsheet_fallback()
                if llm_fb.get("teaching_allocations_extracted", 0) > 0:
                    pipeline_result = llm_fb
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Error executing normalization pipeline on {file.filename}: {str(e)}"
        )

    # Also read sheet notes, footnotes, FY faculty fixed slots & constraints with Gemini LLM
    llm_analysis = None
    if not fn_lower.endswith(".pdf"):
        try:
            from app.parser.llm_document_analyzer import analyze_document_with_llm
            llm_analysis = analyze_document_with_llm(
                db=db,
                file_path=file_path,
                doc_type="load_sheet",
                dept_code=d_code,
                project_id=project_id
            )
        except Exception as llm_exc:
            llm_analysis = {"status": "ERROR", "reason": str(llm_exc)}

    ay = db.query(AcademicYear).filter_by(year_label=year_label, semester=semester).first()
    ay_id = ay.id if ay else None

    # If project_id is given, update project with document reference and academic year
    if project_id:
        proj = db.query(TimetableProject).filter_by(id=project_id).first()
        if proj:
            uploaded = dict(proj.uploaded_documents or {})
            doc_entry = {
                "filename": file.filename,
                "saved_path": file_path,
                "uploaded_at": str(os.path.getmtime(file_path))
            }
            uploaded["load_sheet"] = doc_entry
            if append_mode:
                existing_ls = list(uploaded.get("load_sheet_files") or [])
                existing_ls.append(doc_entry)
                uploaded["load_sheet_files"] = existing_ls
            else:
                uploaded["load_sheet_files"] = [doc_entry]
            proj.uploaded_documents = uploaded
            if ay_id:
                proj.academic_year_id = ay_id
                proj.semester = semester
            db.commit()

            # Initialize academic review items for this project (clearing unapproved drafts only on initial upload)
            if not append_mode:
                from app.models.academic_review import AcademicRequirementItem
                from app.api.v1.academic_review import _init_review_items_from_db
                db.query(AcademicRequirementItem).filter_by(project_id=project_id, is_approved=False).delete()
                db.commit()
                _init_review_items_from_db(db, proj)

    # Count extracted statistics for this project / academic year
    if project_id:
        courses_count = db.query(CourseOffering).filter_by(project_id=project_id).count()
    else:
        courses_count = db.query(CourseOffering).filter_by(academic_year_id=ay_id).count() if ay_id else 0
    slots_count = db.query(CentralSlot).filter_by(academic_year_id=ay_id).count() if ay_id else 0
    flags_count = db.query(VerificationFlag).filter_by(verification_status="NEEDS_CONFIRMATION").count()

    return {
        "status": "SUCCESS",
        "message": f"Workbook '{file.filename}' successfully ingested for {year_label} {semester}.",
        "academic_year_id": ay_id,
        "project_id": project_id,
        "year_label": year_label,
        "semester": semester,
        "saved_path": file_path,
        "statistics": {
            "offerings_extracted": courses_count,
            "central_slots_extracted": slots_count,
            "pending_verification_flags": flags_count
        },
        "llm_analysis": llm_analysis,
        "next_steps": [
            "1. Review extracted courses, faculty, and central slots.",
            "2. Resolve any pending flags in the Verification Inbox.",
            "3. Select classes and configure constraints for solver execution."
        ]
    }

@router.post("/upload-central-slots")
async def upload_central_slots(
    file: UploadFile = File(...),
    project_id: Optional[int] = Form(None),
    academic_year_id: Optional[int] = Form(None),
    db: Session = Depends(get_db)
):
    """
    Upload Document C (Central / Fixed Slots List) in .xlsx, .csv, or .pdf format.
    Extracts slots, day of week, start/end times, cohort, and room reservations.
    dept_code is derived dynamically from the active project's department — zero hardcoding.
    """
    sanitized_filename = f"central_slots_{file.filename}"
    file_path = os.path.join(get_upload_dir(), sanitized_filename)

    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    ay_id = academic_year_id
    dept_code = None  # Will be resolved dynamically from project
    if project_id:
        proj = db.query(TimetableProject).filter_by(id=project_id).first()
        if proj:
            if not ay_id:
                ay_id = proj.academic_year_id
            # Derive dept_code from project's department (fully dynamic)
            if proj.department_id:
                from app.models import Department
                dept = db.query(Department).filter_by(id=proj.department_id).first()
                if dept:
                    dept_code = dept.dept_code

    if not ay_id:
        ay = db.query(AcademicYear).first()
        ay_id = ay.id if ay else None

    # If no dept_code from project, derive from department in the academic year's data
    if not dept_code and ay_id:
        from app.models import Faculty, Department
        fac = db.query(Faculty).first()
        if fac and fac.department_id:
            dept = db.query(Department).filter_by(id=fac.department_id).first()
            if dept:
                dept_code = dept.dept_code

    # Final fallback: use first dept in DB (never hardcode a specific string)
    if not dept_code:
        from app.models import Department
        dept = db.query(Department).first()
        dept_code = dept.dept_code if dept else "COMMON"

    from app.parser.central_slots_loader import parse_central_slots_document
    slots_created = []
    if ay_id:
        slots_created = parse_central_slots_document(db, file_path, ay_id, dept_code=dept_code)

    # Also read any FY department-faculty fixed slots or special notes with Gemini LLM
    llm_analysis = None
    try:
        from app.parser.llm_document_analyzer import analyze_document_with_llm
        llm_analysis = analyze_document_with_llm(
            db=db,
            file_path=file_path,
            doc_type="central_slots",
            dept_code=dept_code,
            project_id=project_id
        )
    except Exception as llm_exc:
        llm_analysis = {"status": "ERROR", "reason": str(llm_exc)}

    if project_id:
        proj = db.query(TimetableProject).filter_by(id=project_id).first()
        if proj:
            uploaded = dict(proj.uploaded_documents or {})
            cs_entry = {
                "filename": file.filename,
                "saved_path": file_path,
                "size_bytes": os.path.getsize(file_path),
                "slots_extracted": len(slots_created)
            }
            uploaded["central_slots"] = cs_entry
            cs_list = list(uploaded.get("central_slots_files") or [])
            cs_list.append(cs_entry)
            uploaded["central_slots_files"] = cs_list
            proj.uploaded_documents = uploaded
            db.commit()

    total_slots = db.query(CentralSlot).filter_by(academic_year_id=ay_id).count() if ay_id else 0

    return {
        "status": "SUCCESS",
        "message": f"Successfully extracted {len(slots_created)} central slots from '{file.filename}'.",
        "dept_code_used": dept_code,
        "total_central_slots": total_slots,
        "extracted_slots": slots_created,
        "llm_analysis": llm_analysis
    }

def parse_and_sync_rooms(file_path: str, db: Session) -> List[dict]:
    """
    Dynamically extracts classrooms and laboratories from an uploaded file (PDF, Excel, or CSV)
    and syncs them to the database so that ONLY user-provided rooms are used for scheduling.
    """
    ext = os.path.splitext(file_path)[1].lower()
    extracted_rooms = []

    if ext == ".pdf":
        import pypdf, re
        try:
            reader = pypdf.PdfReader(file_path)
            full_text = "\n".join([p.extract_text() or "" for p in reader.pages])
            for line in full_text.splitlines():
                line = line.strip()
                if not line or line.lower() == "classroom" or re.search(r"\b(am|pm|slot|common|schedule)\b", line, re.IGNORECASE):
                    continue
                cap_match = re.search(r"capacity\s*[:\-–]?\s*(\d+)", line, re.IGNORECASE)
                capacity = int(cap_match.group(1)) if cap_match else 75
                is_lab = any(k in line.lower() for k in ["lab", "laboratory", "computer lab", "l1", "l2", "l3", "l4", "l5", "l6", "il"])
                room_type = "LABORATORY" if is_lab else "CLASSROOM"

                code_match = re.match(r"^(CR\s*[-_]?\s*\d+|IL\s*[-_]?\s*\d+|LAB\s*[-_]?\s*\d+|LH\s*[-_]?\s*\d+|L\d+|[A-Z]{1,4}[-_]?\d{1,4})", line, re.IGNORECASE)
                if code_match:
                    raw_code = code_match.group(1).upper().replace(" ", "")
                    if raw_code.isdigit():
                        continue
                    if raw_code.startswith("CR") and not raw_code.startswith("CR-") and raw_code[2:].isdigit():
                        clean_code = "CR-" + raw_code[2:]
                    elif raw_code.startswith("IL-"):
                        clean_code = "IL" + raw_code[3:]
                    else:
                        clean_code = raw_code

                    name = line.split("(")[0].strip(" -–:")
                    extracted_rooms.append({
                        "room_code": clean_code,
                        "room_name": name or clean_code,
                        "room_type": room_type,
                        "seating_capacity": capacity
                    })
        except Exception as e:
            print("Error parsing rooms PDF:", e)

    elif ext in [".xlsx", ".xlsm", ".xls", ".csv"]:
        import openpyxl, re
        try:
            wb = openpyxl.load_workbook(file_path, data_only=True)
            ws = wb.active
            for row in ws.iter_rows(values_only=True):
                if not row or not any(row):
                    continue
                row_str = " ".join([str(c) for c in row if c is not None])
                if re.search(r"\b(am|pm|slot|schedule)\b", row_str, re.IGNORECASE):
                    continue
                code_match = re.search(r"\b(CR\s*[-_]?\s*\d+|IL\s*[-_]?\s*\d+|LAB\s*[-_]?\s*\d+|LH\s*[-_]?\s*\d+|L\d+|[A-Z]{1,4}[-_]?\d{1,4})\b", row_str, re.IGNORECASE)
                if code_match:
                    raw_code = code_match.group(1).upper().replace(" ", "")
                    if raw_code.isdigit():
                        continue
                    if raw_code.startswith("CR") and not raw_code.startswith("CR-") and raw_code[2:].isdigit():
                        clean_code = "CR-" + raw_code[2:]
                    elif raw_code.startswith("IL-"):
                        clean_code = "IL" + raw_code[3:]
                    else:
                        clean_code = raw_code

                    cap_match = re.search(r"\b(\d{2,3})\b", row_str)
                    capacity = int(cap_match.group(1)) if cap_match else 75
                    is_lab = any(k in row_str.lower() for k in ["lab", "laboratory", "il", "practical"])
                    extracted_rooms.append({
                        "room_code": clean_code,
                        "room_name": f"{'Laboratory' if is_lab else 'Classroom'} {clean_code}",
                        "room_type": "LABORATORY" if is_lab else "CLASSROOM",
                        "seating_capacity": capacity
                    })
        except Exception as e:
            print("Error parsing rooms Excel:", e)

    if extracted_rooms:
        existing = {r.room_code: r for r in db.query(Room).all()}
        uploaded_codes = set(r["room_code"] for r in extracted_rooms)

        # Remove unuploaded rooms (preserve system-reserved rooms like CENTRAL)
        for code, r_obj in existing.items():
            if code not in uploaded_codes and code not in ["CENTRAL", "CAMPUS"]:
                try:
                    db.delete(r_obj)
                except Exception:
                    pass
        db.commit()

        # Insert or update uploaded rooms
        for r_info in extracted_rooms:
            r_obj = db.query(Room).filter_by(room_code=r_info["room_code"]).first()
            if r_obj:
                r_obj.room_name = r_info["room_name"]
                r_obj.room_type = r_info["room_type"]
                r_obj.seating_capacity = r_info["seating_capacity"]
            else:
                db.add(Room(
                    room_code=r_info["room_code"],
                    room_name=r_info["room_name"],
                    room_type=r_info["room_type"],
                    seating_capacity=r_info["seating_capacity"],
                    is_department_exclusive=True
                ))
        db.commit()

    return extracted_rooms

@router.post("/upload-auxiliary-document")
async def upload_auxiliary_document(
    file: UploadFile = File(...),
    doc_type: str = Form(..., description="rooms, central_slots, constraints, other"),
    doc_label: Optional[str] = Form(None),
    project_id: Optional[int] = Form(None),
    db: Session = Depends(get_db)
):
    """Uploads auxiliary or other supporting documents (Classrooms/Labs, Central Slots, Constraints, or Other) for a project."""
    clean_type = (doc_type or "other").strip().lower()
    sanitized_filename = f"aux_{clean_type}_{file.filename}"
    file_path = os.path.join(get_upload_dir(), sanitized_filename)

    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    rooms_synced = []
    sync_result = {}
    if clean_type == "rooms":
        from app.parser.room_parser import parse_rooms_from_file, sync_extracted_rooms_to_db
        try:
            extracted = parse_rooms_from_file(file_path)
            sync_result = sync_extracted_rooms_to_db(db, extracted, purge_unlisted=False)
            rooms_synced = sync_result.get("rooms", [])
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Error parsing and synchronizing rooms document: {str(e)}")

    # Read EVERY auxiliary/supporting document (rooms notes, constraints, FY schedules, calendars, other) with Gemini LLM
    llm_analysis = None
    try:
        from app.parser.llm_document_analyzer import analyze_document_with_llm
        d_code = "IT"
        if project_id:
            p_tmp = db.query(TimetableProject).filter_by(id=project_id).first()
            if p_tmp and p_tmp.department:
                d_code = p_tmp.department.dept_code
        llm_analysis = analyze_document_with_llm(
            db=db,
            file_path=file_path,
            doc_type=clean_type,
            dept_code=d_code,
            project_id=project_id,
            doc_label=doc_label
        )
    except Exception as llm_exc:
        llm_analysis = {"status": "ERROR", "reason": str(llm_exc)}

    if project_id:
        proj = db.query(TimetableProject).filter_by(id=project_id).first()
        if proj:
            uploaded = dict(proj.uploaded_documents or {})
            doc_entry = {
                "filename": file.filename,
                "label": doc_label or clean_type,
                "saved_path": file_path,
                "size_bytes": os.path.getsize(file_path),
                "items_extracted": len(rooms_synced) if clean_type == "rooms" else None,
                "llm_summary": (llm_analysis or {}).get("summary"),
                "llm_counts": (llm_analysis or {}).get("counts")
            }
            uploaded[clean_type] = doc_entry
            files_key = f"{clean_type}_files"
            existing_list = list(uploaded.get(files_key) or [])
            existing_list.append(doc_entry)
            uploaded[files_key] = existing_list
            proj.uploaded_documents = uploaded
            db.commit()

    return {
        "status": "SUCCESS",
        "message": f"Document '{file.filename}' processed. Extracted {len(rooms_synced)} user rooms." if clean_type == "rooms" else f"Document '{file.filename}' analyzed and registered under '{doc_label or clean_type}'.",
        "doc_type": clean_type,
        "doc_label": doc_label,
        "project_id": project_id,
        "saved_path": file_path,
        "extracted_rooms": rooms_synced,
        "llm_analysis": llm_analysis
    }

@router.get("/academic-years")
def list_academic_years(db: Session = Depends(get_db)):
    """Lists all configured academic years and semesters with their course counts and active status."""
    years = db.query(AcademicYear).order_by(AcademicYear.id.desc()).all()
    out = []
    for ay in years:
        off_count = db.query(CourseOffering).filter_by(academic_year_id=ay.id).count()
        cs_count = db.query(CentralSlot).filter_by(academic_year_id=ay.id).count()
        out.append({
            "id": ay.id,
            "year_label": ay.year_label,
            "semester": ay.semester,
            "is_active": ay.is_active,
            "offerings_count": off_count,
            "central_slots_count": cs_count
        })
    return out

@router.post("/set-active-year/{year_id}")
def set_active_year(year_id: int, db: Session = Depends(get_db)):
    """Sets a specific academic year / semester as the active target for timetable generation."""
    target_ay = db.query(AcademicYear).filter_by(id=year_id).first()
    if not target_ay:
        raise HTTPException(status_code=404, detail=f"AcademicYear {year_id} not found")

    # Deactivate all others
    db.query(AcademicYear).update({"is_active": False})
    target_ay.is_active = True
    db.commit()

    return {
        "status": "SUCCESS",
        "active_academic_year": {
            "id": target_ay.id,
            "year_label": target_ay.year_label,
            "semester": target_ay.semester
        }
    }
