# Deployment & Operations Guide
## RIT IT Department – Intelligent Timetable Generator

### 1. Prerequisites

- **Python:** 3.10 to 3.13
- **Operating System:** Windows, Linux, or macOS
- **System Memory:** Minimum 2 GB RAM (4 GB recommended for large multi-department CP-SAT solving)

---

### 2. Installation & Setup

1. **Clone or Navigate to the Repository:**
   ```bash
   cd d:/TT
   ```

2. **Create and Activate Python Virtual Environment:**
   ```bash
   python -m venv .venv
   # Windows (PowerShell):
   .venv\Scripts\Activate.ps1
   # Linux / macOS:
   source .venv/bin/activate
   ```

3. **Install Backend Dependencies:**
   ```bash
   pip install -r backend/requirements.txt
   ```

4. **Configure Environment:**
   Copy `.env.example` to `.env` and set your configuration:
   ```bash
   cp .env.example .env
   ```
   Provide your `GEMINI_API_KEY` in `.env` if utilizing AI feedback parsing.

5. **Initialize Database:**
   ```bash
   python scripts/init_db.py
   python scripts/seed_projects.py
   ```

---

### 3. Running the Server

#### Development Mode (with hot-reload):
```bash
python -m uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8080 --reload
```

#### Production Mode:
```bash
python -m uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8080 --workers 4
```

Access Points:
- **Interactive UI Portal:** `http://localhost:8080/admin`
- **Interactive API Documentation (Swagger):** `http://localhost:8080/docs`
- **System Health Endpoint:** `http://localhost:8080/`

---

### 4. Running the Automated Test Suite

Execute the full suite of 56 automated tests:
```bash
python -m pytest -v backend/tests/
```

Run CLI Zero-Collision Mathematical Audit on the active timetable:
```bash
python scripts/test_timetable_integrity.py
```

