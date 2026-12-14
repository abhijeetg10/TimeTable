import sys
import os

# Ensure backend directory is in python path
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.core.database import SessionLocal, engine, Base
from app.models import (
    Department, AcademicYear, TimetablePeriod,
    TimetableProject, TimetableVersion, TimetableSession,
    SessionFaculty, SessionStudentGroup, ValidationRun,
    SchedulingRequirement, TeachingAllocation, CourseComponent,
    CourseOffering, Course, ElectiveTrack, ElectiveOption,
    Faculty, FacultyAlias, FacultyAvailability, FacultyPreference,
    StudentGroup, StudentGroupMembership, ProjectGroup, ProjectActivity,
    CentralSlot, CentralSlotScope, Room, RoomCapability, RoomUnavailability,
    ExcelSourceRecord, VerificationFlag
)

def reset_to_clean_slate():
    """
    Purges all test/seed projects, sessions, rooms, central slots, and course data,
    while preserving standard institutional departments, academic calendar, and periods.
    """
    db = SessionLocal()
    try:
        print("Starting clean-slate database reset...")
        
        # 1. Purge Sessions & Timetables
        db.query(SessionFaculty).delete(synchronize_session=False)
        db.query(SessionStudentGroup).delete(synchronize_session=False)
        db.query(TimetableSession).delete(synchronize_session=False)
        db.query(ValidationRun).delete(synchronize_session=False)
        db.query(TimetableVersion).delete(synchronize_session=False)
        db.query(TimetableProject).delete(synchronize_session=False)

        # 2. Purge Central Slots
        db.query(CentralSlotScope).delete(synchronize_session=False)
        db.query(CentralSlot).delete(synchronize_session=False)

        # 3. Purge Requirements & Allocations
        db.query(SchedulingRequirement).delete(synchronize_session=False)
        db.query(TeachingAllocation).delete(synchronize_session=False)
        db.query(CourseComponent).delete(synchronize_session=False)
        db.query(ElectiveOption).delete(synchronize_session=False)
        db.query(ElectiveTrack).delete(synchronize_session=False)
        db.query(CourseOffering).delete(synchronize_session=False)
        db.query(Course).delete(synchronize_session=False)

        # 4. Purge Faculty & Groups
        db.query(FacultyPreference).delete(synchronize_session=False)
        db.query(FacultyAvailability).delete(synchronize_session=False)
        db.query(FacultyAlias).delete(synchronize_session=False)
        db.query(Faculty).delete(synchronize_session=False)

        db.query(StudentGroupMembership).delete(synchronize_session=False)
        db.query(ProjectActivity).delete(synchronize_session=False)
        db.query(ProjectGroup).delete(synchronize_session=False)
        db.query(StudentGroup).delete(synchronize_session=False)

        # 5. Purge Rooms (User requested zero preset rooms — all rooms must come from input only)
        db.query(RoomCapability).delete(synchronize_session=False)
        db.query(RoomUnavailability).delete(synchronize_session=False)
        db.query(Room).delete(synchronize_session=False)

        # 6. Purge Ingestion Logs & Flags
        db.query(VerificationFlag).delete(synchronize_session=False)
        db.query(ExcelSourceRecord).delete(synchronize_session=False)

        db.commit()
        print("Purged all test projects, versions, sessions, requirements, faculties, rooms, and central slots.")

        # Ensure standard departments exist
        standard_depts = [
            ("IT", "Information Technology"),
            ("CSE", "Computer Science & Engineering"),
            ("MECH", "Mechanical Engineering"),
            ("CIVIL", "Civil Engineering"),
            ("ELECT", "Electrical Engineering"),
            ("ETC", "Electronics & Telecommunication Engineering")
        ]
        for code, name in standard_depts:
            dept = db.query(Department).filter_by(dept_code=code).first()
            if not dept:
                dept = Department(dept_code=code, dept_name=name)
                db.add(dept)
        
        # Ensure default academic year exists
        ay = db.query(AcademicYear).filter_by(year_label="2026-27").first()
        if not ay:
            ay = AcademicYear(year_label="2026-27", semester="SEM-I", is_active=True)
            db.add(ay)
        
        db.commit()
        print("Clean slate verified: Standard departments and Academic Year 2026-27 ready.")

    except Exception as e:
        db.rollback()
        print(f"Error during clean slate reset: {e}")
        raise
    finally:
        db.close()

if __name__ == "__main__":
    reset_to_clean_slate()
