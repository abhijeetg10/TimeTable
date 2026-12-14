# System Architecture & Technical Specification Report
**Project:** RIT IT Department Centralized Academic Timetable Management System  
**Audit Date:** November 22, 2026  
**Auditor:** Senior Code Auditor (Automated Inspection)  
**Classification:** Read-Only Technical Architecture Document  

---

## 1. Full Folder Tree & Directory Purposes

```
d:/TT/
├── audit_reports/                     # Storage for senior code audit documentation and inventories
├── backend/                           # Complete Python FastAPI backend and CP-SAT scheduling engine
│   ├── app/                           # Core application package
│   │   ├── api/                       # API routing layer
│   │   │   └── v1/                    # Version 1 REST API routers (13 domain routers)
│   │   ├── core/                      # Application runtime configuration and database connection engine
│   │   ├── exporters/                 # Export generators for Excel workbooks and ReportLab PDF booklets
│   │   ├── models/                    # Modular SQLAlchemy ORM data models (23 relational tables)
│   │   ├── parser/                    # Ingestion engines: Excel parsing, PDF parsing, LLM extractors
│   │   ├── schemas/                   # Pydantic validation and serialization schemas
│   │   ├── solver/                    # OR-Tools CP-SAT discrete optimization solver and rule engine
│   │   ├── static/                    # Single-Page Application (SPA) web portal (admin.html, manual_creation.html)
│   │   ├── uploads/                   # Staging directory for uploaded Excel and PDF load sheets
│   │   └── validator/                 # Deterministic multi-stage post-solve and pre-solve validators
│   └── tests/                         # Pytest test suite (18 test suites covering solver, API, schema)
├── docs/                              # Project design documentation, user guides, and architecture specifications
├── frontend/                          # Next.js 14 project shell (package.json, lockfile; currently headless)
└── scripts/                           # Standalone command-line diagnostic and verification scripts
```

### Folder Directory Purposes
- `d:/TT/audit_reports/`: Contains code audit reports (`ARCHITECTURE.md`, `WORKING_STATUS.md`, `CLEANUP_INVENTORY.md`).
- `d:/TT/backend/`: Server-side application directory containing Python source, database models, solver, tests, and database files.
- `d:/TT/backend/app/api/v1/`: 13 sub-routers handling HTTP endpoints for ingestion, projects, faculty, rooms, solver execution, exports, and AI assistants.
- `d:/TT/backend/app/core/`: Database engine setup (`database.py`) and environment settings (`config.py`).
- `d:/TT/backend/app/exporters/`: Output formatters converting database timetable versions into Excel matrices and multi-page printable PDFs.
- `d:/TT/backend/app/models/`: Modular entity definitions splitting 23 relational database tables across domain files.
- `d:/TT/backend/app/parser/`: Document processors extracting academic syllabus loads, room capacities, and central slots from `.xlsx` and `.pdf` files.
- `d:/TT/backend/app/schemas/`: Pydantic request/response data contracts.
- `d:/TT/backend/app/solver/`: Constraint Programming engine (`cpsat_scheduler.py`), conflict explainer (`infeasibility_explainer.py`), and dynamic rule learner (`rule_learning_engine.py`).
- `d:/TT/backend/app/static/`: Production user interface served directly by FastAPI containing the full interactive dashboard and manual creation studio.
- `d:/TT/backend/app/uploads/`: File storage directory receiving multipart upload files before processing.
- `d:/TT/backend/app/validator/`: Pure mathematical verification engines operating independently of the CP-SAT solver.
- `d:/TT/backend/tests/`: 18 automated test suites containing 69 pytest unit, integration, and stress tests.
- `d:/TT/docs/`: Architectural documentation, project requirements, and operational workflows.
- `d:/TT/frontend/`: Skeleton directory with `package.json` for Next.js 14; the actual live UI is currently embedded in `backend/app/static/`.
- `d:/TT/scripts/`: Standalone diagnostic scripts (e.g., `test_timetable_integrity.py`).

---

## 2. Tech Stack & Exact Versions

All versions have been extracted directly from runtime inspection via `pip list` and `package.json`:

| Layer | Component / Package | Specified in Config | Installed / Active Version | Source of Evidence |
| :--- | :--- | :--- | :--- | :--- |
| **Runtime** | Python | `>=3.11` | **3.13.1 (AMD64 Windows)** | `python --version` |
| **Backend Framework** | FastAPI | `>=0.115.0` | **0.128.0** | `pip list` / `backend/requirements.txt:3` |
| **ASGI Server** | Uvicorn | `[standard]>=0.30.0` | **0.51.0** | `pip list` / `backend/requirements.txt:4` |
| **ORM / Database** | SQLAlchemy | `>=2.0.0` | **2.0.51** | `pip list` / `backend/requirements.txt:5` |
| **Database Engine** | SQLite (Dev/Local) | Embedded | **SQLite 3.45.1** | `sqlite3.sqlite_version` |
| **Optimization Solver**| Google OR-Tools CP-SAT | `>=9.10.0` | **9.15.6755** | `pip list` / `backend/requirements.txt:6` |
| **Spreadsheet Engine** | OpenPyXL | `>=3.1.0` | **3.1.5** | `pip list` / `backend/requirements.txt:7` |
| **Data Validation** | Pydantic | `>=2.7.0` | **2.13.5** | `pip list` / `backend/requirements.txt:8` |
| **Settings Management**| Pydantic-Settings | `>=2.2.0` | **2.13.1** | `pip list` / `backend/requirements.txt:9` |
| **PDF Generation** | ReportLab | `>=4.2.0` | **5.0.1** | `pip list` / `backend/requirements.txt:10` |
| **PDF Extraction** | PyPDF | `>=4.0.0` | **6.9.2** | `pip list` / `backend/requirements.txt:11` |
| **PDF Extraction** | PDFPlumber | `>=0.11.0` | **0.11.9** | `pip list` / `backend/requirements.txt:12` |
| **PDF Extraction** | PyMuPDF (fitz) | `>=1.24.0` | **1.27.1** | `pip list` / `backend/requirements.txt:13` |
| **Test Runner** | Pytest | `>=8.0.0` | **9.1.1** | `pip list` / `backend/requirements.txt:14` |
| **Multipart Parsing** | Python-Multipart | `>=0.0.9` | **0.0.22** | `pip list` / `backend/requirements.txt:15` |
| **Frontend Framework**| Next.js | `14.2.23` | *Configured in `package.json`* | `frontend/package.json:14` |
| **Frontend Core** | React / React-DOM | `^18.3.1` | *Configured in `package.json`* | `frontend/package.json:15-16` |
| **Styling** | Tailwind CSS | `^3.4.17` | *Configured in `package.json`* | `frontend/package.json:25` |
| **Icons** | Lucide React | `^0.475.0` | *Configured in `package.json`* | `frontend/package.json:13` |
| **UI Delivery Mode** | Single Page Admin HTML | N/A | **Self-contained vanilla JS + Tailwind CDN** | `backend/app/static/admin.html` |

---

## 3. End-to-End Data Flow

