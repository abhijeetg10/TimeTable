import os
import re

def refactor_excel_loader():
    path = "backend/app/parser/excel_loader.py"
    with open(path, "r", encoding="utf-8") as f:
        code = f.read()

    # 1. In parse_batchwise_lab_matrix docstrings & comments
    code = code.replace(
        'Identifies multi-batch practicals and Major Project (CI340):',
        'Identifies multi-batch practicals and project courses:'
    )
    code = code.replace(
        '- 4 parallel batches (e.g. I1, I2, I3, I4).',
        '- Parallel batches per class (e.g. B1, B2, B3, B4).'
    )
    code = code.replace(
        'batch_headers = ["I1", "I2", "I3", "I4"]',
        'batch_headers = [f"B{idx}" for idx in range(1, 5)]'
    )
    code = code.replace(
        "b_names = cl_data[\"batches\"] # e.g. ['I1', 'I2', 'I3', 'I4']",
        "b_names = cl_data[\"batches\"]"
    )

    # 2. In run_normalization_pipeline:
    # Replace Section 4, 5, 6, 7 with dynamic matrix-first batch detection and generalized entity creation
    old_sec4_to_7_pattern = re.compile(
        r"# 4\. Student Groups registry.*?# =========================================================================\s+# AUTHORITATIVE EXTRACTION",
        re.DOTALL
    )

    new_sec4_to_7 = '''    # 4. Resolve Faculty Load Sheet dynamically
    ws_fac, sheet_name = resolve_target_worksheet(
        wb,
        ["LOADSHEET", "LOAD SHEET", "FACULTY LOAD", "TEACHING LOAD", "LOAD", "2026-27-FACULTY LOAD"]
    )
    header_row, col_map = detect_table_structure(ws_fac)

    # 5. Detect Right-Side Batchwise Lab & Project Matrix Dynamically
    batchwise_labs = {} # (class_code, clean_name) -> { "subj_name": str, "batches": { batch_name: fac, ... } }
    proj_matrix = {}    # class_code -> { subj_name: { batch_name: { fac: hours } } }
    has_matrix = False
    matrix_batch_cols = []
    matrix_header_row = None
    subj_col = None

    # Scan dynamically for row containing consecutive batch identifiers (e.g. B1..B4, I1..I4, A1..A3, etc.)
    for r in range(1, min(25, ws_fac.max_row + 1)):
        row_batches = []
        for c in range(1, min(40, ws_fac.max_column + 1)):
            val = str(ws_fac.cell(r, c).value or "").strip().upper()
            if re.match(r'^(?:BATCH[\\s_-]*)?([A-Z]*\\d+|[A-Z])$', val) and len(val) <= 10 and not val.startswith("="):
                row_batches.append((c, val))
        if len(row_batches) >= 2:
            matrix_batch_cols = row_batches
            matrix_header_row = r
            subj_col = row_batches[0][0] - 1
            break

    detected_batches = [b_lbl for _, b_lbl in matrix_batch_cols] if matrix_batch_cols else [f"B{i}" for i in range(1, 5)]

    if matrix_batch_cols and subj_col and subj_col >= 1:
        curr_cl = "SY"
        for r in range(matrix_header_row + 1, min(matrix_header_row + 35, ws_fac.max_row + 1)):
            c_val = ws_fac.cell(r, subj_col).value
            c_str = str(c_val or "").strip().upper()
            if any(k == c_str or c_str.startswith(k + " ") or c_str.startswith(k + ".") for k in ["TY", "SY", "BTECH", "FY", "MTECH"]):
                curr_cl = next(k for k in ["TY", "SY", "BTECH", "FY", "MTECH"] if k == c_str or c_str.startswith(k + " ") or c_str.startswith(k + "."))
                continue
            if not c_val or c_str.startswith("="):
                continue

            subj_name = str(c_val).strip()
            batch_facs = {}
            for col_idx, b_label in matrix_batch_cols:
                fac_code = str(ws_fac.cell(r, col_idx).value or "").strip().upper()
                if fac_code and fac_code not in ["-", "NIL", "NONE", ""]:
                    batch_facs[b_label] = fac_code

            if batch_facs:
                has_matrix = True
                is_project = any(k in subj_name.upper() for k in ["PROJECT", "CAPSTONE", "DISSERTATION", "MINI-PROJ"])
                if is_project:
                    proj_matrix.setdefault(curr_cl, {})
                    proj_matrix[curr_cl].setdefault(subj_name, {})
                    for b_label, f_code in batch_facs.items():
                        proj_matrix[curr_cl][subj_name].setdefault(b_label, {})
                        proj_matrix[curr_cl][subj_name][b_label][f_code] = proj_matrix[curr_cl][subj_name][b_label].get(f_code, 0) + 2
                else:
                    clean_s = "".join([c for c in subj_name.upper() if c.isalnum()])
                    batchwise_labs[(curr_cl, clean_s)] = {
                        "subj_name": subj_name,
                        "batches": batch_facs
                    }

    # 6. Student Groups registry (using detected batches from the sheet)
    group_map = {g.group_code: g for g in db.query(StudentGroup).filter_by(academic_year_id=ay.id).all()}
    for cl in ["SY", "TY", "BTECH", "FY", "MTECH"]:
        full_grp_code = f"{cl}_ALL"
        full_grp = group_map.get(full_grp_code)
        if not full_grp:
            full_grp = StudentGroup(
                academic_year_id=ay.id,
                group_type=GroupType.FULL_COHORT,
                group_code=full_grp_code,
                group_name=f"{cl} All Students",
                estimated_size=60
            )
            db.add(full_grp)
            db.flush()
            group_map[full_grp_code] = full_grp

        for b in detected_batches:
            b_code = f"{cl}_{b}"
            b_grp = group_map.get(b_code)
            if not b_grp:
                b_grp = StudentGroup(
                    academic_year_id=ay.id,
                    group_type=GroupType.PRACTICAL_BATCH,
                    group_code=b_code,
                    group_name=f"{cl} Batch {b}",
                    estimated_size=18
                )
                db.add(b_grp)
                db.flush()
                db.add(StudentGroupMembership(parent_group_id=full_grp.id, child_group_id=b_grp.id))
                group_map[b_code] = b_grp

    # 7. Purge previous course offerings, components, allocations, requirements, review items scoped to project_id
    if project_id:
        existing_offerings = db.query(CourseOffering).filter_by(project_id=project_id).all()
        db.query(AcademicRequirementItem).filter_by(project_id=project_id).delete(synchronize_session=False)
    else:
        existing_offerings = db.query(CourseOffering).filter_by(academic_year_id=ay.id).all()

    if existing_offerings:
        off_ids = [o.id for o in existing_offerings]
        comps = db.query(CourseComponent).filter(CourseComponent.course_offering_id.in_(off_ids)).all()
        if comps:
            c_ids = [c.id for c in comps]
            db.query(SchedulingRequirement).filter(SchedulingRequirement.course_component_id.in_(c_ids)).delete(synchronize_session=False)
            db.query(TeachingAllocation).filter(TeachingAllocation.course_component_id.in_(c_ids)).delete(synchronize_session=False)
            db.query(SessionPattern).filter(SessionPattern.course_component_id.in_(c_ids)).delete(synchronize_session=False)
            db.query(CourseComponent).filter(CourseComponent.id.in_(c_ids)).delete(synchronize_session=False)
        db.query(CourseOffering).filter(CourseOffering.id.in_(off_ids)).delete(synchronize_session=False)
        db.flush()

    # =========================================================================
    # AUTHORITATIVE EXTRACTION'''

    match = old_sec4_to_7_pattern.search(code)
    if match:
        code = code[:match.start()] + new_sec4_to_7 + code[match.end():]
        print("Replaced sections 4 to 7 in excel_loader.py successfully!")
    else:
        print("Could not match section 4-7 pattern in excel_loader.py")

    # 3. Replace Cell N67 anomaly with general cell anomaly scanner
    old_anomaly_block = re.compile(
        r"# Check for Cell N67 formula anomaly.*?system_notes=.*?\n\s*\)",
        re.DOTALL
    )
    new_anomaly_block = '''# General formula / excessive value anomaly check across load columns in this row
            for c_key in ["P", "L", "ip", "proj"]:
                if c_key in col_map:
                    c_col = col_map[c_key]
                    c_raw = ws_fac.cell(r, c_col).value
                    is_suspicious_num = False
                    try:
                        if c_raw is not None and float(c_raw) > 30:
                            is_suspicious_num = True
                    except (ValueError, TypeError):
                        pass

                    if is_suspicious_num:
                        db.add(VerificationFlag(
                            entity_table="excel_source_records",
                            entity_id=r,
                            field_name=f"cell_R{r:02d}C{c_col:02d}",
                            flag_type="EXCEL_FORMULA_ANOMALY",
                            verification_status=VerificationStatus.NEEDS_CONFIRMATION,
                            system_notes=f"Cell at row {r}, column {c_col} contains an excessive value ({c_raw}) typical of a misplaced departmental column sum. Reconciled using stated total and row items."
                        ))'''

    code = old_anomaly_block.sub(new_anomaly_block, code)

    # 4. In Left Table: generalize service practicals (replacing hardcoded "PPS" and "EXPLORATION")
    old_fy_block = re.compile(
        r"elif \"EXPLORATION\" in c_upper and p_h > 0:.*?original_data=\{\"sheet_row\": r_num, \"source_cell\": f\"E\{r_num\}:K\{r_num\}\", \"sheet_col_l\": fd\[\"stated_col_l\"\]\}\n\s*\)\)",
        re.DOTALL
    )
    new_fy_block = '''elif p_h > 0 and clean_s not in {k[1] for k in batchwise_labs.keys()} and not is_ure and not is_iip and not is_ed and not any(k in c_upper for k in ["PROJECT", "CAPSTONE", "DISSERTATION"]):
                    target_grp = group_map.get(f"{cls_code}_ALL") or group_map.get("FY_ALL") or group_map.get("SY_ALL")
                    offering = db.query(CourseOffering).filter_by(
                        project_id=project_id, course_id=course.id, student_group_id=target_grp.id
                    ).first() if project_id else db.query(CourseOffering).filter_by(
                        academic_year_id=ay.id, course_id=course.id, student_group_id=target_grp.id
                    ).first()
                    if not offering:
                        offering = CourseOffering(
                            project_id=project_id, academic_year_id=ay.id, course_id=course.id,
                            student_group_id=target_grp.id, syllabus_weekly_practical_hours=p_h
                        )
                        db.add(offering)
                        db.flush()

                    comp = db.query(CourseComponent).filter_by(course_offering_id=offering.id, component_type=ComponentType.PRACTICAL).first()
                    num_blocks = max(1, p_h // 2)
                    if not comp:
                        comp = CourseComponent(course_offering_id=offering.id, component_type=ComponentType.PRACTICAL, total_component_hours=p_h)
                        db.add(comp)
                        db.flush()
                        pat = SessionPattern(course_component_id=comp.id, weekly_frequency=num_blocks, session_duration_minutes=120, is_consecutive_block=True)
                        db.add(pat)
                        db.flush()
                        for s_idx in range(1, num_blocks + 1):
                            db.add(SchedulingRequirement(
                                project_id=project_id, course_component_id=comp.id, session_pattern_id=pat.id,
                                target_student_group_id=target_grp.id, session_index_in_week=s_idx
                            ))

                    db.add(TeachingAllocation(
                        project_id=project_id, course_component_id=comp.id, faculty_id=fac_obj.id,
                        target_student_group_id=target_grp.id, allocated_weekly_hours=p_h, is_primary_instructor=True
                    ))
                    extracted_allocations_count += 1
                    if project_id:
                        db.add(AcademicRequirementItem(
                            project_id=project_id, academic_year_id=ay.id, course_code=course.course_code,
                            course_name=course.course_title, faculty_id=fac_obj.id, faculty_name=fac_obj.full_name,
                            faculty_code=fac_obj.primary_code, class_code=cls_code, batch_code="ALL",
                            student_group_id=target_grp.id, session_type=AcademicSessionType.PRACTICAL,
                            theory_hours=0, practical_hours=p_h, tutorial_hours=0, total_hours=p_h,
                            requirement_status=RequirementStatus.COMPULSORY, is_active=True,
                            original_data={"sheet_row": r_num, "source_cell": f"Row_{r_num}", "sheet_col_l": fd["stated_col_l"]}
                        ))'''

    code = old_fy_block.sub(new_fy_block, code)

    # 5. In Right Matrix: replace hardcoded course codes (CI218, CI2082, etc.) with title matching
    old_matrix_course_code = re.compile(
        r'c_code_guess = "CI218".*?course = get_or_create_course\(c_code_guess, subj_name\)',
        re.DOTALL
    )
    new_matrix_course_code = '''clean_s = re.sub(r'[^A-Za-z0-9]+', '', subj_name.upper())
            matched_course = None
            for c_k, c_cand in courses_map.items():
                cand_clean = re.sub(r'[^A-Za-z0-9]+', '', c_cand.course_title.upper())
                if clean_s and cand_clean and (clean_s in cand_clean or cand_clean in clean_s):
                    matched_course = c_cand
                    break
            if not matched_course:
                words = re.findall(r'[A-Za-z0-9]+', subj_name)
                gen_code = "".join([w[0] for w in words]).upper()[:6]
                if len(gen_code) < 3: gen_code = f"PR_{subj_name[:4].upper()}"
                matched_course = get_or_create_course(gen_code, subj_name)
            course = matched_course'''

    code = old_matrix_course_code.sub(new_matrix_course_code, code)

    # 6. In Project Guidance: replace hardcoded "CI340" and "Major Project" with loop over proj_matrix
    old_proj_block = re.compile(
        r"# 5\. Major Project CI340.*?# 6\. Reconcile with Column L",
        re.DOTALL
    )
    new_proj_block = '''# 5. Dynamic Project Guidance from Matrix
        for cls_name, p_courses in proj_matrix.items():
            cohort_grp = group_map.get(f"{cls_name}_ALL")
            for proj_title, b_data in p_courses.items():
                clean_s = re.sub(r'[^A-Za-z0-9]+', '', proj_title.upper())
                matched_proj = None
                for c_k, c_cand in courses_map.items():
                    cand_clean = re.sub(r'[^A-Za-z0-9]+', '', c_cand.course_title.upper())
                    if clean_s and cand_clean and (clean_s in cand_clean or cand_clean in clean_s):
                        matched_proj = c_cand
                        break
                if not matched_proj:
                    p_code = f"PR_{cls_name}"
                    matched_proj = get_or_create_course(p_code, proj_title)
                proj_course = matched_proj

                proj_offering = db.query(CourseOffering).filter_by(project_id=project_id, course_id=proj_course.id).first() if project_id else db.query(CourseOffering).filter_by(academic_year_id=ay.id, course_id=proj_course.id).first()
                if not proj_offering:
                    proj_offering = CourseOffering(
                        project_id=project_id, academic_year_id=ay.id, course_id=proj_course.id,
                        student_group_id=cohort_grp.id if cohort_grp else None,
                        syllabus_weekly_lecture_hours=0, syllabus_weekly_practical_hours=0, syllabus_weekly_project_hours=10
                    )
                    db.add(proj_offering)
                    db.flush()

                proj_comp = db.query(CourseComponent).filter_by(course_offering_id=proj_offering.id, component_type=ComponentType.PROJECT).first()
                if not proj_comp:
                    proj_comp = CourseComponent(course_offering_id=proj_offering.id, component_type=ComponentType.PROJECT, total_component_hours=10)
                    db.add(proj_comp)
                    db.flush()
                    pat = SessionPattern(course_component_id=proj_comp.id, weekly_frequency=5, session_duration_minutes=120, is_consecutive_block=True)
                    db.add(pat)
                    db.flush()

                pat = db.query(SessionPattern).filter_by(course_component_id=proj_comp.id).first()

                for b_name, fac_hours in b_data.items():
                    b_grp = group_map.get(f"{cls_name}_{b_name}")
                    if not b_grp:
                        continue

                    for s_idx in range(1, 6):
                        db.add(SchedulingRequirement(
                            project_id=project_id, course_component_id=proj_comp.id,
                            session_pattern_id=pat.id if pat else 1, target_student_group_id=b_grp.id,
                            session_index_in_week=s_idx
                        ))

                    for f_code, hrs in fac_hours.items():
                        f_obj = fac_map.get(f_code)
                        if not f_obj:
                            continue

                        db.add(TeachingAllocation(
                            project_id=project_id, course_component_id=proj_comp.id, faculty_id=f_obj.id,
                            target_student_group_id=b_grp.id, allocated_weekly_hours=hrs,
                            is_primary_instructor=(hrs >= 4)
                        ))
                        extracted_allocations_count += 1

                        if project_id:
                            db.add(AcademicRequirementItem(
                                project_id=project_id, academic_year_id=ay.id, course_code=proj_course.course_code,
                                course_name=proj_course.course_title, faculty_id=f_obj.id, faculty_name=f_obj.full_name,
                                faculty_code=f_code, class_code=cls_name, batch_code=b_name,
                                student_group_id=b_grp.id, session_type=AcademicSessionType.PROJECT,
                                theory_hours=0, practical_hours=0, tutorial_hours=0, total_hours=hrs,
                                requirement_status=RequirementStatus.COMPULSORY, is_active=True,
                                original_data={"source_matrix": "Matrix Project Grid", "batch": b_name, "sheet_col_l": f_obj.max_weekly_load_hours}
                            ))

        # 6. Reconcile with Column L'''

    code = old_proj_block.sub(new_proj_block, code)

    # 7. In URE / IIP / ED checks in left table (lines ~680):
    code = code.replace('("RE4044" in code_upper)', 'False')
    code = code.replace('("IP4024" in code_upper)', 'False')
    code = code.replace('("ED4084" in code_upper) or ("IP4084" in code_upper)', 'False')

    with open(path, "w", encoding="utf-8") as f:
        f.write(code)
    print("Refactored excel_loader.py complete!")

if __name__ == "__main__":
    refactor_excel_loader()
