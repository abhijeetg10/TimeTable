from sqlalchemy import Column, Integer, String, Boolean, ForeignKey
from sqlalchemy.orm import relationship
from app.core.database import Base

class ElectiveTrack(Base):
    __tablename__ = "elective_tracks"

    id = Column(Integer, primary_key=True, index=True)
    academic_year_id = Column(Integer, ForeignKey("academic_years.id", ondelete="CASCADE"), nullable=False)
    parent_student_group_id = Column(Integer, ForeignKey("student_groups.id", ondelete="CASCADE"), nullable=False)
    track_code = Column(String(50), nullable=False) # 'PE-IV', 'PE-III'
    track_name = Column(String(150), nullable=False)
    is_synchronized = Column(Boolean, default=True)

    parent_student_group = relationship("StudentGroup")
    options = relationship("ElectiveOption", back_populates="elective_track", cascade="all, delete-orphan")

class ElectiveOption(Base):
    __tablename__ = "elective_options"

    id = Column(Integer, primary_key=True, index=True)
    elective_track_id = Column(Integer, ForeignKey("elective_tracks.id", ondelete="CASCADE"), nullable=False)
    course_component_id = Column(Integer, ForeignKey("course_components.id", ondelete="CASCADE"), nullable=False)
    disjoint_student_group_id = Column(Integer, ForeignKey("student_groups.id", ondelete="RESTRICT"), nullable=False)

    elective_track = relationship("ElectiveTrack", back_populates="options")
    course_component = relationship("CourseComponent")
    disjoint_student_group = relationship("StudentGroup")

