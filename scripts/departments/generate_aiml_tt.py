import sys
sys.path.insert(0, "d:/TT/backend")

from datetime import time as dt_time
from app.core.database import SessionLocal
from app.models import (
    Department, AcademicYear, TimetableProject, StudentGroup,
    Faculty, Room, Course, CourseOffering, CourseComponent,
    ComponentType, TeachingAllocation, SchedulingRequirement, TimetableVersion, SessionPattern,
    GroupType, StudentGroupMembership, CentralSlot, CentralSlotScope, SchedulingRule,
    RuleCategory, RuleScope, RuleSeverity, RuleStatus, TimetableSession, SessionFaculty, SessionStudentGroup
)
from app.solver.cpsat_scheduler import CPSATScheduler
from app.exporters.excel_timetable import ExcelTimetableExporter
from app.exporters.pdf_timetable import PDFTimetableExporter


def main():
    db = SessionLocal()
    try:
        dept = db.query(Department).filter_by(dept_code="AIML").first()
        if not dept:
            dept = Department(dept_code="AIML", dept_name="Department of CSE (AI & ML)")
            db.add(dept)
            db.flush()

        ay = db.query(AcademicYear).filter_by(year_label="2026-27 (AIML)", semester="SEM-II").first()
        if not ay:
            ay = AcademicYear(year_label="2026-27 (AIML)", semester="SEM-II", is_active=False)
            db.add(ay)
            db.flush()

        old_proj = db.query(TimetableProject).filter_by(name="AIML SY-A SY-B TY TT").first()
        if old_proj:
            db.query(SchedulingRule).filter_by(project_id=old_proj.id).delete()
            db.query(SchedulingRequirement).filter_by(project_id=old_proj.id).delete()
            db.query(TeachingAllocation).filter_by(project_id=old_proj.id).delete()
            db.query(CourseOffering).filter_by(project_id=old_proj.id).delete()
            for old_v in db.query(TimetableVersion).filter_by(project_id=old_proj.id).all():
                sess_ids = [s.id for s in db.query(TimetableSession).filter_by(timetable_version_id=old_v.id).all()]
                if sess_ids:
                    db.query(SessionFaculty).filter(SessionFaculty.timetable_session_id.in_(sess_ids)).delete(synchronize_session=False)
                    db.query(SessionStudentGroup).filter(SessionStudentGroup.timetable_session_id.in_(sess_ids)).delete(synchronize_session=False)
                    db.query(TimetableSession).filter(TimetableSession.id.in_(sess_ids)).delete(synchronize_session=False)
                db.delete(old_v)
            db.delete(old_proj)
            db.flush()

        db.query(TimetableSession).filter(~TimetableSession.timetable_version_id.in_(db.query(TimetableVersion.id))).delete(synchronize_session=False)
        db.query(SessionFaculty).filter(~SessionFaculty.timetable_session_id.in_(db.query(TimetableSession.id))).delete(synchronize_session=False)
        db.query(SessionStudentGroup).filter(~SessionStudentGroup.timetable_session_id.in_(db.query(TimetableSession.id))).delete(synchronize_session=False)

        for old_cs in db.query(CentralSlot).filter_by(academic_year_id=ay.id).all():
            db.query(CentralSlotScope).filter_by(central_slot_id=old_cs.id).delete()
            db.delete(old_cs)
        db.flush()

        room_codes = ["AIML-CR1", "AIML-CR2", "AIML-CR3", "AIML-LAB1", "AIML-LAB2", "AIML-LAB3", "AIML-LAB4", "AIML-LAB5"]
        proj = TimetableProject(
            name="AIML SY-A SY-B TY TT",
            department_id=dept.id,
            academic_year_id=ay.id,
            semester="SEM-II",
            selected_classes=["SYA", "SYB", "TY"],
            uploaded_documents={"rooms": {"room_codes": room_codes}},
        )
        db.add(proj)
        db.flush()

        for rc in room_codes:
            rtype = "LABORATORY" if "LAB" in rc else "CLASSROOM"
            if not db.query(Room).filter_by(room_code=rc).first():
                db.add(Room(room_code=rc, room_name=rc, room_type=rtype, seating_capacity=70 if rtype == "CLASSROOM" else 30))
        db.flush()

        def get_grp(code, name, parent_id=None, sz=60):
            g = db.query(StudentGroup).filter_by(academic_year_id=ay.id, group_code=code).first()
            if not g:
                g = StudentGroup(
                    group_code=code, group_name=name,
                    group_type=GroupType.FULL_COHORT if parent_id is None else GroupType.PRACTICAL_BATCH,
                    academic_year_id=ay.id, estimated_size=sz
                )
                db.add(g)
                db.flush()
                if parent_id is not None:
                    db.add(StudentGroupMembership(parent_group_id=parent_id, child_group_id=g.id))
                    db.flush()
            return g

        sy_a = get_grp("SYA_ALL", "SY AIML Div A", sz=64)
        sy_a_batches = [get_grp(f"SYA_A{i}", f"SY AIML A{i}", sy_a.id, 16) for i in range(1, 5)]
        sy_b = get_grp("SYB_ALL", "SY AIML Div B", sz=64)
        sy_b_batches = [get_grp(f"SYB_B{i}", f"SY AIML B{i}", sy_b.id, 16) for i in range(1, 5)]
        ty_all = get_grp("TY_AIML_ALL", "TY AIML", sz=64)
        ty_batches = [get_grp(f"TY_AIML_T{i}", f"TY AIML T{i}", ty_all.id, 16) for i in range(1, 5)]

        fac_defs = [
            ("RAM", "Dr. R. A. Medar"),
            ("KKT", "Dr. K. K. Tangod"),
            ("PBD", "Dr. P. B. Desai"),
            ("SMM", "Dr. S. M. Mangasuli"),
            ("ABP", "Mrs. A. B. Patil"),
            ("ASP", "Mrs. A. S. Patil"),
            ("PPP", "Mrs. P. P. Patil"),
            ("VBD", "Mr. V. B. Dhotare"),
            ("VDD", "Mrs. V. D. Desai"),
            ("DAP", "Mrs. D. A. Patil"),
            ("NNP", "Mrs. N. N. Patil"),
            ("AAM", "Mrs. A. A. Mohite"),
            ("AVL", "Mr. A. V. Lad"),
            ("BS", "Mr. B. Simpi"),
            ("KTS", "Ms. K. T. Salunkhe"),
            ("TDC", "Ms. T. D. Chavan"),
            ("PPN", "Ms. P. P. Nayakal"),
            ("SDP", "Mrs. S. D. Patil"),
        ]
        fac_map = {}
        for code, fname in fac_defs:
            f = db.query(Faculty).filter_by(primary_code=code).first()
            if not f:
                f = Faculty(primary_code=code, full_name=fname, department_id=dept.id, max_weekly_load_hours=20)
                db.add(f)
                db.flush()
            fac_map[code] = f

        def add_course_req(code, title, ctype, hrs, grp, fac_codes):
            crs = db.query(Course).filter_by(course_code=code).first()
            if not crs:
                crs = Course(course_code=code, course_title=title)
                db.add(crs)
                db.flush()
            off = CourseOffering(
                course_id=crs.id, academic_year_id=ay.id, project_id=proj.id,
                student_group_id=grp.id,
                syllabus_weekly_lecture_hours=hrs if ctype == ComponentType.THEORY else 0,
                syllabus_weekly_practical_hours=hrs if ctype == ComponentType.PRACTICAL else 0,
                syllabus_weekly_project_hours=hrs if ctype == ComponentType.PROJECT else 0,
            )
            db.add(off)
            db.flush()
            comp = CourseComponent(course_offering_id=off.id, component_type=ctype, total_component_hours=hrs)
            db.add(comp)
            db.flush()
            for fc in fac_codes:
                db.add(TeachingAllocation(
                    course_component_id=comp.id, faculty_id=fac_map[fc].id,
                    target_student_group_id=grp.id, project_id=proj.id, allocated_weekly_hours=hrs
                ))
            n_sess = hrs if ctype == ComponentType.THEORY else max(1, hrs // 2)
            dur = 60 if ctype == ComponentType.THEORY else 120
            pat = SessionPattern(
                course_component_id=comp.id, weekly_frequency=n_sess,
                session_duration_minutes=dur, is_consecutive_block=(dur == 120),
                required_room_category="LABORATORY" if ctype != ComponentType.THEORY else "CLASSROOM",
            )
            db.add(pat)
            db.flush()
            for s_idx in range(1, n_sess + 1):
                db.add(SchedulingRequirement(
                    course_component_id=comp.id, target_student_group_id=grp.id,
                    session_pattern_id=pat.id, session_index_in_week=s_idx, project_id=proj.id
                ))

        # SY Div A Theory
        for c, t, h, fc in [
            ("AM201", "OOPJ", 2, ["ABP"]),
            ("AM202", "Machine Learning", 3, ["ASP"]),
            ("AM203", "Operating Systems", 3, ["PPP"]),
            ("AM204", "DBMS", 3, ["VDD"]),
            ("AM205", "NLP", 3, ["DAP"]),
            ("AM206", "Software Engineering", 3, ["AAM"]),
        ]:
            add_course_req(c, t, ComponentType.THEORY, h, sy_a, fc)

        # SY Div B Theory
        for c, t, h, fc in [
            ("AM201", "OOPJ", 2, ["ABP"]),
            ("AM202", "Machine Learning", 3, ["ASP"]),
            ("AM203", "Operating Systems", 3, ["PPP"]),
            ("AM204", "DBMS", 3, ["NNP"]),
            ("AM205", "NLP", 3, ["SMM"]),
            ("AM206", "Software Engineering", 3, ["VDD"]),
        ]:
            add_course_req(c, t, ComponentType.THEORY, h, sy_b, fc)

        # TY Theory (MDM-V and OE-II are in CentralSlots)
        for c, t, h, fc in [
            ("AM301", "Automata Theory", 3, ["RAM"]),
            ("AM302", "Program Elective", 3, ["PBD", "VBD"]),
            ("AM303", "LLM Theory", 1, ["SMM"]),
            ("AM304", "Research Methodology", 2, ["AAM"]),
        ]:
            add_course_req(c, t, ComponentType.THEORY, h, ty_all, fc)

        # SY Div A Labs (4 batches each)
        for c, t, facs_b in [
            ("AM201L", "OOPJ Lab", ["ABP", "AVL", "AVL", "AVL"]),
            ("AM202L", "ML Lab", ["ASP", "ASP", "TDC", "SDP"]),
            ("AM204L", "DBMS Lab", ["VDD", "AAM", "KTS", "KTS"]),
        ]:
            for idx, b in enumerate(sy_a_batches):
                add_course_req(c, t, ComponentType.PRACTICAL, 2, b, [facs_b[idx]])

        # SY Div B Labs (4 batches each)
        for c, t, facs_b in [
            ("AM201L", "OOPJ Lab", ["ABP", "ABP", "AVL", "AVL"]),
            ("AM202L", "ML Lab", ["AVL", "TDC", "SDP", "DAP"]),
            ("AM204L", "DBMS Lab", ["NNP", "KTS", "KTS", "SDP"]),
        ]:
            for idx, b in enumerate(sy_b_batches):
                add_course_req(c, t, ComponentType.PRACTICAL, 2, b, [facs_b[idx]])

        # TY Labs & Major Project (4 batches each)
        for c, t, ctype, hrs, facs_b in [
            ("AM305L", "MAD Lab", ComponentType.PRACTICAL, 2, ["PBD", "PBD", "VBD", "TDC"]),
            ("AM303L", "LLM Lab", ComponentType.PRACTICAL, 2, ["SMM", "AAM", "AAM", "AAM"]),
            ("AM390P", "Major Project", ComponentType.PROJECT, 4, ["RAM", "KKT", "PBD", "ABP"]),
        ]:
            for idx, b in enumerate(ty_batches):
                add_course_req(c, t, ctype, hrs, b, [facs_b[idx]])

        # University Central Slots (from COMMON_Slot_AY2026-27_SEM-II (1).docx)
        central_defs = [
            ("MDM-II [DSA - KTS/NNP]", "Monday", dt_time(16, 0), dt_time(17, 0), sy_a),
            ("MDM-II [DSA - KTS/NNP]", "Wednesday", dt_time(11, 0), dt_time(12, 0), sy_a),
            ("MDM-II [DSA - KTS/NNP]", "Thursday", dt_time(11, 0), dt_time(12, 0), sy_a),
            ("MDM-II [DSA - KTS/NNP]", "Saturday", dt_time(12, 45), dt_time(13, 45), sy_a),
            ("PSD / Japanese Language", "Friday", dt_time(12, 45), dt_time(14, 45), sy_a),
            ("MDM-II [DSA - KTS/NNP]", "Monday", dt_time(16, 0), dt_time(17, 0), sy_b),
            ("MDM-II [DSA - KTS/NNP]", "Wednesday", dt_time(11, 0), dt_time(12, 0), sy_b),
            ("MDM-II [DSA - KTS/NNP]", "Thursday", dt_time(11, 0), dt_time(12, 0), sy_b),
            ("MDM-II [DSA - KTS/NNP]", "Saturday", dt_time(12, 45), dt_time(13, 45), sy_b),
            ("PSD / Japanese Language", "Friday", dt_time(12, 45), dt_time(14, 45), sy_b),
            ("MDM-V [PAI - DAP/PPN]", "Monday", dt_time(13, 45), dt_time(14, 45), ty_all),
            ("MDM-V [PAI - DAP/PPN]", "Tuesday", dt_time(10, 0), dt_time(11, 0), ty_all),
            ("MDM-V [PAI - DAP/PPN]", "Friday", dt_time(10, 0), dt_time(11, 0), ty_all),
            ("MDM-V [PAI - DAP/PPN]", "Saturday", dt_time(10, 0), dt_time(11, 0), ty_all),
            ("Open Elective-II [AI Agri/DM - TDC/SDP]", "Monday", dt_time(12, 45), dt_time(13, 45), ty_all),
            ("Open Elective-II [AI Agri/DM - TDC/SDP]", "Tuesday", dt_time(11, 0), dt_time(12, 0), ty_all),
            ("Open Elective-II [AI Agri/DM - TDC/SDP]", "Friday", dt_time(11, 0), dt_time(12, 0), ty_all),
            ("Open Elective-II [AI Agri/DM - TDC/SDP]", "Saturday", dt_time(11, 0), dt_time(12, 0), ty_all),
            ("Scholastic Aptitude-II", "Saturday", dt_time(15, 0), dt_time(17, 0), ty_all),
        ]
        for sname, sday, sst, set_, sgrp in central_defs:
            cs = CentralSlot(academic_year_id=ay.id, slot_name=sname, day_of_week=sday, start_time=sst, end_time=set_)
            db.add(cs)
            db.flush()
            db.add(CentralSlotScope(central_slot_id=cs.id, restricted_student_group_id=sgrp.id))

        # FY Busy + Central Faculty Busy Protection
        fy_busy_list = [
            # EEDP (PPP, NNP)
            ("PPP", "Wednesday", "12:45", "14:45", "FY EEDP Div H"),
            ("PPP", "Friday", "12:45", "14:45", "FY EEDP Div H"),
            ("PPP", "Friday", "15:00", "17:00", "FY EEDP Project Div H"),
            ("NNP", "Wednesday", "12:45", "14:45", "FY EEDP Div K"),
            ("NNP", "Thursday", "12:45", "14:45", "FY EEDP Div K"),
            ("NNP", "Friday", "15:00", "17:00", "FY EEDP Div K"),
            # UHVPE (BS)
            ("BS", "Monday", "10:00", "11:00", "FY UHVPE Div L"),
            ("BS", "Wednesday", "11:00", "12:00", "FY UHVPE Div K"),
            ("BS", "Thursday", "13:45", "14:45", "FY UHVPE Div L"),
            ("BS", "Friday", "15:00", "16:00", "FY UHVPE Div K"),
            # MDM & OE Faculty Locks
            ("KTS", "Monday", "16:00", "17:00", "SY MDM-II (DSA)"),
            ("KTS", "Wednesday", "11:00", "12:00", "SY MDM-II (DSA)"),
            ("KTS", "Thursday", "11:00", "12:00", "SY MDM-II (DSA)"),
            ("NNP", "Monday", "16:00", "17:00", "SY MDM-II (DSA)"),
            ("NNP", "Wednesday", "11:00", "12:00", "SY MDM-II (DSA)"),
            ("NNP", "Thursday", "11:00", "12:00", "SY MDM-II (DSA)"),
            ("DAP", "Monday", "13:45", "14:45", "TY MDM-V (PAI)"),
            ("DAP", "Tuesday", "10:00", "11:00", "TY MDM-V (PAI)"),
            ("DAP", "Friday", "10:00", "11:00", "TY MDM-V (PAI)"),
            ("PPN", "Monday", "13:45", "14:45", "TY MDM-V (PAI)"),
            ("PPN", "Tuesday", "10:00", "11:00", "TY MDM-V (PAI)"),
            ("PPN", "Friday", "10:00", "11:00", "TY MDM-V (PAI)"),
            ("TDC", "Monday", "12:45", "13:45", "TY OE-II (AI Agri)"),
            ("TDC", "Tuesday", "11:00", "12:00", "TY OE-II (AI Agri)"),
            ("TDC", "Friday", "11:00", "12:00", "TY OE-II (AI Agri)"),
            ("SDP", "Monday", "12:45", "13:45", "TY OE-II (Data Mining)"),
            ("SDP", "Tuesday", "11:00", "12:00", "TY OE-II (Data Mining)"),
            ("SDP", "Friday", "11:00", "12:00", "TY OE-II (Data Mining)"),
        ]
        for idx_r, (fc_code, day_n, st_s, et_s, note_s) in enumerate(fy_busy_list, 1):
            db.add(SchedulingRule(
                project_id=proj.id,
                department_id=dept.id,
                academic_year_id=ay.id,
                rule_code=f"AIML_BUSY_{idx_r}_{fc_code}",
                title=f"Fixed Busy: {note_s}",
                description=f"Block {fc_code} during {note_s}",
                category=RuleCategory.CENTRAL_SLOT_PROTECTION,
                scope=RuleScope.DATASET_SPECIFIC,
                severity=RuleSeverity.HARD_CONSTRAINT,
                status=RuleStatus.ACTIVE,
                is_active=True,
                rule_logic={
                    "type": "fy_faculty_busy",
                    "faculty_code": fc_code,
                    "faculty_id": fac_map[fc_code].id,
                    "day": day_n,
                    "start_time": st_s,
                    "end_time": et_s,
                    "overlap_only": True,
                    "note": note_s,
                },
            ))

        # Clone exact RIT Academic Calendar & 10 Constraints (36/22/12/11, 5-5:30 overflow, 9 working Saturdays, holidays/exams)
        for src_id in (108, 109, 110, 111, 113):
            src_r = db.query(SchedulingRule).filter_by(id=src_id).first()
            if src_r:
                db.add(SchedulingRule(
                    project_id=proj.id,
                    department_id=dept.id,
                    academic_year_id=ay.id,
                    rule_code=f"AIML_{src_r.rule_code}",
                    title=src_r.title,
                    description=src_r.description,
                    category=src_r.category,
                    scope=RuleScope.DATASET_SPECIFIC,
                    severity=src_r.severity,
                    status=RuleStatus.ACTIVE,
                    is_active=True,
                    rule_logic=dict(src_r.rule_logic or {}),
                ))

        db.commit()
        print("Created AIML project:", proj.id)

        scheduler = CPSATScheduler(db, academic_year_id=ay.id, department_id=dept.id)
        res = scheduler.build_and_solve(
            time_limit_seconds=30.0,
            version_tag="AIML SY-A SY-B TY",
            project_id=proj.id,
            selected_classes=["SYA", "SYB", "TY"],
        )
        print("Solver result:", {k: res.get(k) for k in ("status", "solver_status", "version_id", "sessions_scheduled")})
        ver_id = res.get("version_id")
        if not ver_id:
            raise RuntimeError(f"Solve failed: {res}")

        out_dir = "d:/TT/TT DATA AIML"
        xl_stream = ExcelTimetableExporter(db, ver_id).export_workbook()
        xl_path = f"{out_dir}/Generated_AIML_Timetable.xlsx"
        with open(xl_path, "wb") as f:
            f.write(xl_stream.getvalue())

        pdf_stream = PDFTimetableExporter(db, ver_id).export_pdf()
        pdf_path = f"{out_dir}/Generated_AIML_Timetable.pdf"
        with open(pdf_path, "wb") as f:
            f.write(pdf_stream.getvalue())

        print("Exported:", xl_path, pdf_path)
    finally:
        db.close()


if __name__ == "__main__":
    main()
