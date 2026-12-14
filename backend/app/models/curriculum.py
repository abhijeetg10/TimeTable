from sqlalchemy import Column, Integer, String, Boolean, ForeignKey, Enum as SQLEnum, UniqueConstraint
from sqlalchemy.orm import relationship
from app.core.database import Base
from app.models.provenance import VerificationStatus
import enum

class ComponentType(str, enum.Enum):
    THEORY = "THEORY"
    PRACTICAL = "PRACTICAL"
    PROJECT = "PROJECT"
    TUTORIAL = "TUTORIAL"
    CENTRAL_RESERVED = "CENTRAL_RESERVED"

class Course(Base):
    __tablename__ = "courses"

    id = Column(Integer, primary_key=True, index=True)
    course_code = Column(String(50), nullable=False, index=True) # e.g. 'CS101', 'ME201'
    course_title = Column(String(150), nullable=False)
    is_multidisciplinary = Column(Boolean, default=False)
    is_open_elective = Column(Boolean, default=False)
    source_record_id = Column(Integer, ForeignKey("excel_source_records.id"), nullable=True)
    verification_status = Column(SQLEnum(VerificationStatus), default=VerificationStatus.VERIFIED, nullable=False)

    __table_args__ = (
        UniqueConstraint("course_code", "course_title", name="uq_course_code_title"),
    )

    offerings = relationship("CourseOffering", back_populates="course", cascade="all, delete-orphan")

class CourseOffering(Base):
    __tablename__ = "course_offerings"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("timetable_projects.id", ondelete="CASCADE"), nullable=True, index=True)
    academic_year_id = Column(Integer, ForeignKey("academic_years.id", ondelete="CASCADE"), nullable=False)
    course_id = Column(Integer, ForeignKey("courses.id", ondelete="RESTRICT"), nullable=False)
    student_group_id = Column(Integer, ForeignKey("student_groups.id", ondelete="RESTRICT"), nullable=False)
    syllabus_weekly_lecture_hours = Column(Integer, default=3, nullable=False)
    syllabus_weekly_practical_hours = Column(Integer, default=0, nullable=False)
    syllabus_weekly_project_hours = Column(Integer, default=0, nullable=False)
    source_record_id = Column(Integer, ForeignKey("excel_source_records.id"), nullable=True)
    verification_status = Column(SQLEnum(VerificationStatus), default=VerificationStatus.VERIFIED, nullable=False)

    course = relationship("Course", back_populates="offerings")
    student_group = relationship("StudentGroup")
    components = relationship("CourseComponent", back_populates="course_offering", cascade="all, delete-orphan")

class CourseComponent(Base):
    __tablename__ = "course_components"

    id = Column(Integer, primary_key=True, index=True)
    course_offering_id = Column(Integer, ForeignKey("course_offerings.id", ondelete="CASCADE"), nullable=False)
    component_type = Column(SQLEnum(ComponentType), nullable=False) # THEORY, PRACTICAL, PROJECT
    total_component_hours = Column(Integer, nullable=False)        # e.g. 3h, 4h
    source_record_id = Column(Integer, ForeignKey("excel_source_records.id"), nullable=True)
    verification_status = Column(SQLEnum(VerificationStatus), default=VerificationStatus.VERIFIED, nullable=False)

    course_offering = relationship("CourseOffering", back_populates="components")
    patterns = relationship("SessionPattern", back_populates="course_component", cascade="all, delete-orphan")
    allocations = relationship("TeachingAllocation", back_populates="course_component", cascade="all, delete-orphan")
    scheduling_requirements = relationship("SchedulingRequirement", back_populates="course_component", cascade="all, delete-orphan")

class SessionPattern(Base):
    __tablename__ = "session_patterns"

    id = Column(Integer, primary_key=True, index=True)
    course_component_id = Column(Integer, ForeignKey("course_components.id", ondelete="CASCADE"), nullable=False)
    weekly_frequency = Column(Integer, nullable=False, default=1)         # e.g. 3 lectures/week or 1 practical block/week
    session_duration_minutes = Column(Integer, nullable=False, default=60) # 60 or 120
    is_consecutive_block = Column(Boolean, default=False)
    required_room_category = Column(String(50), nullable=False, default="CLASSROOM") # 'CLASSROOM', 'LABORATORY', 'SEMINAR_HALL'
    pattern_status = Column(SQLEnum(VerificationStatus), default=VerificationStatus.NEEDS_CONFIRMATION, nullable=False)
    source_record_id = Column(Integer, ForeignKey("excel_source_records.id"), nullable=True)

    course_component = relationship("CourseComponent", back_populates="patterns")
    scheduling_requirements = relationship("SchedulingRequirement", back_populates="session_pattern")
