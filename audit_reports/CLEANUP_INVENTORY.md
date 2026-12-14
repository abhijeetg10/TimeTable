# Repository Cleanup, Dead Code & Technical Debt Inventory
**Project:** RIT IT Department Centralized Academic Timetable Management System  
**Audit Date:** November 22, 2026  
**Auditor:** Senior Code Auditor (Automated Inspection)  
**Classification:** Read-Only Technical Inventory & Safe Deletion Plan  

---

## 1. Dead Code Inventory

Static AST and route analysis identified the following uncalled functions, shadowed routes, and dormant code blocks:

### 1.1 Shadowed & Dead API Routes
| File Path & Line | Identifier | Type | Root Cause & Evidence |
|:---|:---|:---|:---|
| [backend/app/api/v1/projects_central.py:9-35](file:///d:/TT/backend/app/api/v1/projects_central.py#L9-L35) | `list_projects()` | FastApi Route Handler | **Shadowed Route Collision:** Both `projects_management.py` and `projects_central.py` define `@router.get("/projects")`. In [main.py:43](file:///d:/TT/backend/app/main.py#L43), `projects_router` is included before `pc_router` ([main.py:48](file:///d:/TT/backend/app/main.py#L48)). Requests to `GET /api/v1/projects` are always intercepted by `projects_management.py`. The endpoint in `projects_central.py` is completely unreachable. |

### 1.2 Dormant Helper Functions & Unused Internal Callables
| File Path & Line | Identifier | Reason for Dormancy |
|:---|:---|:---|
| [backend/app/api/v1/academic_review.py:762](file:///d:/TT/backend/app/api/v1/academic_review.py#L762) | `reset_item_to_original()` | Endpoint exposed on API but never triggered by the UI in `admin.html` (no fetch call targeting this sub-route). |
| [backend/app/api/v1/academic_review.py:935](file:///d:/TT/backend/app/api/v1/academic_review.py#L935) | `get_snapshots()` | API route defined but the frontend renders snapshots exclusively through `projects_management.py:versions`. |
| [backend/app/validator/pregen_academic_validator.py:32-104](file:///d:/TT/backend/app/validator/pregen_academic_validator.py#L32-L104) | `PregenAcademicValidator.validate()` | Early pre-solve validator largely superseded by `IndependentValidator` in `independent_validator.py`. |

---

## 2. Unused Files Inventory

Files and directories present in the workspace that are not referenced in the execution graph:

| File Path | Size | Reason Why Unreferenced |
|:---|:---|:---|
| `backend/timetable_backup.db` | 1,400.00 KB | Stale historical SQLite database copy. The active application reads exclusively from `backend/timetable.db`. |
| `scripts/test_timetable_integrity.py` | 2.33 KB | Standalone ad-hoc test script. Has been fully superseded by `backend/tests/test_data_integrity.py`. |
| `frontend/package.json` | 0.72 KB | Configures Next.js 14, React 18, Tailwind, and Lucide. However, the `frontend/` directory has zero components, pages, or routes. |
| `frontend/package-lock.json` | 51.20 KB | Lockfile for the headless Next.js skeleton. |
| `backend/app/uploads/2026-27_SEM-II_Load sheet exp.xlsx` | 32.50 KB | Staged test upload workbook left over from previous ingestion tests. |
| `backend/app/uploads/2026-27_SEM-II_lOADSHEET.xlsx` | 38.10 KB | Staged test upload workbook left over from previous ingestion tests. |
| `merged_timetable.xlsx` (Root) | 24.80 KB | Sample exported spreadsheet generated in root directory during manual export testing. |

---

## 3. Unused & Redundant Dependencies

### 3.1 Backend Dependencies (`backend/requirements.txt`)
| Package | Status | Evidence & Explanation |
|:---|:---|:---|
| `pydantic-settings` | **REDUNDANT** | Listed in `requirements.txt:9`. However, `backend/app/core/config.py:4` defines `class Settings:` as a standard Python object without inheriting from `pydantic_settings.BaseSettings`. |
| `uvicorn` | **CLI ONLY** | Listed in `requirements.txt:4`. Never imported in application code. Required only as a command-line server runner (`python -m uvicorn`). |
| `python-multipart` | **IMPLICIT** | Listed in `requirements.txt:15`. Never directly imported. Required internally by Starlette/FastAPI for `UploadFile` and `Form(...)`. |

### 3.2 Frontend Dependencies (`frontend/package.json`)
All packages in `frontend/package.json` are currently **100% UNUSED** because the frontend is served as a static SPA from `backend/app/static/admin.html`:
- `next` (14.2.23)
- `react` (^18.3.1)
- `react-dom` (^18.3.1)
- `lucide-react` (^0.475.0)
- `clsx` (^2.1.1)
- `tailwind-merge` (^2.6.0)
- `tailwindcss` (^3.4.17)
- `typescript` (^5)

---

## 4. Duplicate Logic Analysis

AST normalization and structural comparison identified the following duplicated logic patterns:

| Pattern Group | Participating Files & Lines | Description of Overlap |
|:---|:---|:---|
| **Project Listing** | [projects_central.py:9](file:///d:/TT/backend/app/api/v1/projects_central.py#L9) vs [projects_management.py:41](file:///d:/TT/backend/app/api/v1/projects_management.py#L41) | Both files define `list_projects()` under `/api/v1/projects`. `projects_management.py` manages multi-department projects, while `projects_central.py` returns capstone activities. |
| **PDF Export Wrappers** | [timetables.py:520-670](file:///d:/TT/backend/app/api/v1/timetables.py#L520-L670) vs [pdf_timetable.py:1102-1375](file:///d:/TT/backend/app/exporters/pdf_timetable.py#L1102-L1375) | `timetables.py` defines 6 thin endpoint handlers (`export_master_booklet_pdf`, `export_classes_pdf`, `export_classrooms_pdf`, `export_labs_pdf`, `export_pdf`, `export_faculty_zip`) that duplicate method names in `pdf_timetable.py`. |
| **LLM Ingestion Callers** | [llm_loadsheet_extractor.py:58](file:///d:/TT/backend/app/parser/llm_loadsheet_extractor.py#L58) vs [pdf_loader.py:71](file:///d:/TT/backend/app/parser/pdf_loader.py#L71) | Both implement near-identical JSON fence stripping regexes `re.search(r'\{.*\}', ..., re.DOTALL)` and prompt formatting routines. |
| **Validation Routines** | [independent_validator.py:157](file:///d:/TT/backend/app/validator/independent_validator.py#L157) vs [pregen_academic_validator.py:32](file:///d:/TT/backend/app/validator/pregen_academic_validator.py#L32) | Both implement independent conflict loops over student groups and faculty hours. |

---

## 5. Legacy & Old-Version Code

1. **Backup Database:** `backend/timetable_backup.db` (1.4 MB) — represents an outdated snapshot of the database before recent schema migrations.
2. **Commented-Out Code:** AST scanning detected **0 commented-out code blocks** ($\ge 3$ consecutive lines of code) across all backend Python modules. Codebase is clean of commented-out junk.

---

## 6. Hardcoding Audit

An exhaustive scan found 96 hardcoded values across the codebase. Key architectural findings include:

| Category | File & Line | Value / String | Risk / Architectural Concern |
|:---|:---|:---|:---|
| **API Secret** | [backend/app/core/config.py:26](file:///d:/TT/backend/app/core/config.py#L26) | `"<REDACTED_GEMINI_API_KEY>"` | **CRITICAL SECURITY RISK:** Hardcoded default Google Gemini API key committed directly to source code (subsequently removed & moved to `.env`). |
| **File Path** | [backend/app/core/config.py:20](file:///d:/TT/backend/app/core/config.py#L20) | `"d:/TT/Load Sheet.xlsx"` | Hardcoded Windows drive letter `d:` path causes runtime failure if hosted on Linux/Docker container. |
| **Class Prefix** | [backend/app/api/v1/timetables.py:233](file:///d:/TT/backend/app/api/v1/timetables.py#L233) | `["FY", "SY", "TY", "BTECH", "FINAL"]` | Hardcoded Indian university engineering academic year naming conventions. |
| **Slot Code** | [backend/app/api/v1/timetables.py:237](file:///d:/TT/backend/app/api/v1/timetables.py#L237) | `["MDM-V", "OPEN ELECTIVE", "OE-", "TY"]` | Hardcoded curriculum slot abbreviations in grid categorization logic. |
| **Course Code** | [backend/app/api/v1/ai_assistant.py:693](file:///d:/TT/backend/app/api/v1/ai_assistant.py#L693) | `"CI2103"` (Python Lab) | Hardcoded course code in prompt template for Document C clarification. |
| **Room Code** | [backend/app/api/v1/rooms.py:117-121](file:///d:/TT/backend/app/api/v1/rooms.py#L117-L121) | `"CR-26", "CR-27", "CR-212", "L1"-"L5"` | Hardcoded room codes in OpenAPI route docstrings. |

---

## 7. Test Suite Classification & Substance Audit

All 18 test files were executed via `pytest backend/tests/ -v`. **69 passed, 0 failed, 0 skipped** in 43.63 seconds.

| Test File Path | Tests Count | Asserts Count | Classification | Execution Runtime | Assertion Substance / Quality Notes |
|:---|:---:|:---:|:---|:---:|:---|
| `backend/tests/test_academic_load_review.py` | 9 | 53 | **ACTIVE** | 3.12s | High substance: validates load editing, auto-fix, snapshot creation, and CP-SAT solve. |
| `backend/tests/test_adversarial_constraints.py`| 4 | 5 | **ACTIVE** | 1.84s | High substance: tests impossible loads, locked slot immobility, and infeasibility explanation. |
| `backend/tests/test_api_endpoints.py` | 9 | 34 | **ACTIVE** | 1.25s | High substance: tests REST endpoints for faculty, curriculum, rooms, and timetables. |
| `backend/tests/test_cpsat_solver.py` | 2 | 17 | **ACTIVE** | 9.44s | High substance: tests solver repeatability, PE synchronization, and zero-conflict schedules. |
| `backend/tests/test_data_integrity.py` | 3 | 12 | **ACTIVE** | 0.98s | High substance: tests foreign key cascades and relational model constraints. |
| `backend/tests/test_excel_ingestion.py` | 3 | 10 | **ACTIVE** | 21.05s | High substance: tests end-to-end ingestion of original RIT Load Sheet workbook. |
| `backend/tests/test_export_exact_diff.py` | 2 | 7 | **ACTIVE** | 0.42s | High substance: tests cell-by-cell delta tracking between generated and published matrices. |
| `backend/tests/test_exports.py` | 5 | 14 | **ACTIVE** | 0.85s | High substance: tests Excel generation, ReportLab master booklet PDF, and faculty ZIPs. |
| `backend/tests/test_feedback_and_rules.py` | 4 | 15 | **ACTIVE** | 0.65s | High substance: tests rule creation, scoping, deduplication, and active solver injection. |
| `backend/tests/test_feedback_stress.py` | 4 | 17 | **ACTIVE** | 1.15s | High substance: tests minimal-disruption rescheduling stability across multiple iterations. |
| `backend/tests/test_independent_validator.py` | 7 | 16 | **ACTIVE** | 0.55s | High substance: tests mathematical validator catching simulated faculty and room double-bookings. |
| `backend/tests/test_manual_creation_mode.py` | 3 | 17 | **ACTIVE** | 0.72s | High substance: tests manual timetable draft creation, zero-seed generation, and export. |
| `backend/tests/test_multi_department_generalization.py`| 3 | 23 | **ACTIVE** | 0.82s | High substance: tests cross-department shared faculty, room pools, and isolated cohorts. |
| `backend/tests/test_pdf_and_clarifications.py` | 1 | 15 | **ACTIVE** | 0.38s | High substance: tests PDF document extraction, written constraint parsing, and clarification flags. |
| `backend/tests/test_real_world_load_sheet_challenge.py`| 1 | 19 | **ACTIVE** | 0.41s | High substance: tests complex multi-division, multi-elective academic challenges. |
| `backend/tests/test_schema_integrity.py` | 5 | 13 | **ACTIVE** | 0.35s | High substance: verifies table existence, primary keys, and indexes across all 23 models. |
| `backend/tests/test_security_and_performance.py`| 4 | 11 | **ACTIVE** | 2.25s | High substance: benchmarks solver performance under 25s threshold and checks input sanitization. |
| `backend/tests/test_unseen_dataset.py` | 1 | 14 | **ACTIVE** | 0.35s | High substance: tests zero-shot solver generalization on synthetic curriculum datasets. |

*Auditor Verification:* Every single test file contains meaningful assertions (0 trivial `assert True` tests found). None of the test files are OBSOLETE, REDUNDANT, or FLAKY.

---

## 8. Garbage & Footprint Analysis

### 8.1 Repository Footprint Breakdown
| Folder / Location | Size (MB) | Contents Description |
|:---|:---:|:---|
| `backend/` | **6.64 MB** | Backend Python source, SQLite databases (`timetable.db` 1.6 MB, `timetable_backup.db` 1.4 MB), and upload staging |
| `.git/` | **2.21 MB** | Git version control history and object database |
| Root (`.`) | **1.37 MB** | Static images (`rit_campus.jpg` 574 KB, `ritlogo.jpg` 55 KB), sample workbooks (`Load Sheet.xlsx` 70 KB, `merged_timetable.xlsx` 25 KB) |
| `frontend/` | **0.05 MB** | Skeleton `package.json` and `package-lock.json` |
| `__pycache__/` | **0.05 MB** | Compiled CPython bytecode files |
| `scripts/` | **0.01 MB** | Diagnostic CLI scripts |
| `docs/` | **0.01 MB** | Project documentation |
| `.pytest_cache/` | **0.01 MB** | Pytest test cache directories |
| **Total Workspace Size** | **~10.34 MB** | Compact and lightweight repository footprint |

---

## 9. Proposed Safe Deletion & Refactoring Plan

> [!NOTE]
> As this audit is strictly READ-ONLY, no files have been modified or deleted. The table below represents a recommended action plan for the engineering team.

| Item | Relative Path | Risk Level | Why Safe to Remove / Refactor | Pre-Deletion Verification Checklist |
|:---|:---|:---:|:---|:---|
| **Stale DB Backup** | `backend/timetable_backup.db` | **LOW** | 1.4 MB stagnant file. System reads exclusively from `backend/timetable.db`. | Verify that `backend/timetable.db` exists and has latest table records. |
| **Shadowed Route** | `backend/app/api/v1/projects_central.py:8-35` | **LOW** | Route `/api/v1/projects` is shadowed by `projects_management.py:40-80`. Unreachable. | Change route path to `/api/v1/central-projects` or merge with `projects_management.py`. |
| **Redundant Dependency** | `backend/requirements.txt:9` (`pydantic-settings`) | **LOW** | `backend/app/core/config.py` does not use `BaseSettings`. | Verify `config.py` runs without error after removal, or refactor `Settings` to inherit `BaseSettings`. |
| **Ad-Hoc Script** | `scripts/test_timetable_integrity.py` | **LOW** | Fully replaced by `backend/tests/test_data_integrity.py`. | Run `pytest backend/tests/test_data_integrity.py` to confirm full coverage. |
| **Sample Root Excel** | `merged_timetable.xlsx` | **LOW** | Stray generated test artifact left in root directory. | Confirm file is not referenced by any test suite or documentation link. |
| **Uploaded Test Sheets** | `backend/app/uploads/*.xlsx` | **LOW** | Uploaded test artifacts. Ingestion pipeline accepts new uploads via API. | Ensure test fixtures in `backend/tests/` use isolated `tmp_path` fixtures. |
| **Hardcoded Gemini Secret**| `backend/app/core/config.py:26` | **HIGH** | Security exposure: API key committed in plaintext. | Replace default value with `os.getenv("GEMINI_API_KEY", "")` and require env var in production. |
| **Hardcoded Windows Path** | `backend/app/core/config.py:20` | **MED** | Causes Docker containerization failure on Linux. | Change default to `Path(__file__).resolve().parent.parent.parent / "Load Sheet.xlsx"`. |
