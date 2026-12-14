import openpyxl
import re

def parse_sem2_loadsheet_authoritative(excel_path: str):
    wb = openpyxl.load_workbook(excel_path, data_only=True)
    ws = wb['lOADSHEET']
    
    # 1. Parse right-side batchwise lab matrix (Cols 18-22, Rows 8-20)
    batch_matrix = {} # (class, subject_clean) -> {batch: [(fac, hrs)]}
    proj_matrix = {}  # batch -> [(fac, hrs)]
    
    curr_class = "SY"
    for r in range(7, 21):
        c18 = ws.cell(r, 18).value
        c18_str = str(c18 or "").strip().upper()
        if "TY" in c18_str:
            curr_class = "TY"
            continue
        elif "SY" in c18_str:
            curr_class = "SY"
            continue
            
        if not c18:
            continue
            
        subj_name = str(c18).strip()
        i1 = str(ws.cell(r, 19).value or "").strip()
        i2 = str(ws.cell(r, 20).value or "").strip()
        i3 = str(ws.cell(r, 21).value or "").strip()
        i4 = str(ws.cell(r, 22).value or "").strip()
        
        if "MAJOR PROJECT" in subj_name.upper():
            # Project rows (rows 16-20)
            for b_idx, fac_code in enumerate([i1, i2, i3, i4], 1):
                b_name = f"I{b_idx}"
                if fac_code:
                    proj_matrix.setdefault(b_name, {})
                    proj_matrix[b_name][fac_code] = proj_matrix[b_name].get(fac_code, 0) + 2 # 2h per session
        else:
            clean_k = re.sub(r'[^A-Z0-9]', '', subj_name.upper())
            b_map = {}
            for b_idx, fac_code in enumerate([i1, i2, i3, i4], 1):
                b_name = f"I{b_idx}"
                if fac_code:
                    b_map[b_name] = fac_code
            batch_matrix[(curr_class, clean_k)] = b_map

    # 2. Parse left-side faculty blocks (Cols 1-17, Rows 8-72)
    faculties = {}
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
        
        if code or name or (s_no and str(s_no).strip().replace('.','').isdigit()):
            f_code = str(code or "").strip()
            f_name = str(name or "").strip()
            if current_fac:
                faculties[current_fac["code"]] = current_fac
            current_fac = {
                "code": f_code,
                "name": f_name,
                "emp_id": str(emp_id or "").strip(),
                "sheet_col_l": int(float(tot12)) if tot12 is not None else 0,
                "items": []
            }
            
        def clean_h(v):
            if v is None or str(v).strip() in ['-', '', 'None']: return 0
            try: return int(float(v))
            except: return 0

        l_h = clean_h(l_val)
        p_h = clean_h(p_val)
        ip_h = clean_h(ip_val)
        proj_h = clean_h(proj_val)
        
        if current_fac and (subj or c_code or l_h or p_h or ip_h or proj_h):
            s_name = str(subj or "").strip()
            c_code_str = str(c_code or "").strip()
            cls_str = str(cls or "").strip()
            
            # Determine session type
            is_proj = "MAJOR PROJECT" in s_name.upper() or proj_h > 0
            is_ure = "URE" in s_name.upper() or "RI" in s_name.upper() or "RE4044" in c_code_str.upper()
            is_iip = "IIP" in s_name.upper() or "IP4024" in c_code_str.upper()
            is_ed = "ED" in s_name.upper() and ("4084" in c_code_str.upper() or len(s_name) <= 3)
            
            current_fac["items"].append({
                "row": r,
                "course_code": c_code_str,
                "course_name": s_name,
                "class_code": cls_str,
                "L": l_h,
                "P": p_h,
                "IP": ip_h,
                "Proj": proj_h,
                "is_proj": is_proj,
                "is_ure": is_ure,
                "is_iip": is_iip,
                "is_ed": is_ed
            })
            
    if current_fac:
        faculties[current_fac["code"]] = current_fac

    return faculties, batch_matrix, proj_matrix

# Test the extraction
facs, bm, pm = parse_sem2_loadsheet_authoritative('sample_data/2026-27_SEM-II_lOADSHEET.xlsx')

print(f"{'Code':<5} | {'Faculty Name':<30} | {'Col L':<6} | {'Computed Workload':<18} | {'Schedulable Contact':<20} | {'Match?'}")
print("-" * 95)

for code, f_data in facs.items():
    tot_workload = 0
    contact_hours = 0
    th_sum = 0
    pr_sum = 0
    ip_sum = 0
    proj_sum = 0
    ure_sum = 0
    ed_sum = 0
    
    for it in f_data["items"]:
        # Workload calculation
        row_tot = it["L"] + it["P"] + it["IP"] + it["Proj"]
        tot_workload += row_tot
        th_sum += it["L"]
        pr_sum += it["P"]
        if it["is_ure"]: ure_sum += it["IP"]
        elif it["is_iip"]: ip_sum += it["IP"]
        elif it["is_ed"]: ed_sum += (it["P"] if it["P"] > 0 else it["IP"])
        proj_sum += it["Proj"]
        
        # Schedulable contact hours: Theory + scheduled Practical + scheduled Proj
        if not (it["is_ure"] or it["is_iip"] or it["is_ed"]):
            contact_hours += (it["L"] + it["P"] + it["Proj"])
            
    col_l = f_data["sheet_col_l"]
    match = "MATCH 100%" if tot_workload == col_l else f"DIFF ({tot_workload} vs {col_l})"
    print(f"{code:<5} | {f_data['name'][:30]:<30} | {col_l:<6} | {tot_workload:<18} | {contact_hours:<20} | {match}")
