from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import os
from app.core.config import settings
from app.core.database import Base, engine, sync_database_schema
from app.api.v1.verification import router as verification_router
from app.api.v1.faculty import router as faculty_router
from app.api.v1.curriculum import router as curriculum_router
from app.api.v1.projects_central import router as pc_router
from app.api.v1.timetables import router as timetables_router
from app.api.v1.ingestion import router as ingestion_router
from app.api.v1.rooms import router as rooms_router
from app.api.v1.departments import router as departments_router
from app.api.v1.projects_management import router as projects_router
from app.api.v1.ai_assistant import router as ai_router
from app.api.v1.academic_review import router as academic_review_router
from app.api.v1.manual_creation import router as manual_router
from app.api.v1.clarifications import router as clarifications_router

from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.validate_production_secrets()
    sync_database_schema()
    yield

app = FastAPI(
    title="RIT Centralized University Timetable Management System",
    description="Deterministic academic timetable system for multiple departments, Rajarambapu Institute of Technology",
    version="2.0.0",
    lifespan=lifespan
)

# Enable CORS for Next.js frontend, Live Server (port 3000), and all local clients
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"https?://.*",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount static files
static_dir = os.path.join(os.path.dirname(__file__), "static")
if os.path.exists(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

# Include API v1 Routers
app.include_router(projects_router, prefix="/api/v1")
app.include_router(ai_router, prefix="/api/v1")
app.include_router(verification_router, prefix="/api/v1")
app.include_router(faculty_router, prefix="/api/v1")
app.include_router(curriculum_router, prefix="/api/v1")
app.include_router(pc_router, prefix="/api/v1")
app.include_router(timetables_router, prefix="/api/v1")
app.include_router(ingestion_router, prefix="/api/v1")
app.include_router(rooms_router, prefix="/api/v1")
app.include_router(departments_router, prefix="/api/v1")
app.include_router(academic_review_router, prefix="/api/v1")
app.include_router(manual_router, prefix="/api/v1")
app.include_router(clarifications_router, prefix="/api/v1")

@app.get("/")
def health_check():
    return {
        "status": "HEALTHY",
        "system": "RIT IT Department Timetable System",
        "academic_year": "2026-27 SEM-I",
        "database": "CONNECTED",
        "admin_portal": "/admin",
        "manual_studio": "/manual-studio",
        "docs_url": "/docs"
    }

@app.get("/admin", response_class=FileResponse)
def serve_admin_portal():
    admin_path = os.path.join(os.path.dirname(__file__), "static", "admin.html")
    return FileResponse(admin_path, headers={"Cache-Control": "no-cache, no-store, must-revalidate"})

@app.get("/manual-studio", response_class=FileResponse)
def serve_manual_studio():
    studio_path = os.path.join(os.path.dirname(__file__), "static", "manual_creation.html")
    return FileResponse(studio_path, headers={"Cache-Control": "no-cache, no-store, must-revalidate"})

@app.get("/ritlogo.jpg")
def serve_rit_logo():
    logo_path = os.path.join(os.path.dirname(__file__), "static", "ritlogo.jpg")
    if not os.path.exists(logo_path):
        logo_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "ritlogo.jpg")
    return FileResponse(logo_path)

@app.get("/rit_campus.jpg")
def serve_rit_campus():
    campus_path = os.path.join(os.path.dirname(__file__), "static", "rit_campus.jpg")
    if not os.path.exists(campus_path):
        campus_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "rit_campus.jpg")
    return FileResponse(campus_path)

@app.get("/api/v1/system/summary")
def get_system_summary():
    from app.core.database import SessionLocal
    from app.models import Faculty, Course, StudentGroup, VerificationFlag, ProjectGroup, CentralSlot
    
    db = SessionLocal()
    try:
        core_fac = db.query(Faculty).filter_by(faculty_type="CORE").count()
        adjunct_fac = db.query(Faculty).filter(Faculty.faculty_type != "CORE").count()
        courses = db.query(Course).count()
        groups = db.query(StudentGroup).count()
        flags = db.query(VerificationFlag).filter_by(verification_status="NEEDS_CONFIRMATION").count()
        capstone_groups = db.query(ProjectGroup).count()
        central_slots = db.query(CentralSlot).count()

        return {
            "department": "Information Technology, RIT Rajaramnagar",
            "academic_year": "2026-27",
            "semester": "SEM-I",
            "metrics": {
                "core_faculty": core_fac,
                "adjunct_faculty": adjunct_fac,
                "courses_extracted": courses,
                "student_groups": groups,
                "capstone_project_groups": capstone_groups,
                "locked_central_slots": central_slots,
                "pending_verification_flags": flags
            }
        }
    finally:
        db.close()
