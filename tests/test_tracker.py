"""Spreadsheet output safety: values from postings must stay inert text in both backends."""
from typing import Any

from openpyxl import load_workbook

from sources import Job
from tracker import ExcelTracker, build_row, safe_link


def job(**kw):
    d: dict[str, Any] = dict(source="x", job_id="1", title="AppSec Engineer", company="Acme", location="Remote", remote=True,
             description="", board_url="https://jobs.example.com/1", board_posted=None)
    d.update(kw)
    return Job(**d)


def test_formula_like_text_is_stored_as_text_in_excel(tmp_path):
    t = ExcelTracker(str(tmp_path / "t.xlsx"))
    t.add(job(title='=HYPERLINK("http://evil.example","Click")', company="+cmd|' /C calc'!A0"),
          {"fit_score": 5, "tweaks": [], "rejected": []})
    ws = load_workbook(tmp_path / "t.xlsx").active
    title = ws["C2"]
    assert title.value == '=HYPERLINK("http://evil.example","Click")' and title.data_type == "s"
    assert ws["B2"].data_type == "s"


def test_excel_tracker_appends_and_reports_keys(tmp_path):
    p = str(tmp_path / "t.xlsx")
    t = ExcelTracker(p)
    t.add(job(), {"tweaks": [], "rejected": []})
    t.add(job(title="Product Security Engineer"), {"tweaks": [], "rejected": []})
    t2 = ExcelTracker(p)  # reopen: existing rows are kept, new ones go below
    assert t2.keys() == {"acme|appsec engineer", "acme|product security engineer"}
    t2.add(job(title="Third"), {"tweaks": [], "rejected": []})
    ws = load_workbook(p).active
    assert [ws.cell(row=r, column=3).value for r in (2, 3, 4)] == ["AppSec Engineer", "Product Security Engineer",
                                                                  "Third"]


def test_only_web_links_become_clickable():
    assert safe_link("https://boards.greenhouse.io/acme/jobs/1") == "https://boards.greenhouse.io/acme/jobs/1"
    for bad in ("javascript:alert(1)", "file:///etc/passwd", "data:text/html,x", "http://", "", None):
        assert safe_link(bad) == ""
    row = build_row(job(board_url="javascript:alert(1)"), {"tweaks": [], "rejected": []})
    assert row["Board Link"] == ""
