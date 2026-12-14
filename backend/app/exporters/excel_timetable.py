import io
import re
from typing import Dict, List, Any, Optional, Tuple
import openpyxl
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
from openpyxl.utils import get_column_letter
from sqlalchemy.orm import Session

from app.models import (
    TimetableVersion, TimetableSession, CentralSlot,
    Faculty, Room, SchedulingRule, ElectiveOption
)

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]

# Standard RIT periods: (sr_no, label, start_hour, start_min)
RIT_PERIODS = [
    ("1.", "10:00\nTo\n11:00", 10, 0),
    ("2.", "11:00\nTo\n12:00", 11, 0),
    ("LUNCH", "12:00 To 12:45", 12, 0),
    ("3.", "12:45\nTo\n01:45", 12, 45),
    ("4.", "01:45\nTo\n02:45", 13, 45),
    ("RECESS", "02:45 To 03:00", 14, 45),
    ("5.", "03:00\nTo\n04:00", 15, 0),
    ("6.", "04:00\nTo\n05:00", 16, 0),
]

OVERFLOW_PERIOD = ("7.", "05:00\nTo\n05:30", 17, 0)

DAY_HEADER_COLORS = {
    "Monday": "BDD7EE",
    "Tuesday": "FFF2CC",
    "Wednesday": "E2EFDA",
    "Thursday": "FCE4D6",
    "Friday": "D9E1F2",
    "Saturday": "EDEDED",
}

COURSE_ABBR_MAP = {
    "Design and Analysis of Algorithm": "DAA",
    "Design and Analysis of Algorithm lab": "DAA",
    "Software Engineering and Project Management": "SEPM",
    "Database Management Systems": "DBMS",
    "Database Management Systems lab": "DBMS",
    "Python Lab": "PL",
    "Mathematics for IT": "MIT",
    "Web development Lab": "WT",
    "Management of Technology": "MT",
    "Machine Learning": "ML",
    "Machine Learning Lab": "ML",
    "Research Methodology": "RM",
    "Block Chain Technology": "BCT",
    "Full Stack-Front End Web Technology": "FSWT",
    "Full Stack-Front End Web Technology Lab": "FSWT",
    "Data Mining": "DM",
    "Major Project": "MP",
    "Major Project Phase-I": "MP",
    "Major Project Phase-II": "MP",
}


def _short_course(title: str, code: str = "") -> str:
    if not title:
        return code or "COURSE"
    m = re.match(r"^\s*([A-Z0-9\-]+)\s*\((.+?)\)\s*$", title.strip())
    if m:
        code = code or m.group(1).strip()
        title = m.group(2).strip()
    for k, v in COURSE_ABBR_MAP.items():
        if k.lower() == title.strip().lower():
            return v
    if "major project" in title.lower():
        return "MP"
    if "open elective" in title.lower() or code.upper().startswith("OE"):
        return code or "OE"
    if "mdm" in title.lower():
        return "MDM"
    if "scholastic" in title.lower():
        return "SA-II"
    words = [
        re.sub(r"[^A-Za-z0-9]", "", w)
        for w in re.split(r"[\s\-]+", title)
        if w and w.lower() not in {"and", "of", "for", "the", "in", "to", "lab"}
    ]
    words = [w for w in words if w]
    if len(words) >= 2:
        return "".join(w[0].upper() for w in words[:4])
    return (code or title[:6]).upper()


