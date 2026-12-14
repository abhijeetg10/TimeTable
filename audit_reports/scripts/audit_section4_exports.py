import os
import sys
import openpyxl
import fitz
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, 'backend')
from app.exporters.excel_timetable import ExcelTimetableExporter
from app.exporters.pdf_timetable import PDFTimetableExporter
from app.models import TimetableVersion

db_path = 'd:/TT/audit_reports/test_generation.db'
engine = create_engine(f'sqlite:///{db_path}')
Session = sessionmaker(bind=engine)
db = Session()

version_id = 1
excel_exporter = ExcelTimetableExporter(db, version_id)
excel_stream = excel_exporter.export_workbook()

export_xlsx_path = 'd:/TT/audit_reports/exported_timetable.xlsx'
with open(export_xlsx_path, 'wb') as f:
    f.write(excel_stream.getvalue())

pdf_exporter = PDFTimetableExporter(db, version_id)
pdf_stream = pdf_exporter.export_master_booklet_pdf()

export_pdf_path = 'd:/TT/audit_reports/master_booklet.pdf'
with open(export_pdf_path, 'wb') as f:
    f.write(pdf_stream.getvalue())

classes_pdf_stream = pdf_exporter.export_classes_pdf()
export_classes_pdf_path = 'd:/TT/audit_reports/classes_booklet.pdf'
with open(export_classes_pdf_path, 'wb') as f:
    f.write(classes_pdf_stream.getvalue())

print(f"Generated Excel export: {export_xlsx_path} ({os.path.getsize(export_xlsx_path)} bytes)")
print(f"Generated Master PDF export: {export_pdf_path} ({os.path.getsize(export_pdf_path)} bytes)")
print(f"Generated Classes PDF export: {export_classes_pdf_path} ({os.path.getsize(export_classes_pdf_path)} bytes)")

# 1. Audit Exported Excel against Source Sheet
wb_exp = openpyxl.load_workbook(export_xlsx_path, data_only=True)
print(f"\nExported Excel Sheets: {wb_exp.sheetnames}")

# Read all cell strings from exported sheets
exported_text = ""
for sname in wb_exp.sheetnames:
    ws = wb_exp[sname]
    for r in range(1, ws.max_row + 1):
        for c in range(1, ws.max_column + 1):
            v = ws.cell(r, c).value
            if v: exported_text += " " + str(v)

# Read raw source sheet courses and faculty
wb_raw = openpyxl.load_workbook('d:/TT/backend/app/uploads/2026-27_SEM-II_lOADSHEET.xlsx', data_only=True)
ws_raw = wb_raw['lOADSHEET']
raw_courses = set()
raw_fac_abbrs = set()

for r in range(8, ws_raw.max_row + 1):
    abbr = ws_raw.cell(r, 3).value
    subj = ws_raw.cell(r, 5).value
    ccode = ws_raw.cell(r, 6).value
    if abbr: raw_fac_abbrs.add(str(abbr).strip())
    if ccode: raw_courses.add(str(ccode).strip())

missing_courses = [c for c in raw_courses if c not in exported_text]
missing_faculty = [f for f in raw_fac_abbrs if f not in exported_text]

print("\n=== EXPORT EXCEL VS SOURCE SHEET AUDIT ===")
print(f"Total Source Sheet Courses: {len(raw_courses)}")
print(f"Missing from Exported Excel: {len(missing_courses)} -> {missing_courses}")
print(f"Total Source Sheet Faculty: {len(raw_fac_abbrs)}")
print(f"Missing from Exported Excel: {len(missing_faculty)} -> {missing_faculty}")

# 2. Audit Exported PDF Readability
print("\n=== EXPORT PDF READABILITY AUDIT ===")
doc = fitz.open(export_pdf_path)
print(f"Master Booklet PDF Pages: {len(doc)}")
for pno in range(min(5, len(doc))):
    page = doc[pno]
    rect = page.rect
    text = page.get_text()
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    print(f"  Page {pno+1}: Dimensions={rect.width}x{rect.height} pt, Line count={len(lines)}, Preview: {lines[:4]}")

classes_doc = fitz.open(export_classes_pdf_path)
print(f"\nClasses PDF Booklet Pages: {len(classes_doc)}")
for pno in range(len(classes_doc)):
    page = classes_doc[pno]
    rect = page.rect
    text = page.get_text()
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    print(f"  Page {pno+1}: Dimensions={rect.width}x{rect.height} pt, Line count={len(lines)}, Header: {lines[0] if lines else 'EMPTY'}")

db.close()
