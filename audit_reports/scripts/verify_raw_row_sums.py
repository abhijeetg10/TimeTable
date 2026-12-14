import openpyxl

wb = openpyxl.load_workbook('sample_data/2026-27_SEM-II_lOADSHEET.xlsx', data_only=True)
ws = wb['lOADSHEET']

faculties = []
curr_fac = None
for r in range(8, 73):
    s_no = ws.cell(r, 1).value
    code = ws.cell(r, 3).value
    name = ws.cell(r, 4).value
    tot_l = ws.cell(r, 12).value
    if code or name or (s_no and str(s_no).strip().replace('.', '').isdigit()):
        if curr_fac: faculties.append(curr_fac)
        curr_fac = {
            'code': str(code or '').strip(),
            'name': str(name or '').strip(),
            'col_l': int(float(tot_l)) if tot_l else 0,
            'rows': []
        }
    
    def to_i(v):
        if not v or str(v).strip() in ['-', '', 'None']: return 0
        try: return int(float(v))
        except: return 0

    l = to_i(ws.cell(r, 8).value)
    p = to_i(ws.cell(r, 9).value)
    ip = to_i(ws.cell(r, 10).value)
    proj = to_i(ws.cell(r, 11).value)
    subj = ws.cell(r, 5).value
    c_code = ws.cell(r, 6).value
    cls = ws.cell(r, 7).value
    if curr_fac and (subj or c_code or l or p or ip or proj):
        curr_fac['rows'].append({
            'r': r, 'subj': subj, 'c_code': c_code, 'cls': cls,
            'L': l, 'P': p, 'IP': ip, 'Proj': proj, 'sum': l + p + ip + proj
        })
if curr_fac: faculties.append(curr_fac)

print(f"Parsed {len(faculties)} faculties:")
for f in faculties:
    row_sum = sum(x['sum'] for x in f['rows'])
    match = (row_sum == f['col_l'])
    print(f"{f['code']:<5} | Stated Col L: {f['col_l']:<3} | row_sum: {row_sum:<3} | match={match}")
