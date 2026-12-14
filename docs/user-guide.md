# User & Administrator Guide
## RIT IT Department – Intelligent Timetable Generator

### 1. Administrative Workflow

```mermaid
flowchart TD
    Step1["1. Upload Department Load Sheet (.xlsx)"] --> Step2["2. Review Normalized Curriculum & Faculty Allocations"]
    Step2 --> Step3["3. Configure Constraints & Room Assignments"]
    Step3 --> Step4["4. Click 'Generate Timetable' (CP-SAT Solver)"]
    Step4 --> Step5["5. Automated Independent Validation (PASS / FAIL)"]
    Step5 --> Step6["6. Review Interactive Timetable Grid"]
    Step6 --> Step7["7. Export to Excel (.xlsx) and Publication PDF (.pdf)"]
    Step6 --> Step8["8. Submit Feedback / Correction (AI Learned Rules)"]
    Step8 -->|Compile New Constraint| Step4
```

---

### 2. Features Walkthrough

#### 2.1 Excel Workload Ingestion
- Upload your institutional workload sheet via the **Ingestion Portal** or using `python scripts/run_pipeline.py`.
- The system automatically parses theory courses, laboratory blocks, practical batches (e.g. `I1`..`I4`, `M1`..`M2`), and Program Electives.

#### 2.2 Timetable Generation
- Click **"Generate Timetable"** in the Admin Portal (`/admin`).
- The CP-SAT engine solves all constraints concurrently:
  - Theory lectures are distributed across distinct days (max 1 lecture per subject per day).
  - Practicals are placed in unbroken 2-hour laboratory blocks.
  - Program Electives (PE1 and PE2) are synchronized at the exact same start times in separate rooms.
  - Institutional Central Slots (e.g. MDM, Open Electives) remain locked and reserved.

#### 2.3 Independent Validation
- Immediately upon solving, the **Deterministic Independent Validator** audits all sessions:
  - Faculty collision check.
  - Room double-booking check.
  - Student cohort and sub-batch overlap check.
  - Lunch break protection check.

#### 2.4 Multi-Format Exports
- **Master PDF Booklet:** Complete university booklet containing title cover, institutional calendar, departmental class timetables, faculty load summaries, classroom allocations, and laboratory utilization matrices.
- **Class Timetables PDF:** Individual sheets tailored for student notice boards.
- **Faculty Timetables PDF:** Personal weekly schedules for instructors.
- **Excel Timetable:** Editable multi-sheet workbook matching university regulatory formats.

#### 2.5 Feedback-to-Rule Learning
- If an administrator notices a scheduling mistake or wants to adjust a policy:
  1. Open the **AI Assistant / Feedback** panel in `/admin`.
  2. Type the issue (e.g. *"Prof. Kulkarni cannot teach on Wednesday afternoons"* or *"Elective PE1 and PE2 must be in parallel"*).
  3. The system parses the root cause, classifies the rule as `GLOBAL` or `DATASET_SPECIFIC`, and stores it in `scheduling_rules`.
  4. Subsequent timetable generations automatically enforce the newly learned constraint.

