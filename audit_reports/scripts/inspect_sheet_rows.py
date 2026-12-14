import openpyxl

wb = openpyxl.load_workbook('sample_data/2026-27_SEM-II_lOADSHEET.xlsx', data_only=True)
ws = wb['lOADSHEET']

print(f"{'Row':<4} | {'S.No':<4} | {'Code':<5} | {'Faculty':<30} | {'Subject':<32} | {'Class':<5} | {'L':<3} | {'P':<3} | {'IP':<4} | {'Proj':<4} | {'Tot12':<5} | {'L13':<4} | {'P14':<4} | {'IP15':<4} | {'Pr16':<4}")
print("-" * 145)

for r in range(7, 75):
    c1 = ws.cell(r, 1).value
    c2 = ws.cell(r, 2).value
    c3 = ws.cell(r, 3).value
    c4 = ws.cell(r, 4).value
    c5 = ws.cell(r, 5).value
    c6 = ws.cell(r, 6).value
    c7 = ws.cell(r, 7).value
    c8 = ws.cell(r, 8).value
    c9 = ws.cell(r, 9).value
    c10 = ws.cell(r, 10).value
    c11 = ws.cell(r, 11).value
    c12 = ws.cell(r, 12).value
    c13 = ws.cell(r, 13).value
    c14 = ws.cell(r, 14).value
    c15 = ws.cell(r, 15).value
    c16 = ws.cell(r, 16).value
    
    # print if any value in row
    if any(x is not None for x in [c1, c3, c4, c5, c8, c9, c10, c11, c12]):
        print(f"{r:<4} | {str(c1 or ''):<4} | {str(c3 or ''):<5} | {str(c4 or '')[:30]:<30} | {str(c5 or '')[:32]:<32} | {str(c7 or ''):<5} | {str(c8 or ''):<3} | {str(c9 or ''):<3} | {str(c10 or ''):<4} | {str(c11 or ''):<4} | {str(c12 or ''):<5} | {str(c13 or ''):<4} | {str(c14 or ''):<4} | {str(c15 or ''):<4} | {str(c16 or ''):<4}")
