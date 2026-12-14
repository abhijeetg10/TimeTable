import openpyxl

wb = openpyxl.load_workbook('sample_data/Load Sheet.xlsx', data_only=True)
ws = wb['2026-27-Faculty Load ']

faculties = []
current_fac = None

for r in range(4, 80):
    s_no = ws.cell(r, 1).value
    name = ws.cell(r, 2).value
    subj = ws.cell(r, 3).value
    c_code = ws.cell(r, 4).value
    cls = ws.cell(r, 5).value
    l_val = ws.cell(r, 6).value
    p_val = ws.cell(r, 7).value
    proj_val = ws.cell(r, 8).value
    tot = ws.cell(r, 9).value
    
    if (s_no and str(s_no).strip().isdigit()) or (name and str(name).strip() and any(k in str(name) for k in ['Dr.', 'Prof.', 'Mr.', 'Ms.'])):
        if current_fac:
            faculties.append(current_fac)
        current_fac = {
            "s_no": s_no,
            "name": str(name or "").strip(),
            "sheet_tot": tot,
            "rows": []
        }
    
    def parse_h(v):
        if v is None or str(v).strip() in ['-', '', 'None']: return 0.0
        try: return float(v)
        except: return 0.0

    if current_fac and (subj or c_code or l_val or p_val or proj_val):
        current_fac["rows"].append({
            "row": r,
            "subj": str(subj or "").strip(),
            "course_code": str(c_code or "").strip(),
            "class": str(cls or "").strip(),
            "L": parse_h(l_val),
            "P": parse_h(p_val),
            "Proj": parse_h(proj_val)
        })

if current_fac:
    faculties.append(current_fac)

print(f"Found {len(faculties)} faculty blocks in SEM-I sheet.\n")
print(f"{'Faculty Name':<35} | {'Sheet Tot':<9} | {'Sum L':<7} | {'Sum P':<7} | {'Sum Proj':<9} | {'Hand Tot':<9} | {'Match?'}")
print("-" * 105)

for f in faculties:
    sum_l = sum(r["L"] for r in f["rows"])
    sum_p = sum(r["P"] for r in f["rows"])
    sum_proj = sum(r["Proj"] for r in f["rows"])
    hand_tot = sum_l + sum_p + sum_proj
    st = f["sheet_tot"]
    st_val = float(st) if st is not None and str(st).replace('.','',1).isdigit() else 0.0
    match = "YES" if abs(hand_tot - st_val) < 0.01 else f"DIFF ({hand_tot} vs {st_val})"
    print(f"{f['name'][:35]:<35} | {str(st):<9} | {sum_l:<7.1f} | {sum_p:<7.1f} | {sum_proj:<9.1f} | {hand_tot:<9.1f} | {match}")
