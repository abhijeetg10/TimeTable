from sqlalchemy import Column, Integer, String, Boolean, Time, ForeignKey, Text, UniqueConstraint
from sqlalchemy.orm import relationship
from app.core.database import Base

class Room(Base):
    __tablename__ = "rooms"

    id = Column(Integer, primary_key=True, index=True)
    room_code = Column(String(50), unique=True, nullable=False, index=True) # 'CR-26', 'CR-27', 'CR-212', 'IL1'
    room_name = Column(String(150), nullable=False)
    room_type = Column(String(50), nullable=False)                         # 'CLASSROOM', 'LABORATORY', 'SEMINAR_HALL'
    seating_capacity = Column(Integer, default=70, nullable=False)
    is_department_exclusive = Column(Boolean, default=True)
    lab_incharge_faculty_id = Column(Integer, ForeignKey("faculty.id", ondelete="SET NULL"), nullable=True)

    lab_incharge = relationship("Faculty")
    capabilities = relationship("RoomCapability", back_populates="room", cascade="all, delete-orphan")
    unavailabilities = relationship("RoomUnavailability", back_populates="room", cascade="all, delete-orphan")

class RoomCapability(Base):
    __tablename__ = "room_capabilities"

    id = Column(Integer, primary_key=True, index=True)
    room_id = Column(Integer, ForeignKey("rooms.id", ondelete="CASCADE"), nullable=False)
    capability_tag = Column(String(100), nullable=False) # 'HIGH_COMPUTE_GPU', 'NETWORKING_RACK', 'SMART_BOARD'

    __table_args__ = (
        UniqueConstraint("room_id", "capability_tag", name="uq_room_capability"),
    )

    room = relationship("Room", back_populates="capabilities")

class RoomUnavailability(Base):
    __tablename__ = "room_unavailabilities"

    id = Column(Integer, primary_key=True, index=True)
    room_id = Column(Integer, ForeignKey("rooms.id", ondelete="CASCADE"), nullable=False)
    day_of_week = Column(String(15), nullable=False)
    start_time = Column(Time, nullable=False)
    end_time = Column(Time, nullable=False)
    reason = Column(Text, nullable=True)

    room = relationship("Room", back_populates="unavailabilities")

