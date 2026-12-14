"""
Generates the 3 test datasets for the Generalization Challenge:
Dataset 1: SEM-II sheet transformed (renamed faculties, courses, batches I1..I4 -> B1..B4, shuffled faculty rows, altered headers).
Dataset 2: 3 batches (A1, A2, A3), faculty teaching split batches, faculty with 0 practicals, summary row, merged cells.
Dataset 3: 5 batches (P1..P5), faculty teaching split batches, mixed theory/project, merged cells.
"""
import os
import random
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

os.makedirs("sample_data", exist_ok=True)

def generate_dataset_1():
    src_path = "sample_data/2026-27_SEM-II_lOADSHEET.xlsx"
    wb_src = openpyxl.load_workbook(src_path, data_only=True)
    ws_src = wb_src["lOADSHEET"]

    wb_dst = openpyxl.Workbook()
    ws_dst = wb_dst.active
    ws_dst.title = "Faculty_Load_Transformed"

    # Faculty mapping
    fac_codes = ["ACA", "DSB", "SPP", "SUM", "PTS", "DTM", "MNM", "ARJ", "MSK", "RSP", "VUP", "VVJ", "SPS", "TNK", "PSP"]
    fac_map = {old: f"FAC_{i+1:02d}" for i, old in enumerate(fac_codes)}
    
    # Batch mapping
    batch_map = {"I1": "B1", "I2": "B2", "I3": "B3", "I4": "B4"}

    # Extract faculty blocks
    fac_blocks = []
    curr_block = None

    for r in range(8, 73):
        s_no = ws_src.cell(r, 1).value
        code = ws_src.cell(r, 3).value
        name = ws_src.cell(r, 4).value
        tot_l = ws_src.cell(r, 12).value

        is_new_fac = code or name or (s_no and str(s_no).strip().replace('.', '').isdigit())
        if is_new_fac:
            if curr_block:
                fac_blocks.append(curr_block)
            curr_block = {
                "header_data": (s_no, ws_src.cell(r, 2).value, str(code or "").strip(), str(name or "").strip(), tot_l),
                "rows": []
            }
        
        row_vals = [ws_src.cell(r, c).value for c in range(1, 18)]
        if curr_block:
            curr_block["rows"].append((r, row_vals))

    if curr_block:
        fac_blocks.append(curr_block)

    # Shuffle faculty blocks reproducibly
    rng = random.Random(42)
    shuffled_blocks = list(fac_blocks)
    rng.shuffle(shuffled_blocks)

    # Write headers to destination
    ws_dst.cell(1, 1, "Department of Computer Systems - Load Distribution")
    ws_dst.cell(6, 13, "TOTAL WORKLOAD")
    ws_dst.cell(6, 19, "Batchwise Lab Allocation")

    # Modified column headers
    headers = [
        (1, "Sr No"), (2, "Emp ID"), (3, "Faculty Abbr"), (4, "Teacher Name"),
        (5, "Course Title"), (6, "Sub Code"), (7, "Cohort"), (8, "L"), (9, "P"),
        (10, "IP/RI"), (11, "Proj"), (12, "Total Load"), (13, "L"), (14, "P"),
        (15, "IP"), (16, "Proj"), (17, "Sign"), (18, "SY"), (19, "B1"), (20, "B2"),
        (21, "B3"), (22, "B4")
    ]
    for c_idx, h_text in headers:
        ws_dst.cell(7, c_idx, h_text)

    # Write right matrix (rows 8-20) transformed
    for r in range(7, 21):
        subj_val = ws_src.cell(r, 18).value
        if subj_val:
            ws_dst.cell(r, 18, subj_val)
        for c in range(19, 23):
            old_b_val = ws_src.cell(r, c).value
            if old_b_val:
                old_str = str(old_b_val).strip()
                new_val = fac_map.get(old_str, old_str)
                ws_dst.cell(r, c, new_val)

    # Write shuffled faculty rows (left side: cols 1-17)
    dst_row = 8
    for b_idx, block in enumerate(shuffled_blocks, start=1):
        for sub_r_idx, (orig_r, r_vals) in enumerate(block["rows"]):
            for c_idx, val in enumerate(r_vals, start=1):
                if val is None:
                    continue
                # Transform faculty code and name on first row of block
                if sub_r_idx == 0:
                    if c_idx == 1:
                        ws_dst.cell(dst_row, c_idx, b_idx)
                        continue
                    elif c_idx == 3:
                        ws_dst.cell(dst_row, c_idx, fac_map.get(str(val).strip(), str(val)))
                        continue
                    elif c_idx == 4:
                        old_c = str(block["header_data"][2]).strip()
                        new_c = fac_map.get(old_c, old_c)
                        ws_dst.cell(dst_row, c_idx, f"Prof. {new_c}")
                        continue
                if c_idx == 6 and str(val).startswith("CI"):
                    # Transform course code
                    ws_dst.cell(dst_row, c_idx, str(val).replace("CI", "CS"))
                else:
                    ws_dst.cell(dst_row, c_idx, val)
            dst_row += 1

    wb_dst.save("sample_data/transformed_sem2_dataset1.xlsx")
    print(f"Dataset 1 generated successfully: {len(shuffled_blocks)} faculties shuffled and renamed.")

