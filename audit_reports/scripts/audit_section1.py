import os
import sys
import openpyxl
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, 'backend')
from app.core.database import Base
from app.models import (
    Department, AcademicYear, Faculty, Course, CourseOffering,
    CourseComponent, ComponentType, StudentGroup, GroupType,
    SchedulingRequirement, TeachingAllocation, CentralSlot, Room
)
from app.parser.excel_loader import run_normalization_pipeline

# 1. Parse Excel directly
excel_file = 'd:/TT/backend/app/uploads/2026-27_SEM-II_lOADSHEET.xlsx'
wb = openpyxl.load_workbook(excel_file, data_only=True)
ws = wb['lOADSHEET']

raw_entries = []
cur_fac_name = None
cur_fac_abbr = None
cur_emp_id = None

for r in range(8, ws.max_row + 1):
    vals = [ws.cell(r, c).value for c in range(1, 13)]
    sno, empid, abbr, fac, subj, ccode, cls, l_val, p_val, ip_val, proj_val, tot = vals[:12]
    
    if fac and str(fac).strip():
        cur_fac_name = str(fac).strip()
        cur_fac_abbr = str(abbr).strip() if abbr else None
        cur_emp_id = str(empid).strip() if empid else None
    
    if subj and str(subj).strip():
        def clean_num(x):
            if x is None: return 0.0
            s = str(x).strip()
            try: return float(s)
            except: return 0.0
        
        raw_entries.append({
            "row": r,
            "faculty": cur_fac_name,
            "abbr": cur_fac_abbr,
            "emp_id": cur_emp_id,
            "subject": str(subj).strip(),
            "course_code": str(ccode).strip() if ccode else None,
            "class_code": str(cls).strip() if cls else None,
            "L": clean_num(l_val),
            "P": clean_num(p_val),
            "IP": clean_num(ip_val),
            "Proj": clean_num(proj_val),
            "reported_total": clean_num(tot)
        })

print(f"Total raw curriculum rows in sheet: {len(raw_entries)}")

# 2. Run App Normalization in isolated test db
db_file = 'd:/TT/audit_reports/test_audit.db'
if os.path.exists(db_file): os.remove(db_file)

engine = create_engine(f'sqlite:///{db_file}')
Base.metadata.create_all(bind=engine)
Session = sessionmaker(bind=engine)
db = Session()

pipeline_res = run_normalization_pipeline(
    db=db,
    excel_path=excel_file,
    year_label='2026-27',
    semester='SEM-II',
    project_id=None
)

parsed_faculty = {f.primary_code: f for f in db.query(Faculty).all()}
parsed_courses = {c.course_code: c for c in db.query(Course).all()}
parsed_offerings = db.query(CourseOffering).all()
parsed_allocs = db.query(TeachingAllocation).all()
parsed_reqs = db.query(SchedulingRequirement).all()

# Compute totals from raw sheet
raw_faculty_names = set(e["faculty"] for e in raw_entries if e["faculty"])
raw_faculty_abbrs = set(e["abbr"] for e in raw_entries if e["abbr"])
raw_course_codes = set(e["course_code"] for e in raw_entries if e["course_code"])
raw_total_L = sum(e["L"] for e in raw_entries)
raw_total_P = sum(e["P"] for e in raw_entries)
raw_total_Proj = sum(e["Proj"] for e in raw_entries)

# Compute parsed totals
parsed_total_L = sum(o.syllabus_weekly_lecture_hours for o in parsed_offerings)
parsed_total_P = sum(o.syllabus_weekly_practical_hours for o in parsed_offerings)
parsed_total_Proj = sum(o.syllabus_weekly_project_hours for o in parsed_offerings)

print("\n=== RAW VS PARSED TOTALS ===")
print(f"Faculty Count: Raw={len(raw_faculty_abbrs)} ({len(raw_faculty_names)} names) | Parsed={len(parsed_faculty)}")
print(f"Course Count: Raw={len(raw_course_codes)} codes | Parsed={len(parsed_courses)}")
print(f"Weekly Theory Hours (L): Raw={raw_total_L} | Parsed Offerings={parsed_total_L}")
print(f"Weekly Practical Hours (P): Raw={raw_total_P} | Parsed Offerings={parsed_total_P}")
print(f"Weekly Project Hours (Proj): Raw={raw_total_Proj} | Parsed Offerings={parsed_total_Proj}")
print(f"Teaching Allocations: {len(parsed_allocs)}")
print(f"Scheduling Requirements: {len(parsed_reqs)}")

# Compare row by row
discrepancies = []
for entry in raw_entries:
    code = entry["course_code"]
    matched_course = parsed_courses.get(code)
    matched_fac = parsed_faculty.get(entry["abbr"])
    
    issues = []
    if not matched_course and code:
        issues.append(f"Course code '{code}' not in parsed courses")
    if not matched_fac and entry["abbr"]:
        issues.append(f"Faculty abbr '{entry['abbr']}' not in parsed faculty")
        
    if issues:
        discrepancies.append((entry, issues))

print(f"\nTotal Discrepancies / Missing entities: {len(discrepancies)}")
for d, iss in discrepancies[:15]:
    print(f"Row {d['row']}: {d['subject']} ({d['course_code']}) by {d['abbr']} -> {iss}")

# Check ambiguous cells
print("\n=== AMBIGUOUS CELLS CHECK ===")
ambiguities = []
for entry in raw_entries:
    # 1. Faculty with role in name
    if '(' in entry['faculty']:
        ambiguities.append((entry['row'], "Faculty Role in Name", entry['faculty'], f"Parsed Abbr: {entry['abbr']}"))
    # 2. Missing course code
    if not entry['course_code']:
        ambiguities.append((entry['row'], "Missing Course Code", entry['subject'], f"Class: {entry['class_code']}, L={entry['L']}, P={entry['P']}"))
    # 3. Non-IT department course (SH1894, RE4044, IP4024)
    if entry['course_code'] and (entry['course_code'].startswith('SH') or entry['course_code'].startswith('RE') or entry['course_code'].startswith('IP')):
        ambiguities.append((entry['row'], "Cross-Dept / Project / URE", f"{entry['subject']} ({entry['course_code']})", f"Allocated: {entry['abbr']}"))

print(f"Found {len(ambiguities)} ambiguous or cross-department cells:")
for r, cat, val, note in ambiguities[:20]:
    print(f"  Row {r:2d} [{cat}]: {val} -> {note}")

db.close()
