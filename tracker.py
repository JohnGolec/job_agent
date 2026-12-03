"""Job tracker: Google Sheets or a local Excel file.

Both backends behave the same way: new jobs are appended, and rows already in
the sheet are never overwritten, so whatever you type in Date Applied / Status /
My Notes is safe between runs.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from sources import Job

COLUMNS = [
    # (header, width in Excel characters)
    ("Found", 11), ("Company", 22), ("Title", 32), ("Location", 18), ("Remote", 8),
    ("Salary", 16), ("Source", 14), ("Board Link", 12), ("Board Posted", 12),
    ("Verified", 16), ("Company Link", 12), ("Company Posted", 14), ("Age (days)", 10),
    ("Verification Notes", 40), ("Fit (1-10)", 9), ("Red Flags", 30), ("Resume Tweaks", 60),
    ("Missing Keywords", 30), ("Gaps", 30),
    ("Date Applied", 13), ("Status", 14), ("My Notes", 30),
    ("Key", 4),  # hidden dedup key
]
HEAD = [c[0] for c in COLUMNS]
COL = {h: i + 1 for i, h in enumerate(HEAD)}
STATUSES = ["New", "Interested", "Applied", "Interviewing", "Offer", "Rejected", "Not a fit"]
WRAP = ("Title", "Verification Notes", "Red Flags", "Resume Tweaks", "Missing Keywords", "Gaps")
DATES = ("Found", "Board Posted", "Company Posted", "Date Applied")
LINKS = ("Board Link", "Company Link")


def letter(h: str) -> str:
    n, s = COL[h], ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def safe_link(url: str | None) -> str:
    """Only http(s) URLs become clickable links; anything else (javascript:, file:, data:...)
    from board or company data is dropped."""
    u = (url or "").strip()
    return u if urlsplit(u).scheme in ("http", "https") and urlsplit(u).netloc else ""


def build_row(job: Job, s: dict) -> dict:
    """Column header -> value for one job. Links are raw URLs; each backend
    turns them into clickable 'Open' links its own way."""
    d = lambda dt: dt.date() if dt else None
    bullets = lambda xs: "\n".join(f"• {x}" for x in xs or [])
    return {
        "Found": date.today(),
        "Company": job.company,
        "Title": job.title,
        "Location": job.location,
        "Remote": "Yes" if job.remote else "",
        "Salary": job.salary,
        "Source": job.publisher or job.source,
        "Board Link": safe_link(job.board_url),
        "Board Posted": d(job.board_posted),
        "Verified": job.verified,
        "Company Link": safe_link(job.company_url),
        "Company Posted": d(job.company_posted),
        "Age (days)": job.age_days(),
        "Verification Notes": job.verify_notes,
        "Fit (1-10)": s.get("fit_score"),
        "Red Flags": bullets(s.get("red_flags")),
        "Resume Tweaks": bullets(s.get("tweaks")) or (
            "Not tailored: scored skip" if s.get("tailoring_skipped") else
            f"No suggestions passed the grounding check ({len(s['rejected'])} rejected; see tailoring note)"
            if s.get("rejected") else ""),
        "Missing Keywords": ", ".join(s.get("keywords") or []),
        "Gaps": bullets(s.get("gaps")),
        "Status": "New",
        "Key": job.key,
    }


def open_tracker(cfg: dict):
    if cfg.get("tracker", "excel") == "google":
        from tracker_google import GoogleTracker
        return GoogleTracker(cfg)
    return ExcelTracker(cfg["spreadsheet_path"])


class ExcelTracker:
    def __init__(self, path: str):
        from openpyxl import Workbook, load_workbook
        self.path = path
        if Path(path).exists():
            self.wb = load_workbook(path)
            self.ws = self.wb.active
        else:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            self.wb = Workbook()
            self.ws = self.wb.active
            self._setup()

    def describe(self) -> str:
        return self.path

    def _setup(self):
        from openpyxl.formatting.rule import FormulaRule
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.worksheet.datavalidation import DataValidation

        ws = self.ws
        ws.title = "Jobs"
        ws.append(HEAD)
        for i, (_h, w) in enumerate(COLUMNS, 1):
            c = ws.cell(row=1, column=i)
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1F3864")
            c.alignment = Alignment(vertical="center", wrap_text=True)
            ws.column_dimensions[c.column_letter].width = w
        ws.column_dimensions[letter("Key")].hidden = True
        ws.freeze_panes = "D2"
        ws.auto_filter.ref = f"A1:{letter('Key')}1"

        dv = DataValidation(type="list", formula1=f'"{",".join(STATUSES)}"', allow_blank=True)
        ws.add_data_validation(dv)
        dv.add(f"{letter('Status')}2:{letter('Status')}5000")

        v = letter("Verified")
        ws.conditional_formatting.add(f"A2:{letter('My Notes')}5000", FormulaRule(
            formula=[f'${letter("Date Applied")}2<>""'], fill=PatternFill("solid", fgColor="E2EFDA")))
        ws.conditional_formatting.add(f"{v}2:{v}5000", FormulaRule(
            formula=[f'{v}2="Verified"'], font=Font(color="006100", bold=True)))
        ws.conditional_formatting.add(f"{v}2:{v}5000", FormulaRule(
            formula=[f'{v}2="Not found on company site"'], font=Font(color="9C0006", bold=True)))

    def keys(self) -> set[str]:
        return {r[0] for r in self.ws.iter_rows(min_row=2, min_col=COL["Key"], max_col=COL["Key"],
                                                values_only=True) if r[0]}

    def add(self, job: Job, s: dict) -> None:
        from openpyxl.styles import Alignment, Font
        ws, row = self.ws, build_row(job, s)
        r = ws.max_row + 1
        for h, val in row.items():
            if h in LINKS:
                if val:
                    c = ws.cell(row=r, column=COL[h], value="Open")
                    c.hyperlink = val
                    c.font = Font(color="0563C1", underline="single")
            else:
                c = ws.cell(row=r, column=COL[h], value=val)
                if isinstance(val, str) and val.startswith("="):
                    c.data_type = "s"  # posting text, not a formula (openpyxl would store "=..." as one)
        for h in DATES:
            ws.cell(row=r, column=COL[h]).number_format = "yyyy-mm-dd"
        for h in WRAP:
            ws.cell(row=r, column=COL[h]).alignment = Alignment(wrap_text=True, vertical="top")
        self.wb.save(self.path)  # save per job so a crash loses nothing
