from sqlalchemy import Column, Integer, Boolean, ForeignKey, Enum as SQLEnum
from sqlalchemy.orm import relationship
from app.core.database import Base
from app.models.provenance import VerificationStatus

class TeachingAllocation(Base):
    __tablename__ = "teaching_allocations"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("timetable_projects.id", ondelete="CASCADE"), nullable=True, index=True)
    course_component_id = Column(Integer, ForeignKey("course_components.id", ondelete="CASCADE"), nullable=False)
    faculty_id = Column(Integer, ForeignKey("faculty.id", ondelete="RESTRICT"), nullable=False)
    target_student_group_id = Column(Integer, ForeignKey("student_groups.id", ondelete="RESTRICT"), nullable=False)
    allocated_weekly_hours = Column(Integer, nullable=False)
    is_primary_instructor = Column(Boolean, default=True)
    source_record_id = Column(Integer, ForeignKey("excel_source_records.id"), nullable=True)
    verification_status = Column(SQLEnum(VerificationStatus), default=VerificationStatus.VERIFIED, nullable=False)

    course_component = relationship("CourseComponent", back_populates="allocations")
    faculty = relationship("Faculty")
    target_student_group = relationship("StudentGroup")

class SchedulingRequirement(Base):
    __tablename__ = "scheduling_requirements"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("timetable_projects.id", ondelete="CASCADE"), nullable=True, index=True)
    course_component_id = Column(Integer, ForeignKey("course_components.id", ondelete="CASCADE"), nullable=False)
    session_pattern_id = Column(Integer, ForeignKey("session_patterns.id", ondelete="RESTRICT"), nullable=False)
    target_student_group_id = Column(Integer, ForeignKey("student_groups.id", ondelete="RESTRICT"), nullable=False)
    session_index_in_week = Column(Integer, default=1, nullable=False) # e.g. 1st lecture, 2nd lecture
    preferred_room_id = Column(Integer, ForeignKey("rooms.id"), nullable=True)
    source_record_id = Column(Integer, ForeignKey("excel_source_records.id"), nullable=True)
    verification_status = Column(SQLEnum(VerificationStatus), default=VerificationStatus.VERIFIED, nullable=False)

    course_component = relationship("CourseComponent", back_populates="scheduling_requirements")
    session_pattern = relationship("SessionPattern", back_populates="scheduling_requirements")
    target_student_group = relationship("StudentGroup")
    preferred_room = relationship("Room")

