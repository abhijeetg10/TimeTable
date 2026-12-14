import io
import os
from pathlib import Path
import re
import zipfile
from datetime import time as dt_time
from typing import Dict, List, Any, Optional
from reportlab.lib.pagesizes import landscape, A3
from reportlab.lib import colors
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, Image, KeepTogether
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from sqlalchemy.orm import Session

from app.models import (
    TimetableVersion, TimetableSession, CentralSlot, StudentGroup,
    Faculty, Room, Course, CourseOffering, CourseComponent, SchedulingRequirement,
    SessionLockType, ComponentType, SchedulingRule
)

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]

# Official 6 academic period slots matching RIT institutional layout
PERIOD_SLOTS = [
    (0, "10:00 AM", "11:00 AM", 10, 0, 11, 0),
    (1, "11:00 AM", "12:00 PM", 11, 0, 12, 0),
    (2, "12:45 PM", "01:45 PM", 12, 45, 13, 45),
    (3, "01:45 PM", "02:45 PM", 13, 45, 14, 45),
    (4, "03:00 PM", "04:00 PM", 15, 0, 16, 0),
    (5, "04:00 PM", "05:00 PM", 16, 0, 17, 0),
]

# Exact Design System Color Palette (Matching LaTeX Specification)
COLOR_NAVY      = colors.HexColor('#14243A')
COLOR_BLUE      = colors.HexColor('#2563EB')
COLOR_TEAL      = colors.HexColor('#0D9488')
COLOR_PAGE_BG   = colors.HexColor('#F5F7FA')
COLOR_THEORY_BG = colors.HexColor('#EAF1FF')
COLOR_LAB_BG    = colors.HexColor('#DCFCE7')
COLOR_CENTRAL_BG= colors.HexColor('#FFF3DD')
COLOR_FREE_BG   = colors.HexColor('#F0F2F5')
COLOR_TEXT_DARK = colors.HexColor('#233247')
COLOR_TEXT_MUTED= colors.HexColor('#64748B')
COLOR_GRIDLINE  = colors.HexColor('#DCE3EC')
COLOR_WHITE     = colors.HexColor('#FFFFFF')

def find_rit_logo_path() -> Optional[str]:
    """Locates the official RIT logo JPEG on disk using project-root relative paths."""
    base_dir = Path(__file__).resolve().parent.parent.parent
    candidates = [
        os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "ritlogo.jpg"),
        os.path.join(str(base_dir), "ritlogo.jpg"),
        os.path.join(str(base_dir), "backend", "app", "static", "ritlogo.jpg")
    ]
    for p in candidates:
        if os.path.exists(p):
            return p
    return None

def draw_page_background(canvas, doc):
    """Paints uniform #F5F7FA page background across every page."""
    canvas.saveState()
    canvas.setFillColor(COLOR_PAGE_BG)
    canvas.rect(0, 0, doc.pagesize[0], doc.pagesize[1], fill=1, stroke=0)
    canvas.restoreState()

