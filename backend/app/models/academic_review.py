from sqlalchemy import Column, Integer, String, Boolean, ForeignKey, Float, Text, JSON, DateTime, Enum as SQLEnum
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.core.database import Base
from app.models.provenance import VerificationStatus
import enum

class RequirementStatus(str, enum.Enum):
    COMPULSORY = "COMPULSORY"
    OPTIONAL = "OPTIONAL"
    CONDITIONAL = "CONDITIONAL"
    INACTIVE = "INACTIVE"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"

class AcademicSessionType(str, enum.Enum):
    THEORY = "THEORY"
    PRACTICAL = "PRACTICAL"
    TUTORIAL = "TUTORIAL"
    PROJECT = "PROJECT"
    PROFESSIONAL_ELECTIVE = "PROFESSIONAL_ELECTIVE"
    OPEN_ELECTIVE = "OPEN_ELECTIVE"
    IIP = "IIP"
    URE = "URE"
    OTHER = "OTHER"

class AcademicRequirementItem(Base):
    __tablename__ = "academic_requirement_items"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("timetable_projects.id", ondelete="CASCADE"), nullable=False, index=True)
    academic_year_id = Column(Integer, ForeignKey("academic_years.id", ondelete="CASCADE"), nullable=False)
    
    # Subject Identification
    course_code = Column(String(50), nullable=False, index=True)
    course_name = Column(String(150), nullable=False)
    
    # Faculty Mapping
    faculty_id = Column(Integer, ForeignKey("faculty.id", ondelete="SET NULL"), nullable=True)
    faculty_name = Column(String(150), nullable=True)
    faculty_code = Column(String(50), nullable=True)
    
    # Class & Batch Scope
    class_code = Column(String(50), nullable=False, index=True) # 'SY', 'TY', 'BTECH', 'FY', etc.
    batch_code = Column(String(50), nullable=False, default="ALL") # 'ALL', 'B1', 'B2', 'T1', etc.
    student_group_id = Column(Integer, ForeignKey("student_groups.id", ondelete="SET NULL"), nullable=True)
    student_strength = Column(Integer, default=18)
    
    # Session Type & Hours Breakdown
    session_type = Column(SQLEnum(AcademicSessionType), default=AcademicSessionType.THEORY, nullable=False)
    theory_hours = Column(Integer, default=0, nullable=False)
    practical_hours = Column(Integer, default=0, nullable=False)
    tutorial_hours = Column(Integer, default=0, nullable=False)
    total_hours = Column(Integer, default=0, nullable=False)
    
    # Room / Laboratory Requirements
    lab_requirement = Column(String(100), nullable=True) # e.g. 'COMPUTING_LAB', 'ANY_LAB', 'L1'
    compatible_room_id = Column(Integer, ForeignKey("rooms.id", ondelete="SET NULL"), nullable=True)
    
    # Operational Status & Provenance
    requirement_status = Column(SQLEnum(RequirementStatus), default=RequirementStatus.COMPULSORY, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    extraction_confidence = Column(String(50), default="HIGH") # 'HIGH', 'MEDIUM', 'REVIEW_REQUIRED', 'MANUAL'
    is_approved = Column(Boolean, default=False, nullable=False)
    
    # Links to original extracted entities (preserves original extraction permanently)
    source_offering_id = Column(Integer, nullable=True)
    source_component_id = Column(Integer, nullable=True)
    source_allocation_id = Column(Integer, nullable=True)
    source_requirement_id = Column(Integer, nullable=True)
    
    # Original values for one-click reset
    original_data = Column(JSON, nullable=True)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    project = relationship("TimetableProject")
    academic_year = relationship("AcademicYear")
    faculty = relationship("Faculty")
    student_group = relationship("StudentGroup")
    compatible_room = relationship("Room")

class AcademicRequirementAuditLog(Base):
    __tablename__ = "academic_requirement_audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("timetable_projects.id", ondelete="CASCADE"), nullable=False, index=True)
    requirement_item_id = Column(Integer, ForeignKey("academic_requirement_items.id", ondelete="SET NULL"), nullable=True)
    action = Column(String(50), nullable=False) # 'CREATE', 'UPDATE', 'SPLIT', 'MERGE', 'DEACTIVATE', 'ACTIVATE', 'RESET', 'CONFIRM_ALL'
    field_name = Column(String(100), nullable=True)
    original_value = Column(Text, nullable=True)
    corrected_value = Column(Text, nullable=True)
    details = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    project = relationship("TimetableProject")
    requirement_item = relationship("AcademicRequirementItem")

class AcademicRequirementSnapshot(Base):
    __tablename__ = "academic_requirement_snapshots"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("timetable_projects.id", ondelete="CASCADE"), nullable=False, index=True)
    academic_year_id = Column(Integer, ForeignKey("academic_years.id", ondelete="SET NULL"), nullable=True)
    version_number = Column(Integer, default=1, nullable=False)
    snapshot_tag = Column(String(150), default="Approved Academic Requirements", nullable=False)
    total_requirements = Column(Integer, default=0, nullable=False)
    active_requirements_count = Column(Integer, default=0, nullable=False)
    total_teaching_hours = Column(Integer, default=0, nullable=False)
    total_practical_hours = Column(Integer, default=0, nullable=False)
    requirements_data = Column(JSON, nullable=False) # Full JSON snapshot of approved requirements
    validation_summary = Column(JSON, nullable=True) # Pre-generation validation result summary
    is_locked = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    project = relationship("TimetableProject")
    academic_year = relationship("AcademicYear")

