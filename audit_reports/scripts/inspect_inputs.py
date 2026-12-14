import openpyxl
import fitz # PyMuPDF
import os

print("=== INSPECTING EXCEL LOAD SHEETS ===")

for p in ['d:/TT/Load Sheet.xlsx', 'd:/TT/backend/app/uploads/2026-27_SEM-II_lOADSHEET.xlsx', 'd:/TT/backend/app/uploads/2026-27_SEM-II_Load sheet exp.xlsx']:
    if os.path.exists(p):
        try:
            wb = openpyxl.load_workbook(p, data_only=True)
            print(f"\nFile: {p}")
            print(f"  Sheets: {wb.sheetnames}")
            for name in wb.sheetnames:
                ws = wb[name]
                print(f"  Sheet '{name}': {ws.max_row} rows, {ws.max_column} cols")
                # print first 5 non-empty rows
                rows_printed = 0
                for r in range(1, min(ws.max_row + 1, 30)):
                    vals = [str(ws.cell(r, c).value or '').strip() for c in range(1, min(ws.max_column + 1, 15))]
                    if any(vals):
                        print(f"    Row {r:2d}: {vals[:8]}")
                        rows_printed += 1
                        if rows_printed >= 6:
                            break
        except Exception as e:
            print(f"Error reading {p}: {e}")

print("\n=== INSPECTING PDFs ===")
for p in ['d:/TT/backend/app/uploads/central_slots_COMMON_Slot_AY2025-26_SEM-II.pdf', 'd:/TT/backend/app/uploads/aux_rooms_ClassRoom.pdf']:
    if os.path.exists(p):
        try:
            doc = fitz.open(p)
            print(f"\nPDF: {p}")
            print(f"  Pages: {len(doc)}")
            for pno in range(len(doc)):
                text = doc[pno].get_text()
                lines = [l.strip() for l in text.splitlines() if l.strip()]
                print(f"  Page {pno+1}: {len(lines)} lines. Sample:")
                for l in lines[:8]:
                    print(f"    {l}")
        except Exception as e:
            print(f"Error reading {p}: {e}")
