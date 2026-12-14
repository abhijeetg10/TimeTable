# Database Documentation
## RIT IT Department – Intelligent Timetable Generator

### 1. Database Overview

The system uses SQLAlchemy ORM with a normalized relational database schema. By default, it operates on a high-concurrency SQLite database located at `backend/timetable.db`, and is fully compatible with PostgreSQL.

```mermaid
erDiagram
    DEPARTMENTS ||--o{ FACULTY : employs
    DEPARTMENTS ||--o{ TIMETABLE_PROJECTS : owns
    ACADEMIC_YEARS ||--o{ TIMETABLE_PROJECTS : schedules
    ACADEMIC_YEARS ||--o{ STUDENT_GROUPS : defines
    TIMETABLE_PROJECTS ||--o{ TIMETABLE_VERSIONS : generates
    TIMETABLE_VERSIONS ||--o{ TIMETABLE_SESSIONS : contains
    COURSES ||--o{ COURSE_OFFERINGS : offers
    COURSE_OFFERINGS ||--o{ COURSE_COMPONENTS : divides
    COURSE_COMPONENTS ||--o{ SCHEDULING_REQUIREMENTS : generates
    SCHEDULING_REQUIREMENTS ||--o{ TIMETABLE_SESSIONS : realizes
    ROOMS ||--o{ TIMETABLE_SESSIONS : hosts
    FACULTY ||--o{ SESSION_FACULTY : assigned
    STUDENT_GROUPS ||--o{ SESSION_STUDENT_GROUPS : attends
```

---

### 2. Primary Entities & Tables

#### 2.1 Academic Structure
- **`departments`:** Engineering departments (`IT`, `CSE`, `MECH`, `CIVIL`, `ELECT`, `ETC`).
- **`academic_years`:** Calendar cycles (e.g. `2026-27 SEM-I`, `2027-28 SEM-II`).
- **`faculty`:** Teaching faculty members, primary codes, full names, appointment types (`CORE`, `ADJUNCT`, `VISITING`), and leave status.
- **`rooms`:** Classrooms and laboratories with seating capacity, exclusive department assignments, and capability tags (`CLASSROOM`, `LABORATORY`, `COMPUTING_CENTER`, `DRAWING_HALL`).

#### 2.2 Student Group Hierarchy
- **`student_groups`:** Cohorts (`FULL_COHORT`, e.g. `SY`, `TY`), practical batches (`PRACTICAL_BATCH`, e.g. `I1`, `I2`, `M1`, `M2`), and elective groups (`ELECTIVE_GROUP`, e.g. `PE1`, `PE2`).
- **`student_group_memberships`:** Parent-child directed acyclic graph defining which practical batches and elective tracks belong to which parent cohort.

#### 2.3 Curriculum & Load Requirements
- **`courses`:** Course code (`course_code`) and title (`course_title`).
- **`course_offerings`:** Maps a course to an academic cycle and student group.
- **`course_components`:** Component breakdown (`THEORY`, `PRACTICAL`, `TUTORIAL`, `PROJECT`) with weekly hour allocations.
- **`teaching_allocations`:** Instructor assignments linking faculty members to specific course components and student batches.
- **`scheduling_requirements`:** Atomic units of scheduling fed into the CP-SAT solver (e.g. Session 1 of 4 for Lecture, or 2-hour lab block for Batch I1).
- **`elective_tracks` & `elective_options`:** Configuration for Program Electives and Open Electives requiring synchronized time slots.
- **`central_slots` & `central_slot_scopes`:** Institutional fixed windows (e.g. MDM, Campus Placements).

#### 2.4 Timetable Generation & Storage
- **`timetable_projects`:** Administrative workspaces linking load sheets, department configurations, and version histories.
- **`timetable_versions`:** Versioned generation runs tracking solver outcomes (`OPTIMAL`, `FEASIBLE`, `INFEASIBLE`), execution runtime, publication status, and validation results.
- **`timetable_sessions`:** Scheduled events containing `day_of_week`, `start_time`, `end_time`, `duration_minutes`, `room_id`, and `lock_type`.
- **`session_faculty`:** Junction mapping assigned faculty to timetable sessions.
- **`session_student_groups`:** Junction mapping attending student cohorts or batches to timetable sessions.
- **`scheduling_rules`:** Formalized constraints extracted from user feedback and institutional axioms (`RuleScope.GLOBAL` vs `RuleScope.DATASET_SPECIFIC`).

