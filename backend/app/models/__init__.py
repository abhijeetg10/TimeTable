from app.core.database import Base
from app.models.provenance import ExcelSourceRecord, VerificationFlag, VerificationStatus
from app.models.academic_groups import AcademicYear, TimetablePeriod, StudentGroup, StudentGroupMembership, GroupType
from app.models.faculty import Department, Faculty, FacultyAlias, FacultyAvailability, FacultyPreference, FacultyType
from app.models.curriculum import Course, CourseOffering, CourseComponent, SessionPattern, ComponentType
from app.models.allocations import TeachingAllocation, SchedulingRequirement
from app.models.electives import ElectiveTrack, ElectiveOption
from app.models.projects import ProjectActivity, ProjectGroup
from app.models.central_slots import CentralSlot, CentralSlotScope
from app.models.infrastructure import Room, RoomCapability, RoomUnavailability
from app.models.timetable import (
    TimetableProject, ProjectStatus,
    TimetableVersion, TimetableSession, SessionFaculty, SessionStudentGroup,
    ValidationRun, TimetableLifecycle, SolverOutcome, SessionLockType
)
from app.models.rules import (
    SchedulingRule, LearnedPreference, RuleScope, RuleCategory, RuleSeverity, RuleStatus
)
from app.models.academic_review import (
    AcademicRequirementItem, AcademicRequirementAuditLog, AcademicRequirementSnapshot,
    RequirementStatus, AcademicSessionType
)
from app.models.manual_entry import ManualTimetableDraft

__all__ = [
    "Base",
    "ExcelSourceRecord",
    "VerificationFlag",
    "VerificationStatus",
    "AcademicYear",
    "TimetablePeriod",
    "StudentGroup",
    "StudentGroupMembership",
    "GroupType",
    "Department",
    "Faculty",
    "FacultyAlias",
    "FacultyAvailability",
    "FacultyPreference",
    "FacultyType",
    "Course",
    "CourseOffering",
    "CourseComponent",
    "SessionPattern",
    "ComponentType",
    "TeachingAllocation",
    "SchedulingRequirement",
    "ElectiveTrack",
    "ElectiveOption",
    "ProjectActivity",
    "ProjectGroup",
    "CentralSlot",
    "CentralSlotScope",
    "Room",
    "RoomCapability",
    "RoomUnavailability",
    "TimetableProject",
    "ProjectStatus",
    "TimetableVersion",
    "TimetableSession",
    "SessionFaculty",
    "SessionStudentGroup",
    "ValidationRun",
    "TimetableLifecycle",
    "SolverOutcome",
    "SessionLockType",
    "SchedulingRule",
    "LearnedPreference",
    "RuleScope",
    "RuleCategory",
    "RuleSeverity",
    "RuleStatus",
    "AcademicRequirementItem",
    "AcademicRequirementAuditLog",
    "AcademicRequirementSnapshot",
    "RequirementStatus",
    "AcademicSessionType",
    "ManualTimetableDraft"
]
