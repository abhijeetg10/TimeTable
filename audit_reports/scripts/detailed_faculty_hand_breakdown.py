import openpyxl

wb = openpyxl.load_workbook('sample_data/2026-27_SEM-II_lOADSHEET.xlsx', data_only=True)
ws = wb['lOADSHEET']

fac_codes = ['ACA', 'DSB', 'SPP', 'SUM', 'PTS', 'DTM', 'MNM', 'ARJ', 'MSK', 'RSP', 'VUP', 'VVJ', 'SPS', 'TNK', 'PSP']

for target in fac_codes:
    print(f"\n==================================================")
    print(f"FACULTY: {target}")
    print(f"==================================================")
    # 1. Left table rows
    found_rows = []
    for r in range(8, 73):
        code = str(ws.cell(r, 3).value or "").strip()
        if code == target:
            # find all rows until next faculty
            curr_r = r
            while curr_r <= 72:
                s_c = str(ws.cell(curr_r, 3).value or "").strip()
                s_no = ws.cell(curr_r, 1).value
                if curr_r > r and (s_c != "" or (s_no is not None and str(s_no).strip().isdigit())):
                    break
                subj = ws.cell(curr_r, 5).value
                c_code = ws.cell(curr_r, 6).value
                cls = ws.cell(curr_r, 7).value
                l_val = ws.cell(curr_r, 8).value
                p_val = ws.cell(curr_r, 9).value
                ip_val = ws.cell(curr_r, 10).value
                proj_val = ws.cell(curr_r, 11).value
                tot12 = ws.cell(curr_r, 12).value
                if any(x is not None for x in [subj, c_code, l_val, p_val, ip_val, proj_val]):
                    found_rows.append((curr_r, subj, c_code, cls, l_val, p_val, ip_val, proj_val, tot12))
                curr_r += 1
            break
            
    print("  [LEFT TABLE ROWS]")
    for r_data in found_rows:
        r, subj, c_code, cls, l_val, p_val, ip_val, proj_val, tot12 = r_data
        print(f"    Row {r:2d} (E{r}:K{r}): {str(c_code):8s} | {str(subj)[:28]:28s} | Class={str(cls):5s} | L={str(l_val or 0):4s} P={str(p_val or 0):4s} IP={str(ip_val or 0):4s} Proj={str(proj_val or 0):4s} | StatedTot(L{r})={str(tot12 or '')}")

    # 2. Right table batchwise lab matrix entries
    print("  [RIGHT TABLE BATCHWISE LAB MATRIX ENTRIES (Cols 18-22 / R8-R20)]")
    for r in range(8, 21):
        lab_name = ws.cell(r, 18).value
        i1 = str(ws.cell(r, 19).value or "").strip()
        i2 = str(ws.cell(r, 20).value or "").strip()
        i3 = str(ws.cell(r, 21).value or "").strip()
        i4 = str(ws.cell(r, 22).value or "").strip()
        matched_batches = []
        if i1 == target: matched_batches.append("I1")
        if i2 == target: matched_batches.append("I2")
        if i3 == target: matched_batches.append("I3")
        if i4 == target: matched_batches.append("I4")
        if matched_batches:
            print(f"    Row {r:2d} (R{r}:V{r}): {str(lab_name):32s} -> Batches: {', '.join(matched_batches)}")