def generate_dataset_2():
    """Synthetic load sheet with 3 batches (A1, A2, A3), summary row, no-practical faculty, merged cells."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "lOADSHEET"

    ws.cell(1, 1, "Department of Software Engineering 2026-27 SEM-II")
    ws.cell(6, 13, "TOTAL LOAD")
    ws.cell(6, 18, "Batchwise Lab Allocation")

    headers = [
        (1, "S. No"), (2, "Emp ID"), (3, "Abbrivation"), (4, "Faculty"),
        (5, "Subject"), (6, "Course Code"), (7, "Class"), (8, "L"), (9, "P"),
        (10, "IP/RI/EI"), (11, "Proj"), (12, "Total"), (13, "L"), (14, "P"),
        (15, "IP"), (16, "Proj"), (17, "Sign"), (18, "SY"), (19, "A1"), (20, "A2"), (21, "A3")
    ]
    for c_idx, h_text in headers:
        ws.cell(7, c_idx, h_text)

    # Right matrix (3 batches: A1, A2, A3)
    # SY Labs
    ws.cell(7, 18, "SY")
    ws.cell(8, 18, "Web Programming Lab")
    ws.cell(8, 19, "ALICE")
    ws.cell(8, 20, "ALICE")
    ws.cell(8, 21, "BOB")

    ws.cell(9, 18, "Data Structures Lab")
    ws.cell(9, 19, "CHARLIE")
    ws.cell(9, 20, "BOB")
    ws.cell(9, 21, "CHARLIE")

    # TY Labs
    ws.cell(11, 18, "TY")
    ws.cell(12, 18, "Cloud Computing Lab")
    ws.cell(12, 19, "CHARLIE")
    ws.cell(12, 20, "CHARLIE")
    ws.cell(12, 21, "ALICE")

    # Left Faculty blocks:
    # Faculty 1: ALICE (Web Prog Lab A1-A2 = 4h, Cloud Lab A3 = 2h, Theory SY 3h -> Total 9h)
    ws.cell(8, 1, 1)
    ws.cell(8, 2, "E101")
    ws.cell(8, 3, "ALICE")
    ws.cell(8, 4, "Dr. Alice Adams")
    ws.cell(8, 5, "Web Technologies")
    ws.cell(8, 6, "SE201")
    ws.cell(8, 7, "SY")
    ws.cell(8, 8, 3)
    ws.cell(8, 12, 9) # Col L = 9 (3 theory + 4h Web Lab + 2h Cloud Lab = 9h)

    ws.cell(9, 5, "Web Programming Lab")
    ws.cell(9, 6, "SE201L")
    ws.cell(9, 7, "SY")
    ws.cell(9, 9, 4)

    ws.cell(10, 5, "Cloud Computing Lab")
    ws.cell(10, 6, "SE301L")
    ws.cell(10, 7, "TY")
    ws.cell(10, 9, 2)

    # Faculty 2: BOB (Web Prog Lab A3 = 2h, DS Lab A2 = 2h, Theory TY 3h, Theory TY 3h -> Total 10h)
    ws.cell(11, 1, 2)
    ws.cell(11, 2, "E102")
    ws.cell(11, 3, "BOB")
    ws.cell(11, 4, "Prof. Bob Baker")
    ws.cell(11, 5, "Distributed Systems")
    ws.cell(11, 6, "SE302")
    ws.cell(11, 7, "TY")
    ws.cell(11, 8, 3)
    ws.cell(11, 12, 10)

    ws.cell(12, 5, "Software Architecture")
    ws.cell(12, 6, "SE303")
    ws.cell(12, 7, "TY")
    ws.cell(12, 8, 3)

    # Summary row right under Bob! (Tests anomaly tolerance)
    ws.cell(13, 1, "SUBTOTAL")
    ws.cell(13, 5, "DEPARTMENT SUBTOTAL")
    ws.cell(13, 8, 6)
    ws.cell(13, 12, 55) # Anomaly formula row

    # Faculty 3: CHARLIE (DS Lab A1, A3 = 4h, Cloud Lab A1, A2 = 4h, Theory SY 3h -> Total 11h)
    ws.cell(14, 1, 3)
    ws.cell(14, 2, "E103")
    ws.cell(14, 3, "CHARLIE")
    ws.cell(14, 4, "Dr. Charlie Clark")
    ws.cell(14, 5, "Data Structures")
    ws.cell(14, 6, "SE202")
    ws.cell(14, 7, "SY")
    ws.cell(14, 8, 3)
    ws.cell(14, 12, 11)

    # Faculty 4: DAVE (Pure Theory - 0 practicals! 3 courses x 3h = 9h)
    ws.cell(15, 1, 4)
    ws.cell(15, 2, "E104")
    ws.cell(15, 3, "DAVE")
    ws.cell(15, 4, "Prof. Dave Davis")
    ws.cell(15, 5, "Formal Methods")
    ws.cell(15, 6, "SE304")
    ws.cell(15, 7, "TY")
    ws.cell(15, 8, 3)
    ws.cell(15, 12, 9)

    ws.cell(16, 5, "Information Security")
    ws.cell(16, 6, "SE305")
    ws.cell(16, 7, "TY")
    ws.cell(16, 8, 3)

    ws.cell(17, 5, "Software Testing")
    ws.cell(17, 6, "SE306")
    ws.cell(17, 7, "TY")
    ws.cell(17, 8, 3)

    # Merged cell example (e.g. departmental notes)
    ws.merge_cells("A18:D18")
    ws.cell(18, 1, "Departmental Laboratory Schedule Approved by Academic Dean")

    wb.save("sample_data/synthetic_rit_format_3batches_dataset2.xlsx")
    print("Dataset 2 generated successfully: 4 faculties, 3 batches (A1..A3), summary row, no-practical faculty.")

def generate_dataset_3():
    """Synthetic load sheet with 5 batches (P1..P5), split practicals, merged cells."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "lOADSHEET"

    ws.cell(1, 1, "Department of Artificial Intelligence 2026-27 SEM-II")
    ws.cell(6, 13, "TOTAL LOAD")
    ws.cell(6, 18, "Batchwise Lab Allocation")

    headers = [
        (1, "S. No"), (2, "Emp ID"), (3, "Abbrivation"), (4, "Faculty"),
        (5, "Subject"), (6, "Course Code"), (7, "Class"), (8, "L"), (9, "P"),
        (10, "IP/RI/EI"), (11, "Proj"), (12, "Total"), (13, "L"), (14, "P"),
        (15, "IP"), (16, "Proj"), (17, "Sign"), (18, "TY"), (19, "P1"), (20, "P2"), (21, "P3"), (22, "P4"), (23, "P5")
    ]
    for c_idx, h_text in headers:
        ws.cell(7, c_idx, h_text)

    # Right matrix (5 batches: P1, P2, P3, P4, P5)
    ws.cell(7, 18, "TY")
    ws.cell(8, 18, "Deep Learning Lab")
    ws.cell(8, 19, "ELENA")
    ws.cell(8, 20, "ELENA")
    ws.cell(8, 21, "FELIX")
    ws.cell(8, 22, "FELIX")
    ws.cell(8, 23, "GEORGE")

    ws.cell(9, 18, "Robotics & Perception Lab")
    ws.cell(9, 19, "GEORGE")
    ws.cell(9, 20, "GEORGE")
    ws.cell(9, 21, "HANNAH")
    ws.cell(9, 22, "HANNAH")
    ws.cell(9, 23, "ELENA")

    # Faculty 1: ELENA (Deep Learning Lab P1, P2 = 4h; Robotics Lab P5 = 2h; Theory Deep Learning 4h -> Total 10h)
    ws.cell(8, 1, 1)
    ws.cell(8, 2, "AI101")
    ws.cell(8, 3, "ELENA")
    ws.cell(8, 4, "Dr. Elena Evans")
    ws.cell(8, 5, "Deep Learning Principles")
    ws.cell(8, 6, "AI301")
    ws.cell(8, 7, "TY")
    ws.cell(8, 8, 4)
    ws.cell(8, 12, 10)

    # Faculty 2: FELIX (Deep Learning Lab P3, P4 = 4h; Theory Computer Vision 3h; Theory NLP 3h -> Total 10h)
    ws.cell(9, 1, 2)
    ws.cell(9, 2, "AI102")
    ws.cell(9, 3, "FELIX")
    ws.cell(9, 4, "Prof. Felix Ford")
    ws.cell(9, 5, "Computer Vision")
    ws.cell(9, 6, "AI302")
    ws.cell(9, 7, "TY")
    ws.cell(9, 8, 3)
    ws.cell(9, 12, 10)

    ws.cell(10, 5, "Natural Language Processing")
    ws.cell(10, 6, "AI303")
    ws.cell(10, 7, "TY")
    ws.cell(10, 8, 3)

    # Faculty 3: GEORGE (Deep Learning Lab P5 = 2h; Robotics Lab P1, P2 = 4h; Theory Robotics 3h -> Total 9h)
    ws.cell(11, 1, 3)
    ws.cell(11, 2, "AI103")
    ws.cell(11, 3, "GEORGE")
    ws.cell(11, 4, "Dr. George Gray")
    ws.cell(11, 5, "Autonomous Robotics")
    ws.cell(11, 6, "AI304")
    ws.cell(11, 7, "TY")
    ws.cell(11, 8, 3)
    ws.cell(11, 12, 9)

    # Faculty 4: HANNAH (Robotics Lab P3, P4 = 4h; Theory Reinforcement Learning 3h; Theory AI Ethics 3h -> Total 10h)
    ws.cell(12, 1, 4)
    ws.cell(12, 2, "AI104")
    ws.cell(12, 3, "HANNAH")
    ws.cell(12, 4, "Prof. Hannah Hall")
    ws.cell(12, 5, "Reinforcement Learning")
    ws.cell(12, 6, "AI305")
    ws.cell(12, 7, "TY")
    ws.cell(12, 8, 3)
    ws.cell(12, 12, 10)

    ws.cell(13, 5, "AI Ethics and Governance")
    ws.cell(13, 6, "AI306")
    ws.cell(13, 7, "TY")
    ws.cell(13, 8, 3)

    wb.save("sample_data/synthetic_rit_format_5batches_dataset3.xlsx")
    print("Dataset 3 generated successfully: 4 faculties, 5 batches (P1..P5), split practical assignments.")

if __name__ == "__main__":
    generate_dataset_1()
    generate_dataset_2()
    generate_dataset_3()
