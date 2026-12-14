from sqlalchemy import Column, Integer, String, Boolean, Time, ForeignKey, Text, Float, JSON, Enum as SQLEnum, DateTime, UniqueConstraint
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.core.database import Base
import enum

class TimetableLifecycle(str, enum.Enum):
    DRAFT = "DRAFT"
    VALIDATED = "VALIDATED"
    PUBLISHED = "PUBLISHED"
    ARCHIVED = "ARCHIVED"

class ProjectStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    GENERATED = "GENERATED"
    VALIDATED = "VALIDATED"
    PUBLISHED = "PUBLISHED"
    ARCHIVED = "ARCHIVED"

class SolverOutcome(str, enum.Enum):
    OPTIMAL = "OPTIMAL"
    FEASIBLE = "FEASIBLE"
    INFEASIBLE = "INFEASIBLE"
    MODEL_INVALID = "MODEL_INVALID"
    UNKNOWN = "UNKNOWN"

class SessionLockType(str, enum.Enum):
    UNLOCKED = "UNLOCKED"
    MANUALLY_LOCKED = "MANUALLY_LOCKED"
    CENTRAL_LOCKED = "CENTRAL_LOCKED"
    ADMIN_PINNED = "ADMIN_PINNED"

class TimetableProject(Base):
    __tablename__ = "timetable_projects"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(200), nullable=False)
    department_id = Column(Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True)
    academic_year_id = Column(Integer, ForeignKey("academic_years.id", ondelete="SET NULL"), nullable=True)
    semester = Column(String(50), nullable=True) # e.g. 'SEM-I', 'SEM-II'
    status = Column(SQLEnum(ProjectStatus), default=ProjectStatus.DRAFT, nullable=False)
    working_days = Column(JSON, default=lambda: ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"])
    period_structure = Column(JSON, nullable=True)
    selected_classes = Column(JSON, default=lambda: [])
    constraint_config = Column(JSON, default=lambda: {})
    uploaded_documents = Column(JSON, default=lambda: {})
    current_version_id = Column(Integer, ForeignKey("timetable_versions.id", ondelete="SET NULL"), nullable=True)
    is_archived = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    department = relationship("Department")
    academic_year = relationship("AcademicYear")
    current_version = relationship("TimetableVersion", foreign_keys=[current_version_id], post_update=True)
    versions = relationship("TimetableVersion", back_populates="project", foreign_keys="TimetableVersion.project_id", cascade="all, delete-orphan")

class TimetableVersion(Base):
    __tablename__ = "timetable_versions"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("timetable_projects.id", ondelete="CASCADE"), nullable=True)
    academic_year_id = Column(Integer, ForeignKey("academic_years.id", ondelete="CASCADE"), nullable=False)
    version_number = Column(Integer, nullable=False)
    version_tag = Column(String(150), nullable=True) # e.g. 'Baseline 2026-27 Sem-I'
    lifecycle_status = Column(SQLEnum(TimetableLifecycle), default=TimetableLifecycle.DRAFT, nullable=False)
    solver_status = Column(SQLEnum(SolverOutcome), default=SolverOutcome.UNKNOWN, nullable=False)
    solver_execution_seconds = Column(Float, nullable=True)
    soft_objective_metrics = Column(JSON, nullable=True)
    parent_version_id = Column(Integer, ForeignKey("timetable_versions.id", ondelete="SET NULL"), nullable=True)
    is_published = Column(Boolean, default=False)
    published_at = Column(DateTime(timezone=True), nullable=True)
    published_by = Column(String(100), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("academic_year_id", "version_number", name="uq_academic_version"),
    )

    project = relationship("TimetableProject", back_populates="versions", foreign_keys=[project_id])
    academic_year = relationship("AcademicYear")
    sessions = relationship("TimetableSession", back_populates="timetable_version", cascade="all, delete-orphan")
    validation_runs = relationship("ValidationRun", back_populates="timetable_version", cascade="all, delete-orphan")

