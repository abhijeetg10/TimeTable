from sqlalchemy import Column, Integer, String, Boolean, Time, ForeignKey, Text, Enum as SQLEnum, UniqueConstraint
from sqlalchemy.orm import relationship
from app.core.database import Base
from app.models.provenance import VerificationStatus
import enum

class FacultyType(str, enum.Enum):
    CORE = "CORE"
    ADJUNCT = "ADJUNCT"
    VISITING = "VISITING"
    TEACHING_ASSISTANT = "TEACHING_ASSISTANT"

class Department(Base):
    __tablename__ = "departments"

    id = Column(Integer, primary_key=True, index=True)
    dept_code = Column(String(20), unique=True, nullable=False) # 'IT'
    dept_name = Column(String(150), nullable=False)
    hod_name = Column(String(100), nullable=True)

    faculty_members = relationship("Faculty", back_populates="department")

class Faculty(Base):
    __tablename__ = "faculty"

    id = Column(Integer, primary_key=True, index=True)
    department_id = Column(Integer, ForeignKey("departments.id"), nullable=False)
    primary_code = Column(String(20), unique=True, nullable=False, index=True) # e.g. 'FAC1', 'FAC2'
    full_name = Column(String(150), nullable=False)
    faculty_type = Column(SQLEnum(FacultyType), default=FacultyType.CORE, nullable=False)
    is_on_leave = Column(Boolean, default=False)
    max_weekly_load_hours = Column(Integer, default=20, nullable=False)
    max_daily_sessions = Column(Integer, default=4, nullable=False)
    source_record_id = Column(Integer, ForeignKey("excel_source_records.id"), nullable=True)
    verification_status = Column(SQLEnum(VerificationStatus), default=VerificationStatus.VERIFIED, nullable=False)

    department = relationship("Department", back_populates="faculty_members")
    aliases = relationship("FacultyAlias", back_populates="faculty", cascade="all, delete-orphan")
    availabilities = relationship("FacultyAvailability", back_populates="faculty", cascade="all, delete-orphan")
    preferences = relationship("FacultyPreference", back_populates="faculty", cascade="all, delete-orphan")

class FacultyAlias(Base):
    __tablename__ = "faculty_aliases"

    id = Column(Integer, primary_key=True, index=True)
    faculty_id = Column(Integer, ForeignKey("faculty.id", ondelete="CASCADE"), nullable=False)
    alias_string = Column(String(100), unique=True, nullable=False, index=True) # e.g. 'SSP', 'Dr.Mrs. A.R. Jadhav'
    context_note = Column(String(150), nullable=True)
    source_record_id = Column(Integer, ForeignKey("excel_source_records.id"), nullable=True)

    faculty = relationship("Faculty", back_populates="aliases")

class FacultyAvailability(Base):
    __tablename__ = "faculty_availabilities"

    id = Column(Integer, primary_key=True, index=True)
    faculty_id = Column(Integer, ForeignKey("faculty.id", ondelete="CASCADE"), nullable=False)
    day_of_week = Column(String(15), nullable=False)
    start_time = Column(Time, nullable=False)
    end_time = Column(Time, nullable=False)
    is_available = Column(Boolean, default=True)
    reason = Column(Text, nullable=True)

    faculty = relationship("Faculty", back_populates="availabilities")

class FacultyPreference(Base):
    __tablename__ = "faculty_preferences"

    id = Column(Integer, primary_key=True, index=True)
    faculty_id = Column(Integer, ForeignKey("faculty.id", ondelete="CASCADE"), nullable=False)
    day_of_week = Column(String(15), nullable=False)
    start_time = Column(Time, nullable=False)
    end_time = Column(Time, nullable=False)
    preference_weight = Column(Integer, default=1) # positive = preferred, negative = avoid
    notes = Column(Text, nullable=True)

    faculty = relationship("Faculty", back_populates="preferences")