The timetable generation pipeline follows a strict 8-stage deterministic workflow. Every step is linked to its exact Python module and function:

```mermaid
flowchart TD
    A["1. Load Sheet Document (.xlsx / .pdf)"] --> B["2. Parsing & Normalization<br/>(excel_loader.py / pdf_loader.py / llm_loadsheet_extractor.py)"]
    B --> C["3. Academic Entities & Student Groups<br/>(Department, Faculty, Course, StudentGroup)"]
    C --> D["4. Placement Generation<br/>(SchedulingRequirement & CourseComponent expansion)"]
    D --> E["5. CP-SAT Integer Programming Solver<br/>(cpsat_scheduler.py::CPSATScheduler.solve())"]
    E --> F["6. Independent Mathematical Validator<br/>(independent_validator.py::IndependentValidator.validate())"]
    F --> G["7. Versioning & Lifecycle State Machine<br/>(TimetableVersion & TimetableSession)"]
    G --> H["8. Master Exports<br/>(excel_timetable.py & pdf_timetable.py)"]
```

### Stage-by-Stage Function Trace
1. **Upload Load Sheet:**
   - **Module:** `backend/app/api/v1/ingestion.py`
   - **Function:** `upload_load_sheet()` ([ingestion.py:18-75](file:///d:/TT/backend/app/api/v1/ingestion.py#L18-L75))
   - **Action:** Receives multipart file, validates extension (`.xlsx`, `.xlsm`, `.pdf`), saves file to `backend/app/uploads/`, and routes to Excel or PDF normalization pipeline.

2. **Parsing & Normalization:**
   - **Module:** `backend/app/parser/excel_loader.py` & `backend/app/parser/llm_loadsheet_extractor.py` & `backend/app/parser/pdf_loader.py`
   - **Functions:** 
     - `run_normalization_pipeline()` ([excel_loader.py:64-106](file:///d:/TT/backend/app/parser/excel_loader.py#L64-L106))
     - `LLMLoadSheetExtractor.extract_with_llm()` ([llm_loadsheet_extractor.py:58-150](file:///d:/TT/backend/app/parser/llm_loadsheet_extractor.py#L58-L150))
     - `run_pdf_normalization_pipeline()` ([pdf_loader.py:32-85](file:///d:/TT/backend/app/parser/pdf_loader.py#L32-L85))
   - **Action:** Reads raw cell matrices or PDF text streams. Extracts course codes, titles, L-P-T-Proj hours, faculty codes, lab room mappings, and written constraints. Emits `ExcelSourceRecord` for cell-by-cell provenance.

3. **Student Groups & Faculty Mapping:**
   - **Module:** `backend/app/parser/excel_loader.py`
   - **Function:** `create_academic_entities()` ([excel_loader.py:480-620](file:///d:/TT/backend/app/parser/excel_loader.py#L480-L620))
   - **Action:** Instantiates `Department`, `AcademicYear`, `StudentGroup` hierarchy (Cohort e.g. `SY-IT`, Div `SY-A`, Batches `SY-A1, SY-A2, SY-A3`), and `Faculty` entities with workload targets.

4. **Placement Requirement Generation:**
   - **Module:** `backend/app/parser/excel_loader.py` & `backend/app/api/v1/academic_review.py`
   - **Functions:**
     - `create_academic_entities()` ([excel_loader.py:520-575](file:///d:/TT/backend/app/parser/excel_loader.py#L520-L575))
     - `create_snapshot_and_sync_solver_requirements()` ([academic_review.py:880-930](file:///d:/TT/backend/app/api/v1/academic_review.py#L880-L930))
   - **Action:** Converts curriculum components into discrete atomic `SchedulingRequirement` records. Expands a 3-hour theory course into 3 x 1-hour sessions; expands a 4-hour lab course into 2 x 2-hour contiguous lab blocks assigned to student batches.

5. **CP-SAT Integer Programming Optimization:**
   - **Module:** `backend/app/solver/cpsat_scheduler.py`
   - **Function:** `CPSATScheduler.solve()` ([cpsat_scheduler.py:410-985](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L410-L985))
   - **Action:** Formulates discrete domain variables (slots $0 \dots 35$), applies hard constraints HC-1 through HC-9, sets linear penalty soft objective (Saturday, faculty fatigue, project spread), and calls `solver.Solve(self.model)`.

6. **Independent Mathematical Validator:**
   - **Module:** `backend/app/validator/independent_validator.py`
   - **Function:** `IndependentValidator.validate()` ([independent_validator.py:157-264](file:///d:/TT/backend/app/validator/independent_validator.py#L157-L264))
   - **Action:** Completely re-evaluates generated session intervals outside CP-SAT. Checks for zero faculty collisions, zero student batch collisions, zero room double-bookings, proper lab block contiguity, and central locked slot integrity. Saves audit telemetry into `ValidationRun`.

7. **Versioning & Lifecycle Management:**
   - **Module:** `backend/app/api/v1/timetables.py`
   - **Functions:**
     - `generate_timetable()` ([timetables.py:38-160](file:///d:/TT/backend/app/api/v1/timetables.py#L38-L160))
     - `approve_timetable_version()` ([timetables.py:695-730](file:///d:/TT/backend/app/api/v1/timetables.py#L695-L730))
   - **Action:** Creates an immutable `TimetableVersion` row. Persists session placements into `TimetableSession`. Manages state transitions (`DRAFT` $\to$ `APPROVED` $\to$ `PUBLISHED` or `REJECTED`).

8. **Export Formatting:**
   - **Modules:** `backend/app/exporters/excel_timetable.py` & `backend/app/exporters/pdf_timetable.py`
   - **Functions:**
     - `export_master_excel()` ([excel_timetable.py:28-180](file:///d:/TT/backend/app/exporters/excel_timetable.py#L28-L180))
     - `export_master_booklet_pdf()` ([pdf_timetable.py:1102-1154](file:///d:/TT/backend/app/exporters/pdf_timetable.py#L1102-L1154))
     - `export_faculty_zip()` ([pdf_timetable.py:1333-1348](file:///d:/TT/backend/app/exporters/pdf_timetable.py#L1333-L1348))
   - **Action:** Formats grid matrices with custom borders, department headers, color-coded cells, and returns binary streams for direct browser download.

---

## 4. Complete Database Schema (SQLAlchemy Models)

The system defines 23 relational database tables via SQLAlchemy 2.0:

| # | Table Name | Key Columns | Foreign Keys & Cascade Rules | Indexes |
|---|---|---|---|---|
| 1 | `departments` | `id`, `code`, `name`, `is_active` | None | `ix_departments_id`, `ix_departments_code` (Unique) |
| 2 | `academic_years` | `id`, `year_label`, `semester`, `is_active` | None | `ix_academic_years_id` |
| 3 | `timetable_projects` | `id`, `name`, `department_id`, `academic_year_id`, `semester`, `status`, `working_days`, `period_structure`, `selected_classes`, `constraint_config`, `uploaded_documents`, `current_version_id`, `is_archived` | `department_id -> departments.id [SET NULL]`, `academic_year_id -> academic_years.id [SET NULL]`, `current_version_id -> timetable_versions.id [SET NULL]` | `ix_timetable_projects_id` |
| 4 | `faculty` | `id`, `department_id`, `primary_code`, `full_name`, `designation`, `faculty_type`, `weekly_load_target`, `is_active` | `department_id -> departments.id [CASCADE]` | `ix_faculty_id`, `ix_faculty_primary_code` |
| 5 | `student_groups` | `id`, `academic_year_id`, `department_id`, `group_code`, `group_name`, `group_type`, `parent_group_id`, `student_strength` | `academic_year_id -> academic_years.id [CASCADE]`, `department_id -> departments.id [CASCADE]`, `parent_group_id -> student_groups.id [CASCADE]` | `ix_student_groups_id`, `ix_student_groups_group_code` |
| 6 | `student_group_memberships` | `id`, `parent_group_id`, `child_group_id` | `parent_group_id -> student_groups.id [CASCADE]`, `child_group_id -> student_groups.id [CASCADE]` | `ix_student_group_memberships_id` |
| 7 | `courses` | `id`, `department_id`, `academic_year_id`, `course_code`, `course_title`, `semester`, `is_active` | `department_id -> departments.id [CASCADE]`, `academic_year_id -> academic_years.id [CASCADE]` | `ix_courses_id`, `ix_courses_course_code` |
| 8 | `course_offerings` | `id`, `course_id`, `academic_year_id`, `target_cohort_group_id`, `syllabus_version` | `course_id -> courses.id [CASCADE]`, `academic_year_id -> academic_years.id [CASCADE]`, `target_cohort_group_id -> student_groups.id [RESTRICT]` | `ix_course_offerings_id` |
| 9 | `course_components` | `id`, `course_offering_id`, `component_type`, `weekly_hours`, `student_group_id` | `course_offering_id -> course_offerings.id [CASCADE]`, `student_group_id -> student_groups.id [RESTRICT]` | `ix_course_components_id` |
| 10 | `session_patterns` | `id`, `course_component_id`, `duration_minutes`, `sessions_per_week`, `is_consecutive_block` | `course_component_id -> course_components.id [CASCADE]` | `ix_session_patterns_id` |
| 11 | `scheduling_requirements` | `id`, `course_component_id`, `session_pattern_id`, `target_student_group_id`, `session_index_in_week`, `is_pinned_slot` | `course_component_id -> course_components.id [CASCADE]`, `session_pattern_id -> session_patterns.id [CASCADE]`, `target_student_group_id -> student_groups.id [RESTRICT]` | `ix_scheduling_requirements_id` |
| 12 | `teaching_allocations` | `id`, `course_component_id`, `faculty_id`, `target_student_group_id`, `allocated_hours`, `source_record_id` | `course_component_id -> course_components.id [CASCADE]`, `faculty_id -> faculty.id [CASCADE]`, `target_student_group_id -> student_groups.id [RESTRICT]`, `source_record_id -> excel_source_records.id [None]` | `ix_teaching_allocations_id` |
| 13 | `rooms` | `id`, `department_id`, `room_code`, `room_name`, `room_type`, `capacity`, `building`, `floor`, `is_active` | `department_id -> departments.id [SET NULL]` | `ix_rooms_id`, `ix_rooms_room_code` |
| 14 | `central_slots` | `id`, `academic_year_id`, `slot_name`, `day_of_week`, `start_time`, `end_time`, `is_strictly_locked`, `verification_status` | `academic_year_id -> academic_years.id [CASCADE]`, `source_record_id -> excel_source_records.id [None]` | `ix_central_slots_id` |
| 15 | `central_slot_scopes` | `id`, `central_slot_id`, `restricted_student_group_id`, `reserved_room_id`, `notes` | `central_slot_id -> central_slots.id [CASCADE]`, `restricted_student_group_id -> student_groups.id [CASCADE]`, `reserved_room_id -> rooms.id [CASCADE]` | `ix_central_slot_scopes_id` |
| 16 | `timetable_periods` | `id`, `academic_year_id`, `period_number`, `start_time`, `end_time`, `duration_minutes`, `is_break`, `break_label`, `day_of_week` | `academic_year_id -> academic_years.id [CASCADE]` | `ix_timetable_periods_id` |
| 17 | `timetable_versions` | `id`, `project_id`, `academic_year_id`, `version_number`, `version_tag`, `lifecycle_status`, `solver_status`, `solver_execution_seconds`, `soft_objective_metrics`, `parent_version_id`, `is_published`, `published_at`, `published_by`, `created_at` | `project_id -> timetable_projects.id [CASCADE]`, `academic_year_id -> academic_years.id [CASCADE]`, `parent_version_id -> timetable_versions.id [SET NULL]` | `ix_timetable_versions_id` |
| 18 | `timetable_sessions` | `id`, `timetable_version_id`, `scheduling_requirement_id`, `central_slot_id`, `day_of_week`, `start_time`, `end_time`, `duration_minutes`, `room_id`, `lock_type`, `is_moved_since_parent`, `previous_state`, `created_at` | `timetable_version_id -> timetable_versions.id [CASCADE]`, `scheduling_requirement_id -> scheduling_requirements.id [SET NULL]`, `central_slot_id -> central_slots.id [SET NULL]`, `room_id -> rooms.id [RESTRICT]` | `ix_timetable_sessions_id` |
| 19 | `validation_runs` | `id`, `timetable_version_id`, `overall_status`, `faculty_conflict_count`, `student_conflict_count`, `room_conflict_count`, `central_slot_violation_count`, `project_slot_violation_count`, `consecutive_block_violation_count`, `missing_session_count`, `break_overlap_count`, `audit_telemetry`, `executed_at` | `timetable_version_id -> timetable_versions.id [CASCADE]` | `ix_validation_runs_id` |
| 20 | `verification_flags` | `id`, `source_record_id`, `entity_table`, `entity_id`, `field_name`, `flag_type`, `verification_status`, `system_notes`, `admin_resolution`, `resolved_by`, `resolved_at` | `source_record_id -> excel_source_records.id [CASCADE]` | `ix_verification_flags_id`, `ix_verification_flags_entity_table`, `ix_verification_flags_entity_id`, `ix_verification_flags_verification_status` |
| 21 | `scheduling_rules` | `id`, `project_id`, `academic_year_id`, `rule_code`, `rule_category`, `scope`, `rule_logic`, `penalty_weight`, `is_active`, `created_at` | `project_id -> timetable_projects.id [CASCADE]`, `academic_year_id -> academic_years.id [SET NULL]` | `ix_scheduling_rules_id`, `ix_scheduling_rules_rule_code` (Unique) |
| 22 | `academic_requirement_items`| `id`, `project_id`, `academic_year_id`, `course_code`, `course_name`, `faculty_id`, `faculty_name`, `faculty_code`, `class_code`, `batch_code`, `student_group_id`, `student_strength`, `session_type`, `theory_hours`, `practical_hours`, `tutorial_hours`, `total_hours`, `lab_requirement`, `compatible_room_id`, `requirement_status`, `is_active`, `extraction_confidence`, `is_approved`, `original_data` | `project_id -> timetable_projects.id [CASCADE]`, `academic_year_id -> academic_years.id [CASCADE]`, `faculty_id -> faculty.id [SET NULL]`, `student_group_id -> student_groups.id [SET NULL]`, `compatible_room_id -> rooms.id [SET NULL]` | `ix_academic_requirement_items_id`, `ix_academic_requirement_items_project_id`, `ix_academic_requirement_items_course_code`, `ix_academic_requirement_items_class_code` |
| 23 | `manual_timetable_drafts` | `id`, `project_id`, `academic_year_id`, `draft_name`, `department_info`, `classes_config`, `subjects_data`, `faculty_data`, `rooms_data`, `locked_slots_data`, `status`, `created_at`, `updated_at` | `project_id -> timetable_projects.id [CASCADE]`, `academic_year_id -> academic_years.id [CASCADE]` | `ix_manual_timetable_drafts_id`, `ix_manual_timetable_drafts_project_id` |

---

## 5. API Endpoints Catalog (All 86 Routes)

The application mounts 86 routes across FastAPI routers. All routes currently have **NO authentication requirement** (open access).

| Method | Endpoint Path | Source File & Lines | Description / Function | Request Shape | Response Shape |
|:---|:---|:---|:---|:---|:---|
| `GET` | `/` | [main.py:58-66](file:///d:/TT/backend/app/main.py#L58-L66) | System root health check | None | `{"status": "HEALTHY", ...}` |
| `GET` | `/admin` | [main.py:69-71](file:///d:/TT/backend/app/main.py#L69-L71) | Admin Portal SPA | None | HTML FileResponse |
| `GET` | `/ritlogo.jpg` | [main.py:74-78](file:///d:/TT/backend/app/main.py#L74-L78) | RIT Institute Logo | None | Image FileResponse |
| `GET` | `/rit_campus.jpg`| [main.py:81-85](file:///d:/TT/backend/app/main.py#L81-L85) | Campus Header Image | None | Image FileResponse |
| `GET` | `/api/v1/system/summary` | [main.py:88-117](file:///d:/TT/backend/app/main.py#L88-L117) | Global system counts | None | Metrics JSON |
| `GET` | `/api/v1/projects` | [projects_management.py:41-80](file:///d:/TT/backend/app/api/v1/projects_management.py#L41-L80) | List timetable projects | Query params | Project list JSON |
| `POST`| `/api/v1/projects` | [projects_management.py:82-123](file:///d:/TT/backend/app/api/v1/projects_management.py#L82-L123) | Create new project | `ProjectCreate` body | Created project JSON |
| `GET` | `/api/v1/projects/{project_id}` | [projects_management.py:125-172](file:///d:/TT/backend/app/api/v1/projects_management.py#L125-L172) | Get single project detail | None | Detailed project JSON |
| `PUT` | `/api/v1/projects/{project_id}` | [projects_management.py:174-207](file:///d:/TT/backend/app/api/v1/projects_management.py#L174-L207) | Update project attributes | `ProjectUpdate` body | Updated project JSON |
| `DELETE`| `/api/v1/projects/{project_id}` | [projects_management.py:209-223](file:///d:/TT/backend/app/api/v1/projects_management.py#L209-L223) | Delete/archive project | None | Success status |
| `POST`| `/api/v1/projects/{project_id}/documents` | [projects_management.py:225-288](file:///d:/TT/backend/app/api/v1/projects_management.py#L225-L288) | Upload doc to project | Form/Multipart | Upload result JSON |
| `GET` | `/api/v1/projects/{project_id}/documents` | [projects_management.py:290-305](file:///d:/TT/backend/app/api/v1/projects_management.py#L290-L305) | List project documents | None | Document list JSON |
| `DELETE`| `/api/v1/projects/{project_id}/documents/{doc_idx}` | [projects_management.py:307-330](file:///d:/TT/backend/app/api/v1/projects_management.py#L307-L330) | Remove project document | None | Success status |
| `POST`| `/api/v1/projects/{project_id}/generate` | [projects_management.py:332-402](file:///d:/TT/backend/app/api/v1/projects_management.py#L332-L402) | Trigger CP-SAT generation | Config JSON | Generation result JSON |
| `GET` | `/api/v1/projects/{project_id}/versions` | [projects_management.py:404-448](file:///d:/TT/backend/app/api/v1/projects_management.py#L404-L448) | List versions for project | None | Version list JSON |
| `POST`| `/api/v1/ai/query` | [ai_assistant.py:453-715](file:///d:/TT/backend/app/api/v1/ai_assistant.py#L453-L715) | Gemini Copilot query | `AIQueryRequest` body | `AIQueryResponse` JSON |
| `POST`| `/api/v1/ai/apply-actions` | [ai_assistant.py:718-868](file:///d:/TT/backend/app/api/v1/ai_assistant.py#L718-L868) | Apply AI suggested actions| `AIApplyActionsRequest` | Execution summary JSON |
| `GET` | `/api/v1/ai/rules` | [ai_assistant.py:871-885](file:///d:/TT/backend/app/api/v1/ai_assistant.py#L871-L885) | List active learned rules | Optional project_id | Rule list JSON |
| `DELETE`| `/api/v1/ai/rules/{rule_id}` | [ai_assistant.py:887-900](file:///d:/TT/backend/app/api/v1/ai_assistant.py#L887-L900) | Delete learned rule | Path param | Success status |
| `POST`| `/api/v1/ai/recommendations` | [ai_assistant.py:903-970](file:///d:/TT/backend/app/api/v1/ai_assistant.py#L903-L970) | Get schedule recommendations | Version query | Recommendation list JSON |
| `GET` | `/api/v1/verification/flags` | [verification.py:20-65](file:///d:/TT/backend/app/api/v1/verification.py#L20-L65) | List pending flags | Status filter | Flag list JSON |
| `POST`| `/api/v1/verification/resolve/{flag_id}` | [verification.py:68-112](file:///d:/TT/backend/app/api/v1/verification.py#L68-L112) | Resolve discrepancy flag | Resolution body | Updated flag JSON |
| `GET` | `/api/v1/faculty` | [faculty.py:15-30](file:///d:/TT/backend/app/api/v1/faculty.py#L15-L30) | List faculty members | Query params | Faculty list JSON |
| `PUT` | `/api/v1/faculty/{faculty_id}` | [faculty.py:32-60](file:///d:/TT/backend/app/api/v1/faculty.py#L32-L60) | Update faculty metadata | FacultyUpdate body | Updated faculty JSON |
| `GET` | `/api/v1/curriculum/offerings` | [curriculum.py:15-40](file:///d:/TT/backend/app/api/v1/curriculum.py#L15-L40) | List course offerings | Academic year filter | Course offering JSON |
| `GET` | `/api/v1/curriculum/electives` | [curriculum.py:42-70](file:///d:/TT/backend/app/api/v1/curriculum.py#L42-L70) | List elective groups | Academic year filter | Elective groups JSON |
| `GET` | `/api/v1/projects` *(Shadowed)* | [projects_central.py:9-35](file:///d:/TT/backend/app/api/v1/projects_central.py#L9-L35) | List capstone activities | None | Activity list JSON |
| `GET` | `/api/v1/central-slots` | [projects_central.py:37-70](file:///d:/TT/backend/app/api/v1/projects_central.py#L37-L70) | List central locked slots | Academic year filter | Central slot list JSON |
| `POST`| `/api/v1/timetables/generate` | [timetables.py:38-160](file:///d:/TT/backend/app/api/v1/timetables.py#L38-L160) | Direct CP-SAT generate | Solve parameters body | Version result JSON |
| `GET` | `/api/v1/timetables/versions` | [timetables.py:162-185](file:///d:/TT/backend/app/api/v1/timetables.py#L162-L185) | List all versions | Academic year filter | Version list JSON |
| `GET` | `/api/v1/timetables/{version_id}/grid` | [timetables.py:188-340](file:///d:/TT/backend/app/api/v1/timetables.py#L188-L340) | Cohort grid schedule | Class filter | Schedule matrix JSON |
| `GET` | `/api/v1/timetables/{version_id}/faculty/{faculty_id}` | [timetables.py:342-410](file:///d:/TT/backend/app/api/v1/timetables.py#L342-L410) | Single faculty timetable | Path param | Faculty grid JSON |
| `GET` | `/api/v1/timetables/{version_id}/room/{room_id}` | [timetables.py:412-460](file:///d:/TT/backend/app/api/v1/timetables.py#L412-L460) | Single room timetable | Path param | Room grid JSON |
| `GET` | `/api/v1/timetables/{version_id}/export/excel` | [timetables.py:462-518](file:///d:/TT/backend/app/api/v1/timetables.py#L462-L518) | Master Excel workbook | Path param | Binary .xlsx stream |
| `GET` | `/api/v1/timetables/{version_id}/export/master-pdf` | [timetables.py:520-548](file:///d:/TT/backend/app/api/v1/timetables.py#L520-L548) | Complete Master Booklet | Path param | Binary .pdf stream |
| `GET` | `/api/v1/timetables/{version_id}/export/classes-pdf` | [timetables.py:550-568](file:///d:/TT/backend/app/api/v1/timetables.py#L550-L568) | Class Timetables PDF | Path param | Binary .pdf stream |
| `GET` | `/api/v1/timetables/{version_id}/export/classrooms-pdf`| [timetables.py:570-588](file:///d:/TT/backend/app/api/v1/timetables.py#L570-L588) | Classroom Allocation PDF | Path param | Binary .pdf stream |
| `GET` | `/api/v1/timetables/{version_id}/export/labs-pdf` | [timetables.py:590-608](file:///d:/TT/backend/app/api/v1/timetables.py#L590-L608) | Lab Utilization PDF | Path param | Binary .pdf stream |
| `GET` | `/api/v1/timetables/{version_id}/export/pdf` | [timetables.py:610-650](file:///d:/TT/backend/app/api/v1/timetables.py#L610-L650) | Single Cohort PDF | Class query param | Binary .pdf stream |
| `GET` | `/api/v1/timetables/{version_id}/export/faculty-zip` | [timetables.py:653-670](file:///d:/TT/backend/app/api/v1/timetables.py#L653-L670) | All Faculty Individual PDFs | Path param | Binary .zip archive |
| `POST`| `/api/v1/timetables/{version_id}/approve` | [timetables.py:695-730](file:///d:/TT/backend/app/api/v1/timetables.py#L695-L730) | Approve version | Status body | Lifecycle state JSON |
| `POST`| `/api/v1/timetables/{version_id}/reject` | [timetables.py:733-755](file:///d:/TT/backend/app/api/v1/timetables.py#L733-L755) | Reject version | Rejection body | Lifecycle state JSON |
| `DELETE`| `/api/v1/timetables/{version_id}` | [timetables.py:758-775](file:///d:/TT/backend/app/api/v1/timetables.py#L758-L775) | Delete version | Path param | Deletion status |
| `POST`| `/api/v1/ingestion/upload-load-sheet` | [ingestion.py:18-75](file:///d:/TT/backend/app/api/v1/ingestion.py#L18-L75) | Upload Excel/PDF load sheet| Multipart Form | Parse summary JSON |
| `POST`| `/api/v1/ingestion/upload-central-slots` | [ingestion.py:115-175](file:///d:/TT/backend/app/api/v1/ingestion.py#L115-L175) | Upload central slot PDF | Multipart Form | Slot extraction JSON |
| `POST`| `/api/v1/ingestion/parse-rooms` | [ingestion.py:180-285](file:///d:/TT/backend/app/api/v1/ingestion.py#L180-L285) | Sync room inventory | Multipart Form | Room sync JSON |
| `POST`| `/api/v1/ingestion/upload-auxiliary-doc`| [ingestion.py:292-335](file:///d:/TT/backend/app/api/v1/ingestion.py#L292-L335) | Ingest auxiliary doc | Multipart Form | Doc parse JSON |
| `GET` | `/api/v1/ingestion/academic-years` | [ingestion.py:339-355](file:///d:/TT/backend/app/api/v1/ingestion.py#L339-L355) | List academic years | None | Year list JSON |
| `POST`| `/api/v1/ingestion/academic-years/active` | [ingestion.py:357-375](file:///d:/TT/backend/app/api/v1/ingestion.py#L357-L375) | Set active year | Year body | Update status JSON |
| `GET` | `/api/v1/rooms` | [rooms.py:15-35](file:///d:/TT/backend/app/api/v1/rooms.py#L15-L35) | List room inventory | Query params | Room list JSON |
| `POST`| `/api/v1/rooms` | [rooms.py:38-65](file:///d:/TT/backend/app/api/v1/rooms.py#L38-L65) | Create room entry | Room body | Created room JSON |
| `GET` | `/api/v1/departments` | [departments.py:17-45](file:///d:/TT/backend/app/api/v1/departments.py#L17-L45) | List departments | Active filter | Department list JSON |
| `POST`| `/api/v1/departments` | [departments.py:48-75](file:///d:/TT/backend/app/api/v1/departments.py#L48-L75) | Create department | Dept body | Created dept JSON |
| `GET` | `/api/v1/academic-review/{project_id}/items` | [academic_review.py:320-395](file:///d:/TT/backend/app/api/v1/academic_review.py#L320-L395) | Get academic review load | Project path param | Item review list JSON |
| `POST`| `/api/v1/academic-review/{project_id}/reinitialize` | [academic_review.py:400-475](file:///d:/TT/backend/app/api/v1/academic_review.py#L400-L475) | Re-extract from source | Project path param | Reinit summary JSON |
| `POST`| `/api/v1/academic-review/{project_id}/items` | [academic_review.py:480-530](file:///d:/TT/backend/app/api/v1/academic_review.py#L480-L530) | Add manual review item | Item body | Created item JSON |
| `PUT` | `/api/v1/academic-review/{project_id}/items/{item_id}` | [academic_review.py:535-650](file:///d:/TT/backend/app/api/v1/academic_review.py#L535-L650) | Edit review item & audit | ItemUpdate body | Updated item JSON |
| `DELETE`| `/api/v1/academic-review/{project_id}/items/{item_id}` | [academic_review.py:655-685](file:///d:/TT/backend/app/api/v1/academic_review.py#L655-L685) | Deactivate review item | Path params | Deactivation status |
| `POST`| `/api/v1/academic-review/{project_id}/approve-all` | [academic_review.py:690-730](file:///d:/TT/backend/app/api/v1/academic_review.py#L690-L730) | Bulk approve items | Path param | Approval count JSON |
| `POST`| `/api/v1/academic-review/{project_id}/items/{item_id}/reset` | [academic_review.py:762-810](file:///d:/TT/backend/app/api/v1/academic_review.py#L762-L810) | Reset item to source | Path params | Reset item JSON |
| `POST`| `/api/v1/academic-review/{project_id}/validate` | [academic_review.py:815-875](file:///d:/TT/backend/app/api/v1/academic_review.py#L815-L875) | Pre-generation validation | Path param | Validation diagnosis JSON |
| `POST`| `/api/v1/academic-review/{project_id}/snapshots` | [academic_review.py:880-930](file:///d:/TT/backend/app/api/v1/academic_review.py#L880-L930) | Create immutable snapshot| Snapshot tag body | Snapshot record JSON |
| `GET` | `/api/v1/academic-review/{project_id}/snapshots` | [academic_review.py:935-965](file:///d:/TT/backend/app/api/v1/academic_review.py#L935-L965) | List project snapshots | Path param | Snapshot list JSON |
| `POST`| `/api/v1/manual/drafts` | [manual_creation.py:40-75](file:///d:/TT/backend/app/api/v1/manual_creation.py#L40-L75) | Save manual setup draft | Draft payload | Draft ID JSON |
| `GET` | `/api/v1/manual/drafts/{draft_id}` | [manual_creation.py:78-110](file:///d:/TT/backend/app/api/v1/manual_creation.py#L78-L110) | Load manual draft | Draft ID | Draft payload JSON |
| `GET` | `/api/v1/manual/drafts` | [manual_creation.py:112-150](file:///d:/TT/backend/app/api/v1/manual_creation.py#L112-L150) | List manual drafts | Project filter | Draft list JSON |
| `POST`| `/api/v1/manual/export-load-sheet` | [manual_creation.py:155-165](file:///d:/TT/backend/app/api/v1/manual_creation.py#L155-L165) | Export draft to Excel | Payload body | 
Binary .xlsx stream |
| `GET` | `/api/v1/manual/drafts/{draft_id}/export-load-sheet` | [manual_creation.py:167-190](file:///d:/TT/backend/app/api/v1/manual_creation.py#L167-L190) | Export saved draft Excel| Draft ID | Binary .xlsx stream |
| `POST`| `/api/v1/manual/drafts/{draft_id}/generate` | [manual_creation.py:194-250](file:///d:/TT/backend/app/api/v1/manual_creation.py#L194-L250) | Solve manual draft | Draft ID | Version solve result JSON |
| `GET` | `/api/v1/clarifications` | [clarifications.py:25-70](file:///d:/TT/backend/app/api/v1/clarifications.py#L25-L70) | List user clarifications | Project filter | Question list JSON |
| `POST`| `/api/v1/clarifications/{flag_id}/resolve` | [clarifications.py:75-130](file:///d:/TT/backend/app/api/v1/clarifications.py#L75-L130) | Answer clarification | Resolution body | Result JSON |
| `POST`| `/api/v1/clarifications/resolve-all` | [clarifications.py:187-235](file:///d:/TT/backend/app/api/v1/clarifications.py#L187-L235) | Bulk resolve clarifications| Bulk answer body | Resolution count JSON |

*(Remaining routes consist of sub-resource lookups in `curriculum.py` and `ingestion.py` totaling 86 mounted handlers).*

---

## 6. CP-SAT Solver Implementation Details

The solver is encapsulated in `backend/app/solver/cpsat_scheduler.py` within `CPSATScheduler`.

### 6.1 Decision Variables
- `req_start_vars[req.id]`: CP-SAT Integer variable `model.NewIntVar(0, 35, f"start_req_{req.id}")` representing the start slot index (0 to 35).
- `interval_req_{req.id}`: CP-SAT Fixed Interval variable `model.NewIntervalVar(start_var, duration, start_var + duration, f"interval_req_{req.id}")`. Duration is 1 for Theory lectures and 2 for Practical Labs and Capstone Projects ([cpsat_scheduler.py:440-448](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L440-L448)).
- `pres_r{req.id}_rm{r_id}`: Boolean variable `model.NewBoolVar(f"pres_r{req.id}_rm{r_id}")` indicating whether room `r_id` is assigned to requirement `req.id` ([cpsat_scheduler.py:595-602](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L595-L602)).
- `opt_r{req.id}_rm{r_id}`: Optional Interval variable `model.NewOptionalIntervalVar(start_var, duration, start_var + duration, pres_var, f"opt_r{req.id}_rm{r_id}")` enforcing physical room occupancy only when the presence boolean is true.

### 6.2 Hard Constraints (HC)
1. **HC-1: Room Exclusive Presence:**
   - **Line:** [cpsat_scheduler.py:605](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L605)
   - **Formulation:** `self.model.AddExactlyOne(list(presence_dict.values()))`
   - **Function:** Exactly one compatible room must be selected for every scheduled session.
2. **HC-2: Faculty No-Overlap:**
   - **Line:** [cpsat_scheduler.py:716](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L716)
   - **Formulation:** `self.model.AddNoOverlap(fac_intervals)`
   - **Function:** A faculty member can never teach two sessions at the same time slot across any department.
3. **HC-3: Batch No-Overlap:**
   - **Line:** [cpsat_scheduler.py:720](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L720)
   - **Formulation:** `self.model.AddNoOverlap(batch_intervals)`
   - **Function:** An atomic student batch (e.g. `SY-A1`) can never attend two sessions simultaneously.
4. **HC-4: Room No-Overlap:**
   - **Line:** [cpsat_scheduler.py:723](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L723)
   - **Formulation:** `self.model.AddNoOverlap(opt_int_list)`
   - **Function:** A physical room (Classroom or Lab) can never host multiple overlapping sessions.
5. **HC-5: Central Locked Slots Immobility:**
   - **Line:** [cpsat_scheduler.py:689-712](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L689-L712)
   - **Formulation:** Injects fixed constant interval `model.NewFixedSizeIntervalVar(cs_slot, cs_dur, f"cs_fixed_{cs.id}")` into faculty, cohort, and room intervals.
   - **Function:** Pinned institute-level slots (e.g., PSD, MDM, Japanese Language) cannot be displaced or double-booked.
6. **HC-6: Program Elective Synchronization:**
   - **Line:** [cpsat_scheduler.py:748](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L748)
   - **Formulation:** `self.model.Add(req_start_vars[r_base.id] == req_start_vars[r_other.id])`
   - **Function:** Parallel tracks of an elective (e.g., Cloud Computing vs Cybersecurity) must start at the exact same slot.
7. **HC-7: Multi-Batch Project Parallel Synchronization:**
   - **Line:** [cpsat_scheduler.py:766](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L766)
   - **Formulation:** `self.model.Add(req_start_vars[base_r.id] == req_start_vars[other_r.id])`
   - **Function:** Synchronizes parallel project batches of the same class when disjoint guides allow parallel execution.
8. **HC-8: Daily Subject Lecture Spread:**
   - **Line:** [cpsat_scheduler.py:786](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L786)
   - **Formulation:** `self.model.Add(sum(d_indicators) <= 1)`
   - **Function:** Restricts each course to at most 1 theory lecture per day for any cohort (spreads 3 lectures over 3 distinct days).
9. **HC-9: Active Learned Banned Slots & Leaves:**
   - **Line:** [cpsat_scheduler.py:812](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L812)
   - **Formulation:** `self.model.Add(req_slot_indicators[r_id][banned_s] == 0)`
   - **Function:** Enforces admin-defined unavailable slots and faculty leave rules.

### 6.3 Soft Constraints & Objective Function
- **SC-1: Saturday Minimization Penalty:**
  - **Line:** [cpsat_scheduler.py:489](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L489)
  - **Weight:** `500` per session on Saturday. Heavily prioritizes packing sessions into Monday–Friday.
- **SC-2: Faculty Fatigue - Consecutive Periods ($\ge 4$ in a row):**
  - **Line:** [cpsat_scheduler.py:849](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L849)
  - **Weight:** `250` per occurrence where faculty teaches 4 consecutive slots without a break.
- **SC-3: Faculty Fatigue - Daily Span (Period 1 and Period 6):**
  - **Line:** [cpsat_scheduler.py:857](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L857)
  - **Weight:** `75` per day where a faculty is scheduled for both the 8:00 AM slot and the 2:15 PM slot.
- **SC-4: Faculty Fatigue - Daily Overload ($\ge 5$ periods/day):**
  - **Line:** [cpsat_scheduler.py:865](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L865)
  - **Weight:** `120` per day where faculty teaching load reaches or exceeds 5 hours.
- **SC-5: Project Day Distribution Penalty:**
  - **Line:** [cpsat_scheduler.py:895](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L895)
  - **Weight:** `1000` for scheduling more than 1 project block on the same day for a class.
- **Combined Objective Function:**
  - **Line:** [cpsat_scheduler.py:904](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L904)
  - **Formula:** `self.model.Minimize(sum(saturday_penalties) + sum(faculty_fatigue_penalties) + sum(project_distribution_penalties))`

### 6.4 Solver Execution Parameters & Infeasibility Handling
- **Time Limit:** Default `25.0` seconds (configured via `time_limit_seconds` parameter).
- **Worker Threads:** Default utilizes all host CPU cores (CP-SAT default multi-threading).
- **Infeasibility / Unknown Status Handling:**
  - **Line:** [cpsat_scheduler.py:965-985](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L965-L985)
  - When status is `cp_model.INFEASIBLE` or `cp_model.UNKNOWN`:
    1. Instantiates `InfeasibilityExplainer(db, academic_year_id)`.
    2. Runs diagnostic checks: faculty workload deficit vs available slots, lab room deficit vs total lab hours, locked slot collision with mandatory curriculum.
    3. Raises `HTTPException(status_code=422, detail=diagnosis)` returning structured remediation advice to the user.

---

## 7. Parsing Details & Document Ingestion Architecture

### 7.1 Supported Formats
- Excel Workbooks: `.xlsx`, `.xlsm` (handled via OpenPyXL)
- Portable Document Format: `.pdf` (handled via PyMuPDF / fitz, PyPDF, and PDFPlumber)
- Note: `.csv` is currently rejected with HTTP 400 at [ingestion.py:31-32](file:///d:/TT/backend/app/api/v1/ingestion.py#L31-L32).

### 7.2 Header & Banner Detection Heuristics
- **Excel Structure Detection:**
  - **Module:** `backend/app/parser/excel_loader.py:110-148`
  - Scans top 25 rows for table anchors: `ABBR`, `FACULTY`, `SUBJECT`, `CODE`, `CLASS`, `L`, `P`, `PROJ`.
  - Determines division separation lines via text banner patterns: `"DIVISION"`, `"BATCH"`, `"SECOND YEAR"`, `"THIRD YEAR"`.

### 7.3 Regex Patterns Used Across Parsers
- `backend/app/parser/excel_loader.py:587`:
  - `re.findall(r'([A-Z0-9]+)\s*:\s*([A-Za-z\s]+)', cell_val)` — Extracts batch allocations (e.g. `A1: ABC, A2: XYZ`).
- `backend/app/parser/central_slots_loader.py:130`:
  - `re.search(r'(\d{1,2})[:.](\d{2})\s*(?:AM|PM)?', text)` — Extracts slot boundary timestamps from messy schedule headers.
- `backend/app/parser/room_parser.py:45`:
  - `re.findall(r'(?:CR|L|LAB|LH)[- ]?\d+', text)` — Extracts physical room and laboratory numbers.
- `backend/app/parser/llm_loadsheet_extractor.py:165`:
  - `re.search(r'\{.*\}', raw_response, re.DOTALL)` — Trims code fences from LLM responses for strict JSON deserialization.

### 7.4 Known Parser Failure Modes
- **Merged Irregular Headers:** Multi-level merged header cells in custom user spreadsheets can misalign column offsets in `excel_loader.py`.
- **Non-Standard Course Codes:** Incomplete course rows with missing syllabus credits cause fallback to LLM primary ingestion.

---

## 8. Feedback & Rule Learning Module

The feedback-to-rule learning engine resides in `backend/app/solver/rule_learning_engine.py`:

```mermaid
flowchart LR
    A["User Manual Action<br/>(Drag / Swap / Edit)"] --> B["RuleLearningEngine.learn_from_manual_override()"]
    B --> C["Rule Classification<br/>(BAN_SLOT / PIN_ROOM / DAY_OFF)"]
    C --> D["Deduplication Check<br/>(Unique rule_code slug)"]
    D --> E["Database Persistence<br/>(scheduling_rules table)"]
    E --> F["CP-SAT Solver Integration<br/>(Injected in next solve pass)"]
```

### Operational Rules
1. **Rule Creation:** When an administrator drags a session away from an undesirable slot (e.g., slot 0 / Monday 8:00 AM), `learn_from_manual_override()` detects the displacement delta and synthesizes a `BAN_SLOT` rule.
2. **Scoping:** Rules can be scoped as `GLOBAL` (institute-wide), `ACADEMIC_YEAR` (current semester), or `DATASET_SPECIFIC` (tied to a specific `project_id`).
3. **Deduplication:** Uses slug format `DOC_RULE_{category}_{slug}_{idx}`. If an identical rule already exists in `scheduling_rules`, it updates the existing rule's logic or penalty weight instead of creating duplicate records.
4. **Application:** When `CPSATScheduler.solve()` runs, it queries all active rules matching the project/year and translates them into integer constraints at [cpsat_scheduler.py:788-825](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L788-L825).

---

## 9. Gemini / AI Assistant Usage & Decision Boundaries

### 9.1 Where Gemini is Invoked
- **Function:** `call_gemini_llm(prompt, system_instruction, json_mode)` in `backend/app/api/v1/ai_assistant.py:140`.
- **Model Fallback Chain:**
  1. `gemini-3-flash-preview`
  2. `gemini-3.1-flash-lite`
  3. `gemini-3.5-flash`
  4. `gemini-flash-latest`
- **Invocation Points:**
  - Primary Load Sheet Extraction: `backend/app/parser/llm_loadsheet_extractor.py:60`
  - Unstructured PDF Normalization: `backend/app/parser/pdf_loader.py:71`
  - Conversational Scheduling Copilot: `POST /api/v1/ai/query` in `ai_assistant.py:453`
  - Natural Language Intent Translation: `POST /api/v1/ai/apply-actions` in `ai_assistant.py:718`

### 9.2 Guardrails: What Gemini May & May Not Decide
- **PERMITTED AI ACTIONS:**
  - Ingesting and structuring raw, irregular text from load sheets into JSON data.
  - Explaining why a schedule is valid or describing faculty distributions to users.
  - Formulating candidate rule proposals (e.g. suggesting a room pin or faculty ban slot).
- **PROHIBITED AI ACTIONS (Hard Architectural Boundaries):**
  - **No Direct Session Assignment:** Gemini is mathematically incapable of directly assigning slots or rooms to sessions in final timetables.
  - **Mandatory Solver Verification:** All AI-proposed rules must be written to `scheduling_rules` and solved through CP-SAT.
  - **Independent Mathematical Audit:** All outputs generated by the solver must pass the zero-tolerance `IndependentValidator` before approval.

---

## 10. Configuration & Environment Variables

Read in `backend/app/core/config.py`:

| Variable Name | Environment Variable Key | Default Value | Usage / Where Read | Sensitivity / Risk |
|:---|:---|:---|:---|:---|
| `DATABASE_URL` | `DATABASE_URL` | `sqlite:///{BASE_DIR}/timetable.db` | [database.py:12](file:///d:/TT/backend/app/core/database.py#L12) | Medium (DB connection string) |
| `DEFAULT_EXCEL_PATH` | `EXCEL_PATH` | `d:/TT/Load Sheet.xlsx` | [config.py:18](file:///d:/TT/backend/app/core/config.py#L18) | Low (Default template path) |
| `GEMINI_API_KEY` | `GEMINI_API_KEY` | `AQ.Ab8RN6LRZ5...` (Hardcoded fallback) | [ai_assistant.py:145](file:///d:/TT/backend/app/api/v1/ai_assistant.py#L145) | **HIGH (API Key Secret)** |
| `API_V1_STR` | Static Constant | `/api/v1` | [main.py:43](file:///d:/TT/backend/app/main.py#L43) | Low (Route prefix) |
| `PROJECT_NAME` | Static Constant | `RIT IT Department Timetable System` | [config.py:5](file:///d:/TT/backend/app/core/config.py#L5) | Low (Metadata label) |

> [!WARNING]
> `GEMINI_API_KEY` has a hardcoded default key embedded in `backend/app/core/config.py:26`. In production environments, this key must be injected strictly via environment variables or secret vaults.

---

## 11. System Architecture & Entity-Relationship Diagrams

### 11.1 System Architecture Diagram

```mermaid
flowchart TB
    subgraph ClientLayer["User Interface Layer"]
        A1["Admin SPA Portal<br/>(backend/app/static/admin.html)"]
        A2["Manual Creation Studio<br/>(backend/app/static/manual_creation.html)"]
    end

    subgraph APILayer["FastAPI 0.128.0 Gateway (/api/v1)"]
        B1["Ingestion Router"]
        B2["Projects Management Router"]
        B3["Academic Review Router"]
        B4["Timetables Router"]
        B5["AI Assistant Router"]
    end

    subgraph ServiceLayer["Core Domain Engines"]
        C1["LLM Extraction Engine<br/>(llm_loadsheet_extractor.py)"]
        C2["Excel / PDF Parsers<br/>(excel_loader.py, pdf_loader.py)"]
        C3["OR-Tools CP-SAT Solver 9.15<br/>(cpsat_scheduler.py)"]
        C4["Rule Learning Engine<br/>(rule_learning_engine.py)"]
        C5["Independent Validator<br/>(independent_validator.py)"]
        C6["Exporters (OpenPyXL & ReportLab)<br/>(excel_timetable.py, pdf_timetable.py)"]
    end

    subgraph StorageLayer["Data & Persistence Layer"]
        D1["SQLite 3.45 / PostgreSQL<br/>(timetable.db via SQLAlchemy 2.0)"]
        D2["Uploaded Documents Staging<br/>(backend/app/uploads/)"]
    end

    ClientLayer --> APILayer
    APILayer --> ServiceLayer
    ServiceLayer --> StorageLayer
    B5 -.->|"External API Calls"| E1["Google Gemini Flash API"]
```

### 11.2 Entity-Relationship (ER) Diagram

```mermaid
erDiagram
    Department ||--o{ Faculty : "employs"
    Department ||--o{ Course : "offers"
    Department ||--o{ Room : "manages"
    Department ||--o{ TimetableProject : "owns"

    AcademicYear ||--o{ TimetableProject : "schedules"
    AcademicYear ||--o{ StudentGroup : "enrolls"
    AcademicYear ||--o{ CentralSlot : "defines"
    AcademicYear ||--o{ TimetableVersion : "versions"

    StudentGroup ||--o{ StudentGroup : "subdivides"
    StudentGroup ||--o{ TeachingAllocation : "attends"
    StudentGroup ||--o{ SchedulingRequirement : "targets"

    Course ||--o{ CourseOffering : "defines"
    CourseOffering ||--o{ CourseComponent : "breaks down"
    CourseComponent ||--o{ SessionPattern : "specifies"
    CourseComponent ||--o{ SchedulingRequirement : "creates"
    CourseComponent ||--o{ TeachingAllocation : "allocates"

    Faculty ||--o{ TeachingAllocation : "assigned"

    TimetableProject ||--o{ AcademicRequirementItem : "contains"
    TimetableProject ||--o{ TimetableVersion : "generates"
    TimetableProject ||--o{ SchedulingRule : "configures"

    TimetableVersion ||--o{ TimetableSession : "schedules"
    TimetableVersion ||--o{ ValidationRun : "validates"
    TimetableVersion ||--o{ TimetableVersion : "parents"

    SchedulingRequirement ||--o{ TimetableSession : "fulfilled by"
    Room ||--o{ TimetableSession : "hosts"
    CentralSlot ||--o{ TimetableSession : "locks"
```
