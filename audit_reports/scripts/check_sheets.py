import openpyxl

for fp in ['d:/TT/backend/app/uploads/2026-27_SEM-II_lOADSHEET.xlsx', 'd:/TT/Load Sheet.xlsx']:
    wb = openpyxl.load_workbook(fp, data_only=True)
    print(f"=== {fp} ===")
    print("Sheets:", wb.sheetnames)
    ws = wb.active
    print(f"Active sheet: {ws.title}, max_row: {ws.max_row}, max_col: {ws.max_column}")
    for r in range(1, min(ws.max_row+1, 40)):
        row_vals = [ws.cell(r, c).value for c in range(1, min(ws.max_column+1, 12))]
        if any(row_vals):
            print(f"Row {r:2d}: {row_vals}")