class ExcelTimetableExporter:
    """
    Generates multi-worksheet publication-grade Excel timetables matching
    the official RIT University Standard Format:
      1. Master_Class
      2. SY & TY Class Time Tables (with Date-wise Saturdays & Course/Faculty legends)
      3. CRMASTER (Classroom Master)
      4. LAB MASTER (Laboratory Master)
      5. Individual Faculty Personal Timetables (including FY PPS / EEDP / UHVPE)
      6. Individual Lab Timetables (L1..L5)
      7. Faculty Load Summary, Lecture Count Audit, Date-Wise Lecture Chart
    """

    def __init__(self, db: Session, version_id: int):
        self.db = db
        self.version_id = version_id
        self.version = db.query(TimetableVersion).filter_by(id=version_id).first()
        if not self.version:
            raise ValueError(f"TimetableVersion {version_id} not found")

        self.sessions: List[TimetableSession] = (
            db.query(TimetableSession)
            .filter_by(timetable_version_id=version_id)
            .all()
        )
        self.central_slots: List[CentralSlot] = (
            db.query(CentralSlot)
            .filter_by(academic_year_id=self.version.academic_year_id)
            .all()
        )
        self.pe_comp_ids = {eo.course_component_id for eo in db.query(ElectiveOption).all()}

        # Borders & Fills
        thin = Side(style="thin", color="475569")
        med = Side(style="medium", color="1E293B")
        self.thin_border = Border(left=thin, right=thin, top=thin, bottom=thin)
        self.med_border = Border(left=med, right=med, top=med, bottom=med)

        self.header_navy = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
        self.subhdr_fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
        self.time_fill = PatternFill(start_color="D9D9D9", end_color="D9D9D9", fill_type="solid")
        self.break_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
        self.mdm_fill = PatternFill(start_color="B6D7A8", end_color="B6D7A8", fill_type="solid")
        self.oe_fill = PatternFill(start_color="F4B084", end_color="F4B084", fill_type="solid")
        self.lab_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
        self.project_fill = PatternFill(start_color="D1FAE5", end_color="D1FAE5", fill_type="solid")
        self.theory_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
        self.fy_fill = PatternFill(start_color="FEF9C3", end_color="FEF9C3", fill_type="solid")

        # Load FY busy rules scoped to this project
        self.fy_rules = self._load_fy_rules()
        self.has_overflow = any(s.start_time and s.start_time.hour >= 17 for s in self.sessions)

    def _load_fy_rules(self) -> List[Dict[str, Any]]:
        pid = self.version.project_id if self.version else None
        did = self.version.project.department_id if (self.version and self.version.project) else None
        q = self.db.query(SchedulingRule).filter(SchedulingRule.is_active == True)
        if pid:
            q = q.filter(SchedulingRule.project_id == pid)
        elif did:
            q = q.filter(SchedulingRule.department_id == did)
        fac_map = {f.id: f for f in self.db.query(Faculty).all()}
        out = []
        for r in q.all():
            rl = r.rule_logic or {}
            if rl.get("type") == "fy_faculty_busy" and rl.get("faculty_id"):
                fac = fac_map.get(int(rl["faculty_id"]))
                st = str(rl.get("start_time") or "")
                et = str(rl.get("end_time") or "")
                try:
                    sh, sm = map(int, st.split(":"))
                    eh, em = map(int, et.split(":"))
                except Exception:
                    continue
                note = str(rl.get("note") or "FY")
                cat = "FY-PPS" if "pps" in note.lower() else ("FY-UHVPE" if "uhvpe" in note.lower() else "FY-EEDP")
                is_th = ("theory" in note.lower() or "uhvpe" in note.lower())
                out.append({
                    "faculty_id": int(rl["faculty_id"]),
                    "faculty_code": fac.primary_code if fac else "FAC",
                    "day": rl.get("day"),
                    "sh": sh, "sm": sm, "eh": eh, "em": em,
                    "hrs": max(1, round(((eh * 60 + em) - (sh * 60 + sm)) / 60)),
                    "note": note,
                    "cat": cat,
                    "is_theory": is_th,
                })
        return out

    def _get_dept_name(self) -> str:
        if self.version and self.version.project and self.version.project.department and self.version.project.department.dept_name:
            return self.version.project.department.dept_name
        return "Department of Information Technology"

    def _ay_sem(self) -> Tuple[str, str]:
        ay = self.version.academic_year.year_label if self.version and self.version.academic_year else "2026-27"
        sem = self.version.academic_year.semester if self.version and self.version.academic_year else "SEM-II"
        return ay, sem

    def _periods(self) -> List[Tuple[str, str, int, int]]:
        return RIT_PERIODS + ([OVERFLOW_PERIOD] if self.has_overflow else [])

    def _session_info(self, s: TimetableSession) -> Dict[str, Any]:
        comp = s.scheduling_requirement.course_component if s.scheduling_requirement else None
        course = comp.course_offering.course if (comp and comp.course_offering) else None
        grp = s.scheduling_requirement.target_student_group.group_code if (s.scheduling_requirement and s.scheduling_requirement.target_student_group) else ""
        ctype = comp.component_type.value if (comp and hasattr(comp.component_type, "value")) else (str(comp.component_type) if comp else "THEORY")
        c_code = course.course_code if course else ""
        c_title = course.course_title if course else (s.central_slot.slot_name if s.central_slot else "RESERVED")
        abbr = _short_course(c_title, c_code)
        b_tag = grp.split("_")[-1] if "_" in grp else ""
        if ctype in ("PRACTICAL", "PROJECT") and b_tag:
            disp_course = f"{b_tag}-{abbr}"
        else:
            disp_course = abbr
        fac_codes = "/".join(sf.faculty.primary_code for sf in s.session_faculty_members if sf.faculty) or ("TBD" if "OE" in c_code.upper() else "STAFF")
        room_code = s.room.room_code if s.room else "TBD"
        coh = "SY" if "SY" in grp.upper() else ("TY" if "TY" in grp.upper() else ("FY" if "FY" in grp.upper() else grp))
        return {
            "cohort": coh,
            "grp": grp,
            "batch": b_tag,
            "ctype": ctype,
            "c_code": c_code,
            "c_title": c_title,
            "abbr": abbr,
            "disp_course": disp_course,
            "faculty": fac_codes,
            "room": room_code,
            "is_lab": ctype == "PRACTICAL",
            "is_proj": ctype == "PROJECT",
            "is_central": bool(s.central_slot),
        }

    def _matching_sessions(self, day: str, h: int, cohort_code: Optional[str] = None) -> List[TimetableSession]:
        out = []
        for s in self.sessions:
            if s.day_of_week != day or not s.start_time or not s.end_time:
                continue
            s_min = s.start_time.hour * 60 + s.start_time.minute
            e_min = s.end_time.hour * 60 + s.end_time.minute
            p_min = h * 60 + (45 if h in (12, 13) else 0)
            if not (s_min <= p_min < e_min):
                continue
            if cohort_code:
                grp = s.scheduling_requirement.target_student_group.group_code.upper() if (s.scheduling_requirement and s.scheduling_requirement.target_student_group) else ""
                if cohort_code.upper() not in grp:
                    continue
            out.append(s)
        return sorted(out, key=lambda x: (x.scheduling_requirement.target_student_group.group_code if (x.scheduling_requirement and x.scheduling_requirement.target_student_group) else ""))

    def _matching_central(self, day: str, h: int, cohort_code: Optional[str] = None) -> List[CentralSlot]:
        out = []
        for cs in self.central_slots:
            if cs.day_of_week != day or not cs.start_time or not cs.end_time:
                continue
            if not (cs.start_time.hour <= h < cs.end_time.hour):
                continue
            if cohort_code:
                applies = False
                if not cs.scopes:
                    applies = True
                for sc in cs.scopes:
                    if sc.restricted_student_group and cohort_code.upper() in sc.restricted_student_group.group_code.upper():
                        applies = True
                if cohort_code.upper() in cs.slot_name.upper() or "ALL" in cs.slot_name.upper() or "COMMON" in cs.slot_name.upper():
                    applies = True
                if not applies:
                    continue
            out.append(cs)
        return out

    def _write_banner(self, ws, end_col: int, subtitle: str, extra_right: Optional[List[Tuple[int, str]]] = None):
        ay, sem = self._ay_sem()
        end_let = get_column_letter(end_col)
        lines = [
            ("K.E.Society's", 10, True, "334155"),
            ("Rajarambapu Institute of Technology, Rajaramnagar", 13, True, "0F172A"),
            (self._get_dept_name(), 11, True, "1E3A8A"),
            (subtitle, 11, True, "0F172A"),
            (f"{ay} / {sem}   |   Designed and Developed by Department of Information Technology", 10, True, "475569"),
        ]
        for r_idx, (txt, sz, bld, col_hex) in enumerate(lines, 1):
            if extra_right:
                merge_end = get_column_letter(max(1, end_col - 3))
                ws.merge_cells(f"A{r_idx}:{merge_end}{r_idx}")
            else:
                ws.merge_cells(f"A{r_idx}:{end_let}{r_idx}")
            c = ws.cell(r_idx, 1, txt)
            c.font = Font(name="Calibri", size=sz, bold=bld, color=col_hex)
            c.alignment = Alignment(horizontal="center", vertical="center")
            ws.row_dimensions[r_idx].height = 18
        if extra_right:
            for r_idx, r_txt in extra_right:
                ws.merge_cells(f"{get_column_letter(end_col - 2)}{r_idx}:{end_let}{r_idx}")
                rc = ws.cell(r_idx, end_col - 2, r_txt)
                rc.font = Font(name="Calibri", size=10, bold=True, color="0F172A")
                rc.alignment = Alignment(horizontal="right", vertical="center")
        ws.oddHeader.center.text = "Designed and Developed by Department of Information Technology"
        ws.oddHeader.center.size = 9

    def _build_cover_sheet(self, wb: openpyxl.Workbook):
        ws = wb.create_sheet(title="Cover")
        ws.views.sheetView[0].showGridLines = False
        ws.oddHeader.center.text = "Designed and Developed by Department of Information Technology"
        ws.oddHeader.center.size = 9
        ay, sem = self._ay_sem()

        rows = [
            (2, "MASTER TIMETABLE", 22, True, "1E3A8A", "E2E8F0"),
            (4, "Kasegaon Education Society's", 12, True, "475569", None),
            (5, "Rajarambapu Institute of Technology, Rajaramnagar", 16, True, "0F172A", None),
            (6, self._get_dept_name(), 14, True, "1E3A8A", None),
            (7, f"Academic Year {ay}  |  {sem}", 12, True, "334155", None),
            (13, "Designed and Developed by Department of Information Technology", 11, True, "1E3A8A", "EFF6FF"),
        ]
        for r_idx, txt, sz, bld, fg, bg in rows:
            ws.merge_cells(f"B{r_idx}:H{r_idx}")
            c = ws.cell(r_idx, 2, txt)
            c.font = Font(name="Calibri", size=sz, bold=bld, color=fg)
            c.alignment = Alignment(horizontal="center", vertical="center")
            ws.row_dimensions[r_idx].height = 30 if sz >= 16 else 24
            if bg:
                fill = PatternFill(start_color=bg, end_color=bg, fill_type="solid")
                for ci in range(2, 9):
                    ws.cell(r_idx, ci).fill = fill
                    ws.cell(r_idx, ci).border = self.thin_border
        # Same row (Row 10): start, middle, end
        ws.merge_cells("B10:C10")
        ws.merge_cells("D10:F10")
        ws.merge_cells("G10:H10")
        name_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
        for col_s, nm, aln in [
            (2, "Dr. Amol C. Adamuthe", "left"),
            (4, "Mrs. Reva S. Patil", "center"),
            (7, "Mr. Abhijeet R. Gaikwad", "right"),
        ]:
            nc = ws.cell(10, col_s, nm)
            nc.font = Font(name="Calibri", size=11, bold=True, color="0F172A")
            nc.alignment = Alignment(horizontal=aln, vertical="center")
        for ci in range(2, 9):
            ws.cell(10, ci).fill = name_fill
            ws.cell(10, ci).border = self.thin_border
        ws.row_dimensions[10].height = 24
        for ci in range(2, 9):
            ws.column_dimensions[get_column_letter(ci)].width = 18

    def export_workbook(self) -> io.BytesIO:
        wb = openpyxl.Workbook()
        wb.remove(wb.active)

        cal_comp = (self.version.soft_objective_metrics or {}).get("calendar_compliance") or {}
        sat_sched = cal_comp.get("saturday_schedule") or []

        # 0. Cover / Front Page
        self._build_cover_sheet(wb)

        # 1. Master_Class (RIT University Standard)
        self._build_master_class_sheet(wb)

        # 2. SY & TY Class Time Tables (with Date-wise Saturdays & legends)
        self._build_rit_cohort_sheet(wb, "SY", "SY", "Class:- S. Y. IT.", sat_sched)
        self._build_rit_cohort_sheet(wb, "TY", "TY", "Class:- T. Y. IT.", sat_sched)

        # 3. CRMASTER & LAB MASTER
        self._build_room_master_sheet(wb, is_lab=False, title="CRMASTER", banner="CLASS-ROOM MASTER TIME TABLE")
        self._build_room_master_sheet(wb, is_lab=True, title="LAB MASTER", banner="LAB MASTER TIME TABLE")

        # 4. Individual Faculty Personal Timetables (with Date-wise Saturdays)
        self._build_faculty_personal_sheets(wb, sat_sched)

        # 5. Individual Lab Sheets (L1..L5)
        self._build_lab_personal_sheets(wb)

        # 6. Audit & Compliance Sheets
        self._build_faculty_load_summary_sheet(wb)
        if cal_comp.get("theory_courses") or cal_comp.get("practical_courses"):
            self._build_lecture_audit_sheet(wb, cal_comp)
        if any(c.get("date_breakdown") for c in (cal_comp.get("theory_courses") or [])):
            self._build_date_breakdown_chart_sheet(wb, cal_comp)

        stream = io.BytesIO()
        wb.save(stream)
        stream.seek(0)
        return stream

    # ------------------------------------------------------------------
    # 1. Master_Class
    # ------------------------------------------------------------------
    def _build_master_class_sheet(self, wb: openpyxl.Workbook):
        ws = wb.create_sheet(title="Master_Class")
        ws.views.sheetView[0].showGridLines = True
        # Columns: Day(1), SrNo(2), Time(3), SY[4,5,6], TY[7,8,9], FY-EEDP(10), FY-PPS(11), FY-UHVPE(12)
        self._write_banner(ws, 12, "Master Class Time Table")

        # Row 6 & 7 Headers
        for col, lbl in [(1, "Day"), (2, "Sr No"), (3, "Time"), (10, "FY-EEDP"), (11, "FY-PPS"), (12, "FY-UHVPE")]:
            ws.merge_cells(start_row=6, start_column=col, end_row=7, end_column=col)
            c = ws.cell(6, col, lbl)
            c.fill = self.header_navy
            c.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
            c.alignment = Alignment(horizontal="center", vertical="center")
            ws.cell(6, col).border = self.thin_border
            ws.cell(7, col).border = self.thin_border

        for start_c, grp_lbl in [(4, "SY"), (7, "TY")]:
            ws.merge_cells(start_row=6, start_column=start_c, end_row=6, end_column=start_c + 2)
            gc = ws.cell(6, start_c, grp_lbl)
            gc.fill = self.header_navy
            gc.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
            gc.alignment = Alignment(horizontal="center", vertical="center")
            for idx, sub in enumerate(["Course", "Faculty", "Location"]):
                sc = ws.cell(7, start_c + idx, sub)
                sc.fill = self.subhdr_fill
                sc.font = Font(name="Calibri", size=9, bold=True, color="0F172A")
                sc.alignment = Alignment(horizontal="center", vertical="center")
                sc.border = self.thin_border
                ws.cell(6, start_c + idx).border = self.thin_border

        ws.row_dimensions[6].height = 20
        ws.row_dimensions[7].height = 18

        periods = self._periods()
        row = 8
        for day in DAYS:
            day_start = row
            for sr_no, p_lbl, h, m in periods:
                if sr_no in ("LUNCH", "RECESS"):
                    ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=3)
                    bc = ws.cell(row, 2, f"{'Lunch Break' if sr_no == 'LUNCH' else 'Recess'} ({p_lbl})")
                    bc.font = Font(name="Calibri", size=8, bold=True, color="475569")
                    bc.alignment = Alignment(horizontal="center", vertical="center")
                    ws.merge_cells(start_row=row, start_column=4, end_row=row, end_column=12)
                    for ci in range(2, 13):
                        ws.cell(row, ci).fill = self.break_fill
                        ws.cell(row, ci).border = self.thin_border
                    ws.row_dimensions[row].height = 16
                    row += 1
                    continue

                # 2 sub-rows per 1-hr period so parallel lab batches stack cleanly
                r1, r2 = row, row + 1
                ws.merge_cells(start_row=r1, start_column=2, end_row=r2, end_column=2)
                ws.merge_cells(start_row=r1, start_column=3, end_row=r2, end_column=3)
                sc_cell = ws.cell(r1, 2, sr_no)
                sc_cell.font = Font(name="Calibri", size=9, bold=True)
                sc_cell.alignment = Alignment(horizontal="center", vertical="center")
                tc_cell = ws.cell(r1, 3, p_lbl)
                tc_cell.font = Font(name="Calibri", size=8, bold=True)
                tc_cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                for rr in (r1, r2):
                    ws.cell(rr, 2).fill = self.time_fill
                    ws.cell(rr, 3).fill = self.time_fill
                    ws.cell(rr, 2).border = self.thin_border
                    ws.cell(rr, 3).border = self.thin_border
                    ws.row_dimensions[rr].height = 19

                for start_c, coh in [(4, "SY"), (7, "TY")]:
                    sess = self._matching_sessions(day, h, coh)
                    cs_list = self._matching_central(day, h, coh)
                    if not sess and cs_list:
                        cs = cs_list[0]
                        ws.merge_cells(start_row=r1, start_column=start_c, end_row=r2, end_column=start_c + 2)
                        c = ws.cell(r1, start_c, f"[CENTRAL] {cs.slot_name}")
                        c.font = Font(name="Calibri", size=8, bold=True)
                        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                        fill = self.oe_fill if "OE" in cs.slot_name.upper() else self.mdm_fill
                        for rr in (r1, r2):
                            for cc in range(start_c, start_c + 3):
                                ws.cell(rr, cc).fill = fill
                                ws.cell(rr, cc).border = self.thin_border
                    elif len(sess) == 1 and not (self._session_info(sess[0])["is_lab"] or self._session_info(sess[0])["is_proj"]):
                        inf = self._session_info(sess[0])
                        for idx, val in enumerate([inf["disp_course"], inf["faculty"], inf["room"]]):
                            ws.merge_cells(start_row=r1, start_column=start_c + idx, end_row=r2, end_column=start_c + idx)
                            c = ws.cell(r1, start_c + idx, val)
                            c.font = Font(name="Calibri", size=9, bold=(idx == 0))
                            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                            fill = self.oe_fill if "OE" in inf["c_code"].upper() else (self.mdm_fill if inf["is_central"] else self.theory_fill)
                            ws.cell(r1, start_c + idx).fill = fill
                            ws.cell(r2, start_c + idx).fill = fill
                            ws.cell(r1, start_c + idx).border = self.thin_border
                            ws.cell(r2, start_c + idx).border = self.thin_border
                    elif sess:
                        # Multiple batches / practical / project: fill up to 2 sub-rows (2 batches per row or top 2)
                        infos = [self._session_info(s) for s in sess]
                        if len(infos) <= 2:
                            for idx_r, rr in enumerate((r1, r2)):
                                if idx_r < len(infos):
                                    inf = infos[idx_r]
                                    vals = [inf["disp_course"], inf["faculty"], inf["room"]]
                                else:
                                    vals = ["", "", ""]
                                fill = self.project_fill if any(x["is_proj"] for x in infos) else self.lab_fill
                                for idx_c, val in enumerate(vals):
                                    c = ws.cell(rr, start_c + idx_c, val)
                                    c.font = Font(name="Calibri", size=8, bold=(idx_c == 0))
                                    c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                                    c.fill = fill
                                    c.border = self.thin_border
                        else:
                            # 3 or 4 parallel batches: pair into r1 and r2
                            pairs = [(infos[0:2]), (infos[2:4])]
                            fill = self.project_fill if any(x["is_proj"] for x in infos) else self.lab_fill
                            for rr, grp_i in zip((r1, r2), pairs):
                                crs_txt = " | ".join(x["disp_course"] for x in grp_i)
                                fac_txt = " | ".join(x["faculty"] for x in grp_i)
                                rm_txt = " | ".join(x["room"] for x in grp_i)
                                for idx_c, val in enumerate([crs_txt, fac_txt, rm_txt]):
                                    c = ws.cell(rr, start_c + idx_c, val)
                                    c.font = Font(name="Calibri", size=8, bold=(idx_c == 0))
                                    c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                                    c.fill = fill
                                    c.border = self.thin_border
                    else:
                        for rr in (r1, r2):
                            for cc in range(start_c, start_c + 3):
                                ws.cell(rr, cc).border = self.thin_border

                # FY columns (EEDP, PPS, UHVPE)
                for col_i, cat_name in [(10, "FY-EEDP"), (11, "FY-PPS"), (12, "FY-UHVPE")]:
                    fy_hits = [
                        fr for fr in self.fy_rules
                        if fr["day"] == day and fr["cat"] == cat_name and fr["sh"] <= h < fr["eh"]
                    ]
                    ws.merge_cells(start_row=r1, start_column=col_i, end_row=r2, end_column=col_i)
                    txt = "\n".join(f"{fr['note']} ({fr['faculty_code']})" for fr in fy_hits) if fy_hits else ""
                    fc = ws.cell(r1, col_i, txt)
                    fc.font = Font(name="Calibri", size=8, bold=bool(fy_hits))
                    fc.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                    for rr in (r1, r2):
                        if fy_hits:
                            ws.cell(rr, col_i).fill = self.fy_fill
                        ws.cell(rr, col_i).border = self.thin_border

                row += 2

            # Merge Day column for this day block
            day_end = row - 1
            ws.merge_cells(start_row=day_start, start_column=1, end_row=day_end, end_column=1)
            dc = ws.cell(day_start, 1, day)
            dc.font = Font(name="Calibri", size=10, bold=True, color="0F172A")
            dc.alignment = Alignment(horizontal="center", vertical="center", text_rotation=90)
            d_fill = PatternFill(start_color=DAY_HEADER_COLORS.get(day, "E2E8F0"), end_color=DAY_HEADER_COLORS.get(day, "E2E8F0"), fill_type="solid")
            for rr in range(day_start, day_end + 1):
                ws.cell(rr, 1).fill = d_fill
                ws.cell(rr, 1).border = self.thin_border

        # Sign-off row
        row += 1
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=5)
        ws.cell(row, 1, "Time Table Incharge: Mrs. Reva S. Patil").font = Font(name="Calibri", size=10, bold=True)
        ws.merge_cells(start_row=row, start_column=8, end_row=row, end_column=12)
        hod = ws.cell(row, 8, "HOD: Dr. Amol C. Adamuthe")
        hod.font = Font(name="Calibri", size=10, bold=True)
        hod.alignment = Alignment(horizontal="right")

        widths = [8, 7, 14, 15, 9, 10, 15, 9, 10, 22, 22, 22]
        for ci, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(ci)].width = w

    # ------------------------------------------------------------------
    # 2. SY / TY RIT Class Sheet
    # ------------------------------------------------------------------
    def _build_rit_cohort_sheet(self, wb: openpyxl.Workbook, cohort_code: str, tab_name: str, class_label: str, sat_sched: list):
        ws = wb.create_sheet(title=tab_name)
        ws.views.sheetView[0].showGridLines = True

        # Date-wise Saturdays for this cohort (or generic Saturday if none)
        sat_dates = []
        for item in sat_sched:
            dt = item.get("date", "")
            if dt and dt not in sat_dates:
                sat_dates.append(dt)
        day_cols: List[Tuple[str, Optional[dict]]] = [(d, None) for d in DAYS[:5]]
        if sat_dates:
            for item in sat_sched:
                day_cols.append((f"Sat ({item.get('date', '')})", item))
        else:
            day_cols.append(("Saturday", None))

        total_cols = 2 + len(day_cols) * 3
        total_hrs = sum(
            s.duration_minutes // 60
            for s in self.sessions
            if s.scheduling_requirement and s.scheduling_requirement.target_student_group
            and cohort_code in s.scheduling_requirement.target_student_group.group_code.upper()
        )
        self._write_banner(
            ws,
            total_cols,
            "Class Time Table",
            extra_right=[(2, class_label), (4, f"Total Scheduled Hrs: {total_hrs}")],
        )

        # Row 7 & 8: Sr.No | Time | Day1 (Course, Faculty, Location) ...
        ws.merge_cells(start_row=7, start_column=1, end_row=8, end_column=1)
        ws.merge_cells(start_row=7, start_column=2, end_row=8, end_column=2)
        for ci, lbl in [(1, "Sr.No"), (2, "Time")]:
            c = ws.cell(7, ci, lbl)
            c.fill = self.header_navy
            c.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
            c.alignment = Alignment(horizontal="center", vertical="center")
            ws.cell(7, ci).border = self.thin_border
            ws.cell(8, ci).border = self.thin_border

        for d_idx, (d_lbl, _) in enumerate(day_cols):
            sc = 3 + d_idx * 3
            ws.merge_cells(start_row=7, start_column=sc, end_row=7, end_column=sc + 2)
            dc = ws.cell(7, sc, d_lbl)
            base_day = d_lbl.split(" ")[0]
            dc.fill = PatternFill(start_color=DAY_HEADER_COLORS.get(base_day, "EDEDED"), end_color=DAY_HEADER_COLORS.get(base_day, "EDEDED"), fill_type="solid")
            dc.font = Font(name="Calibri", size=10, bold=True, color="0F172A")
            dc.alignment = Alignment(horizontal="center", vertical="center")
            for sub_i, sub_lbl in enumerate(["Course", "Faculty", "Location"]):
                sub_c = ws.cell(8, sc + sub_i, sub_lbl)
                sub_c.fill = self.subhdr_fill
                sub_c.font = Font(name="Calibri", size=8, bold=True)
                sub_c.alignment = Alignment(horizontal="center", vertical="center")
                sub_c.border = self.thin_border
                ws.cell(7, sc + sub_i).border = self.thin_border

        ws.row_dimensions[7].height = 20
        ws.row_dimensions[8].height = 17

        course_legend: Dict[str, str] = {}
        fac_legend: Dict[str, str] = {}

        row = 9
        for sr_no, p_lbl, h, m in self._periods():
            if sr_no in ("LUNCH", "RECESS"):
                ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
                ws.cell(row, 1, p_lbl).font = Font(name="Calibri", size=8, bold=True)
                ws.cell(row, 1).alignment = Alignment(horizontal="center", vertical="center")
                ws.merge_cells(start_row=row, start_column=3, end_row=row, end_column=total_cols)
                bc = ws.cell(row, 3, "Lunch Break" if sr_no == "LUNCH" else "Recess")
                bc.font = Font(name="Calibri", size=9, bold=True, color="475569")
                bc.alignment = Alignment(horizontal="center", vertical="center")
                for ci in range(1, total_cols + 1):
                    ws.cell(row, ci).fill = self.break_fill
                    ws.cell(row, ci).border = self.thin_border
                ws.row_dimensions[row].height = 17
                row += 1
                continue

            r1, r2 = row, row + 1
            ws.merge_cells(start_row=r1, start_column=1, end_row=r2, end_column=1)
            ws.merge_cells(start_row=r1, start_column=2, end_row=r2, end_column=2)
            ws.cell(r1, 1, sr_no).font = Font(name="Calibri", size=9, bold=True)
            ws.cell(r1, 1).alignment = Alignment(horizontal="center", vertical="center")
            ws.cell(r1, 2, p_lbl).font = Font(name="Calibri", size=8, bold=True)
            ws.cell(r1, 2).alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            for rr in (r1, r2):
                ws.cell(rr, 1).fill = self.time_fill
                ws.cell(rr, 2).fill = self.time_fill
                ws.cell(rr, 1).border = self.thin_border
                ws.cell(rr, 2).border = self.thin_border
                ws.row_dimensions[rr].height = 20

            for d_idx, (d_lbl, sat_item) in enumerate(day_cols):
                sc = 3 + d_idx * 3
                if sat_item is not None:
                    # Match from date-wise saturday schedule
                    tm_prefix = f"{h:02d}:{m:02d}"
                    matched_sat = []
                    for ss in (sat_item.get("sessions") or []):
                        s_coh = (ss.get("cohort") or "").upper()
                        s_crs = (ss.get("course") or "").upper()
                        if cohort_code == "SY" and "SCHOLASTIC APTITUDE" in s_crs:
                            continue
                        if not (cohort_code in s_coh or s_coh == "ALL"):
                            continue
                        st_str = str(ss.get("time") or "")
                        if st_str.startswith(tm_prefix) or (h in (15, 16) and st_str == "15:00-17:00"):
                            matched_sat.append(ss)
                    if matched_sat:
                        s0 = matched_sat[0]
                        ws.merge_cells(start_row=r1, start_column=sc, end_row=r2, end_column=sc)
                        ws.merge_cells(start_row=r1, start_column=sc + 1, end_row=r2, end_column=sc + 1)
                        ws.merge_cells(start_row=r1, start_column=sc + 2, end_row=r2, end_column=sc + 2)
                        s_raw = str(s0.get("course") or "")
                        s_code = s_raw.split(" ")[0].strip().upper()
                        crs_lbl = _short_course(s0.get("course", ""), "")
                        rm_lbl = s0.get("room", "CR-26")
                        if "CENTRAL" in (s0.get("kind") or ""):
                            fac_lbl = "CENTRAL"
                        else:
                            fac_lbl = next(
                                (self._session_info(sx)["faculty"] for sx in self.sessions
                                 if self._session_info(sx)["c_code"].upper() == s_code
                                 and cohort_code in self._session_info(sx)["cohort"].upper()),
                                "DEPT",
                            )
                        fill = self.mdm_fill if "CENTRAL" in (s0.get("kind") or "") else self.theory_fill
                        for idx_c, val in enumerate([crs_lbl, fac_lbl, rm_lbl]):
                            c = ws.cell(r1, sc + idx_c, val)
                            c.font = Font(name="Calibri", size=8, bold=(idx_c == 0))
                            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                            ws.cell(r1, sc + idx_c).fill = fill
                            ws.cell(r2, sc + idx_c).fill = fill
                            ws.cell(r1, sc + idx_c).border = self.thin_border
                            ws.cell(r2, sc + idx_c).border = self.thin_border
                    else:
                        for rr in (r1, r2):
                            for cc in range(sc, sc + 3):
                                ws.cell(rr, cc).border = self.thin_border
                    continue

                sess = self._matching_sessions(d_lbl, h, cohort_code)
                cs_list = self._matching_central(d_lbl, h, cohort_code)
                for s in sess:
                    inf = self._session_info(s)
                    course_legend[inf["abbr"]] = inf["c_title"]
                    for sf in s.session_faculty_members:
                        if sf.faculty:
                            fac_legend[sf.faculty.primary_code] = sf.faculty.full_name

                if not sess and cs_list:
                    cs = cs_list[0]
                    ws.merge_cells(start_row=r1, start_column=sc, end_row=r2, end_column=sc + 2)
                    c = ws.cell(r1, sc, cs.slot_name)
                    c.font = Font(name="Calibri", size=8, bold=True)
                    c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                    fill = self.oe_fill if "OE" in cs.slot_name.upper() else self.mdm_fill
                    for rr in (r1, r2):
                        for cc in range(sc, sc + 3):
                            ws.cell(rr, cc).fill = fill
                            ws.cell(rr, cc).border = self.thin_border
                elif len(sess) == 1 and not (self._session_info(sess[0])["is_lab"] or self._session_info(sess[0])["is_proj"]):
                    inf = self._session_info(sess[0])
                    fill = self.oe_fill if "OE" in inf["c_code"].upper() else (self.mdm_fill if inf["is_central"] else self.theory_fill)
                    for idx_c, val in enumerate([inf["disp_course"], inf["faculty"], inf["room"]]):
                        ws.merge_cells(start_row=r1, start_column=sc + idx_c, end_row=r2, end_column=sc + idx_c)
                        c = ws.cell(r1, sc + idx_c, val)
                        c.font = Font(name="Calibri", size=9, bold=(idx_c == 0))
                        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                        ws.cell(r1, sc + idx_c).fill = fill
                        ws.cell(r2, sc + idx_c).fill = fill
                        ws.cell(r1, sc + idx_c).border = self.thin_border
                        ws.cell(r2, sc + idx_c).border = self.thin_border
                elif sess:
                    infos = [self._session_info(s) for s in sess]
                    fill = self.project_fill if any(x["is_proj"] for x in infos) else self.lab_fill
                    if len(infos) <= 2:
                        for idx_r, rr in enumerate((r1, r2)):
                            inf = infos[idx_r] if idx_r < len(infos) else None
                            vals = [inf["disp_course"], inf["faculty"], inf["room"]] if inf else ["", "", ""]
                            for idx_c, val in enumerate(vals):
                                c = ws.cell(rr, sc + idx_c, val)
                                c.font = Font(name="Calibri", size=8, bold=(idx_c == 0))
                                c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                                c.fill = fill
                                c.border = self.thin_border
                    else:
                        for rr, grp_i in zip((r1, r2), [infos[0:2], infos[2:4]]):
                            for idx_c, val in enumerate([
                                " | ".join(x["disp_course"] for x in grp_i),
                                " | ".join(x["faculty"] for x in grp_i),
                                " | ".join(x["room"] for x in grp_i),
                            ]):
                                c = ws.cell(rr, sc + idx_c, val)
                                c.font = Font(name="Calibri", size=7.5, bold=(idx_c == 0))
                                c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                                c.fill = fill
                                c.border = self.thin_border
                else:
                    for rr in (r1, r2):
                        for cc in range(sc, sc + 3):
                            ws.cell(rr, cc).border = self.thin_border

            row += 2

        # Bottom Legend Tables (Abbrv. of Course & Abbrv. of Teacher)
        row += 1
        ws.cell(row, 1, "Abbrv. of Course").font = Font(name="Calibri", size=9, bold=True)
        ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=5)
        ws.cell(row, 2, "Full Name of Course").font = Font(name="Calibri", size=9, bold=True)
        ws.cell(row, 7, "Abbrv. of Teacher").font = Font(name="Calibri", size=9, bold=True)
        ws.merge_cells(start_row=row, start_column=8, end_row=row, end_column=11)
        ws.cell(row, 8, "Full Name of Teacher").font = Font(name="Calibri", size=9, bold=True)
        for ci in [1, 2, 3, 4, 5, 7, 8, 9, 10, 11]:
            ws.cell(row, ci).fill = self.subhdr_fill
            ws.cell(row, ci).border = self.thin_border
        row += 1

        c_items = sorted(course_legend.items())
        f_items = sorted(fac_legend.items())
        for idx in range(max(len(c_items), len(f_items))):
            if idx < len(c_items):
                ws.cell(row, 1, c_items[idx][0]).border = self.thin_border
                ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=5)
                ws.cell(row, 2, c_items[idx][1]).border = self.thin_border
                for ci in range(2, 6):
                    ws.cell(row, ci).border = self.thin_border
            if idx < len(f_items):
                ws.cell(row, 7, f_items[idx][0]).border = self.thin_border
                ws.merge_cells(start_row=row, start_column=8, end_row=row, end_column=11)
                ws.cell(row, 8, f_items[idx][1]).border = self.thin_border
                for ci in range(8, 12):
                    ws.cell(row, ci).border = self.thin_border
            ws.row_dimensions[row].height = 17
            row += 1

        ws.column_dimensions["A"].width = 7
        ws.column_dimensions["B"].width = 13
        for d_idx in range(len(day_cols)):
            sc = 3 + d_idx * 3
            ws.column_dimensions[get_column_letter(sc)].width = 13
            ws.column_dimensions[get_column_letter(sc + 1)].width = 8
            ws.column_dimensions[get_column_letter(sc + 2)].width = 9

    # ------------------------------------------------------------------
    # 3 & 4. CRMASTER and LAB MASTER
    # ------------------------------------------------------------------
    def _build_room_master_sheet(self, wb: openpyxl.Workbook, is_lab: bool, title: str, banner: str):
        ws = wb.create_sheet(title=title)
        ws.views.sheetView[0].showGridLines = True

        # Collect rooms actually used or configured
        rooms = sorted({
            s.room.room_code: s.room
            for s in self.sessions
            if s.room and (
                ("LAB" in (s.room.room_type.value if hasattr(s.room.room_type, "value") else str(s.room.room_type)).upper())
                if is_lab else
                ("LAB" not in (s.room.room_type.value if hasattr(s.room.room_type, "value") else str(s.room.room_type)).upper())
            )
        }.keys())
        if not rooms:
            rooms = ["L1", "L2", "L3", "L4", "L5"] if is_lab else ["CR-26", "CR-27", "CR-212"]

        total_cols = 2 + len(rooms) * 3
        self._write_banner(ws, total_cols, banner)

        ws.cell(6, 1, "Sr.No").fill = self.header_navy
        ws.cell(6, 1).font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        ws.cell(6, 1).alignment = Alignment(horizontal="center", vertical="center")
        ws.cell(6, 1).border = self.thin_border
        ws.cell(6, 2, "Time").fill = self.header_navy
        ws.cell(6, 2).font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        ws.cell(6, 2).alignment = Alignment(horizontal="center", vertical="center")
        ws.cell(6, 2).border = self.thin_border

        for r_idx, r_code in enumerate(rooms):
            sc = 3 + r_idx * 3
            ws.merge_cells(start_row=6, start_column=sc, end_row=6, end_column=sc + 2)
            rc = ws.cell(6, sc, r_code)
            rc.fill = self.header_navy
            rc.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
            rc.alignment = Alignment(horizontal="center", vertical="center")
            for ci in range(sc, sc + 3):
                ws.cell(6, ci).border = self.thin_border
        ws.row_dimensions[6].height = 22

        row = 7
        for day in DAYS:
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=total_cols)
            dc = ws.cell(row, 1, day.upper())
            dc.fill = PatternFill(start_color=DAY_HEADER_COLORS.get(day, "BDD7EE"), end_color=DAY_HEADER_COLORS.get(day, "BDD7EE"), fill_type="solid")
            dc.font = Font(name="Calibri", size=10, bold=True, color="0F172A")
            dc.alignment = Alignment(horizontal="left", vertical="center")
            for ci in range(1, total_cols + 1):
                ws.cell(row, ci).border = self.thin_border
            ws.row_dimensions[row].height = 20
            row += 1

            for sr_no, p_lbl, h, m in self._periods():
                if sr_no in ("LUNCH", "RECESS"):
                    ws.cell(row, 1, p_lbl).font = Font(name="Calibri", size=8, bold=True)
                    ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=total_cols)
                    ws.cell(row, 2, "Lunch Break" if sr_no == "LUNCH" else "Recess").alignment = Alignment(horizontal="center", vertical="center")
                    for ci in range(1, total_cols + 1):
                        ws.cell(row, ci).fill = self.break_fill
                        ws.cell(row, ci).border = self.thin_border
                    ws.row_dimensions[row].height = 16
                    row += 1
                    continue

                ws.cell(row, 1, sr_no).alignment = Alignment(horizontal="center", vertical="center")
                ws.cell(row, 1).fill = self.time_fill
                ws.cell(row, 1).border = self.thin_border
                ws.cell(row, 2, p_lbl.replace("\n", " ")).alignment = Alignment(horizontal="center", vertical="center")
                ws.cell(row, 2).fill = self.time_fill
                ws.cell(row, 2).border = self.thin_border
                ws.row_dimensions[row].height = 22

                day_sess = self._matching_sessions(day, h)
                for r_idx, r_code in enumerate(rooms):
                    sc = 3 + r_idx * 3
                    hits = [s for s in day_sess if s.room and s.room.room_code == r_code]
                    if hits:
                        inf = self._session_info(hits[0])
                        fill = self.project_fill if inf["is_proj"] else (self.lab_fill if inf["is_lab"] else self.theory_fill)
                        for idx_c, val in enumerate([inf["cohort"], inf["disp_course"], inf["faculty"]]):
                            c = ws.cell(row, sc + idx_c, val)
                            c.font = Font(name="Calibri", size=9, bold=(idx_c == 1))
                            c.alignment = Alignment(horizontal="center", vertical="center")
                            c.fill = fill
                            c.border = self.thin_border
                    else:
                        for cc in range(sc, sc + 3):
                            ws.cell(row, cc).border = self.thin_border
                row += 1

        ws.column_dimensions["A"].width = 12
        ws.column_dimensions["B"].width = 16
        for r_idx in range(len(rooms)):
            sc = 3 + r_idx * 3
            ws.column_dimensions[get_column_letter(sc)].width = 8
            ws.column_dimensions[get_column_letter(sc + 1)].width = 14
            ws.column_dimensions[get_column_letter(sc + 2)].width = 8

    # ------------------------------------------------------------------
    # 5. Individual Faculty Personal Timetables
    # ------------------------------------------------------------------
    def _build_faculty_personal_sheets(self, wb: openpyxl.Workbook, sat_sched: Optional[list] = None):
        did = self.version.project.department_id if (self.version and self.version.project) else None
        fac_q = self.db.query(Faculty)
        if did:
            fac_q = fac_q.filter(Faculty.department_id == did)
        fac_list = fac_q.order_by(Faculty.primary_code).all()
        sat_sched = sat_sched or []
        day_cols: List[Tuple[str, Optional[dict]]] = [(d, None) for d in DAYS[:5]]
        if sat_sched:
            for item in sat_sched:
                day_cols.append((f"Sat ({item.get('date', '')})", item))
        else:
            day_cols.append(("Saturday", None))
        total_cols = 2 + len(day_cols) * 3

        for fac in fac_list:
            fac_sess = [s for s in self.sessions if any(sf.faculty_id == fac.id for sf in s.session_faculty_members)]
            fac_fy = [fr for fr in self.fy_rules if fr["faculty_id"] == fac.id]
            if not fac_sess and not fac_fy:
                continue

            fac_course_codes = {
                (self._session_info(s)["c_code"].upper(), self._session_info(s)["cohort"].upper())
                for s in fac_sess if self._session_info(s)["c_code"]
            }

            th_hrs = sum(s.duration_minutes // 60 for s in fac_sess if self._session_info(s)["ctype"] == "THEORY") + sum(fr["hrs"] for fr in fac_fy if fr["is_theory"])
            pr_hrs = sum(s.duration_minutes // 60 for s in fac_sess if self._session_info(s)["ctype"] == "PRACTICAL") + sum(fr["hrs"] for fr in fac_fy if not fr["is_theory"])
            mp_hrs = sum(s.duration_minutes // 60 for s in fac_sess if self._session_info(s)["ctype"] == "PROJECT")
            tot_hrs = th_hrs + pr_hrs + mp_hrs

            sheet_title = re.sub(r'[\\/*?:\[\]]', '', fac.primary_code)[:31]
            ws = wb.create_sheet(title=sheet_title)
            ws.views.sheetView[0].showGridLines = True
            self._write_banner(ws, total_cols, "Personal Timetable")

            ws.cell(6, 1, "Name of Faculty :").font = Font(name="Calibri", size=10, bold=True)
            ws.merge_cells("C6:H6")
            ws.cell(6, 3, f"{fac.full_name} ({fac.primary_code})").font = Font(name="Calibri", size=10, bold=True, color="1E3A8A")
            ws.cell(7, 2, "UG").font = Font(name="Calibri", size=9, bold=True)
            ws.cell(7, 3, f"L: {th_hrs}").font = Font(name="Calibri", size=9, bold=True)
            ws.cell(7, 4, f"PR: {pr_hrs}").font = Font(name="Calibri", size=9, bold=True)
            ws.cell(7, 5, f"M/P: {mp_hrs}").font = Font(name="Calibri", size=9, bold=True)
            ws.cell(7, 6, f"Total: {tot_hrs}").font = Font(name="Calibri", size=9, bold=True, color="15803D")

            ws.cell(8, 1, "Sr.No").fill = self.header_navy
            ws.cell(8, 1).font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
            ws.cell(8, 1).alignment = Alignment(horizontal="center", vertical="center")
            ws.cell(8, 1).border = self.thin_border
            ws.cell(8, 2, "Time").fill = self.header_navy
            ws.cell(8, 2).font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
            ws.cell(8, 2).alignment = Alignment(horizontal="center", vertical="center")
            ws.cell(8, 2).border = self.thin_border

            for d_idx, (d_lbl, _) in enumerate(day_cols):
                sc = 3 + d_idx * 3
                ws.merge_cells(start_row=8, start_column=sc, end_row=8, end_column=sc + 2)
                dc = ws.cell(8, sc, d_lbl)
                base_day = d_lbl.split(" ")[0]
                dc.fill = PatternFill(start_color=DAY_HEADER_COLORS.get(base_day, "EDEDED"), end_color=DAY_HEADER_COLORS.get(base_day, "EDEDED"), fill_type="solid")
                dc.font = Font(name="Calibri", size=10, bold=True)
                dc.alignment = Alignment(horizontal="center", vertical="center")
                for ci in range(sc, sc + 3):
                    ws.cell(8, ci).border = self.thin_border

            row = 9
            for sr_no, p_lbl, h, m in self._periods():
                if sr_no in ("LUNCH", "RECESS"):
                    ws.cell(row, 1, p_lbl).font = Font(name="Calibri", size=8, bold=True)
                    ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=total_cols)
                    ws.cell(row, 2, "Lunch Break" if sr_no == "LUNCH" else "Recess").alignment = Alignment(horizontal="center", vertical="center")
                    for ci in range(1, total_cols + 1):
                        ws.cell(row, ci).fill = self.break_fill
                        ws.cell(row, ci).border = self.thin_border
                    ws.row_dimensions[row].height = 16
                    row += 1
                    continue

                ws.cell(row, 1, sr_no).alignment = Alignment(horizontal="center", vertical="center")
                ws.cell(row, 1).fill = self.time_fill
                ws.cell(row, 1).border = self.thin_border
                ws.cell(row, 2, p_lbl).alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                ws.cell(row, 2).fill = self.time_fill
                ws.cell(row, 2).border = self.thin_border
                ws.row_dimensions[row].height = 28

                for d_idx, (d_lbl, sat_item) in enumerate(day_cols):
                    sc = 3 + d_idx * 3
                    if sat_item is not None:
                        tm_prefix = f"{h:02d}:{m:02d}"
                        vals = None
                        fill = None
                        for ss in (sat_item.get("sessions") or []):
                            if ss.get("kind") != "MAKEUP_LECTURE":
                                continue
                            st_str = str(ss.get("time") or "")
                            if not st_str.startswith(tm_prefix):
                                continue
                            s_code = str(ss.get("course") or "").split(" ")[0].strip().upper()
                            s_coh = str(ss.get("cohort") or "").upper()
                            if any(cc == s_code and (ch in s_coh or s_coh in ch) for cc, ch in fac_course_codes):
                                coh_short = "SY" if "SY" in s_coh else ("TY" if "TY" in s_coh else s_coh)
                                fill = self.theory_fill
                                vals = [coh_short, s_code, ss.get("room", "CR-26")]
                                break
                    else:
                        hits = [s for s in self._matching_sessions(d_lbl, h) if any(sf.faculty_id == fac.id for sf in s.session_faculty_members)]
                        fy_hits = [fr for fr in fac_fy if fr["day"] == d_lbl and fr["sh"] <= h < fr["eh"]]
                        if hits:
                            inf = self._session_info(hits[0])
                            fill = self.project_fill if inf["is_proj"] else (self.lab_fill if inf["is_lab"] else self.theory_fill)
                            vals = [inf["cohort"], inf["disp_course"], inf["room"]]
                        elif fy_hits:
                            fill = self.fy_fill
                            cats = "/".join(dict.fromkeys(fh["cat"].replace("FY-", "") for fh in fy_hits))
                            notes = " / ".join(dict.fromkeys(fh["note"].split("(")[0].strip() for fh in fy_hits))
                            vals = ["FY", cats, notes]
                        else:
                            fill = None
                            vals = None

                    if vals:
                        for idx_c, val in enumerate(vals):
                            c = ws.cell(row, sc + idx_c, val)
                            c.font = Font(name="Calibri", size=9, bold=(idx_c == 1))
                            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                            c.fill = fill
                            c.border = self.thin_border
                    else:
                        for cc in range(sc, sc + 3):
                            ws.cell(row, cc).border = self.thin_border
                row += 1

            ws.column_dimensions["A"].width = 7
            ws.column_dimensions["B"].width = 13
            for d_idx in range(len(day_cols)):
                sc = 3 + d_idx * 3
                ws.column_dimensions[get_column_letter(sc)].width = 8
                ws.column_dimensions[get_column_letter(sc + 1)].width = 13
                ws.column_dimensions[get_column_letter(sc + 2)].width = 9

    # ------------------------------------------------------------------
    # 6. Individual Lab Sheets (L1..L5)
    # ------------------------------------------------------------------
    def _build_lab_personal_sheets(self, wb: openpyxl.Workbook):
        lab_codes = sorted({
            s.room.room_code
            for s in self.sessions
            if s.room and "LAB" in (s.room.room_type.value if hasattr(s.room.room_type, "value") else str(s.room.room_type)).upper()
        })
        total_cols = 2 + len(DAYS) * 3

        for lab_code in lab_codes:
            lab_sess = [s for s in self.sessions if s.room and s.room.room_code == lab_code]
            total_load = sum(s.duration_minutes // 60 for s in lab_sess)
            safe_lab_title = re.sub(r'[\\/*?:\[\]]', '-', lab_code)[:31]
            ws = wb.create_sheet(title=safe_lab_title)
            ws.views.sheetView[0].showGridLines = True
            self._write_banner(ws, total_cols, f"Laboratory Timetable — {lab_code}")

            ws.cell(6, 1, f"Laboratory Name: {lab_code}").font = Font(name="Calibri", size=10, bold=True, color="1E3A8A")
            ws.cell(6, total_cols - 2, f"Total Load: {total_load} Hrs").font = Font(name="Calibri", size=10, bold=True, color="15803D")

            ws.cell(7, 1, "Sr.No").fill = self.header_navy
            ws.cell(7, 1).font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
            ws.cell(7, 1).alignment = Alignment(horizontal="center", vertical="center")
            ws.cell(7, 1).border = self.thin_border
            ws.cell(7, 2, "Time").fill = self.header_navy
            ws.cell(7, 2).font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
            ws.cell(7, 2).alignment = Alignment(horizontal="center", vertical="center")
            ws.cell(7, 2).border = self.thin_border

            for d_idx, day in enumerate(DAYS):
                sc = 3 + d_idx * 3
                ws.merge_cells(start_row=7, start_column=sc, end_row=7, end_column=sc + 2)
                dc = ws.cell(7, sc, day)
                dc.fill = PatternFill(start_color=DAY_HEADER_COLORS.get(day, "EDEDED"), end_color=DAY_HEADER_COLORS.get(day, "EDEDED"), fill_type="solid")
                dc.font = Font(name="Calibri", size=10, bold=True)
                dc.alignment = Alignment(horizontal="center", vertical="center")
                for ci in range(sc, sc + 3):
                    ws.cell(7, ci).border = self.thin_border

            row = 8
            for sr_no, p_lbl, h, m in self._periods():
                if sr_no in ("LUNCH", "RECESS"):
                    ws.cell(row, 1, p_lbl).font = Font(name="Calibri", size=8, bold=True)
                    ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=total_cols)
                    ws.cell(row, 2, "Lunch Break" if sr_no == "LUNCH" else "Recess").alignment = Alignment(horizontal="center", vertical="center")
                    for ci in range(1, total_cols + 1):
                        ws.cell(row, ci).fill = self.break_fill
                        ws.cell(row, ci).border = self.thin_border
                    ws.row_dimensions[row].height = 16
                    row += 1
                    continue

                ws.cell(row, 1, sr_no).alignment = Alignment(horizontal="center", vertical="center")
                ws.cell(row, 1).fill = self.time_fill
                ws.cell(row, 1).border = self.thin_border
                ws.cell(row, 2, p_lbl).alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                ws.cell(row, 2).fill = self.time_fill
                ws.cell(row, 2).border = self.thin_border
                ws.row_dimensions[row].height = 28

                for d_idx, day in enumerate(DAYS):
                    sc = 3 + d_idx * 3
                    hits = [s for s in self._matching_sessions(day, h) if s.room and s.room.room_code == lab_code]
                    if hits:
                        inf = self._session_info(hits[0])
                        fill = self.project_fill if inf["is_proj"] else self.lab_fill
                        for idx_c, val in enumerate([inf["cohort"], inf["disp_course"], inf["faculty"]]):
                            c = ws.cell(row, sc + idx_c, val)
                            c.font = Font(name="Calibri", size=9, bold=(idx_c == 1))
                            c.alignment = Alignment(horizontal="center", vertical="center")
                            c.fill = fill
                            c.border = self.thin_border
                    else:
                        for cc in range(sc, sc + 3):
                            ws.cell(row, cc).border = self.thin_border
                row += 1

            ws.column_dimensions["A"].width = 7
            ws.column_dimensions["B"].width = 13
            for d_idx in range(len(DAYS)):
                sc = 3 + d_idx * 3
                ws.column_dimensions[get_column_letter(sc)].width = 8
                ws.column_dimensions[get_column_letter(sc + 1)].width = 13
                ws.column_dimensions[get_column_letter(sc + 2)].width = 9

    # ------------------------------------------------------------------
    # 7. Audit & Compliance Sheets
    # ------------------------------------------------------------------
    def _build_faculty_load_summary_sheet(self, wb: openpyxl.Workbook):
        ws = wb.create_sheet(title="Faculty Load Summary")
        ws.views.sheetView[0].showGridLines = True
        self._write_banner(ws, 8, "Departmental Faculty Teaching Load & Compliance Summary (Audit Format)")

        headers = [
            ("Sr. No.", 10),
            ("Faculty Code", 14),
            ("Faculty Full Name", 28),
            ("Designation / Dept", 22),
            ("Theory Hours", 14),
            ("Practical Hours", 15),
            ("Total Load (Hrs)", 16),
            ("AICTE / Norms Status", 20),
        ]

        row = 6
        for c_idx, (h_title, width) in enumerate(headers, 1):
            cell = ws.cell(row, c_idx, h_title)
            cell.fill = self.header_navy
            cell.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = self.thin_border
            ws.column_dimensions[get_column_letter(c_idx)].width = width
        ws.row_dimensions[row].height = 24
        row += 1

        fy_rules_by_fac: Dict[int, Dict[str, int]] = {}
        for fr in self.fy_rules:
            fy_rules_by_fac.setdefault(fr["faculty_id"], {"th": 0, "pr": 0})
            fy_rules_by_fac[fr["faculty_id"]]["th" if fr["is_theory"] else "pr"] += fr["hrs"]

        did = self.version.project.department_id if (self.version and self.version.project) else None
        fac_q = self.db.query(Faculty)
        if did:
            fac_q = fac_q.filter(Faculty.department_id == did)
        faculty_list = fac_q.order_by(Faculty.primary_code).all()
        sr = 1
        for fac in faculty_list:
            fac_sessions = [s for s in self.sessions if any(sf.faculty_id == fac.id for sf in s.session_faculty_members)]
            fy_add = fy_rules_by_fac.get(fac.id, {"th": 0, "pr": 0})
            if not fac_sessions and fy_add["th"] == 0 and fy_add["pr"] == 0:
                continue

            theory_hours = sum(
                s.duration_minutes // 60 for s in fac_sessions
                if s.scheduling_requirement and s.scheduling_requirement.course_component
                and (s.scheduling_requirement.course_component.component_type.value if hasattr(s.scheduling_requirement.course_component.component_type, "value") else s.scheduling_requirement.course_component.component_type) == "THEORY"
            ) + fy_add["th"]
            practical_hours = sum(
                s.duration_minutes // 60 for s in fac_sessions
                if s.scheduling_requirement and s.scheduling_requirement.course_component
                and (s.scheduling_requirement.course_component.component_type.value if hasattr(s.scheduling_requirement.course_component.component_type, "value") else s.scheduling_requirement.course_component.component_type) in ("PRACTICAL", "PROJECT")
            ) + fy_add["pr"]
            total_hours = theory_hours + practical_hours

            status_str = "Optimal" if total_hours in range(12, 21) else ("Light Load" if total_hours < 12 else "Heavy Load")
            status_color = "15803D" if total_hours in range(12, 21) else ("B45309" if total_hours < 12 else "B91C1C")

            ws.cell(row, 1, sr).alignment = Alignment(horizontal="center")
            ws.cell(row, 2, fac.primary_code).alignment = Alignment(horizontal="center")
            ws.cell(row, 3, fac.full_name).alignment = Alignment(horizontal="left")
            ws.cell(row, 4, fac.department.dept_name if fac.department else "IT").alignment = Alignment(horizontal="center")
            ws.cell(row, 5, theory_hours).alignment = Alignment(horizontal="center")
            ws.cell(row, 6, practical_hours).alignment = Alignment(horizontal="center")
            tot_cell = ws.cell(row, 7, total_hours)
            tot_cell.alignment = Alignment(horizontal="center")
            tot_cell.font = Font(name="Calibri", size=10, bold=True)
            stat_cell = ws.cell(row, 8, status_str)
            stat_cell.alignment = Alignment(horizontal="center")
            stat_cell.font = Font(name="Calibri", size=10, bold=True, color=status_color)

            for col_idx in range(1, 9):
                c = ws.cell(row, col_idx)
                c.border = self.thin_border
                if row % 2 == 0:
                    c.fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
            ws.row_dimensions[row].height = 20
            row += 1
            sr += 1

    def _build_lecture_audit_sheet(self, wb: openpyxl.Workbook, cal_comp: dict):
        ws = wb.create_sheet(title="Lecture Count Audit")
        ws.views.sheetView[0].showGridLines = True
        self._write_banner(ws, 10, "Subject-Wise Lecture Count & Academic Calendar Compliance Audit")

        hdrs = ["Cohort / Batch", "Code", "Subject / Component", "Wk Hrs", "Mon-Fri Base", "Sat Makeups", "Overflow (5-5:30)", "Total Planned", "Required Target", "Status"]
        widths = [16, 12, 38, 10, 14, 14, 18, 15, 16, 14]
        for ci, (h, w) in enumerate(zip(hdrs, widths), 1):
            c = ws.cell(6, ci, h)
            c.fill = self.header_navy
            c.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = self.thin_border
            ws.column_dimensions[get_column_letter(ci)].width = w
        ws.row_dimensions[6].height = 24

        th_target = cal_comp.get("min_theory_target") or 36
        pr_target = cal_comp.get("min_practical_target") or 10
        ri = 7
        for c in (cal_comp.get("theory_courses") or []):
            wk = int(c.get("weekly_hours") or 0)
            base_l = int(c.get("base_lectures") or 0)
            mk_l = len(c.get("saturday_makeups") or [])
            ov_l = sum(int(o.get("occurrences") or 1) for o in (c.get("overflow_slots") or []))
            tot_l = int(c.get("total_planned_lectures") or 0)
            req_lbl = f">= {th_target} Lectures" if wk >= 3 else (">= 22 Lectures" if wk == 2 else (f"{pr_target}-12 Lectures" if wk == 1 else f"{wk}h/wk Term"))
            ok = (tot_l >= th_target) if wk >= 3 else ((tot_l >= 22) if wk == 2 else ((tot_l >= pr_target) if wk == 1 else True))
            vals = [c.get("cohort", ""), c.get("course_code", ""), c.get("course_title", ""), wk, base_l, mk_l, ov_l, tot_l, req_lbl, "FULFILLED" if ok else "SHORTFALL"]
            for ci, val in enumerate(vals, 1):
                cell = ws.cell(ri, ci, val)
                cell.alignment = Alignment(horizontal="left" if ci == 3 else "center", vertical="center")
                cell.border = self.thin_border
                if ci == 10:
                    cell.font = Font(name="Calibri", size=10, bold=True, color="15803D" if ok else "B91C1C")
            ws.row_dimensions[ri].height = 20
            ri += 1

        for p in (cal_comp.get("practical_courses") or []):
            tot_p = int(p.get("planned_sessions") or 0)
            ok = tot_p >= pr_target
            p_title = p.get("course_title") or "Practical Lab"
            p_rooms = ", ".join(p.get("rooms") or [])
            p_days = ", ".join(p.get("days") or [])
            room_part = f" | Lab: {p_rooms}" if p_rooms else ""
            day_part = f" ({p_days})" if p_days else ""
            vals = [p.get("batch", ""), p.get("course_code", ""), f"{p_title}{room_part}{day_part}", 2, tot_p, 0, 0, tot_p, f"{pr_target}-12 Sessions", "FULFILLED" if ok else "SHORTFALL"]
            for ci, val in enumerate(vals, 1):
                cell = ws.cell(ri, ci, val)
                cell.alignment = Alignment(horizontal="left" if ci == 3 else "center", vertical="center")
                cell.border = self.thin_border
                if ci == 10:
                    cell.font = Font(name="Calibri", size=10, bold=True, color="15803D" if ok else "B91C1C")
            ws.row_dimensions[ri].height = 20
            ri += 1

        for pj in (cal_comp.get("project_courses") or []):
            tot_pj = int(pj.get("planned_sessions") or 0)
            tot_hrs = int(pj.get("total_hours") or (tot_pj * 2))
            wk_h = int(pj.get("weekly_hours") or 4)
            pj_title = pj.get("course_title") or "Major Project"
            pj_rooms = ", ".join(pj.get("rooms") or [])
            pj_days = ", ".join(pj.get("days") or [])
            room_part = f" | Lab: {pj_rooms}" if pj_rooms else ""
            day_part = f" ({pj_days})" if pj_days else ""
            ok_pj = 40 <= tot_pj <= 46
            vals = [pj.get("batch", ""), pj.get("course_code", ""), f"{pj_title}{room_part}{day_part}", wk_h, f"{tot_pj} ({tot_hrs}h)", 0, 0, f"{tot_pj} Labs ({tot_hrs}h)", "40-46 Labs", "FULFILLED" if ok_pj else "SHORTFALL"]
            for ci, val in enumerate(vals, 1):
                cell = ws.cell(ri, ci, val)
                cell.alignment = Alignment(horizontal="left" if ci == 3 else "center", vertical="center")
                cell.border = self.thin_border
                if ci == 10:
                    cell.font = Font(name="Calibri", size=10, bold=True, color="15803D" if ok_pj else "B91C1C")
            ws.row_dimensions[ri].height = 20
            ri += 1

    def _build_date_breakdown_chart_sheet(self, wb: openpyxl.Workbook, cal_comp: dict):
        ws = wb.create_sheet(title="Date-Wise Lecture Chart")
        ws.views.sheetView[0].showGridLines = True
        self._write_banner(ws, 5, "Chronological Date-Wise Lecture Breakdown (Holidays & Exam Days Excluded)")

        hdrs = ["Cohort", "Code", "Course Title", "Total Lectures", "Scheduled Dates"]
        widths = [14, 12, 36, 16, 95]
        for ci, (h, w) in enumerate(zip(hdrs, widths), 1):
            c = ws.cell(6, ci, h)
            c.fill = self.header_navy
            c.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = self.thin_border
            ws.column_dimensions[get_column_letter(ci)].width = w
        ws.row_dimensions[6].height = 24

        ri = 7
        all_chart_rows = []
        for c in sorted((cal_comp.get("theory_courses") or []), key=lambda x: (x.get("cohort", ""), x.get("course_code", ""))):
            c_t = c.get("course_title", "")
            lbl = f"{c_t} [Theory]" if "lab" in c_t.lower() or int(c.get("weekly_hours") or 0) == 1 else f"{c_t} (Theory)"
            all_chart_rows.append((c.get("cohort", ""), c.get("course_code", ""), lbl, c.get("date_breakdown") or []))
        for p in sorted((cal_comp.get("practical_courses") or []), key=lambda x: (x.get("batch", ""), x.get("course_code", ""))):
            p_t = p.get("course_title") or "Practical"
            rms = ", ".join(p.get("rooms") or [])
            lbl = f"{p_t} [Lab: {rms}]" if rms else f"{p_t} [Lab]"
            all_chart_rows.append((p.get("batch", ""), p.get("course_code", ""), lbl, p.get("date_breakdown") or []))
        for pj in sorted((cal_comp.get("project_courses") or []), key=lambda x: (x.get("batch", ""), x.get("course_code", ""))):
            pj_t = pj.get("course_title") or "Major Project"
            rms = ", ".join(pj.get("rooms") or [])
            lbl = f"{pj_t} [Project: {rms}]" if rms else f"{pj_t} [Project]"
            all_chart_rows.append((pj.get("batch", ""), pj.get("course_code", ""), lbl, pj.get("date_breakdown") or []))

        for coh, code, title, dts in all_chart_rows:
            if not dts:
                continue
            compact_dts = ", ".join(
                f"{d[8:10]}/{d[5:7]}{d[10:]}" if len(d) >= 10 and d[4] == "-" else d
                for d in dts
            )
            vals = [coh, code, title, len(dts), compact_dts]
            for ci, val in enumerate(vals, 1):
                cell = ws.cell(ri, ci, val)
                cell.alignment = Alignment(horizontal="left" if ci in (3, 5) else "center", vertical="center", wrap_text=True)
                cell.border = self.thin_border
            ws.row_dimensions[ri].height = 48 if len(dts) > 36 else (38 if len(dts) > 18 else 26)
            ri += 1

        ri += 1
        hol_list = ", ".join(f"{h[8:10]}/{h[5:7]}/{h[:4]}" for h in (cal_comp.get("holidays_excluded") or [])) or "None"
        exm_list = ", ".join(f"{e[8:10]}/{e[5:7]}/{e[:4]}" for e in (cal_comp.get("exam_dates_excluded") or [])) or "None"
        ws.cell(ri, 1, "Skipped Holidays (Green):").font = Font(name="Calibri", size=10, bold=True, color="15803D")
        ws.cell(ri, 3, hol_list)
        ri += 1
        ws.cell(ri, 1, "Skipped Non-Working / Exam Days (Orange / MSE):").font = Font(name="Calibri", size=10, bold=True, color="B45309")
        ws.cell(ri, 3, exm_list)
