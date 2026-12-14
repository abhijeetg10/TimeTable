import openpyxl

wb = openpyxl.load_workbook('sample_data/Load Sheet.xlsx', data_only=True)
print("=== SHEETS IN Load Sheet.xlsx ===")
for sname in wb.sheetnames:
    ws = wb[sname]
    print(f"Sheet '{sname}': max_row={ws.max_row}, max_col={ws.max_column}")

ws = wb['2026-27-Faculty Load ']
print("\n=== '2026-27-Faculty Load ' Rows 1-50 ===")
for r in range(1, 50):
    row_vals = [ws.cell(r, c).value for c in range(1, 20)]
    if any(v is not None for v in row_vals):
        non_empty = [(c, v) for c, v in enumerate(row_vals, 1) if v is not None]
        print(f"R{r:2d}: " + " | ".join([f"C{c}:{v}" for c, v in non_empty[:10]]))
