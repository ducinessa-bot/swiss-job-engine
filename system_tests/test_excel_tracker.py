"""Excel tracker mirror — synthetic workbook only."""

from datetime import date

import pytest

openpyxl = pytest.importorskip("openpyxl")

from swiss_job_engine.database import excel_tracker as xt  # noqa: E402


@pytest.fixture
def workbook(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = xt.SHEET
    ws.append([])
    ws["B5"], ws["C5"], ws["D5"], ws["J5"] = "#", "Company", "Role Title", "Status"
    ws["B6"], ws["C6"], ws["D6"], ws["J6"] = 1, "Example AG", "Data Analyst", "Applied"
    path = tmp_path / "tracker.xlsx"
    wb.save(path)
    return path


def _ws(path):
    return openpyxl.load_workbook(path)[xt.SHEET]


def test_add_appends_a_numbered_row(workbook):
    row = xt.add_application(workbook, company="Muster GmbH", title="BI Analyst", market="CH - Zürich",
                             channel="company_ats", applied=date(2026, 11, 20), cv_version="folder", link="https://x")
    ws = _ws(workbook)
    assert row == 7
    assert (ws["B7"].value, ws["C7"].value, ws["F7"].value, ws["J7"].value) == (2, "Muster GmbH", "Company", "Applied")


def test_add_twice_does_not_duplicate(workbook):
    first = xt.add_application(workbook, company="example ag", title="Data  Analyst", market=None,
                               channel="easy_apply", applied=date(2026, 11, 20), cv_version=None, link=None)
    assert first == 6


def test_update_sets_status_and_note(workbook):
    assert xt.update_status(workbook, company="Example AG", title="Data Analyst", status="interview", when=date(2026, 12, 1)) == 6
    assert xt.update_status(workbook, company="Example AG", title="Data Analyst", status="interview", when=date(2026, 12, 8)) == 6
    ws = _ws(workbook)
    assert ws["J6"].value == "Interview 2"
    assert ws["M6"].value == "Interview 1 01.12.2026 · Interview 2 08.12.2026"


def test_update_unknown_application_returns_none(workbook):
    assert xt.update_status(workbook, company="Nobody", title="X", status="rejected", when=date(2026, 12, 1)) is None
