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
        # 1. Department & Academic Year
        dept = db.query(Department).filter_by(dept_code="CE").first()
        if not dept:
            dept = Department(dept_code="CE", dept_name="Department of Civil Engineering")
            db.add(dept)
            db.flush()

        ay = db.query(AcademicYear).filter_by(year_label="2026-27 (CE)", semester="SEM-II").first()
        if not ay:
            ay = AcademicYear(year_label="2026-27 (CE)", semester="SEM-II", is_active=False)
            db.add(ay)
            db.flush()

        # Clean up any previous test project with same name
        old_proj = db.query(TimetableProject).filter_by(name="CE SY-TY-PG TT").first()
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
            # Clean any orphaned session children from earlier manual deletes
            db.query(SessionFaculty).filter(~SessionFaculty.timetable_session_id.in_(db.query(TimetableSession.id))).delete(synchronize_session=False)
            db.query(SessionStudentGroup).filter(~SessionStudentGroup.timetable_session_id.in_(db.query(TimetableSession.id))).delete(synchronize_session=False)
            db.delete(old_proj)
            db.flush()
        # Refresh central slots for CE AcademicYear
        for old_cs in db.query(CentralSlot).filter_by(academic_year_id=ay.id).all():
            db.query(CentralSlotScope).filter_by(central_slot_id=old_cs.id).delete()
            db.delete(old_cs)
        db.flush()

        room_codes = ["Class 1", "Class 2", "Class 3", "Class 4", "Lab 1", "Lab 2", "Lab 3", "Lab 4"]
        proj = TimetableProject(
            name="CE SY-TY-PG TT",
            department_id=dept.id,
            academic_year_id=ay.id,
            semester="SEM-II",
            selected_classes=["SY", "TY", "PG"],
            uploaded_documents={
                "rooms": {"room_codes": room_codes},
                "calendar": {
                    "term_start": "2026-12-21",
                    "term_end": "2027-03-13",
                    "min_theory_target": 36,
                    "min_practical_target": 11,
                },
            },
        )
        db.add(proj)
        db.flush()

        # 2. Rooms: Class 1..3, Lab 1..4
        for rc in room_codes:
            rtype = "LABORATORY" if rc.startswith("Lab") else "CLASSROOM"
            rm = db.query(Room).filter_by(room_code=rc).first()
            if not rm:
                rm = Room(room_code=rc, room_name=rc, room_type=rtype, seating_capacity=70 if rtype == "CLASSROOM" else 30)
                db.add(rm)
        db.flush()

        # 3. Student Groups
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

        sy_all = get_grp("SY_CE_ALL", "SY Civil", sz=64)
        sy_batches = [get_grp(f"SY_CE_C{i}", f"SY Civil C{i}", sy_all.id, 16) for i in range(1, 5)]
        ty_all = get_grp("TY_CE_ALL", "TY Civil", sz=64)
        ty_batches = [get_grp(f"TY_CE_C{i}", f"TY Civil C{i}", ty_all.id, 16) for i in range(1, 5)]
        pg_all = get_grp("PG_CE_ALL", "PG Civil", sz=30)
        pg_s1 = get_grp("PG_CE_CES", "PG Structural (CES)", pg_all.id, 15)
        pg_s2 = get_grp("PG_CE_CCM", "PG Const. Mgmt (CCM)", pg_all.id, 15)

        # 4. Faculty (18 from load sheet)
        fac_defs = [
            ("PDK", "Dr. P. D. K."),
            ("DSP", "Prof. D. S. P."),
            ("JBD", "Dr. J. B. D."),
            ("YMP", "Dr. Y. M. P."),
            ("SNP", "Prof. S. N. P."),
            ("SRD", "Prof. S. R. D."),
            ("RDP", "Prof. R. D. P."),
            ("PBS", "Dr. P. B. S."),
            ("AST", "Prof. A. S. T."),
            ("MMM", "Prof. M. M. M."),
            ("AMJ", "Prof. A. M. J."),
            ("SKM", "Prof. S. K. M."),
            ("RKP", "Prof. R. K. P."),
            ("SSSATHE", "Dr. S. S. Sathe"),
            ("SSSAYYAD", "Dr. S. S. Sayyad"),
            ("RRK", "Prof. R. R. K."),
            ("APP", "Dr. A. P. P."),
            ("AAS", "Dr. A. A. S."),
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
                    target_student_group_id=grp.id,
                    project_id=proj.id, allocated_weekly_hours=hrs
                ))
            n_sess = hrs if ctype == ComponentType.THEORY else max(1, hrs // 2)
            dur = 60 if ctype == ComponentType.THEORY else 120
            pat = SessionPattern(
                course_component_id=comp.id,
                weekly_frequency=n_sess,
                session_duration_minutes=dur,
                is_consecutive_block=(dur == 120),
                required_room_category="LABORATORY" if ctype != ComponentType.THEORY else "CLASSROOM",
            )
            db.add(pat)
            db.flush()
            for s_idx in range(1, n_sess + 1):
                db.add(SchedulingRequirement(
                    course_component_id=comp.id, target_student_group_id=grp.id,
                    session_pattern_id=pat.id, session_index_in_week=s_idx,
                    project_id=proj.id
                ))

        # SY Theory (CE2021 CEMD is MDM-II in CentralSlot)
        for c, t, h, fc in [
            ("CE2321", "Structural Analysis", 3, ["SRD"]),
            ("CE2025", "Concrete Technology", 3, ["RDP"]),
            ("CE2362", "IE-I", 3, ["AMJ"]),
            ("CE2085", "Fluid Mechanics", 3, ["RKP"]),
            ("CE2341", "WRIE", 3, ["SSSATHE"]),
        ]:
            add_course_req(c, t, ComponentType.THEORY, h, sy_all, fc)

        # University Central Slots for CE SY & TY (MDM-II, MDM-V, OE-II, PSD, SA-II)
        central_defs = [
            ("MDM-II [CEMD - PDK]", "Monday", dt_time(16, 0), dt_time(17, 0), sy_all),
            ("MDM-II [CEMD - PDK]", "Wednesday", dt_time(11, 0), dt_time(12, 0), sy_all),
            ("MDM-II [CEMD - PDK]", "Thursday", dt_time(11, 0), dt_time(12, 0), sy_all),
            ("MDM-II [CEMD - PDK]", "Saturday", dt_time(12, 45), dt_time(13, 45), sy_all),
            ("PSD / Japanese Language", "Friday", dt_time(12, 45), dt_time(14, 45), sy_all),
            ("MDM-V [EE CEMD302 - YMP]", "Monday", dt_time(13, 45), dt_time(14, 45), ty_all),
            ("MDM-V [EE CEMD302 - YMP]", "Tuesday", dt_time(10, 0), dt_time(11, 0), ty_all),
            ("MDM-V [EE CEMD302 - YMP]", "Friday", dt_time(10, 0), dt_time(11, 0), ty_all),
            ("MDM-V [EE CEMD302 - YMP]", "Saturday", dt_time(10, 0), dt_time(11, 0), ty_all),
            ("Open Elective-II [MM/PLUMB - DSP/SSSATHE]", "Monday", dt_time(12, 45), dt_time(13, 45), ty_all),
            ("Open Elective-II [MM/PLUMB - DSP/SSSATHE]", "Tuesday", dt_time(11, 0), dt_time(12, 0), ty_all),
            ("Open Elective-II [MM/PLUMB - DSP/SSSATHE]", "Friday", dt_time(11, 0), dt_time(12, 0), ty_all),
            ("Open Elective-II [MM/PLUMB - DSP/SSSATHE]", "Saturday", dt_time(11, 0), dt_time(12, 0), ty_all),
            ("Scholastic Aptitude-II", "Saturday", dt_time(15, 0), dt_time(17, 0), ty_all),
        ]
        for sname, sday, sst, set_, sgrp in central_defs:
            cs = CentralSlot(
                academic_year_id=ay.id, slot_name=sname,
                day_of_week=sday, start_time=sst, end_time=set_
            )
            db.add(cs)
            db.flush()
            db.add(CentralSlotScope(central_slot_id=cs.id, restricted_student_group_id=sgrp.id))

        # Block faculty teaching MDM/OE during those exact central slots so they are never double-booked
        for idx_r, (fc_code, day_n, st_s, et_s, note_s) in enumerate([
            ("PDK", "Monday", "16:00", "17:00", "SY MDM-II (CEMD CE2021)"),
            ("PDK", "Wednesday", "11:00", "12:00", "SY MDM-II (CEMD CE2021)"),
            ("PDK", "Thursday", "11:00", "12:00", "SY MDM-II (CEMD CE2021)"),
            ("YMP", "Monday", "13:45", "14:45", "TY MDM-V (EE CEMD302)"),
            ("YMP", "Tuesday", "10:00", "11:00", "TY MDM-V (EE CEMD302)"),
            ("YMP", "Friday", "10:00", "11:00", "TY MDM-V (EE CEMD302)"),
            ("DSP", "Monday", "12:45", "13:45", "TY OE-II (MM OE3084)"),
            ("DSP", "Tuesday", "11:00", "12:00", "TY OE-II (MM OE3084)"),
            ("DSP", "Friday", "11:00", "12:00", "TY OE-II (MM OE3084)"),
            ("SSSATHE", "Monday", "12:45", "13:45", "TY OE-II (PLUMB OE358)"),
            ("SSSATHE", "Tuesday", "11:00", "12:00", "TY OE-II (PLUMB OE358)"),
            ("SSSATHE", "Friday", "11:00", "12:00", "TY OE-II (PLUMB OE358)"),
        ], 1):
            db.add(SchedulingRule(
                project_id=proj.id,
                department_id=dept.id,
                academic_year_id=ay.id,
                rule_code=f"CE_CENTRAL_{idx_r}_{fc_code}",
                title=f"Central Slot Busy: {note_s}",
                description=f"Prevent double-booking {fc_code} during {note_s}",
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

        # TY Theory (CE3xxx; OE and CEMD/MDM are handled by CentralSlot)
        for c, t, h, fc in [
            ("CE372", "IWM", 3, ["YMP"]),
            ("CE356", "Research Methodology", 2, ["PBS"]),
            ("CE352", "Geotechnical Engg", 3, ["SKM"]),
            ("CE354", "CP", 3, ["SSSAYYAD"]),
            ("CE3184", "RRS", 3, ["RRK"]),
            ("CE3611", "OT", 3, ["APP"]),
        ]:
            add_course_req(c, t, ComponentType.THEORY, h, ty_all, fc)

        # PG Theory (CES + CCM)
        for c, t, h, g, fc in [
            ("CCM1041", "LAC", 3, pg_s2, ["DSP"]),
            ("CES1146", "AEE", 3, pg_s1, ["JBD", "RRK"]),
            ("CES1046", "DCS", 4, pg_s1, ["SNP"]),
            ("CES1241", "DOF", 3, pg_s1, ["SRD"]),
            ("CES1156", "ACT", 3, pg_s1, ["RDP"]),
            ("CES1226", "DSS", 3, pg_s1, ["PBS"]),
            ("CCM1021", "PEFM", 3, pg_s2, ["AST"]),
            ("CCM1150", "RRS (PG)", 3, pg_s2, ["MMM"]),
            ("CES1162", "DCOS", 3, pg_s1, ["AMJ"]),
            ("CCM1061", "PFA", 3, pg_s2, ["SSSAYYAD"]),
            ("CCM1148", "CRM", 3, pg_s2, ["APP"]),
            ("CCM1266T", "RMIPR", 3, pg_all, ["AAS"]),
        ]:
            add_course_req(c, t, ComponentType.THEORY, h, g, fc)

        # SY Labs (4 batches each, 2h per batch)
        sy_lab_facs = {
            "CE2421": ("BPD Lab", ["PDK", "PDK", "PDK", "RDP"]),
            "CE2165": ("FM Lab", ["SRD", "SRD", "RKP", "RKP"]),
            "CE2185": ("CT Lab", ["SRD", "RDP", "MMM", "MMM"]),
            "CE2381": ("HMT Lab", ["AST", "AST", "AST", "SSSAYYAD"]),
        }
        for c, (t, f_per_b) in sy_lab_facs.items():
            for idx, b in enumerate(sy_batches):
                add_course_req(c, t, ComponentType.PRACTICAL, 2, b, [f_per_b[idx]])

        # TY Labs (4 batches each, 2h per batch)
        ty_lab_facs = {
            "CE3601": ("DSS Lab", ["PBS", "PBS", "AAS", "AAS"]),
            "CE358": ("GE Lab", ["SKM", "SKM", "JBD", "JBD"]),
        }
        for c, (t, f_per_b) in ty_lab_facs.items():
            for idx, b in enumerate(ty_batches):
                add_course_req(c, t, ComponentType.PRACTICAL, 2, b, [f_per_b[idx]])

        # PG Labs
        add_course_req("CCM1246", "BIM Lab", ComponentType.PRACTICAL, 2, pg_s2, ["DSP"])
        add_course_req("CES1086", "CADCS Lab", ComponentType.PRACTICAL, 2, pg_s1, ["SNP", "RRK"])
        add_course_req("CCM1266L", "Primavera Lab", ComponentType.PRACTICAL, 2, pg_s2, ["AST"])
        add_course_req("CES1110", "ST Lab", ComponentType.PRACTICAL, 2, pg_s1, ["AMJ"])
        add_course_req("CES1116", "Major Project (CES)", ComponentType.PROJECT, 2, pg_s1, ["PDK"])
        add_course_req("CCM1286", "Major Project (CCM)", ComponentType.PROJECT, 2, pg_s2, ["DSP"])

        # Clone RIT Academic Calendar & Lecture-Count Compliance Rules from Project 12
        for src_id in (108, 109, 110, 111, 113):
            src_r = db.query(SchedulingRule).filter_by(id=src_id).first()
            if src_r:
                db.add(SchedulingRule(
                    project_id=proj.id,
                    department_id=dept.id,
                    academic_year_id=ay.id,
                    rule_code=f"CE_{src_r.rule_code}",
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
        print("Created CE project:", proj.id)

        # 5. Solve
        scheduler = CPSATScheduler(db, academic_year_id=ay.id, department_id=dept.id)
        res = scheduler.build_and_solve(
            time_limit_seconds=30.0,
            version_tag="CE SY-TY-PG",
            project_id=proj.id,
            selected_classes=["SY", "TY", "PG"],
        )
        print("Solver result:", {k: res.get(k) for k in ("status", "outcome", "version_id", "sessions_scheduled", "message")})
        ver_id = res.get("version_id")
        if not ver_id:
            raise RuntimeError(f"Solve failed: {res}")

        # 6. Export Excel & PDF
        out_dir = "d:/TT/IT  data for TT generation"
        xl_stream = ExcelTimetableExporter(db, ver_id).export_workbook()
        xl_path = f"{out_dir}/Generated_CE_SY_TY_PG_Timetable.xlsx"
        with open(xl_path, "wb") as f:
            f.write(xl_stream.getvalue())

        pdf_stream = PDFTimetableExporter(db, ver_id).export_pdf()
        pdf_path = f"{out_dir}/Generated_CE_SY_TY_PG_Timetable.pdf"
        with open(pdf_path, "wb") as f:
            f.write(pdf_stream.getvalue())

        print("Exported:", xl_path, pdf_path)
    finally:
        db.close()


if __name__ == "__main__":
    main()
