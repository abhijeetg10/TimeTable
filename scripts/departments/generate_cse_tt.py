import sys
sys.path.insert(0, "d:/TT/backend")

from datetime import time as dt_time
from app.core.database import SessionLocal
from app.models import (
    Department, AcademicYear, TimetableProject, StudentGroup,
    Faculty, Room, Course, CourseOffering, CourseComponent,
    ComponentType, TeachingAllocation, SchedulingRequirement, TimetableVersion, SessionPattern,
    GroupType, StudentGroupMembership, CentralSlot, CentralSlotScope, SchedulingRule,
    RuleCategory, RuleScope, RuleSeverity, RuleStatus, TimetableSession, SessionFaculty, SessionStudentGroup,
    ElectiveTrack, ElectiveOption
)
from app.solver.cpsat_scheduler import CPSATScheduler
from app.exporters.excel_timetable import ExcelTimetableExporter
from app.exporters.pdf_timetable import PDFTimetableExporter


def main():
    db = SessionLocal()
    try:
        dept = db.query(Department).filter_by(dept_code="CSE").first()
        if not dept:
            dept = Department(dept_code="CSE", dept_name="Department of Computer Science & Engineering")
            db.add(dept)
            db.flush()

        ay = db.query(AcademicYear).filter_by(year_label="2026-27 (CSE)", semester="SEM-II").first()
        if not ay:
            ay = AcademicYear(year_label="2026-27 (CSE)", semester="SEM-II", is_active=False)
            db.add(ay)
            db.flush()

        old_proj = db.query(TimetableProject).filter_by(name="CSE SY & TY (3 Divs) TT").first()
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

        for trk in db.query(ElectiveTrack).filter_by(academic_year_id=ay.id).all():
            db.query(ElectiveOption).filter_by(elective_track_id=trk.id).delete()
            db.delete(trk)
        db.flush()

        db.query(TimetableSession).filter(~TimetableSession.timetable_version_id.in_(db.query(TimetableVersion.id))).delete(synchronize_session=False)
        db.query(SessionFaculty).filter(~SessionFaculty.timetable_session_id.in_(db.query(TimetableSession.id))).delete(synchronize_session=False)
        db.query(SessionStudentGroup).filter(~SessionStudentGroup.timetable_session_id.in_(db.query(TimetableSession.id))).delete(synchronize_session=False)
        db.query(SchedulingRequirement).filter(~SchedulingRequirement.project_id.in_(db.query(TimetableProject.id))).delete(synchronize_session=False)
        db.query(TeachingAllocation).filter(~TeachingAllocation.project_id.in_(db.query(TimetableProject.id))).delete(synchronize_session=False)
        db.query(CourseOffering).filter(~CourseOffering.project_id.in_(db.query(TimetableProject.id))).delete(synchronize_session=False)

        for old_cs in db.query(CentralSlot).filter_by(academic_year_id=ay.id).all():
            db.query(CentralSlotScope).filter_by(central_slot_id=old_cs.id).delete()
            db.delete(old_cs)
        db.flush()

        class_rooms = ["CR 21", "CR22", "CR24", "NB CR 21", "NB CR 32", "NB CR 61", "NB CR 62"]
        lab_rooms = ["L1", "L2", "APPLE", "AIML", "PROJ", "L4", "L6", "PG1", "PG2", "N/W", "AR/VR", "PL1", "PL2"]
        room_codes = class_rooms + lab_rooms

        proj = TimetableProject(
            name="CSE SY & TY (3 Divs) TT",
            department_id=dept.id,
            academic_year_id=ay.id,
            semester="SEM-II",
            selected_classes=["SYA", "SYB", "SYC", "SYD", "TYA", "TYB", "TYC"],
            uploaded_documents={"rooms": {"room_codes": room_codes}},
        )
        db.add(proj)
        db.flush()

        for rc in room_codes:
            rtype = "CLASSROOM" if rc in class_rooms else "LABORATORY"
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

        sya = get_grp("SYA_CS_ALL", "SY CSE Div A", sz=60)
        sya_b = [get_grp(f"SYA_CS_A{i}", f"SY CSE A{i}", sya.id, 20) for i in range(1, 4)]
        syb = get_grp("SYB_CS_ALL", "SY CSE Div B", sz=60)
        syb_b = [get_grp(f"SYB_CS_B{i}", f"SY CSE B{i}", syb.id, 20) for i in range(1, 4)]
        syc = get_grp("SYC_CS_ALL", "SY CSE Div C", sz=60)
        syc_b = [get_grp(f"SYC_CS_C{i}", f"SY CSE C{i}", syc.id, 20) for i in range(1, 4)]
        syd = get_grp("SYD_CS_ALL", "SY CSE Div D", sz=60)
        syd_b = [get_grp(f"SYD_CS_D{i}", f"SY CSE D{i}", syd.id, 20) for i in range(1, 4)]

        tya = get_grp("TYA_CS_ALL", "TY CSE Div A", sz=64)
        tya_b = [get_grp(f"TYA_CS_A{i}", f"TY CSE A{i}", tya.id, 16) for i in range(1, 5)]
        tyb = get_grp("TYB_CS_ALL", "TY CSE Div B", sz=64)
        tyb_b = [get_grp(f"TYB_CS_B{i}", f"TY CSE B{i}", tyb.id, 16) for i in range(1, 5)]
        tyc = get_grp("TYC_CS_ALL", "TY CSE Div C", sz=64)
        tyc_b = [get_grp(f"TYC_CS_C{i}", f"TY CSE C{i}", tyc.id, 16) for i in range(1, 5)]

        fac_defs = [
            ("CS_SSP", "Dr. S. S. Patil"),
            ("PJK", "Dr. P. J. Kulkarni"),
            ("VHK", "Dr. V. H. Kalmani"),
            ("AVN", "Dr. A. V. Nelli"),
            ("VTL", "Dr. V. T. Lokare"),
            ("AMJ_CS", "Mr. A. M. Jagtap"),
            ("GSW", "Mr. G. S. Wedpathak"),
            ("GGS", "Ms. G. G. Shingan"),
            ("JAP", "Ms. J. A. Patil"),
            ("ADH", "Mr. A. D. Homkar"),
            ("PNJ", "Ms. P. N. Jadhav"),
            ("RRG", "Ms. R. R. Gaur"),
            ("DIG", "Ms. D. I. Ghadage"),
            ("DRP", "Mr. D. R. Patil"),
            ("RBS", "Mr. R. B. Sadigale"),
            ("GBP", "Mr. Ganesh B. Patil"),
            ("SBA", "Mr. S. B. Avagade"),
            ("VCD", "Ms. V. C. Deshmukh"),
            ("MSP_CS", "Ms. Monika S. Patil"),
            ("SSK", "Ms. S. S. Katti"),
            ("SDS", "Ms. S. D. Salunkhe"),
            ("ARG", "Ms. A. R. Gavade"),
            ("SSP_FY", "Ms. Snehal S. Patil"),
            ("NSD", "Prof. N. S. Deokule"),
            ("ARP", "Prof. A. R. Patil"),
            ("SSP_C", "Mrs. Snehal S. Patil"),
            ("SYP", "Mr. Suyash Patil"),
            ("VBP", "Ms. V. B. Patil"),
            ("ANP_CS", "Dr. A. N. Patil"),
            ("SM_CS", "Ms. Sabira Mulla"),
            ("SGM", "Mr. Sagar Mane"),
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
            crs = db.query(Course).filter_by(course_code=code, course_title=title).first()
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
            return comp

        # SY Theory across 4 divs (A, B, C, D)
        for grp_sy, oopj_f, daa_f, dbms_f, sepm_f, cn_f, wd_f in [
            (sya, "CS_SSP", "DIG", "GBP", "VCD", "SM_CS", "SBA"),
            (syb, "AMJ_CS", "ARG", "SM_CS", "VBP", "SSK", "SSP_FY"),
            (syc, "SSP_C", "SSK", "SDS", "SGM", "DRP", "SGM"),
            (syd, "MSP_CS", "JAP", "ARP", "RRG", "SSP_C", "DRP"),
        ]:
            for c, t, h, fc in [
                ("CS201", "OOPJ", 2, [oopj_f]),
                ("CS202", "DAA", 3, [daa_f]),
                ("CS203", "DBMS", 3, [dbms_f]),
                ("CS204", "SEPM", 3, [sepm_f]),
                ("CS205", "CN", 3, [cn_f]),
                ("CS206", "WD", 1, [wd_f]),
            ]:
                add_course_req(c, t, ComponentType.THEORY, h, grp_sy, fc)

        # SY Labs (3 batches per div)
        sy_labs = [
            (sya_b, "CS201L", "OOPJ Lab", ["CS_SSP", "CS_SSP", "SGM"]),
            (sya_b, "CS202L", "DAA Lab", ["DIG", "DIG", "DIG"]),
            (sya_b, "CS203L", "DBMS Lab", ["GBP", "MSP_CS", "MSP_CS"]),
            (sya_b, "CS206L", "WD Lab", ["SBA", "VBP", "VBP"]),
            (syb_b, "CS201L", "OOPJ Lab", ["AMJ_CS", "AMJ_CS", "AMJ_CS"]),
            (syb_b, "CS202L", "DAA Lab", ["GGS", "GGS", "ARG"]),
            (syb_b, "CS203L", "DBMS Lab", ["SM_CS", "SM_CS", "PNJ"]),
            (syb_b, "CS206L", "WD Lab", ["SSP_FY", "SSP_FY", "VBP"]),
            (syc_b, "CS201L", "OOPJ Lab", ["SSP_C", "SSP_C", "SSK"]),
            (syc_b, "CS202L", "DAA Lab", ["SSK", "SSK", "DIG"]),
            (syc_b, "CS203L", "DBMS Lab", ["SDS", "SDS", "SDS"]),
            (syc_b, "CS206L", "WD Lab", ["SDS", "SGM", "SGM"]),
            (syd_b, "CS201L", "OOPJ Lab", ["MSP_CS", "MSP_CS", "SSK"]),
            (syd_b, "CS202L", "DAA Lab", ["SSP_C", "SSP_C", "JAP"]),
            (syd_b, "CS203L", "DBMS Lab", ["ARP", "SM_CS", "PNJ"]),
            (syd_b, "CS206L", "WD Lab", ["DRP", "DRP", "SGM"]),
        ]
        for b_list, c, t, f_list in sy_labs:
            for idx, b in enumerate(b_list):
                add_course_req(c, t, ComponentType.PRACTICAL, 2, b, [f_list[idx]])

        # TY Theory across 3 divs (A, B, C)
        for grp_ty, dl_f, rm_f, pe_t, pe_f, mad_f in [
            (tya, "PJK", "VHK", "PE-II HCI", "GSW", "RRG"),
            (tyb, "AVN", "GGS", "PE-II WSN", "SBA", "ARP"),
            (tyc, "VTL", "PNJ", "PE-II NLP", "ANP_CS", "SYP"),
        ]:
            for c, t, h, fc in [
                ("CS301", "Deep Learning", 3, [dl_f]),
                ("CS302", "Research Methodology", 2, [rm_f]),
                ("CS303", pe_t, 3, [pe_f]),
                ("CS304", "MAD", 1, [mad_f]),
            ]:
                add_course_req(c, t, ComponentType.THEORY, h, grp_ty, fc)

        # TY Labs (4 batches per div)
        ty_labs = [
            (tya_b, "CS301L", "DL Lab", ComponentType.PRACTICAL, 2, ["PJK", "PJK", "PJK", "PJK"]),
            (tya_b, "CS304L", "MAD Lab", ComponentType.PRACTICAL, 2, ["VCD", "RRG", "VCD", "VCD"]),
            (tyb_b, "CS301L", "DL Lab", ComponentType.PRACTICAL, 2, ["AVN", "AVN", "GSW", "GSW"]),
            (tyb_b, "CS304L", "MAD Lab", ComponentType.PRACTICAL, 2, ["ARP", "ARP", "ARP", "ARP"]),
            (tyc_b, "CS301L", "DL Lab", ComponentType.PRACTICAL, 2, ["VTL", "VTL", "ANP_CS", "NSD"]),
            (tyc_b, "CS304L", "MAD Lab", ComponentType.PRACTICAL, 2, ["SYP", "SYP", "SYP", "SYP"]),
        ]
        for b_list, c, t, ct, h, f_list in ty_labs:
            for idx, b in enumerate(b_list):
                add_course_req(c, t, ct, h, b, [f_list[idx]])

        # TY Major-Leap (8 hrs/wk = 4 x 2h practical sessions per batch: either 8h to 1 faculty or 4h+4h to 2 faculties)
        cse_major_leap = [
            (tya_b[0], [("VTL", 4), ("DRP", 4)]),
            (tya_b[1], [("ADH", 8)]),
            (tya_b[2], [("GSW", 8)]),
            (tya_b[3], [("JAP", 8)]),
            (tyb_b[0], [("VHK", 4), ("VCD", 4)]),
            (tyb_b[1], [("GGS", 8)]),
            (tyb_b[2], [("DIG", 4), ("NSD", 4)]),
            (tyb_b[3], [("ANP_CS", 8)]),
            (tyc_b[0], [("AVN", 4), ("AMJ_CS", 4)]),
            (tyc_b[1], [("PNJ", 8)]),
            (tyc_b[2], [("SBA", 8)]),
            (tyc_b[3], [("RRG", 8)]),
        ]
        for b_grp, pairs in cse_major_leap:
            if len(pairs) == 1:
                add_course_req("CS390M8", "Major-Leap Project (8h)", ComponentType.PRACTICAL, 8, b_grp, [pairs[0][0]])
            else:
                add_course_req("CS390M4A", "Major-Leap Project (4h-A)", ComponentType.PRACTICAL, 4, b_grp, [pairs[0][0]])
                add_course_req("CS390M4B", "Major-Leap Project (4h-B)", ComponentType.PRACTICAL, 4, b_grp, [pairs[1][0]])

        # Central Slots (MDM-II, PSD, MDM-V, OE-II, Scholastic Aptitude-II)
        central_defs = []
        for s_grp in (sya, syb, syc, syd):
            central_defs.extend([
                ("MDM-II [FDS - MSP/SYP]", "Monday", dt_time(16, 0), dt_time(17, 0), s_grp),
                ("MDM-II [FDS - MSP/SYP]", "Wednesday", dt_time(11, 0), dt_time(12, 0), s_grp),
                ("MDM-II [FDS - MSP/SYP]", "Thursday", dt_time(11, 0), dt_time(12, 0), s_grp),
                ("MDM-II [FDS - MSP/SYP]", "Saturday", dt_time(12, 45), dt_time(13, 45), s_grp),
                ("PSD / Japanese Language", "Friday", dt_time(12, 45), dt_time(14, 45), s_grp),
            ])
        for t_grp in (tya, tyb, tyc):
            central_defs.extend([
                ("MDM-V [AI - NSD/VBP]", "Monday", dt_time(13, 45), dt_time(14, 45), t_grp),
                ("MDM-V [AI - NSD/VBP]", "Tuesday", dt_time(10, 0), dt_time(11, 0), t_grp),
                ("MDM-V [AI - NSD/VBP]", "Friday", dt_time(10, 0), dt_time(11, 0), t_grp),
                ("MDM-V [AI - NSD/VBP]", "Saturday", dt_time(10, 0), dt_time(11, 0), t_grp),
                ("OE-II [Cyber/ITFP - ADH/RBS]", "Monday", dt_time(12, 45), dt_time(13, 45), t_grp),
                ("OE-II [Cyber/ITFP - ADH/RBS]", "Tuesday", dt_time(11, 0), dt_time(12, 0), t_grp),
                ("OE-II [Cyber/ITFP - ADH/RBS]", "Friday", dt_time(11, 0), dt_time(12, 0), t_grp),
                ("OE-II [Cyber/ITFP - ADH/RBS]", "Saturday", dt_time(11, 0), dt_time(12, 0), t_grp),
                ("Scholastic Aptitude-II", "Saturday", dt_time(15, 0), dt_time(17, 0), t_grp),
            ])
        for sname, sday, sst, set_, sgrp in central_defs:
            cs = CentralSlot(academic_year_id=ay.id, slot_name=sname, day_of_week=sday, start_time=sst, end_time=set_)
            db.add(cs)
            db.flush()
            db.add(CentralSlotScope(central_slot_id=cs.id, restricted_student_group_id=sgrp.id))

        # FY EEDP & FY UHVPE Busy Locks (from CSE EEDP cs.xlsx & CSE UHVPE.xlsx) + MDM/OE Faculty Locks
        fy_busy_list = [
            ("SSP_FY", "Monday", "10:00", "12:00", "FY EEDP Div L"),
            ("SSP_FY", "Thursday", "10:00", "12:00", "FY EEDP Div L"),
            ("SSP_FY", "Thursday", "15:00", "17:00", "FY EEDP Project Div L"),
            ("ARG", "Tuesday", "10:00", "12:00", "FY EEDP Project Div N"),
            ("ARG", "Wednesday", "15:00", "17:00", "FY EEDP Div N"),
            ("ARG", "Friday", "10:00", "12:00", "FY EEDP Div N"),
            ("ARG", "Monday", "10:00", "11:00", "FY UHVPE Div H (303)"),
            ("ARG", "Friday", "16:00", "17:00", "FY UHVPE Div H (301)"),
            ("SSP_FY", "Tuesday", "13:45", "14:45", "FY UHVPE Div I (302)"),
            ("SSP_FY", "Thursday", "12:45", "13:45", "FY UHVPE Div I (301)"),
            ("SDS", "Thursday", "10:00", "11:00", "FY UHVPE Div J (301)"),
            ("SDS", "Friday", "11:00", "12:00", "FY UHVPE Div J (403)"),
            ("MSP_CS", "Monday", "16:00", "17:00", "SY MDM-II"),
            ("MSP_CS", "Wednesday", "11:00", "12:00", "SY MDM-II"),
            ("MSP_CS", "Thursday", "11:00", "12:00", "SY MDM-II"),
            ("SYP", "Monday", "16:00", "17:00", "SY MDM-II"),
            ("SYP", "Wednesday", "11:00", "12:00", "SY MDM-II"),
            ("SYP", "Thursday", "11:00", "12:00", "SY MDM-II"),
            ("NSD", "Monday", "13:45", "14:45", "TY MDM-V"),
            ("NSD", "Tuesday", "10:00", "11:00", "TY MDM-V"),
            ("NSD", "Friday", "10:00", "11:00", "TY MDM-V"),
            ("VBP", "Monday", "13:45", "14:45", "TY MDM-V"),
            ("VBP", "Tuesday", "10:00", "11:00", "TY MDM-V"),
            ("VBP", "Friday", "10:00", "11:00", "TY MDM-V"),
            ("ADH", "Monday", "12:45", "13:45", "TY OE-II"),
            ("ADH", "Tuesday", "11:00", "12:00", "TY OE-II"),
            ("ADH", "Friday", "11:00", "12:00", "TY OE-II"),
            ("RBS", "Monday", "12:45", "13:45", "TY OE-II"),
            ("RBS", "Tuesday", "11:00", "12:00", "TY OE-II"),
            ("RBS", "Friday", "11:00", "12:00", "TY OE-II"),
        ]
        for idx_r, (fc_code, day_n, st_s, et_s, note_s) in enumerate(fy_busy_list, 1):
            db.add(SchedulingRule(
                project_id=proj.id,
                department_id=dept.id,
                academic_year_id=ay.id,
                rule_code=f"CSE_BUSY_{idx_r}_{fc_code}",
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

        for src_id in (108, 109, 110, 111, 113):
            src_r = db.query(SchedulingRule).filter_by(id=src_id).first()
            if src_r:
                db.add(SchedulingRule(
                    project_id=proj.id,
                    department_id=dept.id,
                    academic_year_id=ay.id,
                    rule_code=f"CSE_{src_r.rule_code}",
                    title=src_r.title,
                    description=src_r.description,
                    category=src_r.category,
                    scope=RuleScope.DATASET_SPECIFIC,
                    severity=src_r.severity,
                    status=RuleStatus.ACTIVE,
                    is_active=True,
                    rule_logic=dict(src_r.rule_logic or {}),
                ))

        db.add(SchedulingRule(
            project_id=proj.id,
            department_id=dept.id,
            academic_year_id=ay.id,
            rule_code="CSE_PE_II_SYNC",
            title="Synchronize TY PE-II Across Divisions",
            description="Run PE-II HCI, PE-II WSN, and PE-II NLP in parallel at the exact same time across TYA, TYB, and TYC.",
            category=RuleCategory.CENTRAL_SLOT_PROTECTION,
            scope=RuleScope.DATASET_SPECIFIC,
            severity=RuleSeverity.HARD_CONSTRAINT,
            status=RuleStatus.ACTIVE,
            is_active=True,
            rule_logic={
                "type": "same_time_sync",
                "courses": ["PE-II HCI", "PE-II WSN", "PE-II NLP"],
                "class_code": "TY",
            },
        ))

        db.commit()
        print("Created CSE project:", proj.id)

        scheduler = CPSATScheduler(db, academic_year_id=ay.id, department_id=dept.id)
        res = scheduler.build_and_solve(
            time_limit_seconds=90.0,
            version_tag="CSE SY & TY",
            project_id=proj.id,
            selected_classes=["SYA", "SYB", "SYC", "SYD", "TYA", "TYB", "TYC"],
        )
        print("Solver result:", {k: res.get(k) for k in ("status", "solver_status", "version_id", "sessions_scheduled")})
        ver_id = res.get("version_id")
        if not ver_id:
            raise RuntimeError(f"Solve failed: {res}")

        out_dir = "d:/TT/TT data for CSE"
        xl_stream = ExcelTimetableExporter(db, ver_id).export_workbook()
        xl_path = f"{out_dir}/Generated_CSE_Timetable.xlsx"
        with open(xl_path, "wb") as f:
            f.write(xl_stream.getvalue())

        pdf_stream = PDFTimetableExporter(db, ver_id).export_pdf()
        pdf_path = f"{out_dir}/Generated_CSE_Timetable.pdf"
        with open(pdf_path, "wb") as f:
            f.write(pdf_stream.getvalue())

        print("Exported:", xl_path, pdf_path)
    finally:
        db.close()


if __name__ == "__main__":
    main()
