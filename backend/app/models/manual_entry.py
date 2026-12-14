from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, JSON
from sqlalchemy.sql import func
from app.core.database import Base

class ManualTimetableDraft(Base):
    """
    Stores draft and in-progress manual timetable data entries across all 6 sections:
    1. Department & Academic Year Configuration
    2. Classes & Divisions
    3. Subjects & Syllabus Hours
    4. Faculty Mapping & Workload
    5. Infrastructure & Rooms
    6. Fixed & Locked Slots
    """
    __tablename__ = "manual_timetable_drafts"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("timetable_projects.id"), nullable=True)
    status = Column(String(32), default="DRAFT")  # DRAFT, VALIDATED, COMMITTED

    # Section A: Department Configuration
    institution_name = Column(String(255), default="Rajarambapu Institute of Technology")
    department_name = Column(String(255), default="Department of Information Technology")
    department_code = Column(String(32), default="IT")
    hod_name = Column(String(255), default="Head of Department")
    academic_year_label = Column(String(32), default="2026-27")
    semester = Column(String(32), default="SEM-II")
    working_days = Column(JSON, default=lambda: ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"])
    daily_periods = Column(JSON, default=lambda: [
        {"period": 1, "start": "10:00", "end": "11:00"},
        {"period": 2, "start": "11:00", "end": "12:00"},
        {"period": "LUNCH", "start": "12:00", "end": "12:45", "is_break": True},
        {"period": 3, "start": "12:45", "end": "13:45"},
        {"period": 4, "start": "13:45", "end": "14:45"},
        {"period": "RECESS", "start": "14:45", "end": "15:00", "is_break": True},
        {"period": 5, "start": "15:00", "end": "16:00"},
        {"period": 6, "start": "16:00", "end": "17:00"}
    ])

    # Section B: Classes & Divisions
    classes_config = Column(JSON, default=list)

    # Section C: Subjects & Syllabus Hours
    subjects_config = Column(JSON, default=list)

    # Section D: Faculty & Workload Mappings
    faculty_config = Column(JSON, default=list)

    # Section E: Infrastructure & Rooms
    infrastructure_config = Column(JSON, default=list)

    # Section F: Locked & Central Slots
    locked_slots_config = Column(JSON, default=list)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
