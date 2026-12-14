# Department Timetable Data Submission Guide (AY 2026–27 SEM-II)

**Prepared by:** Department of Information Technology  
**Institution:** K.E. Society's Rajarambapu Institute of Technology, Rajaramnagar  
**Purpose:** Standard data collection format so any department's clash-free timetable (Excel + PDF Master Booklet) can be generated quickly and accurately.

---

## What You Do **NOT** Need to Send (Already Available Centrally)
The following institute-wide documents are common across all departments and are **already configured** in the system:
1. **Academic Calendar (SEM-II):** Working days, green-marked holidays, and orange-marked exam/non-working days.
2. **Central Slot Timetable:** Institute-wide fixed slots for **MDM**, **Open Electives (OE)**, **PSD**, and **Scholastic Aptitude-II** (including designated common Saturdays).

*(Only mention MDM/OE if your department specifically floats an OE/MDM course and wants your faculty name attached or blocked during those slots.)*

---

## Required Inputs (4 Items)

Please use the accompanying **`Standard_Department_Load_Sheet_Template.xlsx`** (modeled on the IT & ENTC load sheets) or provide the same columns cleanly in `.xlsx` format.

---

### 1. Department Load Calculation Sheet (`.xlsx`)

Fill **Sheet 1 (`Load_Sheet`)** with these **9 essential columns** (`S.No`, `Emp ID`, and `Course Code` are **not** required):

| Column | Header | Description & Rules | Example |
| :---: | :--- | :--- | :--- |
| A | `Abbr` | Unique **3-letter** faculty short code (no duplicates) | `RSP`, `GSW`, `ANP` |
| B | `Faculty` | Full faculty name with salutation (used in PDF legend) | `Prof. R. S. Patil` |
| C | `Subject` | Subject name (mark electives as `PE-I`, `PE-II`, etc.) | `Deep Learning`, `PE-II HCI` |
| D | `Class` | Year & Division code (`SY`, `SYA`, `SYB`, `TYA`, `TYB`, `BTECH`, `PG`) | `TYA`, `SYB` |
| E | `Batch` | `ALL` for full-class theory; batch code (`A1`, `B1`, `I1`–`I4`) for labs/projects | `ALL`, `A1`, `A2` |
| F | `L` | Weekly **Theory** hours (`3`, `2`, `1`, or `0`) | `3` |
| G | `P` | Weekly **Practical / Lab** hours (`2`, `4`, `6`, `8`, or `0`) | `2` |
| H | `Proj` | Weekly **Project / Major-Leap / Mini-Project** hours (`0` if included in `P`) | `8` or `4` |
| I | `Total` | Formula `=SUM(F:H)` (total weekly load for that row) | `5` |

#### Important Load Sheet Rules
1. **Do not merge faculty or subject cells vertically** in `Load_Sheet` — repeat `Abbr`, `Faculty`, and `Class` on each row so every row is self-contained.
2. **Theory vs. Practical split:**
   - `3h [T]` theory requires `>= 36` semester lectures.
   - `2h [T]` theory requires `>= 22` semester lectures.
   - `1h [T]` theory requires `11–12` semester lectures.
   - `2h [P]` practical requires `11–12` lab sessions per batch.
3. **Program Electives (`PE-I`, `PE-II`, `PE-III`):**
   - Prefix the subject name with `PE-I`, `PE-II`, etc. (e.g., `PE-II HCI`, `PE-II WSN`, `PE-II NLP`).
   - All PE tracks of the same year (`TYA`, `TYB`, `TYC`) are automatically scheduled **in parallel at the exact same time** for mixed student choices.
4. **Major Project / Major-Leap (`8h` / `6+2` / `4+4`):**
   - Fill **Sheet 2 (`Batchwise_Lab_Matrix`)** clearly showing each batch (`A1`–`A4`, `B1`–`B4`, etc.), whether it has `8h` under 1 faculty or split (`4h + 4h` / `6h + 2h`) across 2 faculties.
   - Specify whether Project sessions must run **in Laboratories only** or classrooms.
5. **Open Electives (OE):**
   - If the OE faculty is **not yet finalized**, write `TBD` or leave faculty blank instead of assigning a placeholder faculty.

---

### 2. Classrooms & Laboratories List (`Rooms_and_Labs` Sheet)

Fill **Sheet 3 (`Rooms_and_Labs`)** in the template:
- **Classrooms:** Exact room code (`CR-24`, `NB CR 61`), Room Type (`CLASSROOM`), Seating Capacity, and Assigned Class/Division (`SYA`, `TYB`, `Spare`).
- **Laboratories:** Exact lab codes used in your department (`L1`, `L2`, `VLSI`, `BEL`, `AIML`, `N/W`, `PROJ`).
  - **Do not use generic names** like `"Lab 1"` unless that is the real room code printed on the timetable.
  - Mention any **subject-to-lab restriction** (e.g., `VLSI Lab -> VLSI only`, `CN Lab -> N/W only`).

---

### 3. First-Year (FY) & External Faculty Allotments (`FY_and_External_Busy` Sheet)

If any of your department's faculty teach **FY courses** (**EEDP**, **UHVPE**, **PPS**, etc.) or courses in **other departments**, list them in **Sheet 4 (`FY_and_External_Busy`)**:
- `Abbr` & `Faculty`
- `External Course / Duty` (e.g., `FY EEDP Div L`, `FY UHVPE Div H`, `Other Dept MDM`)
- `Day` (`Monday`–`Saturday`)
- `Start Time` & `End Time` (`HH:MM` 24-hour format, e.g., `10:00` to `12:00`)

*(This locks those faculty out during FY/external classes so they are never double-booked, while keeping external FY faculty out of your department's faculty timetable booklet.)*

---

### 4. Department-Specific Constraints (`Department_Constraints` Sheet or Text)

List any custom rules in **Sheet 5 (`Department_Constraints`)** or in your email:
- **Fixed / Pinned Slots:** e.g., `PCC – Div D: Tue 13:45–14:45 in CR-306`, `Thu 10:00–11:00 in CR-305`.
- **Faculty Unavailability / Leave:** Specific days or hours when a faculty member cannot teach.
- **Parallel / Synchronized Subjects:** Any electives or combined classes across divisions that must run simultaneously.
- **Lab & Project Rules:** e.g., `Avoid continuous 4 hrs Major Project on the same day`, `Run all 4 batches in parallel during lab slots`.
- **Saturday Preferences:** e.g., `Consolidate Saturday makeups onto fewer full Saturdays so alternate Saturdays stay off`.

---

## Pre-Submission Checklist (Quick Verification)
- [ ] Every faculty has a **unique 3-letter `Abbr`** and full name with salutation (`Dr.` / `Prof.` / `Mr.` / `Mrs.`).
- [ ] All divisions (`SYA`, `SYB`, `TYA`, `TYB`, etc.) and practical batch counts (`3` or `4` batches per division) are clearly named.
- [ ] Theory (`L`), Practical (`P`), and Project (`Proj`) hours are in separate numeric columns (no text like `3+1` inside a single numeric cell).
- [ ] `Batchwise_Lab_Matrix` matches the total `P` + `Proj` hours in `Load_Sheet`.
- [ ] Exact classroom & lab codes are listed in `Rooms_and_Labs`.
- [ ] All FY (`EEDP` / `UHVPE` / `PPS`) and external teaching slots are listed in `FY_and_External_Busy`.
