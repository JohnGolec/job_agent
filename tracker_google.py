"""Google Sheets backend for the tracker (uses a Google service account).

See README → "Google Sheets setup" for the one-time steps.
"""
from __future__ import annotations

import time
from datetime import date

import gspread

from sources import Job
from tracker import COL, COLUMNS, DATES, HEAD, LINKS, STATUSES, WRAP, build_row, letter

TAB = "Jobs"


def _rgb(hex_: str) -> dict:
    return {k: int(hex_[i:i + 2], 16) / 255 for k, i in (("red", 0), ("green", 2), ("blue", 4))}


def _retry(fn, *a, **kw):
    """Sheets allows ~60 writes/minute; wait and retry if we hit the limit."""
    for attempt in range(4):
        try:
            return fn(*a, **kw)
        except gspread.exceptions.APIError as e:
            if attempt == 3 or "429" not in str(e):
                raise
            time.sleep(20 * (attempt + 1))


class GoogleTracker:
    def __init__(self, cfg: dict):
        creds = cfg.get("google_credentials", "google-service-account.json")
        target = cfg.get("google_sheet", "")
        if not target:
            raise ValueError("Set google_sheet in config.yaml to your sheet's URL or ID.")
        gc = gspread.service_account(filename=creds)
        try:
            self.sh = gc.open_by_url(target) if target.startswith("http") else gc.open_by_key(target)
        except gspread.exceptions.SpreadsheetNotFound:
            raise SystemExit(
                f"Can't open the Google Sheet. Share it (Editor access) with the service account "
                f"email in {creds} — it looks like ...@...iam.gserviceaccount.com."
            ) from None
        try:
            self.ws = self.sh.worksheet(TAB)
        except gspread.exceptions.WorksheetNotFound:
            self.ws = self.sh.add_worksheet(title=TAB, rows=1000, cols=len(HEAD))
        if not self.ws.row_values(1):
            self._setup()

    def describe(self) -> str:
        return f"Google Sheet '{self.sh.title}' (tab {TAB})"

    def _setup(self):
        ws, sid = self.ws, self.ws.id
        ws.update(values=[HEAD], range_name="A1")

        def cols(h):
            return {"sheetId": sid, "startColumnIndex": COL[h] - 1, "endColumnIndex": COL[h]}

        def body(h):
            return {**cols(h), "startRowIndex": 1}

        reqs = [
            {"repeatCell": {
                "range": {"sheetId": sid, "startRowIndex": 0, "endRowIndex": 1},
                "cell": {"userEnteredFormat": {
                    "backgroundColor": _rgb("1F3864"), "wrapStrategy": "WRAP",
                    "textFormat": {"bold": True, "foregroundColor": _rgb("FFFFFF")}}},
                "fields": "userEnteredFormat(backgroundColor,textFormat,wrapStrategy)"}},
            {"updateSheetProperties": {
                "properties": {"sheetId": sid, "gridProperties": {"frozenRowCount": 1, "frozenColumnCount": 3}},
                "fields": "gridProperties(frozenRowCount,frozenColumnCount)"}},
            {"setBasicFilter": {"filter": {"range": {"sheetId": sid}}}},
            {"updateDimensionProperties": {
                "range": {"sheetId": sid, "dimension": "COLUMNS",
                          "startIndex": COL["Key"] - 1, "endIndex": COL["Key"]},
                "properties": {"hiddenByUser": True}, "fields": "hiddenByUser"}},
            {"setDataValidation": {
                "range": body("Status"),
                "rule": {"condition": {"type": "ONE_OF_LIST",
                                       "values": [{"userEnteredValue": s} for s in STATUSES]},
                         "showCustomUi": True, "strict": False}}},
            # Row turns green once you fill in Date Applied
            {"addConditionalFormatRule": {"index": 0, "rule": {
                "ranges": [{"sheetId": sid, "startRowIndex": 1, "startColumnIndex": 0,
                            "endColumnIndex": COL["My Notes"]}],
                "booleanRule": {
                    "condition": {"type": "CUSTOM_FORMULA",
                                  "values": [{"userEnteredValue": f'=${letter("Date Applied")}2<>""'}]},
                    "format": {"backgroundColor": _rgb("E2EFDA")}}}}},
        ]
        for text, color in (("Verified", "006100"), ("Not found on company site", "9C0006")):
            reqs.append({"addConditionalFormatRule": {"index": 0, "rule": {
                "ranges": [body("Verified")],
                "booleanRule": {
                    "condition": {"type": "TEXT_EQ", "values": [{"userEnteredValue": text}]},
                    "format": {"textFormat": {"bold": True, "foregroundColor": _rgb(color)}}}}}})
        for h, w in COLUMNS:
            reqs.append({"updateDimensionProperties": {
                "range": {"sheetId": sid, "dimension": "COLUMNS",
                          "startIndex": COL[h] - 1, "endIndex": COL[h]},
                "properties": {"pixelSize": int(w * 7.5)}, "fields": "pixelSize"}})
        for h in WRAP:
            reqs.append({"repeatCell": {
                "range": body(h),
                "cell": {"userEnteredFormat": {"wrapStrategy": "WRAP", "verticalAlignment": "TOP"}},
                "fields": "userEnteredFormat(wrapStrategy,verticalAlignment)"}})
        for h in DATES:
            reqs.append({"repeatCell": {
                "range": body(h),
                "cell": {"userEnteredFormat": {"numberFormat": {"type": "DATE", "pattern": "yyyy-mm-dd"}}},
                "fields": "userEnteredFormat.numberFormat"}})
        self.sh.batch_update({"requests": reqs})

    def keys(self) -> set[str]:
        return {str(k) for k in self.ws.col_values(COL["Key"])[1:] if k}

    def add(self, job: Job, s: dict) -> None:
        row = build_row(job, s)
        values = []
        for h in HEAD:
            v = row.get(h)
            if v is None or v == "":
                values.append("")
            elif h in LINKS:
                values.append(f'=HYPERLINK("{v.replace(chr(34), "%22")}","Open")')
            elif isinstance(v, date):
                values.append(v.isoformat())
            elif isinstance(v, str) and v[0] in "=+-@":
                values.append("'" + v)  # keep text from being read as a formula
            else:
                values.append(v)
        _retry(self.ws.append_row, values, value_input_option="USER_ENTERED", table_range="A1")
