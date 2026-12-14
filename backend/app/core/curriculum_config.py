"""
Curriculum and Loadsheet Vocabulary Configuration.

Defines configurable vocabulary objects for keywords, floating tracks (URE/IIP/ED),
summary row markers, and batch header classification rules.
This externalizes format and institution assumptions out of core business logic.
"""
import re
from typing import List, Set, Optional, Any
from pydantic import BaseModel, Field

class CurriculumVocabularyConfig(BaseModel):
    """
    Configurable vocabulary and classification settings for timetable parsing and generation.
    """
    # Standalone keywords indicating Undergraduate Research Experience (URE / RI)
    ure_keywords: List[str] = Field(
        default=["URE", "UNDERGRADUATE RESEARCH", "RI", "RESEARCH INTERNSHIP"],
        description="Keywords indicating Undergraduate Research Experience"
    )

    # Standalone keywords indicating Industry Internship Project (IIP)
    iip_keywords: List[str] = Field(
        default=["IIP", "INTERNSHIP", "INDUSTRY INTERNSHIP"],
        description="Keywords indicating Industry Internship Projects"
    )

    # Standalone keywords indicating Engineering Design projects (ED)
    ed_keywords: List[str] = Field(
        default=["ED", "ENGINEERING DESIGN"],
        description="Keywords indicating Engineering Design modules"
    )

    # Standalone keywords indicating multi-batch Project / Capstone courses
    project_keywords: List[str] = Field(
        default=["PROJECT", "CAPSTONE", "DISSERTATION", "MINI-PROJECT", "MINI PROJ"],
        description="Keywords indicating Project or Capstone courses"
    )

    # Keywords indicating an aggregate summary / subtotal row in load sheets
    summary_row_keywords: List[str] = Field(
        default=["TOTAL", "SUBTOTAL", "DEPARTMENT LOAD", "SUMMARY", "DEPT LOAD", "GRAND TOTAL"],
        description="Keywords identifying summary rows to exclude from individual faculty blocks"
    )

    # Column header indicators that denote metrics and must never be matched as student batch names
    non_batch_column_headers: List[str] = Field(
        default=[
            "L", "P", "T", "TH", "PR", "TOTAL", "SIGN", "IP", "PROJ",
            "S.NO", "SR.NO", "EMP ID", "ABBR", "FACULTY", "SUBJECT", "COURSE", "CLASS"
        ],
        description="Header labels that denote table columns, not student batches"
    )

    # Room code patterns/prefixes to prevent mistaking lab rooms (e.g. L1..L5) for student batches
    room_code_prefixes: List[str] = Field(
        default=["CR", "LAB", "LH", "HALL", "ROOM", "CENTRAL", "AUDITORIUM"],
        description="Prefixes typical of room names to distinguish from batch codes"
    )

    # Standard periods per working day
    periods_per_day: int = Field(
        default=6,
        description="Number of periods per academic day"
    )

    # Maximum standard weekly periods (derived threshold: 6 days * 6 periods = 36)
    max_weekly_period_capacity: int = Field(
        default=36,
        description="Physical maximum weekly periods in a 6-day academic schedule"
    )

    def is_match(self, text: Optional[str], keywords: List[str]) -> bool:
        """
        Matches keywords against text using strict word boundaries to avoid false substring matches
        (e.g. ensures 'URE' does not match 'ARCHITECTURE' or 'STRUCTURES').
        """
        if not text:
            return False
        text_clean = str(text).upper().strip()
        words = set(re.split(r'[^A-Za-z0-9]+', text_clean))
        for kw in keywords:
            kw_clean = kw.upper().strip()
            if " " in kw_clean or "-" in kw_clean:
                if kw_clean in text_clean:
                    return True
            else:
                if kw_clean in words:
                    return True
        return False

    def is_ure(self, text: Optional[str]) -> bool:
        return self.is_match(text, self.ure_keywords)

    def is_iip(self, text: Optional[str]) -> bool:
        return self.is_match(text, self.iip_keywords)

    def is_ed(self, text: Optional[str]) -> bool:
        return self.is_match(text, self.ed_keywords)

    def is_project(self, text: Optional[str]) -> bool:
        return self.is_match(text, self.project_keywords)

    def is_summary_row(self, *values: Any) -> bool:
        for val in values:
            if val is not None and self.is_match(str(val), self.summary_row_keywords):
                return True
        return False

    def is_valid_batch_header(self, text: Optional[Any]) -> bool:
        """
        Validates whether a cell value is a legitimate student batch column header.
        Strictly rejects:
        - Plain integers ('1', '2', '10')
        - Course codes ('CS101', 'CI3012', 'IT201')
        - Room codes ('L1'..'L5', 'CR1', 'LAB2', 'LH1')
        - Table metrics and column headers ('L', 'P', 'T', 'TOTAL', 'SIGN', etc.)
        Accepts:
        - Standard batch identifiers ('B1'..'B4', 'I1'..'I4', 'P1'..'P5', 'A1'..'A3')
        - Explicitly prefixed batch names ('BATCH 1', 'BATCH-A', 'BATCH_B1')
        - Section identifiers ('SEC-A', 'SEC 1')
        """
        if text is None:
            return False
        val = str(text).strip().upper()
        if not val or val.startswith("="):
            return False

        # 1. Reject table metrics and column headers
        if val in self.non_batch_column_headers:
            return False

        # 2. Reject plain integers (e.g. '1', '2', '10')
        if val.isdigit():
            return False

        # 3. Accept explicit 'BATCH' prefixes (e.g. 'BATCH 1', 'BATCH-A', 'BATCH_B1')
        if val.startswith("BATCH") and len(val) <= 15:
            return True

        # 4. Accept explicit 'SEC' prefixes (e.g. 'SEC-A', 'SEC 1', 'SEC-1')
        if (val.startswith("SEC-") or val.startswith("SEC ") or val.startswith("SECTION")) and len(val) <= 12:
            return True

        # 5. Reject room codes and lab identifiers (e.g. CR1, LAB2, LH1, L1..L5)
        for pfx in self.room_code_prefixes:
            if val.startswith(pfx):
                return False
        if re.match(r'^L\d+$', val):
            return False

        # 6. Reject course codes (typically 2+ letters with digits, e.g. CS101, CI3012)
        if re.match(r'^[A-Z]{2,}\d+$', val):
            return False

        # 7. Match standard single-letter batch identifiers (e.g. B1..B4, I1..I4, P1..P5, A1..A3)
        m_batch = re.match(r'^([A-KM-Z])(\d{1,2})$', val) # Note: 'L' is excluded to avoid room collision
        if m_batch:
            idx = int(m_batch.group(2))
            if 1 <= idx <= 20:
                return True

        return False

# Global configurable default instance
curriculum_config = CurriculumVocabularyConfig()