class TimetableSession(Base):
    __tablename__ = "timetable_sessions"

    id = Column(Integer, primary_key=True, index=True)
    timetable_version_id = Column(Integer, ForeignKey("timetable_versions.id", ondelete="CASCADE"), nullable=False)
    scheduling_requirement_id = Column(Integer, ForeignKey("scheduling_requirements.id", ondelete="SET NULL"), nullable=True)
    central_slot_id = Column(Integer, ForeignKey("central_slots.id", ondelete="SET NULL"), nullable=True)
    day_of_week = Column(String(15), nullable=False)
    start_time = Column(Time, nullable=False)
    end_time = Column(Time, nullable=False)
    duration_minutes = Column(Integer, nullable=False)
    room_id = Column(Integer, ForeignKey("rooms.id", ondelete="RESTRICT"), nullable=False)
    lock_type = Column(SQLEnum(SessionLockType), default=SessionLockType.UNLOCKED, nullable=False)
    is_moved_since_parent = Column(Boolean, default=False)
    previous_state = Column(JSON, nullable=True) # {day, start_time, room_id}
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    timetable_version = relationship("TimetableVersion", back_populates="sessions")
    scheduling_requirement = relationship("SchedulingRequirement")
    central_slot = relationship("CentralSlot")
    room = relationship("Room")
    session_faculty_members = relationship("SessionFaculty", back_populates="timetable_session", cascade="all, delete-orphan")
    session_groups = relationship("SessionStudentGroup", back_populates="timetable_session", cascade="all, delete-orphan")

class SessionFaculty(Base):
    __tablename__ = "session_faculty"

    id = Column(Integer, primary_key=True, index=True)
    timetable_session_id = Column(Integer, ForeignKey("timetable_sessions.id", ondelete="CASCADE"), nullable=False)
    faculty_id = Column(Integer, ForeignKey("faculty.id", ondelete="RESTRICT"), nullable=False)
    is_lead_faculty = Column(Boolean, default=True)

    __table_args__ = (
        UniqueConstraint("timetable_session_id", "faculty_id", name="uq_session_faculty"),
    )

    timetable_session = relationship("TimetableSession", back_populates="session_faculty_members")
    faculty = relationship("Faculty")

class SessionStudentGroup(Base):
    __tablename__ = "session_student_groups"

    id = Column(Integer, primary_key=True, index=True)
    timetable_session_id = Column(Integer, ForeignKey("timetable_sessions.id", ondelete="CASCADE"), nullable=False)
    student_group_id = Column(Integer, ForeignKey("student_groups.id", ondelete="RESTRICT"), nullable=False)

    __table_args__ = (
        UniqueConstraint("timetable_session_id", "student_group_id", name="uq_session_student_group"),
    )

    timetable_session = relationship("TimetableSession", back_populates="session_groups")
    student_group = relationship("StudentGroup")

class ValidationRun(Base):
    __tablename__ = "validation_runs"

    id = Column(Integer, primary_key=True, index=True)
    timetable_version_id = Column(Integer, ForeignKey("timetable_versions.id", ondelete="CASCADE"), nullable=False)
    overall_status = Column(String(20), nullable=False) # 'PASS' or 'FAIL'
    faculty_conflict_count = Column(Integer, default=0)
    student_conflict_count = Column(Integer, default=0)
    room_conflict_count = Column(Integer, default=0)
    central_slot_violation_count = Column(Integer, default=0)
    project_slot_violation_count = Column(Integer, default=0)
    consecutive_block_violation_count = Column(Integer, default=0)
    missing_session_count = Column(Integer, default=0)
    break_overlap_count = Column(Integer, default=0)
    audit_telemetry = Column(JSON, nullable=False)
    executed_at = Column(DateTime(timezone=True), server_default=func.now())

    timetable_version = relationship("TimetableVersion", back_populates="validation_runs")

