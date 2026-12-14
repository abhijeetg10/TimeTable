import openpyxl
import re

wb = openpyxl.load_workbook('sample_data/2026-27_SEM-II_lOADSHEET.xlsx', data_only=True)
ws = wb['lOADSHEET']

faculties = []
current_fac = None

for r in range(8, 73):
    s_no = ws.cell(r, 1).value
    emp_id = ws.cell(r, 2).value
    code = ws.cell(r, 3).value
    name = ws.cell(r, 4).value
    
    subj = ws.cell(r, 5).value
    c_code = ws.cell(r, 6).value
    cls = ws.cell(r, 7).value
    l_val = ws.cell(r, 8).value
    p_val = ws.cell(r, 9).value
    ip_val = ws.cell(r, 10).value
    proj_val = ws.cell(r, 11).value
    tot12 = ws.cell(r, 12).value
    l13 = ws.cell(r, 13).value
    p14 = ws.cell(r, 14).value
    ip15 = ws.cell(r, 15).value
    proj16 = ws.cell(r, 16).value
    
    if code or name or (s_no and str(s_no).strip()):
        if current_fac:
            faculties.append(current_fac)
        current_fac = {
            "s_no": s_no,
            "emp_id": emp_id,
            "code": str(code or "").strip(),
            "name": str(name or "").strip(),
            "sheet_tot12": tot12,
            "sheet_l13": l13,
            "sheet_p14": p14,
            "sheet_ip15": ip15,
            "sheet_proj16": proj16,
            "rows": []
        }
    
    if current_fac and (subj or c_code or l_val or p_val or ip_val or proj_val):
        current_fac["rows"].append({
            "row": r,
            "subj": str(subj or "").strip(),
            "course_code": str(c_code or "").strip(),
            "class": str(cls or "").strip(),
            "L": float(l_val or 0) if l_val is not None else 0.0,
            "P": float(p_val or 0) if p_val is not None else 0.0,
            "IP": float(ip_val or 0) if ip_val is not None else 0.0,
            "Proj": float(proj_val or 0) if proj_val is not None else 0.0
        })

if current_fac:
    faculties.append(current_fac)

print(f"Found {len(faculties)} faculty blocks in sheet.\n")

print(f"{'Code':<5} | {'Faculty Name':<32} | {'Sheet Tot':<9} | {'Hand Sum L':<10} | {'Hand Sum P':<10} | {'Hand Sum IP':<11} | {'Hand Sum Proj':<13} | {'Hand Total':<10} | {'Match?'}")
print("-" * 125)

for f in faculties:
    sum_l = sum(r["L"] for r in f["rows"])
    sum_p = sum(r["P"] for r in f["rows"])
    sum_ip = sum(r["IP"] for r in f["rows"])
    sum_proj = sum(r["Proj"] for r in f["rows"])
    hand_tot = sum_l + sum_p + sum_ip + sum_proj
    st = f["sheet_tot12"]
    st_val = float(st) if st is not None and str(st).replace('.','',1).isdigit() else 0.0
    match = "YES" if abs(hand_tot - st_val) < 0.01 else f"DIFF ({hand_tot} vs {st_val})"
    print(f"{f['code']:<5} | {f['name'][:32]:<32} | {str(st):<9} | {sum_l:<10.1f} | {sum_p:<10.1f} | {sum_ip:<11.1f} | {sum_proj:<13.1f} | {hand_tot:<10.1f} | {match}")
