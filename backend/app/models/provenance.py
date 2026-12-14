from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, Enum as SQLEnum
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.core.database import Base
import enum

class VerificationStatus(str, enum.Enum):
    VERIFIED = "VERIFIED"
    NEEDS_CONFIRMATION = "NEEDS_CONFIRMATION"
    UNVERIFIED = "UNVERIFIED"

class ExcelSourceRecord(Base):
    __tablename__ = "excel_source_records"

    id = Column(Integer, primary_key=True, index=True)
    source_filename = Column(String(255), nullable=False)
    worksheet_name = Column(String(100), nullable=False, index=True)
    cell_row = Column(Integer, nullable=False)
    cell_col = Column(Integer, nullable=False)
    cell_coordinate = Column(String(20), nullable=False, index=True)
    raw_value = Column(Text, nullable=True)
    extracted_data_type = Column(String(50), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    verification_flags = relationship("VerificationFlag", back_populates="source_record", cascade="all, delete-orphan")

class VerificationFlag(Base):
    __tablename__ = "verification_flags"

    id = Column(Integer, primary_key=True, index=True)
    source_record_id = Column(Integer, ForeignKey("excel_source_records.id", ondelete="CASCADE"), nullable=True)
    entity_table = Column(String(100), nullable=False, index=True)
    entity_id = Column(Integer, nullable=False, index=True)
    field_name = Column(String(100), nullable=False)
    flag_type = Column(String(50), nullable=False)
    verification_status = Column(SQLEnum(VerificationStatus), default=VerificationStatus.NEEDS_CONFIRMATION, nullable=False, index=True)
    system_notes = Column(Text, nullable=False)
    admin_resolution = Column(Text, nullable=True)
    resolved_by = Column(String(100), nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)

    source_record = relationship("ExcelSourceRecord", back_populates="verification_flags")

