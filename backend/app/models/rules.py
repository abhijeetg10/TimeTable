import enum
from datetime import datetime
from sqlalchemy import Column, Integer, Float, String, Text, Boolean, DateTime, Enum, ForeignKey, JSON
from sqlalchemy.orm import relationship
from app.core.database import Base

class RuleScope(str, enum.Enum):
    GLOBAL = "GLOBAL"                        # Universal scheduling rule applicable across all semesters, departments & future loadsheets
    DATASET_SPECIFIC = "DATASET_SPECIFIC"    # Scoped strictly to a specific project, academic year, or department

class RuleCategory(str, enum.Enum):
    FACULTY_CLASH = "FACULTY_CLASH"                          # Faculty double-booking prevention
    CLASSROOM_CLASH = "CLASSROOM_CLASH"                      # Room occupancy & double-booking prevention
    STUDENT_COHORT_CLASH = "STUDENT_COHORT_CLASH"            # Cohort / batch overlap prevention
    CENTRAL_SLOT_PROTECTION = "CENTRAL_SLOT_PROTECTION"      # University central slot locking (MDM, OE, Japanese, PSD)
    WEEKLY_LECTURE_REQUIREMENTS = "WEEKLY_LECTURE_REQUIREMENTS" # Syllabus hour enforcement
    LAB_CONSECUTIVE_BLOCK = "LAB_CONSECUTIVE_BLOCK"          # 2-hour continuous practical blocks
    FACULTY_AVAILABILITY = "FACULTY_AVAILABILITY"            # Faculty on leave, part-time, or administrative appointments
    ROOM_CAPACITY_SUITABILITY = "ROOM_CAPACITY_SUITABILITY"  # Lab vs classroom suitability, seating capacity
    SUBJECT_DISTRIBUTION = "SUBJECT_DISTRIBUTION"            # Spread sessions across days (no 2 lectures of same course on same day)
    PARALLEL_ELECTIVE_SYNC = "PARALLEL_ELECTIVE_SYNC"        # Synchronized parallel program electives (PE1, PE2)
    PROJECT_GUIDANCE_BLOCK = "PROJECT_GUIDANCE_BLOCK"        # Dedicated capstone / major project guidance blocks
    FACULTY_FATIGUE = "FACULTY_FATIGUE"                      # Max consecutive hours, daily load limits
    CUSTOM_CONSTRAINT = "CUSTOM_CONSTRAINT"                  # User-defined institutional constraint

class RuleSeverity(str, enum.Enum):
    HARD_CONSTRAINT = "HARD_CONSTRAINT"      # Mathematical hard constraint (must never be violated)
    SOFT_PREFERENCE = "SOFT_PREFERENCE"      # Objective penalty / optimization goal

class RuleStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"                        # Enforced during generation
    INACTIVE = "INACTIVE"                    # Disabled by administrator
    PENDING_APPROVAL = "PENDING_APPROVAL"    # Requires review before enforcement
    SUPERSEDED = "SUPERSEDED"                # Replaced by a more specific rule
    CONFLICTING = "CONFLICTING"              # Conflicts with another active rule

class SchedulingRule(Base):
    """
    Persistent Generalized & Dataset-Specific Scheduling Rule.
    Extracted from user feedback, error audits, and institutional specifications.
    Enforced by CP-SAT solver and Independent Validator across all future load sheets.
    """
    __tablename__ = "scheduling_rules"

    id = Column(Integer, primary_key=True, index=True)
    rule_code = Column(String(50), unique=True, index=True, nullable=False) # e.g. 'RULE-GEN-001'
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=False)
    
    category = Column(Enum(RuleCategory), nullable=False, index=True)
    scope = Column(Enum(RuleScope), default=RuleScope.GLOBAL, nullable=False, index=True)
    severity = Column(Enum(RuleSeverity), default=RuleSeverity.HARD_CONSTRAINT, nullable=False)
    status = Column(Enum(RuleStatus), default=RuleStatus.ACTIVE, nullable=False, index=True)
    
    # Scoping relations (None for GLOBAL rules)
    academic_year_id = Column(Integer, ForeignKey("academic_years.id", ondelete="CASCADE"), nullable=True)
    department_id = Column(Integer, ForeignKey("departments.id", ondelete="CASCADE"), nullable=True)
    project_id = Column(Integer, ForeignKey("timetable_projects.id", ondelete="CASCADE"), nullable=True)
    
    # Traceability & Provenance
    source_feedback = Column(Text, nullable=True)           # User's verbatim feedback or complaint
    root_cause_analysis = Column(Text, nullable=True)       # Why the mistake happened & underlying mathematical constraint
    affected_entities = Column(JSON, default=dict)          # {"faculty": ["FAC1"], "courses": ["CRS101"], "cohorts": ["CLASS1"]}
    
    # Solver & Validator parameterization
    rule_logic = Column(JSON, default=dict)                 # Parameters consumed by CP-SAT: {"type": "parallel_sync", ...}
    
    is_active = Column(Boolean, default=True, index=True)
    is_system_axiom = Column(Boolean, default=False)        # Core axiomatic rule (cannot be deleted, only deactivated)
    validation_status = Column(String(50), default="VALIDATED")
    conflict_with_rule_id = Column(Integer, ForeignKey("scheduling_rules.id", ondelete="SET NULL"), nullable=True)
    
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    academic_year = relationship("AcademicYear")
    department = relationship("Department")
    project = relationship("TimetableProject")


class LearnedPreference(Base):
    """
    Reinforcement-learning policy memory that captures user corrections,
    chat-to-fix directives, and explicit reward feedback (+1/-1) so future
    timetable generations converge to user expectations with minimal prompts.
    """
    __tablename__ = "learned_preferences"

    id = Column(Integer, primary_key=True, index=True)
    preference_key = Column(String(150), unique=True, index=True, nullable=False)
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    category = Column(String(80), default="SOLVER_PREFERENCE", index=True)

    # Scoping (None for global cross-project learned policies)
    academic_year_id = Column(Integer, ForeignKey("academic_years.id", ondelete="CASCADE"), nullable=True)
    department_id = Column(Integer, ForeignKey("departments.id", ondelete="CASCADE"), nullable=True)
    project_id = Column(Integer, ForeignKey("timetable_projects.id", ondelete="CASCADE"), nullable=True)

    # Executable solver / copilot policy payload
    # e.g. {"type": "soft_subject_spread", "second_lecture_penalty": 450, "consecutive_penalty": 1200}
    #      {"type": "avoid_overflow_1700", "penalty": 2000}
    #      {"type": "prefer_day_slot", "course": "CI2062", "class_code": "SY", "day": "Friday", "start_time": "11:00"}
    rule_logic = Column(JSON, default=dict)

    # RL Reward & Confidence Tracking
    reward_score = Column(Float, default=1.0, nullable=False)
    positive_count = Column(Integer, default=1, nullable=False)
    negative_count = Column(Integer, default=0, nullable=False)
    times_applied = Column(Integer, default=0, nullable=False)

    source_prompt = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True, index=True)
    last_feedback_at = Column(DateTime, default=datetime.utcnow)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    academic_year = relationship("AcademicYear")
    department = relationship("Department")
    project = relationship("TimetableProject")
