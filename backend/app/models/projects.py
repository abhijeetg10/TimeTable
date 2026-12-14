from sqlalchemy import Column, Integer, String, Boolean, Time, ForeignKey, Enum as SQLEnum
from sqlalchemy.orm import relationship
from app.core.database import Base
from app.models.provenance import VerificationStatus

class ProjectActivity(Base):
    __tablename__ = "project_activities"

    id = Column(Integer, primary_key=True, index=True)
    academic_year_id = Column(Integer, ForeignKey("academic_years.id", ondelete="CASCADE"), nullable=False)
    student_group_id = Column(Integer, ForeignKey("student_groups.id", ondelete="RESTRICT"), nullable=False)
    activity_name = Column(String(150), nullable=False) # 'Capstone Project Phase-II', 'Mini Project'
    is_centrally_locked = Column(Boolean, default=False)
    fixed_day = Column(String(15), nullable=True)        # 'Tuesday'
    fixed_start_time = Column(Time, nullable=True)       # '12:45:00'
    fixed_end_time = Column(Time, nullable=True)         # '13:45:00'
    weekly_guide_contact_hours = Column(Integer, default=2)
    source_record_id = Column(Integer, ForeignKey("excel_source_records.id"), nullable=True)
    verification_status = Column(SQLEnum(VerificationStatus), default=VerificationStatus.VERIFIED, nullable=False)

    student_group = relationship("StudentGroup")
    project_groups = relationship("ProjectGroup", back_populates="activity", cascade="all, delete-orphan")

class ProjectGroup(Base):
    __tablename__ = "project_groups"

    id = Column(Integer, primary_key=True, index=True)
    project_activity_id = Column(Integer, ForeignKey("project_activities.id", ondelete="CASCADE"), nullable=False)
    group_student_group_id = Column(Integer, ForeignKey("student_groups.id", ondelete="RESTRICT"), nullable=False)
    guide_faculty_id = Column(Integer, ForeignKey("faculty.id", ondelete="SET NULL"), nullable=True)
    assigned_workload_hours = Column(Integer, default=2, nullable=False)
    source_record_id = Column(Integer, ForeignKey("excel_source_records.id"), nullable=True)
    verification_status = Column(SQLEnum(VerificationStatus), default=VerificationStatus.VERIFIED, nullable=False)

    activity = relationship("ProjectActivity", back_populates="project_groups")
    group_student_group = relationship("StudentGroup")
    guide_faculty = relationship("Faculty")

