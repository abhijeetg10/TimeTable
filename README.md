# RIT IT Department – Intelligent Timetable Generator
## Deterministic University Timetable Scheduling, Optimization & Learning Platform

![Platform](https://img.shields.io/badge/Platform-Python%203.10%2B-blue)
![Solver](https://img.shields.io/badge/Solver-Google%20OR--Tools%20CP--SAT-green)
![FastAPI](https://img.shields.io/badge/API-FastAPI-teal)
![Status](https://img.shields.io/badge/Production-READY-brightgreen)
![Tests](https://img.shields.io/badge/Automated%20Tests-56%2F56%20Passing-success)

---

### Overview

The **RIT IT Department Intelligent Timetable Generator** is an automated university academic scheduling platform developed for Rajarambapu Institute of Technology (RIT), Rajaramnagar.

It converts raw, complex academic load sheets into mathematically optimal, conflict-free timetables across multiple departments, academic years, and student cohorts using **Google OR-Tools CP-SAT**.

---

### Key Capabilities

- **Zero-Collision Mathematical Solver:** Guarantees zero faculty clashes, zero classroom double-bookings, and zero student cohort overlaps.
- **Continuous 2-Hour Practical Blocks:** Enforces continuous laboratory practical sessions without breaking across recess.
- **Parallel Program Elective (PE) Synchronization:** Coordinates simultaneous elective tracks running across separate lecture halls.
- **Central Institutional Slot Protection:** Respects institute-wide reserved windows for MDM, Open Electives, and campus events.
- **Generalized Feedback-to-Rule Learning:** Converts human feedback and corrections into formal, generalized scheduling rules that persist across semesters and departments.
- **Independent Deterministic Validator:** Rigorously audits every session against hard constraints with zero reliance on solver heuristics or external AI.
- **Multi-Format Publication Exports:** Produces regulatory Excel workbooks and multi-page ReportLab PDF booklets (Master Booklet, Faculty Timetables, Class Timetables, Room & Lab Matrices).

---

### Project Structure

```
d:/TT/
├── backend/
│   ├── app/
│   │   ├── api/v1/         # FastAPI REST endpoints (timetables, faculty, ingestion, AI)
│   │   ├── core/           # Configuration and database connectivity
│   │   ├── exporters/      # Excel & PDF generation engines
│   │   ├── models/         # SQLAlchemy relational data models
│   │   ├── parser/         # Dynamic Excel normalization pipeline
│   │   ├── schemas/        # Pydantic validation schemas
│   │   ├── solver/         # OR-Tools CP-SAT solver & rule learning engine
│   │   ├── static/         # Production UI assets & Admin Dashboard (admin.html)
│   │   ├── uploads/        # Uploaded institutional load sheets & auxiliary documents
│   │   └── validator/      # Deterministic Independent Validator & Integrity Auditor
│   ├── tests/              # 15 automated test suites (56 regression tests)
│   ├── requirements.txt    # Production Python dependencies
│   └── timetable.db        # Production SQLite database
│
├── frontend/
│   ├── package.json        # Frontend package manifest
│   └── package-lock.json   # Dependency lockfile
│
├── scripts/
│   ├── init_db.py          # Database schema initialization
│   ├── run_pipeline.py     # Ingest Load Sheet.xlsx into database
│   ├── seed_projects.py    # Seed default departments and academic projects
│   └── test_timetable_integrity.py  # Zero-collision CLI audit tool
│
├── docs/
│   ├── architecture.md     # System architecture & component interaction
│   ├── database.md         # Database schema, relationships & ER diagram
│   ├── deployment.md       # Installation, configuration & production deployment
│   └── user-guide.md       # Administrative workflows & user manual
│
├── .env.example            # Environment configuration template
├── .gitignore              # Production git exclusion patterns
├── Load Sheet.xlsx         # Primary institutional workload dataset
└── README.md               # Primary project documentation
```

---

### Quick Start Guide

#### 1. Setup Environment
```bash
# Create virtual environment
python -m venv .venv
.venv\Scripts\Activate.ps1    # On Windows
source .venv/bin/activate      # On Linux / macOS

# Install backend dependencies
pip install -r backend/requirements.txt

# Configure environment variables
cp .env.example .env
```

#### 2. Initialize Database & Seed
```bash
python scripts/init_db.py
python scripts/seed_projects.py
```

#### 3. Start Application Server
```bash
python -m uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8080 --reload
```

- **Admin Web Dashboard:** [http://localhost:8080/admin](http://localhost:8080/admin)
- **API Documentation (Swagger):** [http://localhost:8080/docs](http://localhost:8080/docs)
- **System Health:** [http://localhost:8080/](http://localhost:8080/)

---

### Testing & Verification

Run the complete suite of 56 automated tests:
```bash
python -m pytest -v backend/tests/
```

Run the zero-collision mathematical auditor on the active timetable:
```bash
python scripts/test_timetable_integrity.py
```

---

### Documentation Links

- [System Architecture](docs/architecture.md)
- [Database Schema & ER Diagram](docs/database.md)
- [Deployment & Operations Guide](docs/deployment.md)
- [User & Administrator Guide](docs/user-guide.md)

---

### License & Institutional Notice

Developed for **Rajarambapu Institute of Technology (RIT), Rajaramnagar**  
Department of Information Technology. All rights reserved.

