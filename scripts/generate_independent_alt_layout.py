"""
Independent Generator for Alternative-Layout Load Sheets.
Computes ground truth expected loads strictly outside the application parser.
Generates:
1. sample_data/alt_layout_sheet4_no_matrix.xlsx
   - Different column order: Course Code, Course Title, Faculty Name, Abbreviation, Cohort, Batch, L, P, T, Total
   - No batch matrix on right; practicals specified directly per row in left table.
2. sample_data/alt_layout_sheet5_split_sections.xlsx
   - Multi-tab load sheet (Section_A, Section_B) with shared and section-specific faculty.
"""
import json
from pathlib import Path
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

SAMPLE_DIR = Path(__file__).resolve().parent.parent / "sample_data"
SAMPLE_DIR.mkdir(parents=True, exist_ok=True)

def generate_sheet4_no_matrix():
    """
    Sheet 4: Different column order, No right-hand matrix.
    Practicals are specified directly per-batch in the table.
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "TEACHING LOAD"

    # Title header
    ws.append(["UNIVERSITY OF ENGINEERING - DEPARTMENT OF COMPUTING"])
    ws.append(["FACULTY WORKLOAD ALLOCATION (DIRECT BATCH ROWS - NO MATRIX)"])
    ws.append([]) # empty

    # Table Headers: Different Column Order
    headers = [
        "Course Code", "Course Title", "Faculty Name", "Abbr",
        "Class", "Batch", "L", "P", "T", "Total Load"
    ]
    ws.append(headers)

    # Raw row specifications (ground truth)
    # Faculty:
    # 1. MORPHEUS:
    #    - CS301 Operating Systems (TY, ALL): 3L
    #    - CS302 OS Lab (TY, B1): 2P
    #    - CS302 OS Lab (TY, B2): 2P
    #    - CS401 Advanced Networks (BTECH, ALL): 3L
    #    Total = 3 + 2 + 2 + 3 = 10
    # 2. TRINITY:
    #    - CS201 Data Structures (SY, ALL): 3L
    #    - CS202 DS Lab (SY, B1): 2P
    #    - CS202 DS Lab (SY, B2): 2P
    #    - CS202 DS Lab (SY, B3): 2P
    #    Total = 3 + 2 + 2 + 2 = 9
    # 3. NEO:
    #    - CS305 AI & Machine Learning (TY, ALL): 4L
    #    - CS306 ML Lab (TY, B1): 2P
    #    - CS306 ML Lab (TY, B2): 2P
    #    - CS306 ML Lab (TY, B3): 2P
    #    - CS490 Capstone Project (BTECH, ALL): 4L
    #    Total = 4 + 2 + 2 + 2 + 4 = 14
    # 4. CYPHOR: (Pure Theory Faculty, 0 practicals)
    #    - CS101 Discrete Maths (FY, ALL): 4L
    #    - CS205 Theory of Computation (SY, ALL): 4L
    #    Total = 4 + 4 = 8

    rows_data = [
        # MORPHEUS
        ["CS301", "Operating Systems", "Prof. Morpheus", "MORPH", "TY", "ALL", 3, 0, 0, 10],
        ["CS302", "OS Lab", "Prof. Morpheus", "MORPH", "TY", "B1", 0, 2, 0, ""],
        ["CS302", "OS Lab", "Prof. Morpheus", "MORPH", "TY", "B2", 0, 2, 0, ""],
        ["CS401", "Advanced Networks", "Prof. Morpheus", "MORPH", "BTECH", "ALL", 3, 0, 0, ""],

        # TRINITY
        ["CS201", "Data Structures", "Prof. Trinity", "TRIN", "SY", "ALL", 3, 0, 0, 9],
        ["CS202", "DS Lab", "Prof. Trinity", "TRIN", "SY", "B1", 0, 2, 0, ""],
        ["CS202", "DS Lab", "Prof. Trinity", "TRIN", "SY", "B2", 0, 2, 0, ""],
        ["CS202", "DS Lab", "Prof. Trinity", "TRIN", "SY", "B3", 0, 2, 0, ""],

        # NEO
        ["CS305", "AI & Machine Learning", "Prof. Neo", "NEO", "TY", "ALL", 4, 0, 0, 14],
        ["CS306", "ML Lab", "Prof. Neo", "NEO", "TY", "B1", 0, 2, 0, ""],
        ["CS306", "ML Lab", "Prof. Neo", "NEO", "TY", "B2", 0, 2, 0, ""],
        ["CS306", "ML Lab", "Prof. Neo", "NEO", "TY", "B3", 0, 2, 0, ""],
        ["CS490", "Capstone Project", "Prof. Neo", "NEO", "BTECH", "ALL", 4, 0, 0, ""],

        # CYPHOR
        ["CS101", "Discrete Mathematics", "Prof. Cyphor", "CYPH", "FY", "ALL", 4, 0, 0, 8],
        ["CS205", "Theory of Computation", "Prof. Cyphor", "CYPH", "SY", "ALL", 4, 0, 0, ""]
    ]

    for row in rows_data:
        ws.append(row)

    file_path = SAMPLE_DIR / "alt_layout_sheet4_no_matrix.xlsx"
    wb.save(file_path)

    expected_loads = {
        "MORPH": 10,
        "TRIN": 9,
        "NEO": 14,
        "CYPH": 8
    }

    print(f"Generated Sheet 4: {file_path}")
    print(f"Sheet 4 Expected Ground Truth Loads: {expected_loads}")
    return expected_loads

def generate_sheet5_split_sections():
    """
    Sheet 5: Multi-tab layout (Section A and Section B).
    Tests cross-tab / multi-section faculty extraction.
    """
    wb = openpyxl.Workbook()
    # Sheet 1: Section A
    ws_a = wb.active
    ws_a.title = "SECTION_A"

    ws_a.append(["FACULTY LOAD - SECTION A (COMPUTER SCIENCE)"])
    ws_a.append(["S.No", "Faculty Name", "Abbr", "Subject", "Code", "Class", "L", "P", "Total"])
    ws_a.append([1, "Dr. Bruce Wayne", "BW", "Software Engineering", "SE301", "TY", 3, 0, 7])
    ws_a.append(["", "", "", "SE Lab", "SE302", "TY", 0, 4, ""]) # 2 batches * 2h = 4h
    ws_a.append([2, "Dr. Clark Kent", "CK", "Cloud Infrastructure", "CI303", "TY", 4, 0, 8])
    ws_a.append(["", "", "", "Cloud Lab", "CI304", "TY", 0, 4, ""])

    # Sheet 2: Section B
    ws_b = wb.create_sheet(title="SECTION_B")
    ws_b.append(["FACULTY LOAD - SECTION B (INFORMATION TECHNOLOGY)"])
    ws_b.append(["S.No", "Faculty Name", "Abbr", "Subject", "Code", "Class", "L", "P", "Total"])
    ws_b.append([1, "Dr. Bruce Wayne", "BW", "Cyber Security", "IT305", "TY", 3, 0, 5])
    ws_b.append(["", "", "", "Security Lab", "IT306", "TY", 0, 2, ""])
    ws_b.append([2, "Dr. Diana Prince", "DP", "Mobile Computing", "IT307", "TY", 3, 0, 7])
    ws_b.append(["", "", "", "Mobile Lab", "IT308", "TY", 0, 4, ""])

    file_path = SAMPLE_DIR / "alt_layout_sheet5_split_sections.xlsx"
    wb.save(file_path)

    # Ground truth expected loads per tab:
    # Section A:
    #   BW: 3L + 4P = 7
    #   CK: 4L + 4P = 8
    # Section B:
    #   BW: 3L + 2P = 5
    #   DP: 3L + 4P = 7
    expected = {
        "SECTION_A": {"BW": 7, "CK": 8},
        "SECTION_B": {"BW": 5, "DP": 7}
    }
    print(f"Generated Sheet 5: {file_path}")
    print(f"Sheet 5 Expected Ground Truth Loads: {expected}")
    return expected

if __name__ == "__main__":
    generate_sheet4_no_matrix()
    generate_sheet5_split_sections()
