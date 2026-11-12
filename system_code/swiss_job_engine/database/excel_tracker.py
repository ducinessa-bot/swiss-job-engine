"""Keeps the human-readable Excel tracker in step with the application log.

The workbook (4_application_tracker/application_tracker.xlsx) is hers: layout, dropdowns and colours
stay as they are. This module only appends a row per application and changes the Status / OBS cells.
Columns on the "Application Tracker" sheet: B # · C Company · D Role Title · E Market · F Source ·
G Date Applied · H Recruiter · I Recruiter LinkedIn · J Status · K CV Version · L Link · M OBS.
"""

from __future__ import annotations

from copy import copy
from datetime import date, datetime
from pathlib import Path

SHEET = "Application Tracker"
FIRST_ROW = 6
COLUMNS = "BCDEFGHIJKLM"

SOURCE = {"company_ats": "Company", "easy_apply": "LinkedIn", "agency_direct": "Recruiter",
          "referral": "Referral", "email": "Email", "other": "Other"}
# engine status -> the workbook's Status dropdown (Identified, Applied, Screening, Interview 1,
# Interview 2, Assessment, Offer, Rejected, Withdrawn)
STATUS = {"applied": "Applied", "silent": "Applied", "screen": "Screening", "assessment": "Assessment",
          "interview": "Interview 1", "offer": "Offer", "accepted": "Offer", "rejected": "Rejected",
          "withdrawn": "Withdrawn"}


def _norm(text) -> str:
    return " ".join(str(text or "").lower().split())


def _last_row(ws) -> int:
    rows = [r for r in range(FIRST_ROW, ws.max_row + 1) if ws[f"C{r}"].value not in (None, "")]
    return max(rows) if rows else FIRST_ROW - 1


def find_row(ws, company: str, title: str) -> int | None:
    """Latest row with the same company and role title (case and spacing ignored)."""
    for r in range(_last_row(ws), FIRST_ROW - 1, -1):
        if _norm(ws[f"C{r}"].value) == _norm(company) and _norm(ws[f"D{r}"].value) == _norm(title):
            return r
    return None


def _note(ws, row: int, text: str) -> None:
    old = ws[f"M{row}"].value
    ws[f"M{row}"].value = f"{old} · {text}" if old else text


def add_application(path: Path, *, company: str, title: str, market: str | None, channel: str,
                    applied: date, cv_version: str | None, link: str | None, note: str | None = None) -> int:
    """Appends a row (or returns the existing one for the same company and title). Returns the row number."""
    import openpyxl

    wb = openpyxl.load_workbook(path)
    ws = wb[SHEET]
    existing = find_row(ws, company, title)
    if existing:
        return existing
    last = _last_row(ws)
    row = last + 1
    if last >= FIRST_ROW:
        for col in COLUMNS:
            ws[f"{col}{row}"]._style = copy(ws[f"{col}{last}"]._style)
    previous = ws[f"B{last}"].value if last >= FIRST_ROW else 0
    values = {"B": (previous + 1) if isinstance(previous, int) else None, "C": company, "D": title, "E": market,
              "F": SOURCE.get(channel, channel), "G": datetime(applied.year, applied.month, applied.day),
              "J": "Applied", "K": cv_version, "L": link, "M": note}
    for col, value in values.items():
        if value is not None:
            ws[f"{col}{row}"].value = value
    wb.save(path)
    return row


def update_status(path: Path, *, company: str, title: str, status: str, when: date, reason: str | None = None) -> int | None:
    """Sets Status and adds a dated note. Returns the row, or None when the application isn't in the workbook."""
    import openpyxl

    wb = openpyxl.load_workbook(path)
    ws = wb[SHEET]
    row = find_row(ws, company, title)
    if row is None:
        return None
    new = STATUS[status]
    if new == "Interview 1" and ws[f"J{row}"].value in ("Interview 1", "Interview 2"):
        new = "Interview 2"
    ws[f"J{row}"].value = new
    label = {"silent": "No reply", "accepted": "Offer accepted"}.get(status, new)
    _note(ws, row, f"{label} {when:%d.%m.%Y}" + (f": {reason}" if reason else ""))
    wb.save(path)
    return row
