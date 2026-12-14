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
        dept = db.query(Department).filter_by(dept_code="ETC").first()
        if not dept:
            dept = Department(dept_code="ETC", dept_name="Department of Electronics & Telecommunication")
            db.add(dept)
            db.flush()

        ay = db.query(AcademicYear).filter_by(year_label="2026-27 (ETC)", semester="SEM-II").first()
        if not ay:
            ay = AcademicYear(year_label="2026-27 (ETC)", semester="SEM-II", is_active=False)
            db.add(ay)
            db.flush()

        old_proj = db.query(TimetableProject).filter_by(name="ENTC SY-A SY-B TY-A TY-B TT").first()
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

        class_rooms = ["CR-24", "Cr-25", "CR-26", "CR-27", "CR-28"]
        lab_rooms = ["VLSI", "Project", "Power Electronics", "BEL", "ACOM", "ESD", "MM", "RLAB", "TV Lab", "SP lab"]
        room_codes = class_rooms + lab_rooms

        proj = TimetableProject(
            name="ENTC SY-A SY-B TY-A TY-B TT",
            department_id=dept.id,
            academic_year_id=ay.id,
            semester="SEM-II",
            selected_classes=["SYA", "SYB", "TYA", "TYB"],
            uploaded_documents={"rooms": {"room_codes": room_codes}},
        )
        db.add(proj)
        db.flush()

        room_map = {}
        for rc in room_codes:
            rtype = "CLASSROOM" if rc in class_rooms else "LABORATORY"
            rm = db.query(Room).filter_by(room_code=rc).first()
            if not rm:
                rm = Room(room_code=rc, room_name=rc, room_type=rtype, seating_capacity=70 if rtype == "CLASSROOM" else 30)
                db.add(rm)
                db.flush()
            room_map[rc] = rm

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

        sya = get_grp("SYA_ETC_ALL", "SY ENTC Div A", sz=64)
        sya_b = [get_grp(f"SYA_ETC_A{i}", f"SY ENTC A{i}", sya.id, 16) for i in range(1, 5)]
        syb = get_grp("SYB_ETC_ALL", "SY ENTC Div B", sz=64)
        syb_b = [get_grp(f"SYB_ETC_B{i}", f"SY ENTC B{i}", syb.id, 16) for i in range(1, 5)]
        tya = get_grp("TYA_ETC_ALL", "TY ENTC Div A", sz=64)
        tya_b = [get_grp(f"TYA_ETC_A{i}", f"TY ENTC A{i}", tya.id, 16) for i in range(1, 5)]
        tyb = get_grp("TYB_ETC_ALL", "TY ENTC Div B", sz=64)
        tyb_b = [get_grp(f"TYB_ETC_B{i}", f"TY ENTC B{i}", tyb.id, 16) for i in range(1, 5)]

        fac_defs = [
            ("MSP", "Dr. M. S. Patil"),
            ("ET_MSK", "Dr. M. S. Kumbhar"),
            ("ABK", "Dr. A. B. Kakade"),
            ("RTP", "Mr. R. T. Patil"),
            ("SRJ", "Dr. S. R. Jagtap"),
            ("JSA", "Dr. J. S. Awati"),
            ("SSP", "Dr. S. S. Pawar"),
            ("VSP", "Dr. V. S. Patil"),
            ("UAK", "Mr. U. A. Kamerikar"),
            ("RJP", "Mr. R. J. Patil"),
            ("SRW", "Mrs. S. R. Watharkar"),
            ("PGB", "Mrs. P. G. Bendre"),
            ("PPM", "Mr. P. P. More"),
            ("VCK", "Dr. V. C. Khade"),
            ("AAK", "Mr. A. A. Kadam"),
            ("DMM", "Dr. D. M. Mali"),
            ("CAK", "Mr. C. A. Kulkarni"),
            ("SSW", "Ms. S. S. Waghmare"),
            ("SBW", "Mrs. S. B. Watharkar"),
            ("SJP", "Ms. S. J. Patil"),
            ("RSB", "Ms. R. S. Bodake"),
            ("VDN", "Mr. V. D. Nalawade"),
            ("NRG", "Mr. N. R. Gawade"),
        ]
        fac_map = {}
        for code, fname in fac_defs:
            f = db.query(Faculty).filter_by(primary_code=code).first()
            if not f:
                f = Faculty(primary_code=code, full_name=fname, department_id=dept.id, max_weekly_load_hours=20)
                db.add(f)
                db.flush()
            fac_map[code] = f

        def add_course_req(code, title, ctype, hrs, grp, fac_codes, pref_room=None):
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
            pref_rid = room_map[pref_room].id if pref_room and pref_room in room_map else None
            for s_idx in range(1, n_sess + 1):
                db.add(SchedulingRequirement(
                    course_component_id=comp.id, target_student_group_id=grp.id,
                    session_pattern_id=pat.id, session_index_in_week=s_idx,
                    project_id=proj.id, preferred_room_id=pref_rid
                ))
            return comp

        # SY Div A Theory (CR-28; DS has NO theory, only lab)
        for c, t, h, fc in [
            ("EC201", "ADC", 3, ["AAK"]),
            ("EC202", "LIC", 3, ["ET_MSK"]),
            ("EC203", "Microcontrollers", 3, ["ABK"]),
            ("EC204", "Signals & Systems", 3, ["RJP"]),
        ]:
            add_course_req(c, t, ComponentType.THEORY, h, sya, fc, pref_room="CR-28")

        # SY Div B Theory (Cr-25; DS has NO theory, only lab)
        for c, t, h, fc in [
            ("EC201", "ADC", 3, ["MSP"]),
            ("EC202", "LIC", 3, ["RSB"]),
            ("EC203", "Microcontrollers", 3, ["VCK"]),
            ("EC204", "Signals & Systems", 3, ["RTP"]),
        ]:
            add_course_req(c, t, ComponentType.THEORY, h, syb, fc, pref_room="Cr-25")

        # TY Div A Theory (CR-24)
        for c, t, h, fc in [
            ("EC301", "Power Electronics", 3, ["SRJ"]),
            ("EC302", "CMOS VLSI", 3, ["SRW"]),
        ]:
            add_course_req(c, t, ComponentType.THEORY, h, tya, fc, pref_room="CR-24")

        # TY Div B Theory (CR-26)
        for c, t, h, fc in [
            ("EC301", "Power Electronics", 3, ["UAK"]),
            ("EC302", "CMOS VLSI", 3, ["VSP"]),
        ]:
            add_course_req(c, t, ComponentType.THEORY, h, tyb, fc, pref_room="CR-26")

        # Program Electives: Common across BOTH TYA & TYB, 3 at a time (PE-VLSI, PE-EP, PE-AE)
        pe_trk = ElectiveTrack(track_name="TY_PE_TRACK", track_code="TY_PE_TRACK", academic_year_id=ay.id, parent_student_group_id=tya.id, is_synchronized=True)
        db.add(pe_trk)
        db.flush()
        for opt_idx, (opt_code, opt_title, opt_fac, opt_rm) in enumerate([
            ("EC303V", "PE-VLSI", ["PGB"], "CR-24"),
            ("EC303E", "PE-EP", ["PPM"], "CR-26"),
            ("EC303A", "PE-AE", ["VDN"], "CR-27"),
        ], 1):
            opt_grp = db.query(StudentGroup).filter_by(academic_year_id=ay.id, group_code=f"TYA_TYB_PE{opt_idx}").first()
            if not opt_grp:
                opt_grp = StudentGroup(
                    group_code=f"TYA_TYB_PE{opt_idx}", group_name=f"TY ENTC (A+B) {opt_title}",
                    group_type=GroupType.ELECTIVE_GROUP, academic_year_id=ay.id, estimated_size=40
                )
                db.add(opt_grp)
                db.flush()
                db.add(StudentGroupMembership(parent_group_id=tya.id, child_group_id=opt_grp.id))
                db.add(StudentGroupMembership(parent_group_id=tyb.id, child_group_id=opt_grp.id))
                db.flush()
            comp_pe = add_course_req(opt_code, opt_title, ComponentType.THEORY, 2, opt_grp, opt_fac, pref_room=opt_rm)
            db.add(ElectiveOption(elective_track_id=pe_trk.id, course_component_id=comp_pe.id, disjoint_student_group_id=opt_grp.id))

        # SY Div A Labs (4 batches each, exact lab locations)
        for c, t, lab_rm, facs_b in [
            ("EC201L", "ADC Lab", "TV Lab", ["SBW", "SBW", "SBW", "SBW"]),
            ("EC202L", "LIC Lab", "BEL", ["VDN", "VDN", "ABK", "ABK"]),
            ("EC203L", "Micro Lab", "MM", ["SSW", "SSW", "SSW", "SJP"]),
            ("EC205L", "DS Lab", "RLAB", ["CAK", "CAK", "RJP", "JSA"]),
        ]:
            for idx, b in enumerate(sya_b):
                add_course_req(c, t, ComponentType.PRACTICAL, 2, b, [facs_b[idx]], pref_room=lab_rm)

        # SY Div B Labs (4 batches each, exact lab locations)
        for c, t, lab_rm, facs_b in [
            ("EC201L", "ADC Lab", "TV Lab", ["MSP", "MSP", "AAK", "AAK"]),
            ("EC202L", "LIC Lab", "BEL", ["RSB", "RSB", "RSB", "RSB"]),
            ("EC203L", "Micro Lab", "MM", ["PPM", "VCK", "SJP", "NRG"]),
            ("EC205L", "DS Lab", "RLAB", ["DMM", "DMM", "SBW", "SBW"]),
        ]:
            for idx, b in enumerate(syb_b):
                add_course_req(c, t, ComponentType.PRACTICAL, 2, b, [facs_b[idx]], pref_room=lab_rm)

        # TY Div A Labs (4 batches each)
        for c, t, lab_rm, facs_b in [
            ("EC302L", "CMOS Lab", "VLSI", ["SRW", "SRW", "PGB", "PGB"]),
            ("EC301L", "PE Lab", "Power Electronics", ["VDN", "VDN", "VDN", "SRJ"]),
            ("EC304L", "Python Lab", "SP lab", ["RJP", "RJP", "SJP", "SJP"]),
        ]:
            for idx, b in enumerate(tya_b):
                add_course_req(c, t, ComponentType.PRACTICAL, 2, b, [facs_b[idx]], pref_room=lab_rm)

        # TY Div B Labs (4 batches each)
        for c, t, lab_rm, facs_b in [
            ("EC302L", "CMOS Lab", "VLSI", ["RTP", "RTP", "RTP", "VSP"]),
            ("EC301L", "PE Lab", "Power Electronics", ["UAK", "UAK", "UAK", "UAK"]),
            ("EC304L", "Python Lab", "SP lab", ["NRG", "NRG", "NRG", "NRG"]),
        ]:
            for idx, b in enumerate(tyb_b):
                add_course_req(c, t, ComponentType.PRACTICAL, 2, b, [facs_b[idx]], pref_room=lab_rm)

        # Major Leap (Practical, 8 hrs/wk per batch = 6h (3x2h) faculty + 2h (1x2h) faculty)
        major_leap_pairs = [
            (tya_b[0], "MSP", "RJP", "Project"),
            (tya_b[1], "ABK", "RSB", "ACOM"),
            (tya_b[2], "VCK", "UAK", "ESD"),
            (tya_b[3], "SSP", "SRJ", "Project"),
            (tyb_b[0], "VSP", "PGB", "VLSI"),
            (tyb_b[1], "SRW", "SJP", "ESD"),
            (tyb_b[2], "ET_MSK", "SSW", "ACOM"),
            (tyb_b[3], "JSA", "PPM", "SP lab"),
        ]
        for b_grp, fac6, fac2, ml_rm in major_leap_pairs:
            add_course_req("EC390M6", "Major Leap (6h)", ComponentType.PRACTICAL, 6, b_grp, [fac6], pref_room=ml_rm)
            add_course_req("EC390M2", "Major Leap (2h)", ComponentType.PRACTICAL, 2, b_grp, [fac2], pref_room=ml_rm)

        # University Central Slots (MDM-II, MDM-V, OE-II 3 at a time: AIS/IP/Fuzzy, PSD, SA-II)
        central_defs = []
        for s_grp in (sya, syb):
            central_defs.extend([
                ("MDM-II [CAK/DMM]", "Monday", dt_time(16, 0), dt_time(17, 0), s_grp),
                ("MDM-II [CAK/DMM]", "Wednesday", dt_time(11, 0), dt_time(12, 0), s_grp),
                ("MDM-II [CAK/DMM]", "Thursday", dt_time(11, 0), dt_time(12, 0), s_grp),
                ("MDM-II [CAK/DMM]", "Saturday", dt_time(12, 45), dt_time(13, 45), s_grp),
                ("PSD / Japanese Language", "Friday", dt_time(12, 45), dt_time(14, 45), s_grp),
            ])
        for t_grp in (tya, tyb):
            central_defs.extend([
                ("MDM-V [SSW]", "Monday", dt_time(13, 45), dt_time(14, 45), t_grp),
                ("MDM-V [SSW]", "Tuesday", dt_time(10, 0), dt_time(11, 0), t_grp),
                ("MDM-V [SSW]", "Friday", dt_time(10, 0), dt_time(11, 0), t_grp),
                ("MDM-V [SSW]", "Saturday", dt_time(10, 0), dt_time(11, 0), t_grp),
                ("OE-II [AIS:SSP | IP:NRG | Fuzzy:JSA]", "Monday", dt_time(12, 45), dt_time(13, 45), t_grp),
                ("OE-II [AIS:SSP | IP:NRG | Fuzzy:JSA]", "Tuesday", dt_time(11, 0), dt_time(12, 0), t_grp),
                ("OE-II [AIS:SSP | IP:NRG | Fuzzy:JSA]", "Friday", dt_time(11, 0), dt_time(12, 0), t_grp),
                ("OE-II [AIS:SSP | IP:NRG | Fuzzy:JSA]", "Saturday", dt_time(11, 0), dt_time(12, 0), t_grp),
                ("Scholastic Aptitude-II", "Saturday", dt_time(15, 0), dt_time(17, 0), t_grp),
            ])
        for sname, sday, sst, set_, sgrp in central_defs:
            cs = CentralSlot(academic_year_id=ay.id, slot_name=sname, day_of_week=sday, start_time=sst, end_time=set_)
            db.add(cs)
            db.flush()
            db.add(CentralSlotScope(central_slot_id=cs.id, restricted_student_group_id=sgrp.id))

        # FY EEDP Busy Locks (from Loadsheet.xls rows 116-121) + MDM/OE Faculty Locks
        fy_busy_list = [
            ("CAK", "Tuesday", "12:45", "14:45", "FY EEDP Div K"),
            ("CAK", "Tuesday", "15:00", "17:00", "FY EEDP Project Div K"),
            ("CAK", "Thursday", "15:00", "17:00", "FY EEDP Div K"),
            ("PGB", "Monday", "10:00", "12:00", "FY EEDP Div L"),
            ("PGB", "Thursday", "10:00", "12:00", "FY EEDP Div L"),
            ("PGB", "Thursday", "15:00", "17:00", "FY EEDP Project Div L"),
            ("SRJ", "Monday", "12:45", "14:45", "FY EEDP Project Div J"),
            ("SRJ", "Tuesday", "10:00", "12:00", "FY EEDP Div J"),
            ("SRJ", "Wednesday", "12:45", "14:45", "FY EEDP Div J"),
            ("DMM", "Tuesday", "10:00", "12:00", "FY EEDP Project Div N"),
            ("DMM", "Wednesday", "15:00", "17:00", "FY EEDP Div N"),
            ("DMM", "Friday", "10:00", "12:00", "FY EEDP Div N"),
            # FY PCC Fixed Slots (SBW Div D, SJP Div C)
            ("SBW", "Tuesday", "13:45", "14:45", "FY PCC Div D (Room 306)"),
            ("SBW", "Thursday", "10:00", "11:00", "FY PCC Div D (Room 305)"),
            ("SJP", "Monday", "12:45", "13:45", "FY PCC Div C (Room 402)"),
            ("SJP", "Wednesday", "15:10", "16:10", "FY PCC Div C (Room 307)"),
            ("CAK", "Monday", "16:00", "17:00", "SY MDM-II"),
            ("CAK", "Wednesday", "11:00", "12:00", "SY MDM-II"),
            ("CAK", "Thursday", "11:00", "12:00", "SY MDM-II"),
            ("DMM", "Monday", "16:00", "17:00", "SY MDM-II"),
            ("DMM", "Wednesday", "11:00", "12:00", "SY MDM-II"),
            ("DMM", "Thursday", "11:00", "12:00", "SY MDM-II"),
            ("SSW", "Monday", "13:45", "14:45", "TY MDM-V"),
            ("SSW", "Tuesday", "10:00", "11:00", "TY MDM-V"),
            ("SSW", "Friday", "10:00", "11:00", "TY MDM-V"),
            ("JSA", "Monday", "12:45", "13:45", "TY OE-II Fuzzy"),
            ("JSA", "Tuesday", "11:00", "12:00", "TY OE-II Fuzzy"),
            ("JSA", "Friday", "11:00", "12:00", "TY OE-II Fuzzy"),
            ("SSP", "Monday", "12:45", "13:45", "TY OE-II AIS"),
            ("SSP", "Tuesday", "11:00", "12:00", "TY OE-II AIS"),
            ("SSP", "Friday", "11:00", "12:00", "TY OE-II AIS"),
            ("NRG", "Monday", "12:45", "13:45", "TY OE-II IP"),
            ("NRG", "Tuesday", "11:00", "12:00", "TY OE-II IP"),
            ("NRG", "Friday", "11:00", "12:00", "TY OE-II IP"),
        ]
        for idx_r, (fc_code, day_n, st_s, et_s, note_s) in enumerate(fy_busy_list, 1):
            db.add(SchedulingRule(
                project_id=proj.id,
                department_id=dept.id,
                academic_year_id=ay.id,
                rule_code=f"ETC_BUSY_{idx_r}_{fc_code}",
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
                    rule_code=f"ETC_{src_r.rule_code}",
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
        print("Created ENTC project:", proj.id)

        scheduler = CPSATScheduler(db, academic_year_id=ay.id, department_id=dept.id)
        res = scheduler.build_and_solve(
            time_limit_seconds=35.0,
            version_tag="ENTC SY-A SY-B TY-A TY-B",
            project_id=proj.id,
            selected_classes=["SYA", "SYB", "TYA", "TYB"],
        )
        print("Solver result:", {k: res.get(k) for k in ("status", "solver_status", "version_id", "sessions_scheduled")})
        ver_id = res.get("version_id")
        if not ver_id:
            raise RuntimeError(f"Solve failed: {res}")

        out_dir = "d:/TT/TT Data Entc"
        xl_stream = ExcelTimetableExporter(db, ver_id).export_workbook()
        xl_path = f"{out_dir}/Generated_ENTC_Timetable.xlsx"
        with open(xl_path, "wb") as f:
            f.write(xl_stream.getvalue())

        pdf_stream = PDFTimetableExporter(db, ver_id).export_pdf()
        pdf_path = f"{out_dir}/Generated_ENTC_Timetable.pdf"
        with open(pdf_path, "wb") as f:
            f.write(pdf_stream.getvalue())

        print("Exported:", xl_path, pdf_path)
    finally:
        db.close()


if __name__ == "__main__":
    main()
