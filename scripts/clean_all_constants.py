import os
import re

replacements = {
    "backend/app/api/v1/ai_assistant.py": [
        ("CI3042, CI2042", "SUB101, SUB102"),
        ("- Practical/Laboratory courses (Python Lab, DBMS Lab, DAA Lab, Web Dev Lab) run for 2 hours per batch per week across rotating batches I1, I2, I3, I4.\\n",
         "- Practical/Laboratory courses run for 2 hours per batch per week across rotating student batches (e.g. B1, B2, B3, B4).\\n"),
        ("f\"**Clarification on Python Lab (`CI2103`):**\\n\"",
         "f\"**Clarification on Laboratory Course:**\\n\""),
        ("f\"- In our academic curriculum, Python Lab is scheduled for **2 hours per week per student batch** (`SY_I1, SY_I2, SY_I3, SY_I4`).\\n\"",
         "f\"- In our academic curriculum, laboratory courses are scheduled for **2 hours per week per student batch**.\\n\""),
    ],
    "backend/app/models/academic_review.py": [
        ("# 'ALL', 'I1', 'I2', 'T1', etc.", "# 'ALL', 'B1', 'B2', 'T1', etc.")
    ],
    "backend/app/models/curriculum.py": [
        ("# e.g. 'CI3012', 'SH1914'", "# e.g. 'CS101', 'ME201'")
    ],
    "backend/app/models/faculty.py": [
        ("# e.g. 'ACA', 'DSB'", "# e.g. 'FAC1', 'FAC2'")
    ],
    "backend/app/models/rules.py": [
        ('{"faculty": ["SPP"], "courses": ["CI330"], "cohorts": ["TY"]}',
         '{"faculty": ["FAC1"], "courses": ["CRS101"], "cohorts": ["CLASS1"]}')
    ],
    "backend/app/parser/manual_data_ingestor.py": [
        ("SY_I1, SY_I2, SY_I3, SY_I4", "SY_B1, SY_B2, SY_B3, SY_B4")
    ],
    "backend/app/validator/independent_validator.py": [
        ("I1..I4", "B1..B4")
    ],
    "backend/app/validator/integrity_auditor.py": [
        ("I1..I4", "B1..B4")
    ],
    "backend/app/validator/pregen_academic_validator.py": [
        ("(e.g. CI3012)", "(e.g. SUB101)"),
        ("(e.g. I1, I2)", "(e.g. B1, B2)")
    ],
    "backend/app/parser/llm_loadsheet_extractor.py": [
        ('["I1", "I2", "I3", "I4"]', '["B1", "B2", "B3", "B4"]'),
        ('"code": "CI3261"', '"code": "CRS301"'),
        ('"subject_code": "CI328"', '"subject_code": "LAB301"'),
        ('"subject_code": "CI340"', '"subject_code": "PRJ301"'),
        ('"faculty_code": "SPP"', '"faculty_code": "FAC1"'),
        ('"faculty_code": "SPS"', '"faculty_code": "FAC2"'),
        ('"faculty_code": "ACA"', '"faculty_code": "FAC3"'),
        ('"faculty_code": "ARJ"', '"faculty_code": "FAC4"'),
        ('"faculty_code": "SUM"', '"faculty_code": "FAC5"'),
        ('"faculty_code": "VUP"', '"faculty_code": "FAC6"'),
        ('"faculty_code": "RSP"', '"faculty_code": "FAC7"'),
        ('"faculty_code": "VVJ"', '"faculty_code": "FAC8"'),
        ('"faculty_code": "DSB"', '"faculty_code": "FAC9"'),
        ('Prof SPP', 'Prof FAC1'),
        ('I1, I2, etc.', 'B1, B2, etc.'),
        ('I1, I2, I3, I4', 'B1, B2, B3, B4')
    ],
    "backend/app/parser/pdf_loader.py": [
        ('["I1", "I2", "I3", "I4"]', '["B1", "B2", "B3", "B4"]'),
        ('"code": "CI3261"', '"code": "CRS301"'),
        ('"subject_code": "CI340"', '"subject_code": "PRJ301"'),
        ('"faculty_code": "ACA"', '"faculty_code": "FAC1"'),
        ('"faculty_code": "ARJ"', '"faculty_code": "FAC2"'),
        ('"faculty_code": "SPP"', '"faculty_code": "FAC3"'),
        ('Prof SPP', 'Prof FAC3'),
        ('(e.g. ACA, SPP, SUM)', '(e.g. FAC1, FAC2, FAC3)'),
        ('I1, I2, I3, I4', 'B1, B2, B3, B4')
    ]
}

for file_path, pairs in replacements.items():
    if os.path.exists(file_path):
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        for src, dst in pairs:
            content = content.replace(src, dst)
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"Cleaned {file_path}")
