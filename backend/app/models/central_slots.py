from sqlalchemy import Column, Integer, String, Boolean, Time, ForeignKey, Text, Enum as SQLEnum
from sqlalchemy.orm import relationship
from app.core.database import Base
from app.models.provenance import VerificationStatus

class CentralSlot(Base):
    __tablename__ = "central_slots"

    id = Column(Integer, primary_key=True, index=True)
    academic_year_id = Column(Integer, ForeignKey("academic_years.id", ondelete="CASCADE"), nullable=False)
    slot_name = Column(String(150), nullable=False) # 'Mentoring', 'MDM-I Common', 'Video Conf Hall'
    day_of_week = Column(String(15), nullable=False)
    start_time = Column(Time, nullable=False)
    end_time = Column(Time, nullable=False)
    is_strictly_locked = Column(Boolean, default=True)
    source_record_id = Column(Integer, ForeignKey("excel_source_records.id"), nullable=True)
    verification_status = Column(SQLEnum(VerificationStatus), default=VerificationStatus.VERIFIED, nullable=False)

    scopes = relationship("CentralSlotScope", back_populates="central_slot", cascade="all, delete-orphan")

class CentralSlotScope(Base):
    __tablename__ = "central_slot_scopes"

    id = Column(Integer, primary_key=True, index=True)
    central_slot_id = Column(Integer, ForeignKey("central_slots.id", ondelete="CASCADE"), nullable=False)
    restricted_student_group_id = Column(Integer, ForeignKey("student_groups.id", ondelete="CASCADE"), nullable=True)
    reserved_room_id = Column(Integer, ForeignKey("rooms.id", ondelete="CASCADE"), nullable=True)
    notes = Column(Text, nullable=True)

    central_slot = relationship("CentralSlot", back_populates="scopes")
    restricted_student_group = relationship("StudentGroup")
    reserved_room = relationship("Room")

