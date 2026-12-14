import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models import (
    Department, AcademicYear, Faculty, FacultyType, StudentGroup, GroupType,
    Course, CourseOffering, CourseComponent, SessionPattern, ComponentType,
    TeachingAllocation, SchedulingRequirement, TimetableProject
)
from app.models.academic_review import (
    AcademicRequirementItem, RequirementStatus, AcademicSessionType
)
from app.solver.faculty_workload_calculator import (
    compute_all_faculty_workloads, compute_faculty_workload
)

@pytest.fixture
def multi_project_db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()

def test_two_projects_isolation_in_same_database(multi_project_db):
    db = multi_project_db

    # 1. Departments and Academic Year
    dept_it = Department(dept_code="IT", dept_name="Information Technology")
    dept_chem = Department(dept_code="CHEM", dept_name="Chemical Engineering")
    db.add_all([dept_it, dept_chem])
    db.flush()

    ay = AcademicYear(year_label="2026-27", semester="SEM-II", is_active=True)
    db.add(ay)
    db.flush()

    # 2. Two Distinct Timetable Projects in the SAME database
    proj_it = TimetableProject(
        name="IT Timetable 2026-27",
        department_id=dept_it.id,
        academic_year_id=ay.id,
        semester="SEM-II"
    )
    proj_chem = TimetableProject(
        name="Chemical Timetable 2026-27",
        department_id=dept_chem.id,
        academic_year_id=ay.id,
        semester="SEM-II"
    )
    db.add_all([proj_it, proj_chem])
    db.flush()

    # 3. Faculty in both departments (Shared instructor: Prof. Cross)
    fac_it = Faculty(department_id=dept_it.id, primary_code="VVJ", full_name="Prof. V.V. Jadhav", max_weekly_load_hours=19)
    fac_chem = Faculty(department_id=dept_chem.id, primary_code="ABC", full_name="Prof. A.B. Chem", max_weekly_load_hours=18)
    fac_cross = Faculty(department_id=dept_it.id, primary_code="CROSS", full_name="Prof. Shared Teacher", max_weekly_load_hours=20)
    db.add_all([fac_it, fac_chem, fac_cross])
    db.flush()

    # 4. Student Groups
    grp_it = StudentGroup(academic_year_id=ay.id, group_type=GroupType.FULL_COHORT, group_code="SY_IT_ALL", group_name="SY IT", estimated_size=70)
    grp_chem = StudentGroup(academic_year_id=ay.id, group_type=GroupType.FULL_COHORT, group_code="SY_CHEM_ALL", group_name="SY CHEM", estimated_size=65)
    db.add_all([grp_it, grp_chem])
    db.flush()

    # 5. Courses
    c_it = Course(course_code="CI2022", course_title="Design and Analysis of Algorithms")
    c_chem = Course(course_code="CH2010", course_title="Thermodynamics")
    db.add_all([c_it, c_chem])
    db.flush()

    # 6. Offerings strictly scoped by project_id
    off_it = CourseOffering(
        project_id=proj_it.id,
        academic_year_id=ay.id,
        course_id=c_it.id,
        student_group_id=grp_it.id,
        syllabus_weekly_lecture_hours=3
    )
    off_chem = CourseOffering(
        project_id=proj_chem.id,
        academic_year_id=ay.id,
        course_id=c_chem.id,
        student_group_id=grp_chem.id,
        syllabus_weekly_lecture_hours=4
    )
    db.add_all([off_it, off_chem])
    db.flush()

    comp_it = CourseComponent(course_offering_id=off_it.id, component_type=ComponentType.THEORY, total_component_hours=3)
    comp_chem = CourseComponent(course_offering_id=off_chem.id, component_type=ComponentType.THEORY, total_component_hours=4)
    db.add_all([comp_it, comp_chem])
    db.flush()

    pat_it = SessionPattern(course_component_id=comp_it.id, weekly_frequency=3, session_duration_minutes=60)
    pat_chem = SessionPattern(course_component_id=comp_chem.id, weekly_frequency=4, session_duration_minutes=60)
    db.add_all([pat_it, pat_chem])
    db.flush()

    # 7. Requirements and Allocations stamped with project_id
    for idx in range(1, 4):
        db.add(SchedulingRequirement(
            project_id=proj_it.id,
            course_component_id=comp_it.id,
            session_pattern_id=pat_it.id,
            target_student_group_id=grp_it.id,
            session_index_in_week=idx
        ))
    for idx in range(1, 5):
        db.add(SchedulingRequirement(
            project_id=proj_chem.id,
            course_component_id=comp_chem.id,
            session_pattern_id=pat_chem.id,
            target_student_group_id=grp_chem.id,
            session_index_in_week=idx
        ))

    db.add(TeachingAllocation(
        project_id=proj_it.id,
        course_component_id=comp_it.id,
        faculty_id=fac_it.id,
        target_student_group_id=grp_it.id,
        allocated_weekly_hours=3
    ))
    db.add(TeachingAllocation(
        project_id=proj_chem.id,
        course_component_id=comp_chem.id,
        faculty_id=fac_chem.id,
        target_student_group_id=grp_chem.id,
        allocated_weekly_hours=4
    ))
    # Shared faculty teaching in both projects
    db.add(TeachingAllocation(
        project_id=proj_it.id,
        course_component_id=comp_it.id,
        faculty_id=fac_cross.id,
        target_student_group_id=grp_it.id,
        allocated_weekly_hours=3
    ))
    db.add(TeachingAllocation(
        project_id=proj_chem.id,
        course_component_id=comp_chem.id,
        faculty_id=fac_cross.id,
        target_student_group_id=grp_chem.id,
        allocated_weekly_hours=5
    ))

    # Academic Review Items
    db.add(AcademicRequirementItem(
        project_id=proj_it.id,
        academic_year_id=ay.id,
        course_code="CI2022",
        course_name="Design and Analysis of Algorithms",
        faculty_id=fac_it.id,
        faculty_code="VVJ",
        faculty_name="Prof. V.V. Jadhav",
        class_code="SY",
        batch_code="ALL",
        student_group_id=grp_it.id,
        session_type=AcademicSessionType.THEORY,
        theory_hours=3,
        practical_hours=0,
        tutorial_hours=0,
        total_hours=3,
        requirement_status=RequirementStatus.COMPULSORY,
        is_active=True,
        original_data={"sheet_col_l": 19}
    ))
    db.add(AcademicRequirementItem(
        project_id=proj_it.id,
        academic_year_id=ay.id,
        course_code="CI2022",
        course_name="Design and Analysis of Algorithms",
        faculty_id=fac_cross.id,
        faculty_code="CROSS",
        faculty_name="Prof. Shared Teacher",
        class_code="SY",
        batch_code="ALL",
        student_group_id=grp_it.id,
        session_type=AcademicSessionType.THEORY,
        theory_hours=3,
        practical_hours=0,
        tutorial_hours=0,
        total_hours=3,
        requirement_status=RequirementStatus.COMPULSORY,
        is_active=True,
        original_data={"sheet_col_l": 3}
    ))
    db.add(AcademicRequirementItem(
        project_id=proj_chem.id,
        academic_year_id=ay.id,
        course_code="CH2010",
        course_name="Thermodynamics",
        faculty_id=fac_chem.id,
        faculty_code="ABC",
        faculty_name="Prof. A.B. Chem",
        class_code="SY",
        batch_code="ALL",
        student_group_id=grp_chem.id,
        session_type=AcademicSessionType.THEORY,
        theory_hours=4,
        practical_hours=0,
        tutorial_hours=0,
        total_hours=4,
        requirement_status=RequirementStatus.COMPULSORY,
        is_active=True,
        original_data={"sheet_col_l": 18}
    ))
    db.add(AcademicRequirementItem(
        project_id=proj_chem.id,
        academic_year_id=ay.id,
        course_code="CH2010",
        course_name="Thermodynamics",
        faculty_id=fac_cross.id,
        faculty_code="CROSS",
        faculty_name="Prof. Shared Teacher",
        class_code="SY",
        batch_code="ALL",
        student_group_id=grp_chem.id,
        session_type=AcademicSessionType.THEORY,
        theory_hours=5,
        practical_hours=0,
        tutorial_hours=0,
        total_hours=5,
        requirement_status=RequirementStatus.COMPULSORY,
        is_active=True,
        original_data={"sheet_col_l": 5}
    ))
    db.commit()

    # --- ASSERTION 1: Query Isolation on Offerings ---
    it_offerings = db.query(CourseOffering).filter_by(project_id=proj_it.id).all()
    chem_offerings = db.query(CourseOffering).filter_by(project_id=proj_chem.id).all()
    assert len(it_offerings) == 1
    assert it_offerings[0].course.course_code == "CI2022"
    assert len(chem_offerings) == 1
    assert chem_offerings[0].course.course_code == "CH2010"

    # --- ASSERTION 2: Query Isolation on Requirements ---
    it_reqs = db.query(SchedulingRequirement).filter_by(project_id=proj_it.id).all()
    chem_reqs = db.query(SchedulingRequirement).filter_by(project_id=proj_chem.id).all()
    assert len(it_reqs) == 3
    assert len(chem_reqs) == 4

    # --- ASSERTION 3: Query Isolation on Allocations ---
    it_allocs = db.query(TeachingAllocation).filter_by(project_id=proj_it.id).all()
    chem_allocs = db.query(TeachingAllocation).filter_by(project_id=proj_chem.id).all()
    assert len(it_allocs) == 2
    assert len(chem_allocs) == 2

    # --- ASSERTION 4: Query Isolation on Academic Review Items ---
    it_items = db.query(AcademicRequirementItem).filter_by(project_id=proj_it.id).all()
    chem_items = db.query(AcademicRequirementItem).filter_by(project_id=proj_chem.id).all()
    assert len(it_items) == 2
    assert {it.course_code for it in it_items} == {"CI2022"}
    assert len(chem_items) == 2
    assert {it.course_code for it in chem_items} == {"CH2010"}

    # --- ASSERTION 5: Workload Calculator Strict Project Isolation ---
    it_loads = compute_all_faculty_workloads(db, project_id=proj_it.id)
    chem_loads = compute_all_faculty_workloads(db, project_id=proj_chem.id)

    # In IT project, CROSS has 3 hours
    assert it_loads["CROSS"]["total_workload"] == 3
    assert it_loads["CROSS"]["schedulable_contact_hours"] == 3
    assert "VVJ" in it_loads
    assert "ABC" not in it_loads

    # In CHEM project, CROSS has 5 hours (no cross-project contamination!)
    assert chem_loads["CROSS"]["total_workload"] == 5
    assert chem_loads["CROSS"]["schedulable_contact_hours"] == 5
    assert "ABC" in chem_loads
    assert "VVJ" not in chem_loads

    # --- ASSERTION 6: Mutation / Deletion Isolation ---
    # Deleting all CHEM items leaves IT items completely intact
    db.query(AcademicRequirementItem).filter_by(project_id=proj_chem.id).delete()
    db.commit()

    it_items_after = db.query(AcademicRequirementItem).filter_by(project_id=proj_it.id).all()
    chem_items_after = db.query(AcademicRequirementItem).filter_by(project_id=proj_chem.id).all()
    assert len(it_items_after) == 2
    assert len(chem_items_after) == 0
