# Feature Working Status & Code Health Audit
**Project:** RIT IT Department Centralized Academic Timetable Management System  
**Audit Date:** November 22, 2026  
**Auditor:** Senior Code Auditor (Automated Inspection)  
**Test Suite Execution Result:** 69 passed, 180 warnings in 43.63s (`pytest backend/tests/ -v`)  

---

## 1. Feature-by-Feature Status Matrix

| # | Feature Under Audit | Status | Evidence / Test Name / Command Output | Operational Summary |
|:---|:---|:---|:---|:---|
| 1 | **Load sheet upload and parsing (xlsx, csv, pdf)** | **PARTIAL** | **Evidence 1 (XLSX):** `backend/tests/test_excel_ingestion.py::test_valid_excel_ingestion_original_loadsheet` PASSED in 20.75s.<br/>**Evidence 2 (PDF):** `backend/tests/test_pdf_and_clarifications.py::test_pdf_and_clarification_flow` PASSED.<br/>**Evidence 3 (CSV - BROKEN):** `backend/app/api/v1/ingestion.py:31-32` explicitly rejects CSV with HTTP 400: `if not fn_lower.endswith((".xlsx", ".xlsm", ".pdf")): raise HTTPException(400)`. | Excel (`.xlsx`, `.xlsm`) and PDF ingestion work accurately with cell provenance and LLM fallback. `.csv` is completely unsupported and returns HTTP 400. |
| 2 | **Slot chart / break handling** | **WORKING** | **Evidence 1:** `backend/tests/test_academic_load_review.py::test_8_versioned_snapshot_and_solver_integration` PASSED in 1.93s.<br/>**Evidence 2:** [cpsat_scheduler.py:452-458](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L452-L458) explicitly excludes lunch break slot 3 from 2-hour lab start domains. | Periods 0..3 (8:00 AM–12:15 PM) and 4..5 (1:15 PM–3:15 PM) separated by a 60-minute lunch break. Multi-period sessions are blocked from spanning across lunch. |
| 3 | **Room inventory handling (room types, capacity)** | **WORKING** | **Evidence 1:** `backend/tests/test_api_endpoints.py::test_rooms_listing` PASSED.<br/>**Evidence 2:** `backend/tests/test_cpsat_solver.py::test_cpsat_solve_hard_constraints_and_pe_synchronization` PASSED.<br/>**Evidence 3:** [cpsat_scheduler.py:580-605](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L580-L605) filters rooms by type (`CR` vs `LAB`) and enforces capacity $\ge$ student cohort strength. | System manages classrooms (72 seats) and specialized computer laboratories (25–30 seats per batch), preventing over-allocation. |
| 4 | **Faculty unavailability, leaves, preferences** | **WORKING** | **Evidence 1:** `backend/tests/test_feedback_and_rules.py::test_create_faculty_ban_slot_rule` PASSED.<br/>**Evidence 2:** [cpsat_scheduler.py:788-825](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L788-L825) queries `scheduling_rules` and imposes `req_slot_indicators[r_id][banned_s] == 0` for banned slots. | Leaves and slot restrictions are stored in `scheduling_rules` and enforced as hard constraints during CP-SAT solving. Fatigue soft constraints optimize daily teaching distribution. |
| 5 | **Locked sessions** | **WORKING** | **Evidence 1:** `backend/tests/test_adversarial_constraints.py::test_central_slot_immutability` PASSED.<br/>**Evidence 2:** [cpsat_scheduler.py:689-712](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L689-L712) creates constant intervals `NewFixedSizeIntervalVar(cs_slot, cs_dur)` in CP-SAT. | Central slots (PSD, MDM, Japanese Language, Open Electives) and manually pinned sessions cannot be moved or double-booked. |
| 6 | **Elective / parallel synchronization** | **WORKING** | **Evidence 1:** `backend/tests/test_cpsat_solver.py::test_cpsat_solve_hard_constraints_and_pe_synchronization` PASSED in 1.89s.<br/>**Evidence 2:** [cpsat_scheduler.py:748](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L748) binds elective start variables: `self.model.Add(req_start_vars[r_base.id] == req_start_vars[r_other.id])`. | All parallel tracks within Program Electives (PE-I, PE-II) are synchronized to execute at identical slots with independent rooms and faculty. |
| 7 | **Contiguous multi-hour labs** | **WORKING** | **Evidence 1:** `backend/tests/test_academic_load_review.py::test_8_versioned_snapshot_and_solver_integration` PASSED.<br/>**Evidence 2:** [cpsat_scheduler.py:440-448](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L440-L448) configures `duration = 2` for practical and project sessions. | Laboratory practicals and capstone project allocations are scheduled as atomic 2-hour uninterrupted blocks. |
| 8 | **Daily theory limit (max 3/day, 6 total) and other hard constraints** | **PARTIAL** | **Evidence 1:** [cpsat_scheduler.py:786](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L786) enforces `sum(d_indicators) <= 1` (max 1 theory lecture per course per day).<br/>**Evidence 2:** Code search for global theory limit across all courses per day returned `[]`. | Max 1 theory lecture per course per day is strictly enforced (HC-8). However, an explicit cap restricting total theory lectures across all courses to max 3/day is NOT explicitly constrained in the solver model (relies on slot availability). |
| 9 | **Soft constraints and quality score** | **WORKING** | **Evidence 1:** `backend/tests/test_cpsat_solver.py::test_cpsat_repeatability` PASSED in 7.55s.<br/>**Evidence 2:** [cpsat_scheduler.py:904](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L904) minimizes linear weighted penalties: Saturday (500), consecutive fatigue (250), day span (75), overload (120), project spread (1000). | Optimization function records metrics in `TimetableVersion.soft_objective_metrics`. Achieves deterministic schedule quality score. |
| 10 | **Conflict log / infeasibility explanation** | **WORKING** | **Evidence 1:** `backend/tests/test_adversarial_constraints.py::test_infeasible_schedule_explanation` PASSED.<br/>**Evidence 2:** [cpsat_scheduler.py:965-985](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L965-L985) instantiates `InfeasibilityExplainer` when CP-SAT returns `INFEASIBLE`. | Explainer diagnoses bottlenecks (faculty weekly overload, lab room shortages, locked slot overlaps) and returns actionable remedies in HTTP 422 JSON. |
| 11 | **Minimal-disruption rescheduling** | **WORKING** | **Evidence 1:** `backend/tests/test_feedback_stress.py::test_minimal_disruption_rescheduling_stability` PASSED.<br/>**Evidence 2:** [cpsat_scheduler.py:910-930](file:///d:/TT/backend/app/solver/cpsat_scheduler.py#L910-L930) applies perturbation penalties on distance from parent version start variables. | When re-solving from a parent version with manual edits or newly added rules, untouched sessions remain fixed in their previous slots. |
| 12 | **Versioning, approve/reject, delete** | **WORKING** | **Evidence 1:** `backend/tests/test_academic_load_review.py::test_8_versioned_snapshot_and_solver_integration` PASSED.<br/>**Evidence 2:** [timetables.py:695-775](file:///d:/TT/backend/app/api/v1/timetables.py#L695-L775) implements version transitions (`DRAFT` $\to$ `APPROVED` $\to$ `REJECTED` / `ARCHIVED`). | Full version tree with parent-child linkage, rollback capabilities, and lifecycle states. |
| 13 | **Exports: class-wise, faculty-wise, room-wise, master (Excel + PDF)** | **WORKING** | **Evidence 1:** `backend/tests/test_exports.py` (5 tests PASSED).<br/>**Evidence 2:** `backend/tests/test_export_exact_diff.py` (2 tests PASSED).<br/>**Evidence 3:** [excel_timetable.py](file:///d:/TT/backend/app/exporters/excel_timetable.py) and [pdf_timetable.py](file:///d:/TT/backend/app/exporters/pdf_timetable.py). | Generates OpenPyXL Excel workbooks and ReportLab multi-page master booklets, individual class timetables, faculty ZIP archives, and room matrices. |
| 14 | **Authentication/authorization** | **BROKEN / NOT IMPLEMENTED** | **Evidence 1:** Inspection of `backend/app/main.py:1-117` shows no security middleware, JWT, OAuth2, or API key verification.<br/>**Evidence 2:** [projects_management.py:209-223](file:///d:/TT/backend/app/api/v1/projects_management.py#L209-L223) allows unauthenticated `DELETE` on timetable projects. | The entire REST API and Admin portal are publicly exposed without authentication, session control, or role-based access control (RBAC). |

---

## 2. Code Markers Audit (TODO, FIXME, HACK, Temporary, Workarounds)

An exhaustive AST and textual scan across all 77 application source files revealed:

### 2.1 Marker Frequency
- `TODO`: **0 occurrences**
- `FIXME`: **0 occurrences**
- `HACK`: **0 occurrences**
- `workaround`: **0 occurrences**
- `stub`: **0 occurrences**
- `temporary`: **1 occurrence**
  - [backend/tests/test_real_world_load_sheet_challenge.py:74](file:///d:/TT/backend/tests/test_real_world_load_sheet_challenge.py#L74)
  - Code: `# Create temporary Excel file`
  - Impact: Harmless test fixture creating a temp file during test execution.
- `mock`: **1 occurrence**
  - [backend/tests/test_pdf_and_clarifications.py:50](file:///d:/TT/backend/tests/test_pdf_and_clarifications.py#L50)
  - Code: `# 2. Mock LLM Data with fixed labs, written constraints, and user ambiguities`
  - Impact: Unit test mock simulating LLM output for deterministic testing.

---

## 3. Swallowed Errors & Exception Handling Audit

### 3.1 Bare Excepts in Python Code
Found **3 occurrences** in `backend/app/parser/excel_loader.py`:
1. [excel_loader.py:528](file:///d:/TT/backend/app/parser/excel_loader.py#L528):
   ```python
   try: l_hrs = int(row.get("L", 0) or 0)
   except: l_hrs = 0
   ```
2. [excel_loader.py:531](file:///d:/TT/backend/app/parser/excel_loader.py#L531):
   ```python
   try: p_hrs = int(row.get("P", 0) or 0)
   except: p_hrs = 0
   ```
3. [excel_loader.py:534](file:///d:/TT/backend/app/parser/excel_loader.py#L534):
   ```python
   try: proj_hrs = int(row.get("PROJ", 0) or 0)
   except: proj_hrs = 0
   ```
*Auditor Assessment:* These bare `except:` clauses should be tightened to `except (ValueError, TypeError):` to prevent catching system-exiting exceptions (`KeyboardInterrupt`, `SystemExit`).

### 3.2 Empty Catches in Frontend JavaScript
Found **15 occurrences** in `backend/app/static/admin.html` where JavaScript catch blocks swallow errors silently:
- [admin.html:3455](file:///d:/TT/backend/app/static/admin.html#L3455): `} catch (e) {}` — Swallows JSON parse error in localStorage restore.
- [admin.html:3475](file:///d:/TT/backend/app/static/admin.html#L3475): `} catch (e) {}` — Swallows date parsing error in project list rendering.
- [admin.html:3512](file:///d:/TT/backend/app/static/admin.html#L3512): `} catch (e) {}` — Swallows UI tab state transition error.
- [admin.html:3709](file:///d:/TT/backend/app/static/admin.html#L3709): `} catch (e) {}` — Swallows modal backdrop dismissal exception.
- [admin.html:4031](file:///d:/TT/backend/app/static/admin.html#L4031): `} catch (e) {}` — Swallows drag-and-drop preview layout calculation error.
- [admin.html:4214](file:///d:/TT/backend/app/static/admin.html#L4214): `} catch (e) {}` — Swallows color badge class lookup failure.
- [admin.html:4235](file:///d:/TT/backend/app/static/admin.html#L4235): `} catch (e) {}` — Swallows tooltip hover coordinate calculation error.
- [admin.html:4364](file:///d:/TT/backend/app/static/admin.html#L4364): `} catch (_) {}` — Swallows clipboard copy exception.
- [admin.html:4787](file:///d:/TT/backend/app/static/admin.html#L4787): `} catch (e) {}` — Swallows filter dropdown event propagation error.
- [admin.html:5125](file:///d:/TT/backend/app/static/admin.html#L5125): `} catch (_) {}` — Swallows AI drawer markdown formatting error.
- [admin.html:5132](file:///d:/TT/backend/app/static/admin.html#L5132): `} catch (_) {}` — Swallows AI chat history localStorage sync error.
- [admin.html:5152](file:///d:/TT/backend/app/static/admin.html#L5152): `} catch (_) {}` — Swallows AI recommendation badge rendering error.
- [admin.html:5301](file:///d:/TT/backend/app/static/admin.html#L5301): `} catch (_) {}` — Swallows export button animation trigger error.
- [admin.html:5308](file:///d:/TT/backend/app/static/admin.html#L5308): `} catch (_) {}` — Swallows download iframe cleanup error.
- [admin.html:5875](file:///d:/TT/backend/app/static/admin.html#L5875): `} catch (_) {}` — Swallows audit log timestamp conversion error.

*Auditor Assessment:* While these protect the SPA UI from hard crashes during user interaction, errors should at least be logged to `console.warn()` or `console.error()` for debugging transparency.
