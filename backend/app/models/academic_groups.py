from sqlalchemy import Column, Integer, String, Boolean, Time, ForeignKey, Enum as SQLEnum, UniqueConstraint
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.core.database import Base
from app.models.provenance import VerificationStatus
import enum

class GroupType(str, enum.Enum):
    FULL_COHORT = "FULL_COHORT"
    DIVISION = "DIVISION"
    PRACTICAL_BATCH = "PRACTICAL_BATCH"
    ELECTIVE_GROUP = "ELECTIVE_GROUP"
    PROJECT_GROUP = "PROJECT_GROUP"
    SERVICE_COHORT = "SERVICE_COHORT"
    CUSTOM_GROUP = "CUSTOM_GROUP"

class AcademicYear(Base):
    __tablename__ = "academic_years"

    id = Column(Integer, primary_key=True, index=True)
    year_label = Column(String(50), nullable=False)   # '2026-27'
    semester = Column(String(20), nullable=False)     # 'SEM-I'
    is_active = Column(Boolean, default=True)

    __table_args__ = (
        UniqueConstraint("year_label", "semester", name="uq_academic_term"),
    )

    periods = relationship("TimetablePeriod", back_populates="academic_year", cascade="all, delete-orphan")
    student_groups = relationship("StudentGroup", back_populates="academic_year", cascade="all, delete-orphan")

class TimetablePeriod(Base):
    __tablename__ = "timetable_periods"

    id = Column(Integer, primary_key=True, index=True)
    academic_year_id = Column(Integer, ForeignKey("academic_years.id", ondelete="CASCADE"), nullable=False)
    period_number = Column(Integer, nullable=False)
    start_time = Column(Time, nullable=False)
    end_time = Column(Time, nullable=False)
    duration_minutes = Column(Integer, nullable=False, default=60)
    is_break = Column(Boolean, default=False)
    break_label = Column(String(50), nullable=True)
    day_of_week = Column(String(15), nullable=False)

    __table_args__ = (
        UniqueConstraint("academic_year_id", "day_of_week", "period_number", name="uq_period_slot"),
    )

    academic_year = relationship("AcademicYear", back_populates="periods")

class StudentGroup(Base):
    __tablename__ = "student_groups"

    id = Column(Integer, primary_key=True, index=True)
    academic_year_id = Column(Integer, ForeignKey("academic_years.id", ondelete="CASCADE"), nullable=False)
    group_type = Column(SQLEnum(GroupType), nullable=False)
    group_code = Column(String(50), nullable=False, index=True)
    group_name = Column(String(150), nullable=False)
    estimated_size = Column(Integer, default=18)
    is_schedulable = Column(Boolean, default=True)
    source_record_id = Column(Integer, ForeignKey("excel_source_records.id"), nullable=True)
    verification_status = Column(SQLEnum(VerificationStatus), default=VerificationStatus.VERIFIED, nullable=False)

    __table_args__ = (
        UniqueConstraint("academic_year_id", "group_code", name="uq_academic_group_code"),
    )

    academic_year = relationship("AcademicYear", back_populates="student_groups")
    parent_memberships = relationship("StudentGroupMembership", foreign_keys="StudentGroupMembership.parent_group_id", back_populates="parent_group")
    child_memberships = relationship("StudentGroupMembership", foreign_keys="StudentGroupMembership.child_group_id", back_populates="child_group")

class StudentGroupMembership(Base):
    __tablename__ = "student_group_memberships"

    id = Column(Integer, primary_key=True, index=True)
    parent_group_id = Column(Integer, ForeignKey("student_groups.id", ondelete="CASCADE"), nullable=False)
    child_group_id = Column(Integer, ForeignKey("student_groups.id", ondelete="CASCADE"), nullable=False)
    is_exclusive_partition = Column(Boolean, default=True)

    __table_args__ = (
        UniqueConstraint("parent_group_id", "child_group_id", name="uq_parent_child_group"),
    )

    parent_group = relationship("StudentGroup", foreign_keys=[parent_group_id], back_populates="parent_memberships")
    child_group = relationship("StudentGroup", foreign_keys=[child_group_id], back_populates="child_memberships")

