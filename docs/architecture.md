# System Architecture Documentation
## RIT IT Department – Intelligent Timetable Generator

### 1. High-Level Architectural Overview

The **RIT IT Department Intelligent Timetable Generator** is an enterprise-grade university academic scheduling platform designed to handle multi-departmental, multi-cohort scheduling constraints with mathematical optimality.

```mermaid
graph TD
    A["Excel Load Sheets (.xlsx)"] -->|Normalized Ingestion| B["Parser & Normalization Pipeline"]
    B --> C["Relational Schema (SQLite / PostgreSQL)"]
    C --> D["OR-Tools CP-SAT Solver"]
    E["Learned Scheduling Rules (AI / Feedback)"] --> D
    F["Institutional Global Axioms"] --> D
    D -->|Optimal / Feasible Solution| G["Timetable Sessions"]
    G --> H["Deterministic Independent Validator"]
    H -->|PASS (0 Violations)| I["Production Exporters"]
    I --> J["Excel Timetable (.xlsx)"]
    I --> K["Master PDF Booklet (.pdf)"]
    I --> L["Classrooms / Labs PDFs"]
    I --> M["Faculty Booklets"]
    H -->|FAIL| N["Automated MUC Explainer"]
```

---

### 2. Core Subsystems

#### 2.1 Parser & Normalization Engine (`app/parser/excel_loader.py`)
- **Dynamic Table Structure Detection:** Analyzes worksheet cells to locate header rows, faculty names, course codes, components (L, T, P), and cohort batches without hardcoded row or column offsets.
- **Entity Normalization:** Standardizes faculty codes, room identifiers, student groups, and session patterns.
- **Verification Flags:** Flags ambiguities (e.g. unknown initials, missing rooms) for administrative confirmation rather than dropping data.

#### 2.2 Mathematical Solver (`app/solver/cpsat_scheduler.py`)
- **Technology:** Google OR-Tools CP-SAT (Constraint Programming with SAT).
- **Decision Variables:**
  - `start_req[r]`: Integer variable representing start time slot (`0..35` across 6 working days).
  - `pres_rm[r, m]`: Boolean indicator for assigning requirement `r` to room `m`.
  - `interval_req[r]`: Interval variable linking start, duration (1h theory or 2h continuous lab block), and end time.
- **Hard Constraints:**
  - Faculty collision-free guarantee (`AddNoOverlap`).
  - Classroom & laboratory exclusivity (`AddNoOverlap` on optional room intervals).
  - Student cohort & batch hierarchy integrity.
  - 2-hour unbroken practical blocks.
  - Parallel Program Elective synchronization (`start_req[pe1] == start_req[pe2]`).
  - Institutional Central Slot locking (fixed windows for MDM, Open Electives).
  - Subject distribution: maximum 1 lecture per course per day for any cohort.
- **Soft Objectives:**
  - Saturday session minimization (penalty: 500 points per session).
  - Faculty fatigue reduction (penalizing consecutive lecture clusters).

#### 2.3 Independent Validation Engine (`app/validator/independent_validator.py`)
- **Zero-Dependency Audit:** Evaluates generated sessions independently of the solver heuristics or external AI.
- **Audit Rules:**
  1. Zero faculty double-booking.
  2. Zero room double-booking.
  3. Zero student cohort or sub-batch overlap.
  4. Room capacity and facility suitability (labs in labs, lectures in classrooms).
  5. Lunch break protection (recess immunity).
  6. Central slot preservation.

#### 2.4 Generalized Feedback-to-Rule Learning Engine (`app/solver/rule_learning_engine.py`)
- **Feedback Transformation:** Translates human error reports into formalized CP-SAT constraints.
- **Scoping:** Separates `GLOBAL` institutional rules (enforced on all departments and cycles) from `DATASET_SPECIFIC` preferences (isolated strictly to a specific project).
- **Deduplication:** Consolidates repeated feedback into rule provenance logs without inflating database tables.

#### 2.5 Multi-Format Timetable Exporters (`app/exporters/`)
- **Excel Timetable Exporter (`excel_timetable.py`):** Generates departmental grid sheets with parallel elective display, batch practical blocks, and faculty designations.
- **PDF Timetable Exporter (`pdf_timetable.py`):** Uses ReportLab to generate publication-ready Master Booklets, Class Timetables, Faculty Timetables, Classroom Utilization grids, and Laboratory Utilization charts.

