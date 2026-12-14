import openpyxl

wb = openpyxl.load_workbook('sample_data/2026-27_SEM-II_lOADSHEET.xlsx', data_only=True)
ws = wb['lOADSHEET']

for r in range(7, 21):
    c18 = ws.cell(r, 18).value
    i1 = ws.cell(r, 19).value
    i2 = ws.cell(r, 20).value
    i3 = ws.cell(r, 21).value
    i4 = ws.cell(r, 22).value
    print(f"R{r:2d}: {str(c18):40s} | I1={i1} I2={i2} I3={i3} I4={i4}")