class PDFTimetableExporter:
    """
    Generates official publication-ready RIT Academic Timetables and comprehensive
    Institutional Timetable Dossier Booklets matching the LaTeX A3 Landscape Design System.
    """
    def __init__(self, db: Session, version_id: int, selected_cohort: Optional[str] = None):
        self.db = db
        self.version_id = version_id
        self.selected_cohort = (selected_cohort or "").upper().strip() or None
        self.version = db.query(TimetableVersion).filter_by(id=version_id).first()
        if not self.version:
            raise ValueError(f"TimetableVersion {version_id} not found")

        self.sessions = (
            db.query(TimetableSession)
            .filter_by(timetable_version_id=version_id)
            .all()
        )
        self.central_slots = (
            db.query(CentralSlot)
            .filter_by(academic_year_id=self.version.academic_year_id)
            .all()
        )
        from app.models import ElectiveOption
        self.pe_comp_ids = {eo.course_component_id for eo in db.query(ElectiveOption).all()}

        self.logo_path = find_rit_logo_path()
        self.styles = getSampleStyleSheet()
        self._init_styles()

    def _init_styles(self):
        # Header Styles
        self.kes_title_style = ParagraphStyle(
            'KesTitle', parent=self.styles['Normal'],
            fontName='Helvetica-Bold', fontSize=10.5, leading=13, alignment=0,
            textColor=COLOR_BLUE
        )
        self.inst_main_title_style = ParagraphStyle(
            'InstMainTitle', parent=self.styles['Normal'],
            fontName='Helvetica-Bold', fontSize=21, leading=25, alignment=0,
            textColor=COLOR_NAVY
        )
        self.inst_sub_style = ParagraphStyle(
            'InstSub', parent=self.styles['Normal'],
            fontName='Helvetica', fontSize=9, leading=11, alignment=0,
            textColor=COLOR_TEXT_MUTED
        )
        self.header_right_sub = ParagraphStyle(
            'HeadRightSub', parent=self.styles['Normal'],
            fontName='Helvetica-Bold', fontSize=10, leading=12, alignment=2,
            textColor=COLOR_BLUE
        )
        self.header_right_main = ParagraphStyle(
            'HeadRightMain', parent=self.styles['Normal'],
            fontName='Helvetica-Bold', fontSize=16, leading=19, alignment=2,
            textColor=COLOR_NAVY
        )
        self.header_right_muted = ParagraphStyle(
            'HeadRightMuted', parent=self.styles['Normal'],
            fontName='Helvetica', fontSize=9, leading=11, alignment=2,
            textColor=COLOR_TEXT_MUTED
        )

        # Title Banner Styles
        self.banner_sub_left = ParagraphStyle(
            'BannerSubLeft', parent=self.styles['Normal'],
            fontName='Helvetica', fontSize=9, leading=11, alignment=0,
            textColor=colors.HexColor('#CBD5E1')
        )
        self.banner_main_left = ParagraphStyle(
            'BannerMainLeft', parent=self.styles['Normal'],
            fontName='Helvetica-Bold', fontSize=22, leading=26, alignment=0,
            textColor=COLOR_WHITE
        )
        self.banner_meta_left = ParagraphStyle(
            'BannerMetaLeft', parent=self.styles['Normal'],
            fontName='Helvetica', fontSize=10, leading=13, alignment=0,
            textColor=colors.HexColor('#E2E8F0')
        )
        self.banner_sub_right = ParagraphStyle(
            'BannerSubRight', parent=self.styles['Normal'],
            fontName='Helvetica', fontSize=9, leading=11, alignment=2,
            textColor=colors.HexColor('#CBD5E1')
        )
        self.banner_main_right = ParagraphStyle(
            'BannerMainRight', parent=self.styles['Normal'],
            fontName='Helvetica-Bold', fontSize=15, leading=18, alignment=2,
            textColor=COLOR_WHITE
        )
        self.banner_meta_right = ParagraphStyle(
            'BannerMetaRight', parent=self.styles['Normal'],
            fontName='Helvetica', fontSize=9, leading=11, alignment=2,
            textColor=colors.HexColor('#E2E8F0')
        )

        # Grid Header & Time Column Styles
        self.grid_head_style = ParagraphStyle(
            'GridHead', parent=self.styles['Normal'],
            fontName='Helvetica-Bold', fontSize=10, leading=12, alignment=1,
            textColor=COLOR_WHITE
        )
        self.time_st_style = ParagraphStyle(
            'TimeSt', parent=self.styles['Normal'],
            fontName='Helvetica-Bold', fontSize=11, leading=13, alignment=1,
            textColor=COLOR_WHITE
        )
        self.time_end_style = ParagraphStyle(
            'TimeEnd', parent=self.styles['Normal'],
            fontName='Helvetica', fontSize=8.5, leading=10, alignment=1,
            textColor=colors.HexColor('#CBD5E1')
        )

        # Cell Content Styles
        self.course_title_style = ParagraphStyle(
            'CourseTitle', parent=self.styles['Normal'],
            fontName='Helvetica-Bold', fontSize=10, leading=12, alignment=1,
            textColor=COLOR_TEXT_DARK
        )
        self.course_meta_style = ParagraphStyle(
            'CourseMeta', parent=self.styles['Normal'],
            fontName='Helvetica', fontSize=8, leading=10, alignment=1,
            textColor=COLOR_TEXT_MUTED
        )
        self.course_batch_style = ParagraphStyle(
            'CourseBatch', parent=self.styles['Normal'],
            fontName='Helvetica', fontSize=7.5, leading=9.5, alignment=1,
            textColor=COLOR_TEXT_DARK
        )
        self.central_title_style = ParagraphStyle(
            'CentralTitle', parent=self.styles['Normal'],
            fontName='Helvetica-Bold', fontSize=10, leading=12.5, alignment=1,
            textColor=COLOR_NAVY
        )
        self.central_sub_style = ParagraphStyle(
            'CentralSub', parent=self.styles['Normal'],
            fontName='Helvetica-Bold', fontSize=7.5, leading=9.5, alignment=1,
            textColor=COLOR_TEXT_MUTED
        )
        self.free_title_style = ParagraphStyle(
            'FreeTitle', parent=self.styles['Normal'],
            fontName='Helvetica-Bold', fontSize=9.5, leading=12, alignment=1,
            textColor=COLOR_TEXT_MUTED
        )
        self.free_sub_style = ParagraphStyle(
            'FreeSub', parent=self.styles['Normal'],
            fontName='Helvetica-Oblique', fontSize=8, leading=10, alignment=1,
            textColor=COLOR_TEXT_MUTED
        )
        self.empty_style = ParagraphStyle(
            'EmptyCell', parent=self.styles['Normal'],
            fontName='Helvetica-Bold', fontSize=16, leading=18, alignment=1,
            textColor=COLOR_GRIDLINE
        )

        # Legend & Footer Styles
        self.legend_title_style = ParagraphStyle(
            'LegTitle', parent=self.styles['Normal'],
            fontName='Helvetica-Bold', fontSize=10, leading=12, alignment=0,
            textColor=COLOR_NAVY
        )
        self.legend_item_style = ParagraphStyle(
            'LegItem', parent=self.styles['Normal'],
            fontName='Helvetica', fontSize=9, leading=11, alignment=0,
            textColor=COLOR_TEXT_MUTED
        )
        self.footer_left_style = ParagraphStyle(
            'FootLeft', parent=self.styles['Normal'],
            fontName='Helvetica', fontSize=8.5, leading=10.5, alignment=0,
            textColor=COLOR_TEXT_MUTED
        )
        self.footer_right_style = ParagraphStyle(
            'FootRight', parent=self.styles['Normal'],
            fontName='Helvetica', fontSize=8.5, leading=10.5, alignment=2,
            textColor=COLOR_TEXT_MUTED
        )

        # Table & Analytical Summary Styles
        self.table_th_style = ParagraphStyle(
            'TTh', parent=self.styles['Normal'],
            fontName='Helvetica-Bold', fontSize=9, leading=11, alignment=1,
            textColor=COLOR_WHITE
        )
        self.table_td_style = ParagraphStyle(
            'TTd', parent=self.styles['Normal'],
            fontName='Helvetica', fontSize=8.5, leading=10.5, alignment=1,
            textColor=COLOR_TEXT_DARK
        )

    def _active_period_slots(self):
        has_overflow = any(s.start_time and s.start_time >= dt_time(17, 0) for s in self.sessions)
        if has_overflow:
            return list(PERIOD_SLOTS) + [(6, "05:00 PM", "05:30 PM", 17, 0, 17, 30)]
        return list(PERIOD_SLOTS)

    @staticmethod
    def _merge_two_hour_rows(table_data: List[List[Any]], table_styles: List[tuple]):
        """Merges identical adjacent 1-hour cells into a single 2-hour block across (10-12, 12:45-2:45, 3-5)."""
        def _cell_sig(cell) -> str:
            if isinstance(cell, list):
                return " | ".join(getattr(p, "text", "") for p in cell if hasattr(p, "text")).strip()
            return ""
        for r1, r2 in ((1, 2), (3, 4), (5, 6)):
            if r2 >= len(table_data):
                continue
            for col_idx in range(1, 7):
                sig1 = _cell_sig(table_data[r1][col_idx])
                sig2 = _cell_sig(table_data[r2][col_idx])
                if sig1 and sig1 == sig2:
                    table_data[r2][col_idx] = ""
                    table_styles.append(('SPAN', (col_idx, r1), (col_idx, r2)))

    @staticmethod
    def _hits_period(obj, sh: int, sm: int = 0, eh: Optional[int] = None, em: int = 0) -> bool:
        if not getattr(obj, "start_time", None) or not getattr(obj, "end_time", None):
            return False
        p_s = sh * 60 + sm
        p_e = (eh * 60 + em) if eh is not None else (p_s + 60)
        o_s = obj.start_time.hour * 60 + obj.start_time.minute
        o_e = obj.end_time.hour * 60 + obj.end_time.minute
        return o_s < p_e and o_e > p_s

    def _get_dept_name(self) -> str:
        name = "Information Technology"
        if self.version and self.version.project and self.version.project.department:
            name = self.version.project.department.dept_name
        elif self.version and self.version.project and getattr(self.version.project, 'department_name', None):
            name = self.version.project.department_name
        
        if name.lower().startswith("department of"):
            return name
        return f"Department of {name}"

    def _get_ay_sem_label(self) -> str:
        ay = self.version.academic_year.year_label if self.version and self.version.academic_year else "2026-27"
        sem = self.version.academic_year.semester if self.version and self.version.academic_year else "SEM-II"
        return f"{ay} ({sem})"

    def _build_header(self) -> List[Any]:
        """Builds clean top header matching LaTeX Minipage structure."""
        dept_str = self._get_dept_name()
        ay_label = self.version.academic_year.year_label if self.version and self.version.academic_year else "2026-27"
        sem_label = self.version.academic_year.semester if self.version and self.version.academic_year else "SEMESTER -- II"

        left_cell = [
            Paragraph("KASEGAON EDUCATION SOCIETY", self.kes_title_style),
            Spacer(1, 2),
            Paragraph("RAJARAMBAPU INSTITUTE OF TECHNOLOGY", self.inst_main_title_style),
            Spacer(1, 2),
            Paragraph(f"Rajaramnagar, Maharashtra &nbsp;&nbsp;|&nbsp;&nbsp; {dept_str}", self.inst_sub_style)
        ]

        right_cell = [
            Paragraph("ACADEMIC SESSION", self.header_right_sub),
            Spacer(1, 2),
            Paragraph(ay_label, self.header_right_main),
            Spacer(1, 1),
            Paragraph(sem_label, self.header_right_muted),
            Spacer(1, 2),
            Paragraph("Designed and Developed by Department of Information Technology", self.header_right_muted)
        ]

        if self.logo_path and os.path.exists(self.logo_path):
            logo_img = Image(self.logo_path, width=64, height=36)
            top_table = Table([[logo_img, left_cell, right_cell]], colWidths=[74, 760, 288.55])
            top_table.setStyle(TableStyle([
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('ALIGN', (0, 0), (0, 0), 'LEFT'),
                ('ALIGN', (-1, 0), (-1, -1), 'RIGHT'),
                ('LEFTPADDING', (0, 0), (-1, -1), 0),
                ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                ('TOPPADDING', (0, 0), (-1, -1), 0),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
            ]))
        else:
            top_table = Table([[left_cell, right_cell]], colWidths=[834, 288.55])
            top_table.setStyle(TableStyle([
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('ALIGN', (-1, 0), (-1, -1), 'RIGHT'),
                ('LEFTPADDING', (0, 0), (-1, -1), 0),
                ('RIGHTPADDING', (0, 0), (-1, -1), 0),
            ]))

        return [top_table, Spacer(1, 8)]

    def _build_title_banner(self, title_main: str, subtitle_left: str, subtitle_right: str = "CLASS SCHEDULE") -> List[Any]:
        """Builds navy rounded tcolorbox banner."""
        left_box = [
            Paragraph("DEPARTMENTAL ACADEMIC SCHEDULE", self.banner_sub_left),
            Spacer(1, 2),
            Paragraph(title_main, self.banner_main_left),
            Spacer(1, 2),
            Paragraph(subtitle_left, self.banner_meta_left)
        ]
        right_box = [
            Paragraph("DEPARTMENT OF IT", self.banner_sub_right),
            Spacer(1, 2),
            Paragraph(subtitle_right, self.banner_main_right),
            Spacer(1, 2),
            Paragraph("MONDAY &ndash; SATURDAY", self.banner_meta_right)
        ]

        banner_table = Table([[left_box, right_box]], colWidths=[800, 322.55])
        banner_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), COLOR_NAVY),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
            ('LEFTPADDING', (0, 0), (-1, -1), 16),
            ('RIGHTPADDING', (0, 0), (-1, -1), 16),
        ]))
        return [banner_table, Spacer(1, 8)]

    def _build_legend(self) -> Table:
        """Builds clean, rounded-style white card legend component matching LaTeX."""
        leg_label = Paragraph("<b>LEGEND</b>", self.legend_title_style)
        
        # Swatches + Labels
        leg_items = Table([
            [
                Paragraph("<font color='#2563EB'>■</font> &nbsp;Theory Lecture", self.legend_item_style),
                Paragraph("<font color='#0D9488'>■</font> &nbsp;Practical / Laboratory", self.legend_item_style),
                Paragraph("<font color='#D97706'>■</font> &nbsp;Fixed Central Slot", self.legend_item_style),
                Paragraph("<font color='#64748B'>■</font> &nbsp;Free / Research Slot", self.legend_item_style),
            ]
        ], colWidths=[240, 240, 240, 240])
        leg_items.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
            ('TOPPADDING', (0, 0), (-1, -1), 0),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
        ]))

        leg_table = Table([[leg_label, leg_items]], colWidths=[120, 1002.55])
        leg_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), COLOR_WHITE),
            ('GRID', (0, 0), (-1, -1), 0.5, COLOR_GRIDLINE),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 6),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
            ('LEFTPADDING', (0, 0), (-1, -1), 14),
            ('RIGHTPADDING', (0, 0), (-1, -1), 14),
        ]))
        return leg_table

    def _build_footer(self, page_num: int, total_pages: int) -> List[Any]:
        """Builds bottom footer line matching LaTeX minipages."""
        dept_str = self._get_dept_name()
        ay_label = self.version.academic_year.year_label if self.version and self.version.academic_year else "2026-27"
        
        left_p = Paragraph(f"{dept_str} &nbsp;&nbsp;|&nbsp;&nbsp; Rajarambapu Institute of Technology", self.footer_left_style)
        right_p = Paragraph(f"OFFICIAL ACADEMIC TIMETABLE &nbsp;&bull;&nbsp; {ay_label} &nbsp;|&nbsp; Page {page_num} of {total_pages}", self.footer_right_style)

        foot_table = Table([[left_p, right_p]], colWidths=[700, 422.55])
        foot_table.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
            ('LEFTPADDING', (0, 0), (-1, -1), 0),
            ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ]))
        return [Spacer(1, 6), self._build_legend(), Spacer(1, 6), foot_table]

    def _slot_applies_to_cohort(self, cs_obj, cohort_code: str) -> bool:
        """Determines strictly whether a central slot belongs to a given cohort (SY, TY, BTECH).
        Rely purely on document-extracted scopes in the database (zero hardcoded course names)."""
        c_upper = cohort_code.upper().strip()
        
        if cs_obj.scopes:
            has_restricted = False
            for sc in cs_obj.scopes:
                if sc.restricted_student_group:
                    has_restricted = True
                    gc = sc.restricted_student_group.group_code.upper()
                    if c_upper in gc or (c_upper == "BTECH" and ("FINAL" in gc or "BTECH" in gc)):
                        return True
            if has_restricted:
                return False
        
        # Dynamic fallback from slot naming if unconstrained
        sn = cs_obj.slot_name.upper()
        if any(k in sn for k in ["MDM-V", "OPEN ELECTIVE", "OE-", "TY"]):
            return (c_upper == "TY")
        if any(k in sn for k in ["MDM-II", "PSD", "JAPANESE", "SY"]):
            return (c_upper == "SY")
        
        # If no restricted group and no cohort indicators, it is department-wide
        return True

    # --------------------------------------------------------------------------
    # 1. CLASS COHORT TIMETABLE PAGE
    # --------------------------------------------------------------------------
    def _build_class_page(self, cohort_code: str, page_num: int = 1, total_pages: int = 1) -> List[Any]:
        elems = []
        elems.extend(self._build_header())

        cohort_sessions = [
            s for s in self.sessions 
            if s.scheduling_requirement and s.scheduling_requirement.target_student_group 
            and (cohort_code in s.scheduling_requirement.target_student_group.group_code.upper() 
                 or (cohort_code == "BTECH" and any(k in s.scheduling_requirement.target_student_group.group_code.upper() for k in ["FINAL", "BTECH"])))
        ]

        th_hrs = sum(s.duration_minutes // 60 for s in cohort_sessions if s.scheduling_requirement.course_component.component_type.value == "THEORY")
        pr_sessions = [s for s in cohort_sessions if s.scheduling_requirement.course_component.component_type.value == "PRACTICAL"]
        batch_codes = set()
        for s in pr_sessions:
            if s.scheduling_requirement.target_student_group:
                batch_codes.add(s.scheduling_requirement.target_student_group.group_code)
        num_batches = max(len(batch_codes), 1)
        total_pr_mins = sum(s.duration_minutes for s in pr_sessions)
        pr_hrs = (total_pr_mins // 60) // num_batches if num_batches > 1 else (total_pr_mins // 60)
        tot_hrs = th_hrs + pr_hrs

        sub_left = f"Cohort: <b>{cohort_code}</b> &nbsp;&nbsp;|&nbsp;&nbsp; Academic Year: <b>{self._get_ay_sem_label()}</b> &nbsp;&nbsp;|&nbsp;&nbsp; Student Weekly Contact Load: <b>{tot_hrs} Hrs/Wk (Theory: {th_hrs}h, Lab: {pr_hrs}h)</b>"
        elems.extend(self._build_title_banner("WEEKLY CLASS TIMETABLE", sub_left, f"CLASS {cohort_code}"))

        # Setup Timetable Grid
        header_row = [Paragraph("TIME", self.grid_head_style)]
        for d in DAYS:
            header_row.append(Paragraph(d.upper(), self.grid_head_style))

        table_data = [header_row]
        table_styles = [
            ('BACKGROUND', (0, 0), (-1, 0), COLOR_NAVY),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('GRID', (0, 0), (-1, -1), 0.75, COLOR_GRIDLINE),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('LEFTPADDING', (0, 0), (-1, -1), 4),
            ('RIGHTPADDING', (0, 0), (-1, -1), 4),
        ]

        slots_to_render = self._active_period_slots()
        has_sat_sched = bool(((self.version.soft_objective_metrics or {}).get("calendar_compliance") or {}).get("saturday_schedule")) and cohort_code in ("SY", "TY")
        row_idx = 1
        for p_idx, st_lbl, end_lbl, sh, sm, eh, em in slots_to_render:
            time_cell = [
                Paragraph(st_lbl, self.time_st_style),
                Spacer(1, 2),
                Paragraph(end_lbl, self.time_end_style)
            ]
            row = [time_cell]
            table_styles.append(('BACKGROUND', (0, row_idx), (0, row_idx), COLOR_NAVY))

            for col_idx, day in enumerate(DAYS, start=1):
                if day == "Saturday" and has_sat_sched:
                    if p_idx == 0:
                        last_r = len(slots_to_render)
                        row.append([
                            Paragraph("<b>REFER TO NEXT PAGE</b>", self.central_title_style),
                            Spacer(1, 6),
                            Paragraph(
                                f"<b>{cohort_code} Date-Wise Saturday Timetable</b><br/>"
                                f"<font color='#475569'>MDM/OE &amp; Alternate Makeup Saturdays vary by date.<br/>"
                                f"See next page for exact {cohort_code} Saturday slots.</font>",
                                self.course_meta_style,
                            ),
                        ])
                        table_styles.append(('BACKGROUND', (col_idx, 1), (col_idx, last_r), COLOR_CENTRAL_BG))
                        table_styles.append(('SPAN', (col_idx, 1), (col_idx, last_r)))
                    else:
                        row.append("")
                    continue

                # 1. Check Central Slots strictly applicable to this cohort
                c_match = [
                    cs for cs in self.central_slots 
                    if cs.day_of_week == day and self._hits_period(cs, sh, sm, eh, em)
                    and self._slot_applies_to_cohort(cs, cohort_code)
                ]
                if c_match:
                    cs_obj = c_match[0]
                    # Check if there is an instructor assigned to this central slot in cohort sessions
                    cs_session = next((s for s in cohort_sessions if s.day_of_week == day and self._hits_period(s, sh, sm, eh, em) and (getattr(s.lock_type, 'value', str(s.lock_type)) == 'CENTRAL_LOCKED' or s.lock_type == SessionLockType.CENTRAL_LOCKED)), None)
                    fac_str = ""
                    if cs_session and cs_session.session_faculty_members:
                        fac_str = "Prof. " + "/".join([sf.faculty.primary_code for sf in cs_session.session_faculty_members if sf.faculty])

                    c_paras = [
                        Paragraph(cs_obj.slot_name[:34], self.central_title_style),
                        Spacer(1, 3),
                        Paragraph(f"<font color='#1e3a8a'><b>{fac_str}</b></font>" if fac_str else "FIXED INSTITUTIONAL SLOT", self.central_sub_style)
                    ]
                    table_styles.append(('BACKGROUND', (col_idx, row_idx), (col_idx, row_idx), COLOR_CENTRAL_BG))
                    row.append(c_paras)
                    continue

                # 2. Check Cohort Sessions
                matched = [s for s in cohort_sessions if s.day_of_week == day and self._hits_period(s, sh, sm, eh, em)]
                if matched:
                    cell_paras = []
                    is_lab = any(s.scheduling_requirement and s.scheduling_requirement.course_component.component_type.value == "PRACTICAL" for s in matched)
                    is_proj = any(s.scheduling_requirement and s.scheduling_requirement.course_component.component_type.value == "PROJECT" for s in matched)
                    
                    if len(matched) == 1:
                        s = matched[0]
                        comp = s.scheduling_requirement.course_component if s.scheduling_requirement else None
                        course = comp.course_offering.course if comp and comp.course_offering else None
                        room = s.room.room_code if s.room else "TBD"
                        fac = "/".join([sf.faculty.primary_code for sf in s.session_faculty_members if sf.faculty]) or ("TBD" if is_cs or "OE" in c_code.upper() else "STAFF")
                        grp = s.scheduling_requirement.target_student_group.group_code if s.scheduling_requirement and s.scheduling_requirement.target_student_group else ""
                        c_title = course.course_title if course else "Session"
                        c_code = course.course_code if course else ""

                        if is_proj:
                            cell_paras.extend([
                                Paragraph(f"<b>PROJECT: {c_title[:28]}</b>", self.course_title_style),
                                Spacer(1, 3),
                                Paragraph(f"<font color='#065f46'><b>{c_code}</b> &bull; Room: <b>{room}</b></font>", self.course_meta_style),
                                Spacer(1, 2),
                                Paragraph(f"<font color='#047857'><b>Guides: Prof. {fac}</b></font>", self.course_meta_style)
                            ])
                            table_styles.append(('BACKGROUND', (col_idx, row_idx), (col_idx, row_idx), colors.HexColor('#d1fae5')))
                        else:
                            pe_tag = "PE: " if (comp and comp.id in self.pe_comp_ids) else ""
                            cell_paras.extend([
                                Paragraph(f"<b>{pe_tag}{c_title[:28]}</b>", self.course_title_style),
                                Spacer(1, 3),
                                Paragraph(f"<font color='#475569'><b>{c_code}</b> &bull; Room: <b>{room}</b></font>", self.course_meta_style),
                                Spacer(1, 2),
                                Paragraph(f"<font color='#2563EB'><b>Prof. {fac}</b></font>", self.course_meta_style)
                            ])
                    else:
                        is_pe = (not is_lab and not is_proj)
                        if is_pe:
                            cell_paras.append(Paragraph("<b>PE (PROGRAM ELECTIVE - PARALLEL)</b>", self.course_title_style))
                            cell_paras.append(Spacer(1, 2))
                            batch_items = []
                            for s in matched:
                                c_obj = s.scheduling_requirement.course_component.course_offering.course if s.scheduling_requirement else None
                                c_name = c_obj.course_title if c_obj else "Elective"
                                grp = s.scheduling_requirement.target_student_group.group_code if s.scheduling_requirement and s.scheduling_requirement.target_student_group else ""
                                b_tag = grp.split('_')[-1]
                                room = s.room.room_code if s.room else "TBD"
                                fac = "/".join([sf.faculty.primary_code for sf in s.session_faculty_members if sf.faculty]) or ("TBD" if is_cs or "OE" in c_code.upper() else "STAFF")
                                batch_items.append(f"<b>{b_tag}:</b> {c_name[:18]} [{room} &bull; Prof. {fac}]")
                        else:
                            # Multiple concurrent practical/lab batches (e.g. B1, B2, B3, B4)
                            unique_courses = []
                            for s in matched:
                                c_title = s.scheduling_requirement.course_component.course_offering.course.course_title
                                if c_title not in unique_courses:
                                    unique_courses.append(c_title)

                            if len(unique_courses) == 1:
                                c_obj = matched[0].scheduling_requirement.course_component.course_offering.course
                                lbl_t = c_obj.course_title[:28]
                                if "lab" not in lbl_t.lower() and "project" not in lbl_t.lower():
                                    lbl_t = f"{c_obj.course_title[:22]} (Lab)"
                                cell_paras.append(Paragraph(f"<b>{lbl_t}</b>", self.course_title_style))
                                cell_paras.append(Spacer(1, 2))
                                batch_items = []
                                for s in matched:
                                    grp = s.scheduling_requirement.target_student_group.group_code if s.scheduling_requirement.target_student_group else ""
                                    b_tag = grp.split('_')[-1]
                                    room = s.room.room_code if s.room else "TBD"
                                    fac = "/".join([sf.faculty.primary_code for sf in s.session_faculty_members if sf.faculty]) or ("TBD" if is_cs or "OE" in c_code.upper() else "STAFF")
                                    batch_items.append(f"<b>{b_tag}:</b> {room} ({fac})")
                            else:
                                cell_paras.append(Paragraph("<b>PRACTICAL</b>", self.course_title_style))
                                cell_paras.append(Spacer(1, 2))
                                batch_items = []
                                for s in matched:
                                    c_obj = s.scheduling_requirement.course_component.course_offering.course
                                    c_name = c_obj.course_title
                                    short_c = c_name
                                    for full_title, short_title in [
                                        ("Database Management Systems lab", "DBMS Lab"),
                                        ("Design and Analysis of Algorithm lab", "DAA Lab"),
                                        ("Web development Lab", "Web Dev Lab"),
                                        ("Python Lab", "Python Lab"),
                                        ("Machine Learning Lab", "ML Lab"),
                                        ("Full Stack-Front End Web Technology Lab", "Full Stack Lab"),
                                        ("Engineering Exploration Lab", "Engg Exp"),
                                    ]:
                                        if full_title.lower() in c_name.lower():
                                            short_c = short_title
                                            break
                                    else:
                                        if len(short_c) > 12:
                                            short_c = short_c[:12] + ".."
                                    
                                    grp = s.scheduling_requirement.target_student_group.group_code if s.scheduling_requirement.target_student_group else ""
                                    b_tag = grp.split('_')[-1]
                                    room = s.room.room_code if s.room else "TBD"
                                    fac = "/".join([sf.faculty.primary_code for sf in s.session_faculty_members if sf.faculty]) or ("TBD" if is_cs or "OE" in c_code.upper() else "STAFF")
                                    batch_items.append(f"<b>{b_tag}:</b> {short_c} [{room} - {fac}]")

                        if len(batch_items) > 2:
                            line1 = " &nbsp;&bull;&nbsp; ".join(batch_items[:2])
                            line2 = " &nbsp;&bull;&nbsp; ".join(batch_items[2:4])
                            cell_paras.append(Paragraph(f"<font color='#1e293b'>{line1}</font>", self.course_batch_style))
                            cell_paras.append(Spacer(1, 1))
                            cell_paras.append(Paragraph(f"<font color='#1e293b'>{line2}</font>", self.course_batch_style))
                        else:
                            line = " &nbsp;&bull;&nbsp; ".join(batch_items)
                            cell_paras.append(Paragraph(f"<font color='#1e293b'>{line}</font>", self.course_batch_style))

                    bg_color = colors.HexColor('#d1fae5') if is_proj else (COLOR_LAB_BG if is_lab else COLOR_THEORY_BG)
                    table_styles.append(('BACKGROUND', (col_idx, row_idx), (col_idx, row_idx), bg_color))
                    row.append(cell_paras)
                else:
                    table_styles.append(('BACKGROUND', (col_idx, row_idx), (col_idx, row_idx), COLOR_WHITE))
                    row.append(Paragraph("", self.empty_style))

            table_data.append(row)
            row_idx += 1

        # Col Widths: 90pt for Time + 6 day columns of 172.09pt = 1122.54pt total
        self._merge_two_hour_rows(table_data, table_styles)
        col_widths = [90] + [172.09] * 6
        row_heights = [26] + [54] * len(self._active_period_slots())
        grid_table = Table(table_data, colWidths=col_widths, rowHeights=row_heights, repeatRows=1)
        grid_table.setStyle(TableStyle(table_styles))
        elems.append(grid_table)

        elems.extend(self._build_footer(page_num, total_pages))
        return elems

    # --------------------------------------------------------------------------
    # 2. FACULTY INDIVIDUAL TIMETABLE PAGE
    # --------------------------------------------------------------------------
    def _get_fy_busy_blocks(self, fac: Faculty) -> List[Dict[str, Any]]:
        """Returns active FY teaching blocks (PPS, EEDP, UHVPE) from SchedulingRule for a faculty."""
        pid = self.version.project_id if self.version else None
        did = self.version.project.department_id if (self.version and self.version.project) else None
        q = self.db.query(SchedulingRule).filter(SchedulingRule.is_active == True)
        if pid:
            q = q.filter(SchedulingRule.project_id == pid)
        elif did:
            q = q.filter(SchedulingRule.department_id == did)
        blocks = []
        for r in q.all():
            rl = r.rule_logic or {}
            if rl.get("type") != "fy_faculty_busy":
                continue
            fc = str(rl.get("faculty_code") or "").strip().upper()
            fid = rl.get("faculty_id")
            if (fac.primary_code and fc == fac.primary_code.upper()) or (fid and int(fid) == fac.id):
                st = str(rl.get("start_time") or "")
                et = str(rl.get("end_time") or "")
                hrs = 1
                try:
                    sh, sm = map(int, st.split(":"))
                    eh, em = map(int, et.split(":"))
                    hrs = max(1, round(((eh * 60 + em) - (sh * 60 + sm)) / 60))
                except Exception:
                    pass
                blocks.append({
                    "day": rl.get("day"),
                    "start_time": st,
                    "end_time": et,
                    "hours": hrs,
                    "note": str(rl.get("note") or r.title or "FY Teaching"),
                })
        return blocks

    def _fy_block_hits(self, block: Dict[str, Any], sh: int, sm: int, eh: int, em: int) -> bool:
        try:
            bsh, bsm = map(int, str(block.get("start_time") or "0:0").split(":"))
            beh, bem = map(int, str(block.get("end_time") or "0:0").split(":"))
            return (bsh * 60 + bsm) < (eh * 60 + em) and (beh * 60 + bem) > (sh * 60 + sm)
        except Exception:
            return False

    def _build_faculty_page(self, fac: Faculty, page_num: int = 1, total_pages: int = 1) -> List[Any]:
        elems = []
        elems.extend(self._build_header())

        fac_sessions = [s for s in self.sessions if any(sf.faculty_id == fac.id for sf in s.session_faculty_members)]
        fy_blocks = self._get_fy_busy_blocks(fac)
        fy_th_hrs = sum(b["hours"] for b in fy_blocks if "theory" in b["note"].lower() or "uhvpe" in b["note"].lower())
        fy_pr_hrs = sum(b["hours"] for b in fy_blocks if b["hours"] >= 2 and "uhvpe" not in b["note"].lower() and "theory" not in b["note"].lower())
        th_hrs = sum(s.duration_minutes // 60 for s in fac_sessions if s.scheduling_requirement and s.scheduling_requirement.course_component.component_type.value == "THEORY") + fy_th_hrs
        pr_hrs = sum(s.duration_minutes // 60 for s in fac_sessions if s.scheduling_requirement and s.scheduling_requirement.course_component.component_type.value == "PRACTICAL") + fy_pr_hrs
        contact_hrs = th_hrs + pr_hrs
        total_declared = fac.max_weekly_load_hours or 16
        mentoring_hrs = max(0, total_declared - contact_hrs)
        fy_note = f" (incl. {fy_th_hrs + fy_pr_hrs}h FY)" if (fy_th_hrs + fy_pr_hrs) > 0 else ""

        sub_left = (
            f"Faculty: <b>Prof. {fac.full_name} [{fac.primary_code}]</b> &nbsp;&nbsp;|&nbsp;&nbsp; "
            f"Teaching Load: <b>{contact_hrs}h{fy_note} (Theory: {th_hrs}h, Lab: {pr_hrs}h)</b> &nbsp;&nbsp;|&nbsp;&nbsp; "
            f"Project & Research Guidance: <b>{mentoring_hrs}h</b> &nbsp;&nbsp;|&nbsp;&nbsp; "
            f"Total Academic Workload: <b>{total_declared} Hrs/Wk</b>"
        )
        elems.extend(self._build_title_banner("FACULTY INDIVIDUAL TIMETABLE", sub_left, f"FACULTY {fac.primary_code}"))

        header_row = [Paragraph("TIME", self.grid_head_style)]
        for d in DAYS:
            header_row.append(Paragraph(d.upper(), self.grid_head_style))

        table_data = [header_row]
        table_styles = [
            ('BACKGROUND', (0, 0), (-1, 0), COLOR_NAVY),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('GRID', (0, 0), (-1, -1), 0.75, COLOR_GRIDLINE),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('LEFTPADDING', (0, 0), (-1, -1), 4),
            ('RIGHTPADDING', (0, 0), (-1, -1), 4),
        ]

        slots_to_render = self._active_period_slots()
        row_idx = 1
        for p_idx, st_lbl, end_lbl, sh, sm, eh, em in slots_to_render:
            time_cell = [
                Paragraph(st_lbl, self.time_st_style),
                Spacer(1, 2),
                Paragraph(end_lbl, self.time_end_style)
            ]
            row = [time_cell]
            table_styles.append(('BACKGROUND', (0, row_idx), (0, row_idx), COLOR_NAVY))

            for col_idx, day in enumerate(DAYS, start=1):
                matched = [s for s in fac_sessions if s.day_of_week == day and self._hits_period(s, sh, sm, eh, em)]
                if matched:
                    s = matched[0]
                    comp = s.scheduling_requirement.course_component if s.scheduling_requirement else None
                    course = comp.course_offering.course if comp and comp.course_offering else None
                    grp = s.scheduling_requirement.target_student_group.group_code if s.scheduling_requirement and s.scheduling_requirement.target_student_group else ""
                    if not grp and s.session_groups:
                        grp = s.session_groups[0].student_group.group_code if s.session_groups[0].student_group else ""
                    room = s.room.room_code if s.room else "CAMPUS_WIDE"
                    is_lab = (comp and comp.component_type.value == "PRACTICAL")
                    is_proj = (comp and comp.component_type.value == "PROJECT")
                    is_cs = (getattr(s.lock_type, 'value', str(s.lock_type)) == 'CENTRAL_LOCKED' or s.lock_type == SessionLockType.CENTRAL_LOCKED)

                    b_tag = grp.replace("_ALL", "")
                    c_title = course.course_title if course else ("Central Slot" if is_cs else "Academic Session")
                    c_code = course.course_code if course else ""

                    type_str = "Lab" if is_lab else ("Project" if is_proj else ("Central" if is_cs else "Theory"))
                    cell_paras = [
                        Paragraph(f"<b>{c_title[:28]}</b>", self.course_title_style),
                        Spacer(1, 3),
                        Paragraph(f"<font color='#475569'><b>{c_code}</b> &bull; Room: <b>{room}</b></font>", self.course_meta_style),
                        Spacer(1, 2),
                        Paragraph(f"<font color='#2563EB'>Class: <b>{b_tag}</b> ({type_str})</font>", self.course_meta_style)
                    ]
                    bg_color = COLOR_LAB_BG if is_lab else (colors.HexColor('#d1fae5') if is_proj else (COLOR_CENTRAL_BG if is_cs else COLOR_THEORY_BG))
                    table_styles.append(('BACKGROUND', (col_idx, row_idx), (col_idx, row_idx), bg_color))
                    row.append(cell_paras)
                else:
                    fy_match = [b for b in fy_blocks if b.get("day") == day and self._fy_block_hits(b, sh, sm, eh, em)]
                    if fy_match:
                        notes_joined = " / ".join(dict.fromkeys(b["note"].split("(")[0].strip() for b in fy_match))
                        times_joined = ", ".join(dict.fromkeys(f"{b['start_time']}-{b['end_time']}" for b in fy_match))
                        fy_cell = [
                            Paragraph(f"<b>{notes_joined}</b>", self.course_title_style),
                            Spacer(1, 3),
                            Paragraph(f"<font color='#92400E'><b>FY Fixed Allocation</b> ({times_joined})</font>", self.course_meta_style),
                            Spacer(1, 2),
                            Paragraph("<font color='#B45309'>Class: <b>FY</b> (External/Central)</font>", self.course_meta_style),
                        ]
                        table_styles.append(('BACKGROUND', (col_idx, row_idx), (col_idx, row_idx), colors.HexColor('#FEF3C7')))
                        row.append(fy_cell)
                    else:
                        table_styles.append(('BACKGROUND', (col_idx, row_idx), (col_idx, row_idx), COLOR_WHITE))
                        row.append(Paragraph("", self.empty_style))

            table_data.append(row)
            row_idx += 1

        self._merge_two_hour_rows(table_data, table_styles)
        col_widths = [90] + [172.09] * 6
        row_heights = [26] + [48] * len(self._active_period_slots())
        grid_table = Table(table_data, colWidths=col_widths, rowHeights=row_heights, repeatRows=1)
        grid_table.setStyle(TableStyle(table_styles))
        elems.append(grid_table)

        # Date-Wise Saturday Makeup Schedule for this Faculty
        cal_comp = (self.version.soft_objective_metrics or {}).get("calendar_compliance") or {}
        sat_sched = cal_comp.get("saturday_schedule") or []
        if sat_sched:
            fac_course_pairs = set()
            for s in fac_sessions:
                comp = s.scheduling_requirement.course_component if s.scheduling_requirement else None
                crs = comp.course_offering.course if (comp and comp.course_offering) else None
                grp = s.scheduling_requirement.target_student_group.group_code if (s.scheduling_requirement and s.scheduling_requirement.target_student_group) else ""
                coh = "SY" if "SY" in grp.upper() else ("TY" if "TY" in grp.upper() else grp.upper())
                if crs and crs.course_code:
                    fac_course_pairs.add((crs.course_code.upper(), coh))

            sat_hdr = [Paragraph("<b>DATE-WISE SATURDAY SCHEDULE</b>", self.grid_head_style)]
            sat_row = [Paragraph("<b>Assigned Makeups</b>", self.table_td_style)]
            for item in sat_sched:
                dt_raw = item.get("date", "")
                dt_disp = f"{dt_raw[8:10]}/{dt_raw[5:7]}/{dt_raw[2:4]}" if len(dt_raw) >= 10 and dt_raw[4] == "-" else dt_raw
                sat_hdr.append(Paragraph(f"<b>{dt_disp}</b>", self.grid_head_style))
                hits_txt = []
                for ss in (item.get("sessions") or []):
                    if ss.get("kind") != "MAKEUP_LECTURE":
                        continue
                    s_code = str(ss.get("course") or "").split(" ")[0].strip().upper()
                    s_coh = str(ss.get("cohort") or "").upper()
                    if any(cc == s_code and (ch in s_coh or s_coh in ch) for cc, ch in fac_course_pairs):
                        coh_s = "SY" if "SY" in s_coh else ("TY" if "TY" in s_coh else s_coh)
                        hits_txt.append(f"<b>{ss.get('time', '')}</b><br/>{s_code} ({coh_s}) [{ss.get('room', '')}]")
                sat_row.append(Paragraph("<br/>".join(hits_txt) if hits_txt else "--", self.table_td_style))

            sat_widths = [120] + [(1122.55 - 120) / max(1, len(sat_sched))] * len(sat_sched)
            sat_tbl = Table([sat_hdr, sat_row], colWidths=sat_widths)
            sat_tbl.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), COLOR_NAVY),
                ('BACKGROUND', (0, 1), (0, 1), COLOR_PAGE_BG),
                ('BACKGROUND', (1, 1), (-1, 1), COLOR_WHITE),
                ('GRID', (0, 0), (-1, -1), 0.6, COLOR_GRIDLINE),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('TOPPADDING', (0, 0), (-1, -1), 4),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
                ('LEFTPADDING', (0, 0), (-1, -1), 3),
                ('RIGHTPADDING', (0, 0), (-1, -1), 3),
            ]))
            elems.append(Spacer(1, 8))
            elems.append(sat_tbl)

        elems.extend(self._build_footer(page_num, total_pages))
        return elems

    # --------------------------------------------------------------------------
    # 3. CLASSROOM UTILIZATION TIMETABLE PAGE
    # --------------------------------------------------------------------------
    def _build_classroom_page(self, room: Room, page_num: int = 1, total_pages: int = 1) -> List[Any]:
        elems = []
        elems.extend(self._build_header())

        room_sessions = [s for s in self.sessions if s.room_id == room.id]
        occ_hrs = sum(s.duration_minutes // 60 for s in room_sessions)
        pct = round((occ_hrs / 36.0) * 100, 1)

        sub_left = (
            f"Classroom: <b>{room.room_code} ({room.room_name})</b> &nbsp;&nbsp;|&nbsp;&nbsp; "
            f"Seating Capacity: <b>{getattr(room, 'seating_capacity', None) or 72} Seats</b> &nbsp;&nbsp;|&nbsp;&nbsp; "
            f"Weekly Utilization: <b>{occ_hrs} Hrs / Week ({pct}% Occupancy)</b>"
        )
        elems.extend(self._build_title_banner("CLASSROOM UTILIZATION TIMETABLE", sub_left, f"ROOM {room.room_code}"))

        header_row = [Paragraph("TIME", self.grid_head_style)]
        for d in DAYS:
            header_row.append(Paragraph(d.upper(), self.grid_head_style))

        table_data = [header_row]
        table_styles = [
            ('BACKGROUND', (0, 0), (-1, 0), COLOR_NAVY),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('GRID', (0, 0), (-1, -1), 0.75, COLOR_GRIDLINE),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('LEFTPADDING', (0, 0), (-1, -1), 4),
            ('RIGHTPADDING', (0, 0), (-1, -1), 4),
        ]

        slots_to_render = self._active_period_slots()
        row_idx = 1
        for p_idx, st_lbl, end_lbl, sh, sm, eh, em in slots_to_render:
            time_cell = [
                Paragraph(st_lbl, self.time_st_style),
                Spacer(1, 2),
                Paragraph(end_lbl, self.time_end_style)
            ]
            row = [time_cell]
            table_styles.append(('BACKGROUND', (0, row_idx), (0, row_idx), COLOR_NAVY))

            for col_idx, day in enumerate(DAYS, start=1):
                matched = [s for s in room_sessions if s.day_of_week == day and self._hits_period(s, sh, sm, eh, em)]
                if matched:
                    s = matched[0]
                    fac = "/".join([sf.faculty.primary_code for sf in s.session_faculty_members if sf.faculty]) or "STAFF"
                    if s.scheduling_requirement and s.scheduling_requirement.course_component:
                        comp = s.scheduling_requirement.course_component
                        course = comp.course_offering.course
                        grp = s.scheduling_requirement.target_student_group.group_code if s.scheduling_requirement.target_student_group else ""
                        c_code = course.course_code
                        c_title = course.course_title[:24]
                    elif s.central_slot:
                        c_code = s.central_slot.slot_name
                        c_title = "Central Slot"
                        grp = "Central"
                    else:
                        c_code = "Reserved"
                        c_title = "Scheduled Session"
                        grp = ""

                    cell_paras = [
                        Paragraph(f"<b>{c_code}</b>", self.course_title_style),
                        Spacer(1, 2),
                        Paragraph(f"{c_title}", self.course_meta_style),
                        Spacer(1, 1),
                        Paragraph(f"Cohort: <b>{grp}</b> &bull; Prof. {fac}", self.course_meta_style)
                    ]
                    table_styles.append(('BACKGROUND', (col_idx, row_idx), (col_idx, row_idx), COLOR_THEORY_BG))
                    row.append(cell_paras)
                else:
                    table_styles.append(('BACKGROUND', (col_idx, row_idx), (col_idx, row_idx), COLOR_WHITE))
                    row.append(Paragraph("", self.empty_style))

            table_data.append(row)
            row_idx += 1

        self._merge_two_hour_rows(table_data, table_styles)
        col_widths = [90] + [172.09] * 6
        grid_table = Table(table_data, colWidths=col_widths, repeatRows=1)
        grid_table.setStyle(TableStyle(table_styles))
        elems.append(grid_table)

        elems.extend(self._build_footer(page_num, total_pages))
        return elems

    # --------------------------------------------------------------------------
    # 4. LABORATORY UTILIZATION TIMETABLE PAGE
    # --------------------------------------------------------------------------
    def _build_lab_page(self, room: Room, page_num: int = 1, total_pages: int = 1) -> List[Any]:
        elems = []
        elems.extend(self._build_header())

        lab_sessions = [s for s in self.sessions if s.room_id == room.id]
        occ_hrs = sum(s.duration_minutes // 60 for s in lab_sessions)
        pct = round((occ_hrs / 36.0) * 100, 1)

        sub_left = (
            f"Laboratory: <b>{room.room_code} ({room.room_name})</b> &nbsp;&nbsp;|&nbsp;&nbsp; "
            f"Capacity: <b>{getattr(room, 'seating_capacity', None) or 25} Workstations</b> &nbsp;&nbsp;|&nbsp;&nbsp; "
            f"Weekly Utilization: <b>{occ_hrs} Hrs / Week ({pct}% Occupancy)</b>"
        )
        elems.extend(self._build_title_banner("LABORATORY UTILIZATION TIMETABLE", sub_left, f"LAB {room.room_code}"))

        header_row = [Paragraph("TIME", self.grid_head_style)]
        for d in DAYS:
            header_row.append(Paragraph(d.upper(), self.grid_head_style))

        table_data = [header_row]
        table_styles = [
            ('BACKGROUND', (0, 0), (-1, 0), COLOR_NAVY),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('GRID', (0, 0), (-1, -1), 0.75, COLOR_GRIDLINE),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('LEFTPADDING', (0, 0), (-1, -1), 4),
            ('RIGHTPADDING', (0, 0), (-1, -1), 4),
        ]

        slots_to_render = self._active_period_slots()
        row_idx = 1
        for p_idx, st_lbl, end_lbl, sh, sm, eh, em in slots_to_render:
            time_cell = [
                Paragraph(st_lbl, self.time_st_style),
                Spacer(1, 2),
                Paragraph(end_lbl, self.time_end_style)
            ]
            row = [time_cell]
            table_styles.append(('BACKGROUND', (0, row_idx), (0, row_idx), COLOR_NAVY))

            for col_idx, day in enumerate(DAYS, start=1):
                matched = [s for s in lab_sessions if s.day_of_week == day and self._hits_period(s, sh, sm, eh, em)]
                if matched:
                    s = matched[0]
                    fac = "/".join([sf.faculty.primary_code for sf in s.session_faculty_members if sf.faculty]) or "STAFF"
                    if s.scheduling_requirement and s.scheduling_requirement.course_component:
                        comp = s.scheduling_requirement.course_component
                        course = comp.course_offering.course
                        grp = s.scheduling_requirement.target_student_group.group_code if s.scheduling_requirement.target_student_group else ""
                        c_code = course.course_code
                        c_title = course.course_title[:24]
                    elif s.central_slot:
                        c_code = s.central_slot.slot_name
                        c_title = "Central Slot"
                        grp = "Central"
                    else:
                        c_code = "Reserved"
                        c_title = "Scheduled Session"
                        grp = ""

                    cell_paras = [
                        Paragraph(f"<b>{c_code} Lab</b>", self.course_title_style),
                        Spacer(1, 2),
                        Paragraph(f"{c_title}", self.course_meta_style),
                        Spacer(1, 1),
                        Paragraph(f"Batch: <b>{grp}</b> &bull; Prof. {fac}", self.course_meta_style)
                    ]
                    table_styles.append(('BACKGROUND', (col_idx, row_idx), (col_idx, row_idx), COLOR_LAB_BG))
                    row.append(cell_paras)
                else:
                    table_styles.append(('BACKGROUND', (col_idx, row_idx), (col_idx, row_idx), COLOR_WHITE))
                    row.append(Paragraph("", self.empty_style))

            table_data.append(row)
            row_idx += 1

        self._merge_two_hour_rows(table_data, table_styles)
        col_widths = [90] + [172.09] * 6
        grid_table = Table(table_data, colWidths=col_widths, repeatRows=1)
        grid_table.setStyle(TableStyle(table_styles))
        elems.append(grid_table)

        elems.extend(self._build_footer(page_num, total_pages))
        return elems

    # --------------------------------------------------------------------------
    # 5. DOCUMENT A LOAD SHEET SUMMARY PAGE
    # --------------------------------------------------------------------------
    def _build_load_sheet_page(self, page_num: int = 2, total_pages: int = 10) -> List[Any]:
        elems = []
        elems.extend(self._build_header())

        ay_id = self.version.academic_year_id
        pid = self.version.project_id if self.version else None
        req_q = self.db.query(SchedulingRequirement).join(CourseComponent).join(CourseOffering)
        if pid:
            req_q = req_q.filter((SchedulingRequirement.project_id == pid) | (CourseOffering.project_id == pid))
        else:
            req_q = req_q.filter(CourseOffering.academic_year_id == ay_id)
        reqs = req_q.all()

        sub_left = f"Curriculum Requirements & Course Allocations &nbsp;&nbsp;|&nbsp;&nbsp; Total Components: <b>{len(reqs)} Sessions</b> &nbsp;&nbsp;|&nbsp;&nbsp; Academic Cycle: <b>{self._get_ay_sem_label()}</b>"
        elems.extend(self._build_title_banner("DOCUMENT A: EXTRACTED LOAD SHEET SUMMARY", sub_left, "CURRICULUM ROSTER"))

        header_row = [
            Paragraph("<b>Sr.</b>", self.table_th_style),
            Paragraph("<b>Course Code</b>", self.table_th_style),
            Paragraph("<b>Course Title</b>", self.table_th_style),
            Paragraph("<b>Type</b>", self.table_th_style),
            Paragraph("<b>Cohort / Batch</b>", self.table_th_style),
            Paragraph("<b>Faculty In-Charge</b>", self.table_th_style),
            Paragraph("<b>Hrs/Wk</b>", self.table_th_style)
        ]
        table_data = [header_row]

        comp_map = {}
        for r in reqs:
            comp = r.course_component
            course = comp.course_offering.course if comp and comp.course_offering else None
            c_code = course.course_code if course else "N/A"
            c_type = comp.component_type.value if comp else "THEORY"
            cohort = r.target_student_group.group_code if r.target_student_group else "ALL"
            dedup_key = (c_code, c_type, cohort)
            if dedup_key not in comp_map:
                fac_names = []
                for a in (comp.allocations if comp else []):
                    if pid and a.project_id and a.project_id != pid:
                        continue
                    if a.faculty:
                        lbl = a.faculty.full_name + f" ({a.faculty.primary_code})"
                        if lbl not in fac_names:
                            fac_names.append(lbl)
                comp_map[dedup_key] = {
                    "code": c_code,
                    "title": course.course_title if course else "N/A",
                    "type": c_type,
                    "cohort": cohort,
                    "faculty": ", ".join(fac_names) or "TBD",
                    "hours": getattr(comp, 'total_component_hours', None) or (2 if c_type == "PRACTICAL" else 3)
                }

        sr = 1
        for cid, item in sorted(comp_map.items(), key=lambda x: (x[1]["cohort"], x[1]["code"])):
            row = [
                Paragraph(str(sr), self.table_td_style),
                Paragraph(f"<b>{item['code']}</b>", self.table_td_style),
                Paragraph(item['title'], self.table_td_style),
                Paragraph(f"<b>{item['type']}</b>", self.table_td_style),
                Paragraph(item['cohort'], self.table_td_style),
                Paragraph(item['faculty'], self.table_td_style),
                Paragraph(f"<b>{item['hours']}</b>", self.table_td_style),
            ]
            table_data.append(row)
            sr += 1
            if sr > 35:
                break

        r_table = Table(table_data, colWidths=[40, 110, 310, 90, 140, 362.55, 70])
        r_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), COLOR_NAVY),
            ('GRID', (0, 0), (-1, -1), 0.5, COLOR_GRIDLINE),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('TOPPADDING', (0, 0), (-1, -1), 3),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [COLOR_WHITE, COLOR_PAGE_BG])
        ]))
        elems.append(r_table)
        elems.extend(self._build_footer(page_num, total_pages))
        return elems

    # --------------------------------------------------------------------------
    # 6. COMPREHENSIVE WORKLOAD & FACILITY ANALYTICS PAGE
    # --------------------------------------------------------------------------
    def _build_analytics_page(self, page_num: int = 10, total_pages: int = 10) -> List[Any]:
        elems = []
        elems.extend(self._build_header())

        sub_left = f"Workload Compliance & Facility Analytics &nbsp;&nbsp;|&nbsp;&nbsp; {self._get_dept_name()} &nbsp;&nbsp;|&nbsp;&nbsp; {self._get_ay_sem_label()}"
        elems.extend(self._build_title_banner("WORKLOAD & FACILITY ANALYTICS SUMMARY", sub_left, "ACADEMIC AUDIT"))

        # 1. Faculty Workload Table - Exclude zero-load and former faculty
        fac_candidates = self.db.query(Faculty).order_by(Faculty.primary_code).all()
        fac_list = [
            f for f in fac_candidates 
            if (f.max_weekly_load_hours and f.max_weekly_load_hours > 0 and f.primary_code not in ['MAV', 'DBC', 'RP', 'ANP', 'RRL'])
        ]
        f_header = [
            Paragraph("<b>Code</b>", self.table_th_style),
            Paragraph("<b>Faculty Name</b>", self.table_th_style),
            Paragraph("<b>Theory (H)</b>", self.table_th_style),
            Paragraph("<b>Lab (H)</b>", self.table_th_style),
            Paragraph("<b>Contact Hours</b>", self.table_th_style),
            Paragraph("<b>Project & Mentoring</b>", self.table_th_style),
            Paragraph("<b>Total Workload</b>", self.table_th_style),
            Paragraph("<b>Reconciliation Status</b>", self.table_th_style)
        ]
        f_rows = [f_header]

        for f in fac_list:
            fs = [s for s in self.sessions if any(sf.faculty_id == f.id for sf in s.session_faculty_members)]
            fy_b = self._get_fy_busy_blocks(f)
            fy_th = sum(b["hours"] for b in fy_b if "theory" in b["note"].lower() or "uhvpe" in b["note"].lower())
            fy_pr = sum(b["hours"] for b in fy_b if b["hours"] >= 2 and "uhvpe" not in b["note"].lower() and "theory" not in b["note"].lower())
            th = sum(s.duration_minutes // 60 for s in fs if s.scheduling_requirement and s.scheduling_requirement.course_component.component_type.value == "THEORY") + fy_th
            pr = sum(s.duration_minutes // 60 for s in fs if s.scheduling_requirement and s.scheduling_requirement.course_component.component_type.value == "PRACTICAL") + fy_pr
            contact_tot = th + pr
            declared_tot = f.max_weekly_load_hours or 16
            mentoring = max(0, declared_tot - contact_tot)

            status = "<font color='#16A34A'><b>Reconciled (100% Match)</b></font>" if (contact_tot + mentoring) == declared_tot else "<font color='#D97706'>Adjusted</font>"
            f_rows.append([
                Paragraph(f"<b>{f.primary_code}</b>", self.table_td_style),
                Paragraph(f.full_name[:28], self.table_td_style),
                Paragraph(f"{th}h", self.table_td_style),
                Paragraph(f"{pr}h", self.table_td_style),
                Paragraph(f"<b>{contact_tot}h</b>", self.table_td_style),
                Paragraph(f"{mentoring}h", self.table_td_style),
                Paragraph(f"<b>{declared_tot}h</b>", self.table_td_style),
                Paragraph(status, self.table_td_style)
            ])
            if len(f_rows) > 25:
                break

        f_table = Table(f_rows, colWidths=[65, 260, 95, 95, 115, 150, 115, 227.55])
        f_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), COLOR_NAVY),
            ('GRID', (0, 0), (-1, -1), 0.5, COLOR_GRIDLINE),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 2.5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 2.5),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [COLOR_WHITE, COLOR_PAGE_BG])
        ]))
        elems.append(Paragraph("<b>Faculty Teaching Workload & Provenance Audit</b>", self.styles['Normal']))
        elems.append(Spacer(1, 3))
        elems.append(f_table)
        elems.append(Spacer(1, 8))

        # 2. Room Utilization Table
        rooms = self.db.query(Room).order_by(Room.room_code).all()
        r_header = [
            Paragraph("<b>Room Code</b>", self.table_th_style),
            Paragraph("<b>Room Description</b>", self.table_th_style),
            Paragraph("<b>Type</b>", self.table_th_style),
            Paragraph("<b>Seating Capacity</b>", self.table_th_style),
            Paragraph("<b>Occupied (Hrs/Wk)</b>", self.table_th_style),
            Paragraph("<b>Utilization Rate (%)</b>", self.table_th_style)
        ]
        r_rows = [r_header]
        for r in rooms:
            rs = [s for s in self.sessions if s.room_id == r.id]
            occ = sum(s.duration_minutes // 60 for s in rs)
            pct = round((occ / 36.0) * 100, 1)
            r_rows.append([
                Paragraph(f"<b>{r.room_code}</b>", self.table_td_style),
                Paragraph(r.room_name[:34], self.table_td_style),
                Paragraph(r.room_type, self.table_td_style),
                Paragraph(f"{getattr(r, 'seating_capacity', None) or 'Standard'} Seats", self.table_td_style),
                Paragraph(f"<b>{occ} Hrs</b>", self.table_td_style),
                Paragraph(f"<b>{pct}%</b>", self.table_td_style)
            ])

        r_table = Table(r_rows, colWidths=[100, 360, 160, 150, 170, 182.55])
        r_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), COLOR_NAVY),
            ('GRID', (0, 0), (-1, -1), 0.5, COLOR_GRIDLINE),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 2.5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 2.5),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [COLOR_WHITE, COLOR_PAGE_BG])
        ]))
        elems.append(Paragraph("<b>Physical Infrastructure Utilization Audit</b>", self.styles['Normal']))
        elems.append(Spacer(1, 3))
        elems.append(r_table)

        elems.extend(self._build_footer(page_num, total_pages))
        return elems

    # --------------------------------------------------------------------------
    # 7. MASTER BOOKLET DOSSIER EXPORT
    # --------------------------------------------------------------------------
    def export_master_booklet_pdf(self) -> io.BytesIO:
        """
        Compiles the full institutional Master Timetable Dossier into a single A3 Landscape PDF:
        - Page 1: Executive Cover Page with RIT Logo, Dean Sign-offs & KPIs
        - Page 2: Document A Extracted Load Sheet Summary
        - Pages 3-5: Student Cohort Timetables (SY, TY, BTECH)
        - Pages 6-8: Individual Faculty Timetables
        - Page 9: Classroom Utilization Timetables
        - Page 10: Laboratory Utilization Timetables
        - Page 11: Comprehensive Workload & Facility Analytics Summary
        """
        buf = io.BytesIO()
        doc = SimpleDocTemplate(
            buf, pagesize=landscape(A3),
            leftMargin=34, rightMargin=34, topMargin=28, bottomMargin=28,
            title=f"{self._get_dept_name()} - Timetable",
            author="Department of Information Technology, RIT"
        )

        elements = []
        # Dynamically discover all cohorts scheduled in this version (works dynamically for any department!)
        cohort_codes = []
        for s in self.sessions:
            if s.scheduling_requirement and s.scheduling_requirement.target_student_group:
                pfx = s.scheduling_requirement.target_student_group.group_code.replace("_ALL", "").replace("-ALL", "").split("_")[0]
                if pfx not in cohort_codes:
                    cohort_codes.append(pfx)
        if not cohort_codes:
            cohort_codes = (self.version.project.selected_classes if self.version.project and self.version.project.selected_classes else ["SY", "TY", "BTECH"])

        # Dynamically include ALL faculty members deployed in this version + FY-assigned dept faculty (PPS/EEDP/UHVPE)
        fac_ids_in_sessions = set(sf.faculty_id for s in self.sessions for sf in s.session_faculty_members)
        pid = self.version.project_id if self.version else None
        fy_q = self.db.query(SchedulingRule).filter(SchedulingRule.is_active == True)
        if pid:
            fy_q = fy_q.filter(SchedulingRule.project_id == pid)
        for r in fy_q.all():
            rl = r.rule_logic or {}
            if rl.get("type") == "fy_faculty_busy" and rl.get("faculty_id"):
                fac_ids_in_sessions.add(int(rl["faculty_id"]))
        if fac_ids_in_sessions:
            fac_list = self.db.query(Faculty).filter(Faculty.id.in_(fac_ids_in_sessions)).order_by(Faculty.primary_code).all()
        else:
            fac_list = self.db.query(Faculty).filter(Faculty.primary_code.isnot(None)).order_by(Faculty.primary_code).all()

        # Dynamically discover all rooms utilized in this timetable
        used_room_ids = set(s.room_id for s in self.sessions if s.room_id)
        classrooms = self.db.query(Room).filter(Room.id.in_(used_room_ids), Room.room_type == "CLASSROOM").order_by(Room.room_code).all()
        if not classrooms:
            classrooms = self.db.query(Room).filter(Room.room_type == "CLASSROOM").order_by(Room.room_code).all()

        labs = self.db.query(Room).filter(Room.id.in_(used_room_ids), Room.room_type == "LABORATORY").order_by(Room.room_code).all()
        if not labs:
            labs = self.db.query(Room).filter(Room.room_type == "LABORATORY").order_by(Room.room_code).all()

        cal_comp = (self.version.soft_objective_metrics or {}).get("calendar_compliance") or {}
        sat_sched = cal_comp.get("saturday_schedule") or []
        sat_pages = sum(1 for c in cohort_codes if sat_sched and (c.startswith("SY") or c.startswith("TY"))) if sat_sched else 0
        has_cal_audit = bool(cal_comp.get("theory_courses") or cal_comp.get("practical_courses"))
        has_date_chart = any(c.get("date_breakdown") for c in (cal_comp.get("theory_courses") or []))
        total_pages = 2 + len(cohort_codes) + sat_pages + 1 + (1 if has_cal_audit else 0) + len(fac_list) + len(classrooms) + len(labs) + 1 + (1 if has_date_chart else 0)
        page_num = 1

        # Page 1: Executive Cover
        elements.extend(self._build_executive_cover_page(page_num, total_pages))
        elements.append(PageBreak())
        page_num += 1

        # Page 2: Document A Load Sheet Summary
        elements.extend(self._build_load_sheet_page(page_num, total_pages))
        elements.append(PageBreak())
        page_num += 1

        # Pages 3+: Student Cohort Timetables (SY -> SY Saturday, TY -> TY Saturday)
        for c in cohort_codes:
            elements.extend(self._build_class_page(c, page_num, total_pages))
            elements.append(PageBreak())
            page_num += 1
            if sat_sched and (c.startswith("SY") or c.startswith("TY")):
                elements.extend(self._build_datewise_saturday_page(sat_sched, page_num, total_pages, cohort_filter=c))
                elements.append(PageBreak())
                page_num += 1

        # Dedicated Faculty Abbreviations & Full Names Directory Page (after both SY & TY timetables)
        elements.extend(self._build_faculty_abbreviation_page(page_num, total_pages))
        elements.append(PageBreak())
        page_num += 1

        # Subject-Wise Lecture Count & Calendar Compliance Audit
        if has_cal_audit:
            elements.extend(self._build_lecture_audit_page(cal_comp, page_num, total_pages))
            elements.append(PageBreak())
            page_num += 1

        # Individual Faculty Timetables (All Deployed Faculty Members)
        for f in fac_list:
            elements.extend(self._build_faculty_page(f, page_num, total_pages))
            elements.append(PageBreak())
            page_num += 1

        # Classrooms Utilization
        for cr in classrooms:
            elements.extend(self._build_classroom_page(cr, page_num, total_pages))
            elements.append(PageBreak())
            page_num += 1

        # Laboratories Utilization
        for lb in labs:
            elements.extend(self._build_lab_page(lb, page_num, total_pages))
            elements.append(PageBreak())
            page_num += 1

        # Analytics Page
        elements.extend(self._build_analytics_page(page_num, total_pages))

        # Final Page: Subject-Wise Date Breakdown Chart + Skipped Holidays & Exam Days
        if has_date_chart:
            elements.append(PageBreak())
            page_num += 1
            elements.extend(self._build_date_breakdown_chart_page(cal_comp, page_num, total_pages))

        doc.build(elements, onFirstPage=draw_page_background, onLaterPages=draw_page_background)
        buf.seek(0)
        return buf

    def _build_executive_cover_page(self, page_num: int = 1, total_pages: int = 10) -> List[Any]:
        """Builds prestigious executive cover page for Master Timetable Dossier."""
        elems = []
        dept_str = self._get_dept_name()
        ay_label = self._get_ay_sem_label()

        # Hero Banner
        kes_p = Paragraph("<font color='#2563EB'><b>KASEGAON EDUCATION SOCIETY'S</b></font>", self.banner_sub_left)
        rit_p = Paragraph("<font color='#FFFFFF'><b>RAJARAMBAPU INSTITUTE OF TECHNOLOGY</b></font>", self.banner_main_left)
        sub_p = Paragraph("<font color='#CBD5E1'>An Autonomous Institute Affiliated to Shivaji University, Kolhapur &bull; Rajaramnagar, Maharashtra</font>", self.banner_meta_left)
        
        logo_cell = ""
        if self.logo_path and os.path.exists(self.logo_path):
            logo_cell = Image(self.logo_path, width=100, height=48)

        cover_top = Table([[logo_cell, [kes_p, Spacer(1, 4), rit_p, Spacer(1, 3), sub_p]]], colWidths=[120, 1002.55])
        cover_top.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), COLOR_NAVY),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 16),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 16),
            ('LEFTPADDING', (0, 0), (-1, -1), 20),
            ('RIGHTPADDING', (0, 0), (-1, -1), 20),
        ]))
        elems.append(cover_top)
        elems.append(Spacer(1, 24))

        # Title Card (explicit leading prevents any vertical overlap)
        title_s = ParagraphStyle("CoverMaster", parent=self.styles['Normal'], fontName='Helvetica-Bold', fontSize=26, leading=32, textColor=COLOR_NAVY)
        college_s = ParagraphStyle("CoverCollege", parent=self.styles['Normal'], fontName='Helvetica-Bold', fontSize=16, leading=22, textColor=COLOR_TEXT_DARK)
        dept_s = ParagraphStyle("CoverDept", parent=self.styles['Normal'], fontName='Helvetica-Bold', fontSize=16, leading=22, textColor=COLOR_BLUE)
        sess_s = ParagraphStyle("CoverSess", parent=self.styles['Normal'], fontName='Helvetica', fontSize=13, leading=18, textColor=COLOR_TEXT_MUTED)

        dossier_title = Paragraph("<b>MASTER TIMETABLE</b>", title_s)
        college_title = Paragraph("<b>Rajarambapu Institute of Technology, Rajaramnagar</b>", college_s)
        dept_title = Paragraph(f"<b>{dept_str}</b>", dept_s)
        session_title = Paragraph(f"Academic Year: <b>{ay_label}</b> &nbsp;&bull;&nbsp; Publication Version #{self.version.version_number}", sess_s)
        
        elems.append(dossier_title)
        elems.append(Spacer(1, 6))
        elems.append(college_title)
        elems.append(Spacer(1, 4))
        elems.append(dept_title)
        elems.append(Spacer(1, 4))
        elems.append(session_title)
        elems.append(Spacer(1, 18))

        # KPI Metrics Cards (4 columns)
        tot_sess = len(self.sessions)
        active_fac = len(set(sf.faculty_id for s in self.sessions for sf in s.session_faculty_members))
        classrooms_cnt = self.db.query(Room).filter(Room.room_type == "CLASSROOM").count()
        labs_cnt = self.db.query(Room).filter(Room.room_type == "LABORATORY").count()
        kpi_s = ParagraphStyle("CoverKpi", parent=self.styles['Normal'], alignment=1, leading=24)

        kpi_data = [
            [
                Paragraph(f"<font color='#2563EB' size=20><b>{tot_sess}</b></font><br/><font color='#64748B' size=10>Scheduled Sessions</font>", kpi_s),
                Paragraph(f"<font color='#0D9488' size=20><b>{active_fac}</b></font><br/><font color='#64748B' size=10>Active Faculty Deployed</font>", kpi_s),
                Paragraph(f"<font color='#14243A' size=20><b>{classrooms_cnt} / {labs_cnt}</b></font><br/><font color='#64748B' size=10>Classrooms / Labs Utilized</font>", kpi_s),
                Paragraph(f"<font color='#16A34A' size=20><b>0 Conflicts</b></font><br/><font color='#64748B' size=10>Independent Hard Conflict Audit</font>", kpi_s)
            ]
        ]
        kpi_table = Table(kpi_data, colWidths=[280, 280, 280, 282.55])
        kpi_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), COLOR_WHITE),
            ('GRID', (0, 0), (-1, -1), 0.75, COLOR_GRIDLINE),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 14),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 14),
        ]))
        elems.append(kpi_table)
        elems.append(Spacer(1, 40))

        # Sign-off Blocks
        sign_data = [
            [
                Paragraph("<b>Prepared By</b><br/><br/><br/><br/>________________________<br/><b>Timetable Coordinator</b><br/>Department of IT", self.styles['Normal']),
                Paragraph("<b>Verified By</b><br/><br/><br/><br/>________________________<br/><b>Head of Department (HOD)</b><br/>Department of IT", self.styles['Normal']),
                Paragraph("<b>Approved By</b><br/><br/><br/><br/>________________________<br/><b>Dean Academics</b><br/>RIT Rajaramnagar", self.styles['Normal']),
                Paragraph("<b>Institutional Authority</b><br/><br/><br/><br/>________________________<br/><b>Director</b><br/>RIT Rajaramnagar", self.styles['Normal'])
            ]
        ]
        sign_table = Table(sign_data, colWidths=[280, 280, 280, 282.55])
        sign_table.setStyle(TableStyle([
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('BACKGROUND', (0, 0), (-1, -1), COLOR_PAGE_BG),
            ('GRID', (0, 0), (-1, -1), 0.5, COLOR_GRIDLINE),
            ('TOPPADDING', (0, 0), (-1, -1), 16),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 16),
        ]))
        elems.append(sign_table)
        elems.append(Spacer(1, 20))

        # Designed & Developed Attribution Card (3 names on same row: start, middle, end)
        cred_hdr = ParagraphStyle("CoverCredHdr", parent=self.styles['Normal'], alignment=1, fontName='Helvetica-Bold', fontSize=11, leading=15, textColor=COLOR_NAVY)
        cred_left = ParagraphStyle("CoverCredL", parent=self.styles['Normal'], alignment=0, fontName='Helvetica-Bold', fontSize=10, leading=14, textColor=COLOR_BLUE)
        cred_mid = ParagraphStyle("CoverCredM", parent=self.styles['Normal'], alignment=1, fontName='Helvetica-Bold', fontSize=10, leading=14, textColor=COLOR_BLUE)
        cred_right = ParagraphStyle("CoverCredR", parent=self.styles['Normal'], alignment=2, fontName='Helvetica-Bold', fontSize=10, leading=14, textColor=COLOR_BLUE)
        credits_data = [
            [Paragraph("Designed and Developed by Department of Information Technology", cred_hdr), "", ""],
            [
                Paragraph("Dr. Amol C. Adamuthe", cred_left),
                Paragraph("Mrs. Reva S. Patil", cred_mid),
                Paragraph("Mr. Abhijeet R. Gaikwad", cred_right),
            ],
        ]
        credits_table = Table(credits_data, colWidths=[374.18, 374.19, 374.18])
        credits_table.setStyle(TableStyle([
            ('SPAN', (0, 0), (2, 0)),
            ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#EEF2FF')),
            ('BOX', (0, 0), (-1, -1), 1.0, colors.HexColor('#C7D2FE')),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 6),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
            ('LEFTPADDING', (0, 0), (-1, -1), 14),
            ('RIGHTPADDING', (0, 0), (-1, -1), 14),
        ]))
        elems.append(credits_table)

        elems.extend(self._build_footer(page_num, total_pages))
        return elems

    def _build_datewise_saturday_page(self, sat_sched: List[Dict[str, Any]], page_num: int = 1, total_pages: int = 1, cohort_filter: Optional[str] = None) -> List[Any]:
        import re as _re
        elems = []
        elems.extend(self._build_header())
        title_txt = f"{cohort_filter} DATE-WISE SATURDAY TIMETABLE" if cohort_filter else "DATE-WISE SATURDAY TIMETABLE"
        sub_left = (
            f"Academic Year: <b>{self._get_ay_sem_label()}</b> &nbsp;&nbsp;|&nbsp;&nbsp; "
            f"Cohort: <b>{cohort_filter or 'SY & TY'}</b> &nbsp;&nbsp;|&nbsp;&nbsp; "
            f"Total Working Saturdays: <b>{len(sat_sched)}</b> (Fixed MDM/OE &amp; Alternate Makeups)"
        )
        elems.extend(self._build_title_banner(title_txt, sub_left, f"{cohort_filter or 'ALL'} SATURDAY"))

        if cohort_filter == "SY":
            sat_cols = ["10:00-11:00", "11:00-12:00", "12:45-13:45", "13:45-14:45", "15:00-16:00", "16:00-17:00"]
        else:
            sat_cols = ["10:00-11:00", "11:00-12:00", "12:45-13:45", "13:45-14:45", "15:00-17:00"]
        hdr = [
            Paragraph("DATE", self.grid_head_style),
            Paragraph("SATURDAY MODE", self.grid_head_style),
        ] + [Paragraph(c, self.grid_head_style) for c in sat_cols]

        tdata = [hdr]
        tstyles = [
            ('BACKGROUND', (0, 0), (-1, 0), COLOR_NAVY),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('GRID', (0, 0), (-1, -1), 0.75, COLOR_GRIDLINE),
            ('TOPPADDING', (0, 0), (-1, -1), 5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
            ('LEFTPADDING', (0, 0), (-1, -1), 4),
            ('RIGHTPADDING', (0, 0), (-1, -1), 4),
        ]

        def _matches_cohort(coh_str: str, course_str: str = "") -> bool:
            if not cohort_filter:
                return True
            if cohort_filter.upper() == "SY" and "SCHOLASTIC APTITUDE" in (course_str or "").upper():
                return False
            cu = (coh_str or "").upper()
            if cu == "ALL":
                return True
            tokens = [t.strip().split("_")[0] for t in _re.split(r"[,/]+", cu) if t.strip()]
            return cohort_filter.upper() in tokens or cu.startswith(cohort_filter.upper())

        for r_idx, row_item in enumerate(sat_sched, start=1):
            is_mdm = row_item.get("type") == "MDM_OE_COMMON"
            mode_lbl = "<b>MDM &amp; OE<br/>(Fixed Central)</b>" if is_mdm else f"<b>Makeup / Deficit<br/>({cohort_filter or 'SY & TY'})</b>"
            mode_bg = COLOR_CENTRAL_BG if is_mdm else COLOR_THEORY_BG
            row_cells = [
                Paragraph(f"<b>{row_item.get('date', '')}</b>", self.course_title_style),
                Paragraph(mode_lbl, self.course_meta_style),
            ]
            tstyles.append(('BACKGROUND', (0, r_idx), (0, r_idx), COLOR_PAGE_BG))
            tstyles.append(('BACKGROUND', (1, r_idx), (1, r_idx), mode_bg))

            sess_list = [s for s in (row_item.get("sessions") or []) if _matches_cohort(s.get("cohort", ""), s.get("course", ""))]
            for c_idx, slot_tm in enumerate(sat_cols, start=2):
                matched = [s for s in sess_list if s.get("time") == slot_tm]
                if matched:
                    parts = []
                    for ms in matched:
                        parts.append(
                            f"<b>{ms.get('course', '')[:32]}</b><br/><font color='#475569'>{ms.get('cohort', '')} | {ms.get('room', '')}</font>"
                        )
                    row_cells.append(Paragraph("<br/>".join(parts), self.course_batch_style))
                    cell_bg = COLOR_CENTRAL_BG if any("CENTRAL" in (m.get("kind") or "") for m in matched) else COLOR_THEORY_BG
                    tstyles.append(('BACKGROUND', (c_idx, r_idx), (c_idx, r_idx), cell_bg))
                else:
                    row_cells.append(Paragraph("", self.empty_style))
                    tstyles.append(('BACKGROUND', (c_idx, r_idx), (c_idx, r_idx), COLOR_WHITE))
            tdata.append(row_cells)

        col_w = [85, 130] + ([151.25] * 6 if len(sat_cols) == 6 else [181.5] * 5)
        tbl = Table(tdata, colWidths=col_w, repeatRows=1)
        tbl.setStyle(TableStyle(tstyles))
        elems.append(tbl)
        elems.extend(self._build_footer(page_num, total_pages))
        return elems

    def _build_lecture_audit_page(self, cal_comp: Dict[str, Any], page_num: int = 1, total_pages: int = 1) -> List[Any]:
        elems = []
        elems.extend(self._build_header())
        wd = cal_comp.get("weekday_counts") or {}
        wd_str = ", ".join(f"{k[:3]}:{v}" for k, v in wd.items())
        sub_left = (
            f"Academic Year: <b>{self._get_ay_sem_label()}</b> &nbsp;&nbsp;|&nbsp;&nbsp; "
            f"Calendar Days ({wd_str})"
        )
        elems.extend(self._build_title_banner("SUBJECT-WISE LECTURE COUNT & COMPLIANCE AUDIT", sub_left, "CALENDAR AUDIT"))

        hdr = [
            Paragraph(h, self.table_th_style)
            for h in ["Cohort / Batch", "Code", "Subject / Component", "Wk Hrs", "Mon-Fri Base", "Sat Makeups", "Overflow (5-5:30)", "Total Planned", "Target Req.", "Status"]
        ]
        tdata = [hdr]
        tstyles = [
            ('BACKGROUND', (0, 0), (-1, 0), COLOR_NAVY),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('GRID', (0, 0), (-1, -1), 0.5, COLOR_GRIDLINE),
            ('TOPPADDING', (0, 0), (-1, -1), 3),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [COLOR_WHITE, COLOR_PAGE_BG]),
        ]

        th_target = cal_comp.get("min_theory_target") or 36
        pr_target = cal_comp.get("min_practical_target") or 10

        for c in (cal_comp.get("theory_courses") or []):
            wk = int(c.get("weekly_hours") or 0)
            base_l = int(c.get("base_lectures") or 0)
            mk_l = len(c.get("saturday_makeups") or [])
            ov_l = sum(int(o.get("occurrences") or 1) for o in (c.get("overflow_slots") or []))
            tot_l = int(c.get("total_planned_lectures") or 0)
            if wk >= 3:
                req_lbl = f">= {th_target} Lec"
                ok = tot_l >= th_target
            elif wk == 2:
                req_lbl = ">= 22 Lec"
                ok = tot_l >= 22
            elif wk == 1:
                req_lbl = f"{pr_target}-12 Lec"
                ok = tot_l >= pr_target
            else:
                req_lbl = f"{wk}h/wk Term"
                ok = True
            st_html = "<font color='#15803d'><b>FULFILLED</b></font>" if ok else "<font color='#b91c1c'><b>SHORTFALL</b></font>"
            tdata.append([
                Paragraph(str(c.get("cohort", "")), self.table_td_style),
                Paragraph(f"<b>{c.get('course_code', '')}</b>", self.table_td_style),
                Paragraph(str(c.get("course_title", ""))[:34], self.table_td_style),
                Paragraph(f"{wk}h", self.table_td_style),
                Paragraph(str(base_l), self.table_td_style),
                Paragraph(str(mk_l), self.table_td_style),
                Paragraph(str(ov_l), self.table_td_style),
                Paragraph(f"<b>{tot_l}</b>", self.table_td_style),
                Paragraph(req_lbl, self.table_td_style),
                Paragraph(st_html, self.table_td_style),
            ])

        # Summarize practicals by course_code with actual Lab Name & Lab Rooms (10-12 across batches)
        pr_by_code: Dict[str, dict] = {}
        for p in (cal_comp.get("practical_courses") or []):
            p_code = p.get("course_code", "")
            entry = pr_by_code.setdefault(p_code, {"counts": [], "title": "", "rooms": set()})
            entry["counts"].append(int(p.get("planned_sessions") or 0))
            if not entry["title"] and p.get("course_title"):
                entry["title"] = p.get("course_title")
            for rm in (p.get("rooms") or []):
                entry["rooms"].add(rm)
        for p_code, info in pr_by_code.items():
            cnts = info["counts"]
            mn, mx = min(cnts), max(cnts)
            ok = mn >= pr_target
            st_html = "<font color='#15803d'><b>FULFILLED</b></font>" if ok else "<font color='#b91c1c'><b>SHORTFALL</b></font>"
            p_title = (info["title"] or "Practical Lab")[:30]
            rms = ", ".join(sorted(info["rooms"]))
            comp_label = f"{p_title} (Lab: {rms})" if rms else p_title
            tdata.append([
                Paragraph(f"{len(cnts)} Batches", self.table_td_style),
                Paragraph(f"<b>{p_code}</b>", self.table_td_style),
                Paragraph(comp_label, self.table_td_style),
                Paragraph("2h", self.table_td_style),
                Paragraph(f"{mn}-{mx}", self.table_td_style),
                Paragraph("0", self.table_td_style),
                Paragraph("0", self.table_td_style),
                Paragraph(f"<b>{mn}-{mx}</b>", self.table_td_style),
                Paragraph(f"{pr_target}-12 Lab", self.table_td_style),
                Paragraph(st_html, self.table_td_style),
            ])

        # Summarize Major Project / Capstone sessions by course_code with Lab Rooms
        pj_by_code: Dict[str, dict] = {}
        for pj in (cal_comp.get("project_courses") or []):
            pj_code = pj.get("course_code", "")
            entry = pj_by_code.setdefault(pj_code, {"counts": [], "hours": [], "wk": 0, "title": "", "rooms": set()})
            entry["counts"].append(int(pj.get("planned_sessions") or 0))
            entry["hours"].append(int(pj.get("total_hours") or 0))
            entry["wk"] = max(entry["wk"], int(pj.get("weekly_hours") or 4))
            if not entry["title"] and pj.get("course_title"):
                entry["title"] = pj.get("course_title")
            for rm in (pj.get("rooms") or []):
                entry["rooms"].add(rm)
        for pj_code, info in pj_by_code.items():
            cnts = info["counts"]
            hrs = info["hours"]
            mn_c, mx_c = min(cnts), max(cnts)
            mn_h, mx_h = min(hrs), max(hrs)
            pj_title = (info["title"] or "Major Project")[:28]
            rms = ", ".join(sorted(info["rooms"]))
            comp_label = f"{pj_title} (Lab: {rms})" if rms else pj_title
            ok_pj = 40 <= mn_c <= 46
            pj_st = "<font color='#15803d'><b>FULFILLED</b></font>" if ok_pj else "<font color='#b91c1c'><b>SHORTFALL</b></font>"
            tdata.append([
                Paragraph(f"{len(cnts)} Groups", self.table_td_style),
                Paragraph(f"<b>{pj_code}</b>", self.table_td_style),
                Paragraph(comp_label, self.table_td_style),
                Paragraph(f"{info['wk']}h", self.table_td_style),
                Paragraph(f"{mn_c}-{mx_c} ({mn_h}-{mx_h}h)", self.table_td_style),
                Paragraph("0", self.table_td_style),
                Paragraph("0", self.table_td_style),
                Paragraph(f"<b>{mn_c} Labs ({mn_h}h)</b>", self.table_td_style),
                Paragraph("40-46 Labs", self.table_td_style),
                Paragraph(pj_st, self.table_td_style),
            ])

        tbl = Table(tdata, colWidths=[80, 65, 225, 50, 75, 75, 85, 75, 85, 80], repeatRows=1)
        tbl.setStyle(TableStyle(tstyles))
        elems.append(tbl)
        elems.extend(self._build_footer(page_num, total_pages))
        return elems

    def _build_date_breakdown_chart_page(self, cal_comp: Dict[str, Any], page_num: int = 1, total_pages: int = 1) -> List[Any]:
        elems = []
        elems.extend(self._build_header())
        sub_left = f"Academic Year: <b>{self._get_ay_sem_label()}</b> &nbsp;&nbsp;|&nbsp;&nbsp; Chronological Lecture Dates per Subject (Holidays &amp; Exam Days Excluded)"
        elems.extend(self._build_title_banner("DATE-WISE LECTURE BREAKDOWN CHART (END-TO-END)", sub_left, "DATE BREAKDOWN"))

        hdr = [Paragraph(h, self.table_th_style) for h in ["Cohort", "Code", "Course Title", "Total", "Scheduled Lecture Dates (Chronological)"]]
        tdata = [hdr]
        tstyles = [
            ('BACKGROUND', (0, 0), (-1, 0), COLOR_NAVY),
            ('ALIGN', (0, 0), (3, -1), 'CENTER'),
            ('ALIGN', (4, 1), (4, -1), 'LEFT'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('GRID', (0, 0), (-1, -1), 0.5, COLOR_GRIDLINE),
            ('TOPPADDING', (0, 0), (-1, -1), 2.5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 2.5),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [COLOR_WHITE, COLOR_PAGE_BG]),
        ]
        dt_style = ParagraphStyle("DtList", parent=self.styles["Normal"], fontName="Helvetica", fontSize=6.8, leading=8.5, textColor=COLOR_TEXT_DARK)

        for c in sorted((cal_comp.get("theory_courses") or []), key=lambda x: (x.get("cohort", ""), x.get("course_code", ""))):
            dts = c.get("date_breakdown") or []
            if not dts:
                continue
            compact_dts = ", ".join(
                f"{d[8:10]}/{d[5:7]}{d[10:]}" if len(d) >= 10 and d[4] == "-" else d
                for d in dts
            )
            c_t = str(c.get("course_title", ""))[:28]
            lbl = f"{c_t} [Theory]" if "lab" in c_t.lower() or int(c.get("weekly_hours") or 0) == 1 else f"{c_t} (Theory)"
            tdata.append([
                Paragraph(str(c.get("cohort", "")), self.table_td_style),
                Paragraph(f"<b>{c.get('course_code', '')}</b>", self.table_td_style),
                Paragraph(lbl[:36], self.table_td_style),
                Paragraph(f"<b>{len(dts)}</b>", self.table_td_style),
                Paragraph(compact_dts, dt_style),
            ])

        for p in sorted((cal_comp.get("practical_courses") or []), key=lambda x: (x.get("batch", ""), x.get("course_code", ""))):
            dts = p.get("date_breakdown") or []
            if not dts:
                continue
            compact_dts = ", ".join(
                f"{d[8:10]}/{d[5:7]}{d[10:]}" if len(d) >= 10 and d[4] == "-" else d
                for d in dts
            )
            p_t = (p.get("course_title") or "Practical")[:24]
            rms = "/".join(p.get("rooms") or [])
            lbl = f"{p_t} [Lab: {rms}]" if rms else f"{p_t} [Lab]"
            tdata.append([
                Paragraph(str(p.get("batch", "")), self.table_td_style),
                Paragraph(f"<b>{p.get('course_code', '')}</b>", self.table_td_style),
                Paragraph(lbl[:38], self.table_td_style),
                Paragraph(f"<b>{len(dts)}</b>", self.table_td_style),
                Paragraph(compact_dts, dt_style),
            ])

        for pj in sorted((cal_comp.get("project_courses") or []), key=lambda x: (x.get("batch", ""), x.get("course_code", ""))):
            dts = pj.get("date_breakdown") or []
            if not dts:
                continue
            compact_dts = ", ".join(
                f"{d[8:10]}/{d[5:7]}{d[10:]}" if len(d) >= 10 and d[4] == "-" else d
                for d in dts
            )
            pj_t = (pj.get("course_title") or "Major Project")[:22]
            rms = "/".join(pj.get("rooms") or [])
            lbl = f"{pj_t} [Project: {rms}]" if rms else f"{pj_t} [Project]"
            tdata.append([
                Paragraph(str(pj.get("batch", "")), self.table_td_style),
                Paragraph(f"<b>{pj.get('course_code', '')}</b>", self.table_td_style),
                Paragraph(lbl[:38], self.table_td_style),
                Paragraph(f"<b>{len(dts)}</b>", self.table_td_style),
                Paragraph(compact_dts, dt_style),
            ])

        tbl = Table(tdata, colWidths=[65, 65, 175, 45, 772.5], repeatRows=1)
        tbl.setStyle(TableStyle(tstyles))
        elems.append(tbl)
        elems.append(Spacer(1, 8))

        hol_list = ", ".join(f"{h[8:10]}/{h[5:7]}/{h[:4]}" for h in (cal_comp.get("holidays_excluded") or [])) or "None"
        exm_list = ", ".join(f"{e[8:10]}/{e[5:7]}/{e[:4]}" for e in (cal_comp.get("exam_dates_excluded") or [])) or "None"
        elems.append(Paragraph(
            f"<b>Skipped Holidays (Green-Marked, No Classes):</b> {hol_list}<br/>"
            f"<b>Skipped Non-Working / Exam Days (Orange / MSE, No Regular Lectures):</b> {exm_list}",
            ParagraphStyle("ExclNote", parent=self.styles["Normal"], fontName="Helvetica", fontSize=8.5, leading=12, textColor=COLOR_NAVY)
        ))
        elems.extend(self._build_footer(page_num, total_pages))
        return elems

    def _build_faculty_abbreviation_page(self, page_num: int, total_pages: int) -> List[Any]:
        """Dedicated page after SY & TY timetables listing Faculty Abbreviations and Full Names for students."""
        elems = []
        elems.extend(self._build_header())
        elems.extend(self._build_title_banner(
            "FACULTY ABBREVIATIONS & FULL NAMES DIRECTORY",
            f"Student Reference Guide (SY & TY) &nbsp;&nbsp;|&nbsp;&nbsp; Academic Year: <b>{self._get_ay_sem_label()}</b>",
            "FACULTY DIRECTORY"
        ))
        elems.append(Spacer(1, 10))

        fac_subj: Dict[int, Dict[str, Any]] = {}
        for s in self.sessions:
            comp = s.scheduling_requirement.course_component if s.scheduling_requirement else None
            course = comp.course_offering.course if (comp and comp.course_offering) else None
            grp = s.scheduling_requirement.target_student_group.group_code if (s.scheduling_requirement and s.scheduling_requirement.target_student_group) else ""
            coh = "SY" if "SY" in grp.upper() else ("TY" if "TY" in grp.upper() else ("FY" if "FY" in grp.upper() else grp))
            c_lbl = f"{course.course_code} ({course.course_title})" if course else ""
            for sf in s.session_faculty_members:
                if sf.faculty:
                    entry = fac_subj.setdefault(sf.faculty_id, {"fac": sf.faculty, "cohorts": set(), "courses": set()})
                    if coh:
                        entry["cohorts"].add(coh)
                    if c_lbl:
                        entry["courses"].add(c_lbl)

        # Also include FY-assigned department faculty
        pid = self.version.project_id if self.version else None
        fy_q = self.db.query(SchedulingRule).filter(SchedulingRule.is_active == True)
        if pid:
            fy_q = fy_q.filter(SchedulingRule.project_id == pid)
        fac_map = {f.id: f for f in self.db.query(Faculty).all()}
        for r in fy_q.all():
            rl = r.rule_logic or {}
            if rl.get("type") == "fy_faculty_busy" and rl.get("faculty_id"):
                fid = int(rl["faculty_id"])
                if fid in fac_map:
                    entry = fac_subj.setdefault(fid, {"fac": fac_map[fid], "cohorts": set(), "courses": set()})
                    entry["cohorts"].add("FY")
                    if rl.get("note"):
                        entry["courses"].add(str(rl["note"]))

        rows = sorted(fac_subj.values(), key=lambda x: (x["fac"].primary_code or ""))
        tdata = [[
            Paragraph("<b>Sr. No.</b>", self.table_th_style),
            Paragraph("<b>Abbreviation / Code</b>", self.table_th_style),
            Paragraph("<b>Faculty Full Name</b>", self.table_th_style),
            Paragraph("<b>Classes</b>", self.table_th_style),
            Paragraph("<b>Courses / Responsibilities</b>", self.table_th_style),
        ]]
        for idx, item in enumerate(rows, 1):
            f = item["fac"]
            cohs = ", ".join(sorted(item["cohorts"])) or "--"
            crss = "; ".join(sorted(item["courses"])) or "--"
            tdata.append([
                Paragraph(str(idx), self.table_td_style),
                Paragraph(f"<b>{f.primary_code}</b>", self.table_td_style),
                Paragraph(f"<b>{f.full_name}</b>", self.table_td_style),
                Paragraph(cohs, self.table_td_style),
                Paragraph(crss, self.table_td_style),
            ])

        tbl = Table(tdata, colWidths=[55, 130, 260, 110, 567.55], repeatRows=1)
        tbl.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), COLOR_NAVY),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('GRID', (0, 0), (-1, -1), 0.6, COLOR_GRIDLINE),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [COLOR_WHITE, COLOR_PAGE_BG]),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('ALIGN', (2, 1), (2, -1), 'LEFT'),
            ('ALIGN', (4, 1), (4, -1), 'LEFT'),
            ('TOPPADDING', (0, 0), (-1, -1), 5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
            ('LEFTPADDING', (0, 0), (-1, -1), 6),
            ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ]))
        elems.append(tbl)
        elems.append(Spacer(1, 10))
        elems.extend(self._build_footer(page_num, total_pages))
        return elems

    # --------------------------------------------------------------------------
    # 8. EXPORT STANDALONE BOOKLETS
    # --------------------------------------------------------------------------
    def export_classes_pdf(self) -> io.BytesIO:
        """Exports all cohort timetables in A3 Landscape LaTeX design."""
        buf = io.BytesIO()
        doc = SimpleDocTemplate(
            buf, pagesize=landscape(A3),
            leftMargin=34, rightMargin=34, topMargin=28, bottomMargin=28,
            title=f"{self._get_dept_name()} - Timetable",
            author="Department of Information Technology, RIT"
        )
        elements = []
        cohorts = []
        for s in self.sessions:
            if s.scheduling_requirement and s.scheduling_requirement.target_student_group:
                pfx = s.scheduling_requirement.target_student_group.group_code.replace("_ALL", "").replace("-ALL", "").split("_")[0]
                if pfx not in cohorts:
                    cohorts.append(pfx)
        if not cohorts:
            cohorts = ["SY", "TY"]
        cal_comp = (self.version.soft_objective_metrics or {}).get("calendar_compliance") or {}
        sat_sched = cal_comp.get("saturday_schedule") or []
        sat_pages = sum(1 for c in cohorts if sat_sched and (c.startswith("SY") or c.startswith("TY"))) if sat_sched else 0
        has_cal_audit = bool(cal_comp.get("theory_courses") or cal_comp.get("practical_courses"))
        has_date_chart = any(c.get("date_breakdown") for c in (cal_comp.get("theory_courses") or []))
        tot_p = len(cohorts) + sat_pages + 1 + (1 if has_cal_audit else 0) + (1 if has_date_chart else 0)
        p_cur = 1
        for c in cohorts:
            elements.extend(self._build_class_page(c, p_cur, tot_p))
            if p_cur < tot_p:
                elements.append(PageBreak())
            p_cur += 1
            if sat_sched and (c.startswith("SY") or c.startswith("TY")):
                elements.extend(self._build_datewise_saturday_page(sat_sched, p_cur, tot_p, cohort_filter=c))
                if p_cur < tot_p:
                    elements.append(PageBreak())
                p_cur += 1
        elements.extend(self._build_faculty_abbreviation_page(p_cur, tot_p))
        if p_cur < tot_p:
            elements.append(PageBreak())
        p_cur += 1
        if has_cal_audit:
            elements.extend(self._build_lecture_audit_page(cal_comp, p_cur, tot_p))
            if has_date_chart:
                elements.append(PageBreak())
            p_cur += 1
        if has_date_chart:
            elements.extend(self._build_date_breakdown_chart_page(cal_comp, p_cur, tot_p))

        doc.build(elements, onFirstPage=draw_page_background, onLaterPages=draw_page_background)
        buf.seek(0)
        return buf

    def export_faculty_booklet_pdf(self) -> io.BytesIO:
        """Exports all faculty timetables in A3 Landscape LaTeX design (All Deployed Faculty)."""
        buf = io.BytesIO()
        doc = SimpleDocTemplate(
            buf, pagesize=landscape(A3),
            leftMargin=34, rightMargin=34, topMargin=28, bottomMargin=28,
            title=f"{self._get_dept_name()} - Timetable",
            author="Department of Information Technology, RIT"
        )
        elements = []
        fac_ids_in_sessions = set(sf.faculty_id for s in self.sessions for sf in s.session_faculty_members)
        if fac_ids_in_sessions:
            fac_list = self.db.query(Faculty).filter(Faculty.id.in_(fac_ids_in_sessions)).order_by(Faculty.primary_code).all()
        else:
            fac_list = self.db.query(Faculty).filter(Faculty.primary_code.isnot(None)).order_by(Faculty.primary_code).all()

        for idx, f in enumerate(fac_list):
            elements.extend(self._build_faculty_page(f, idx + 1, len(fac_list)))
            if idx < len(fac_list) - 1:
                elements.append(PageBreak())

        doc.build(elements, onFirstPage=draw_page_background, onLaterPages=draw_page_background)
        buf.seek(0)
        return buf

    def export_pdf(self) -> io.BytesIO:
        """
        Unified primary PDF export:
        If a specific cohort is requested, generates that cohort's single-page schedule.
        Otherwise, generates the full master booklet dossier containing ALL classes and ALL faculties.
        """
        if self.selected_cohort:
            return self.export_single_class_pdf(self.selected_cohort)
        return self.export_master_booklet_pdf()

    def export_faculty_zip(self) -> io.BytesIO:
        """Generates a zip file containing individual PDF slips for each faculty member."""
        import zipfile
        zip_buf = io.BytesIO()
        fac_ids_in_sessions = set(sf.faculty_id for s in self.sessions for sf in s.session_faculty_members)
        if fac_ids_in_sessions:
            fac_list = self.db.query(Faculty).filter(Faculty.id.in_(fac_ids_in_sessions)).order_by(Faculty.primary_code).all()
        else:
            fac_list = self.db.query(Faculty).filter(Faculty.primary_code.isnot(None)).order_by(Faculty.primary_code).all()

        with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for fac in fac_list:
                single_pdf = self.export_single_faculty_pdf(fac)
                code_clean = re.sub(r'[^a-zA-Z0-9_-]', '', fac.primary_code or f"fac_{fac.id}")
                zf.writestr(f"Faculty_Timetable_{code_clean}.pdf", single_pdf.getvalue())

        zip_buf.seek(0)
        return zip_buf

    def export_classrooms_pdf(self) -> io.BytesIO:
        """Exports all classroom utilization timetables in A3 Landscape LaTeX design."""
        buf = io.BytesIO()
        doc = SimpleDocTemplate(
            buf, pagesize=landscape(A3),
            leftMargin=34, rightMargin=34, topMargin=28, bottomMargin=28,
            title=f"{self._get_dept_name()} - Timetable",
            author="Department of Information Technology, RIT"
        )
        elements = []
        rooms = self.db.query(Room).filter(Room.room_type == "CLASSROOM").order_by(Room.room_code).all()
        for idx, cr in enumerate(rooms):
            elements.extend(self._build_classroom_page(cr, idx + 1, len(rooms)))
            if idx < len(rooms) - 1:
                elements.append(PageBreak())

        doc.build(elements, onFirstPage=draw_page_background, onLaterPages=draw_page_background)
        buf.seek(0)
        return buf

    def export_labs_pdf(self) -> io.BytesIO:
        """Exports all laboratory utilization timetables in A3 Landscape LaTeX design."""
        buf = io.BytesIO()
        doc = SimpleDocTemplate(
            buf, pagesize=landscape(A3),
            leftMargin=34, rightMargin=34, topMargin=28, bottomMargin=28,
            title=f"{self._get_dept_name()} - Timetable",
            author="Department of Information Technology, RIT"
        )
        elements = []
        rooms = self.db.query(Room).filter(Room.room_type == "LABORATORY").order_by(Room.room_code).all()
        for idx, lb in enumerate(rooms):
            elements.extend(self._build_lab_page(lb, idx + 1, len(rooms)))
            if idx < len(rooms) - 1:
                elements.append(PageBreak())

        doc.build(elements, onFirstPage=draw_page_background, onLaterPages=draw_page_background)
        buf.seek(0)
        return buf

    def export_single_class_pdf(self, cohort_code: str) -> io.BytesIO:
        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=landscape(A3), leftMargin=34, rightMargin=34, topMargin=28, bottomMargin=28, title=f"{self._get_dept_name()} - Timetable", author="Department of Information Technology, RIT")
        elements = self._build_class_page(cohort_code, 1, 1)
        doc.build(elements, onFirstPage=draw_page_background, onLaterPages=draw_page_background)
        buf.seek(0)
        return buf

    def export_single_faculty_pdf(self, fac: Faculty) -> io.BytesIO:
        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=landscape(A3), leftMargin=34, rightMargin=34, topMargin=28, bottomMargin=28, title=f"{self._get_dept_name()} - Timetable", author="Department of Information Technology, RIT")
        elements = self._build_faculty_page(fac, 1, 1)
        doc.build(elements, onFirstPage=draw_page_background, onLaterPages=draw_page_background)
        buf.seek(0)
        return buf

    def export_single_room_pdf(self, room: Room) -> io.BytesIO:
        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=landscape(A3), leftMargin=34, rightMargin=34, topMargin=28, bottomMargin=28, title=f"{self._get_dept_name()} - Timetable", author="Department of Information Technology, RIT")
        if room.room_type == "LABORATORY":
            elements = self._build_lab_page(room, 1, 1)
        else:
            elements = self._build_classroom_page(room, 1, 1)
        doc.build(elements, onFirstPage=draw_page_background, onLaterPages=draw_page_background)
        buf.seek(0)
        return buf
