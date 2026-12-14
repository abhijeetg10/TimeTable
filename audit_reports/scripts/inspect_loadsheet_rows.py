import openpyxl

fp = 'd:/TT/backend/app/uploads/2026-27_SEM-II_lOADSHEET.xlsx'
wb = openpyxl.load_workbook(fp, data_only=True)
ws = wb['lOADSHEET']

print(f"Sheet dimensions: {ws.max_row} rows x {ws.max_column} cols")
for r in range(1, 40):
    vals = [ws.cell(r, c).value for c in range(1, ws.max_column + 1)]
    if any(vals):
        print(f"Row {r:2d}: {vals[:12]}")
