"""CV checks on synthetic text — no real CV content in the repo."""

from swiss_job_engine.parsing.cv_parser import analyse_cv_lines, keyword_coverage

STACKED = """Alex Muster
Data Specialist
Bahnhofstrasse 1, 8001 Zürich ZH | +41 79 000 00 00 | alex@example.com
PROFESSIONAL EXPERIENCE
Company: Beta AG, Switzerland Role: Team Lead Period: Jun 2018 – Dec 2020
Company: Beta AG, Switzerland Role: Analyst Period: Jan 2016 – Mai 2018
• Led a team of 9 analysts.
• Cut stockouts by 20%.
EDUCATION
MSc Statistics
""".splitlines()

CLEAN = """Alex Muster
Data Analyst | Swiss work permit B
alex@example.com | +41 79 000 00 00 | linkedin.com/in/alexmuster
PROFILE
Analyst.
EXPERIENCE
Gamma GmbH, Switzerland — Retail 01/2020 – 12/2023
Data Analyst
• Built Power BI dashboards.
LANGUAGES
German C1
""".splitlines()

REPORTLAB_STYLE = """Alex Muster
alex@example.com
EXPERIENCE
Delta SA, Switzerland — Logistics 01/2016 – 12/2020
Lead | Analyst | Trainee
(cid:127) Did things in S&OP; planning
""".splitlines()


def test_orphan_headers_detected():
    a = analyse_cv_lines(STACKED)
    assert a.orphan_role_headers == ["Team Lead @ Beta AG, Switzerland"]
    assert a.roles[1].bullets == 2


def test_non_english_month_flagged():
    a = analyse_cv_lines(STACKED)
    assert "Mai 2018" in a.unparseable_dates


def test_missing_permit_flagged():
    a = analyse_cv_lines(STACKED)
    assert a.permit_line_index is None
    assert any("Permit status not stated" in d for d in a.defects)


def test_inline_labels_flagged():
    assert any("Company: … Role:" in d for d in analyse_cv_lines(STACKED).defects)


def test_address_canton():
    assert analyse_cv_lines(STACKED).address_canton == "ZH"


def test_clean_cv_has_permit_near_top_and_no_layout_defects():
    a = analyse_cv_lines(CLEAN)
    assert a.permit_line_index == 2
    assert a.headline == "Data Analyst | Swiss work permit B"
    assert a.has_languages_section
    assert a.roles[0].title == "Data Analyst"
    assert a.roles[0].start_ok and a.roles[0].end_ok
    assert a.defects == []


def test_reportlab_artefacts():
    a = analyse_cv_lines(REPORTLAB_STYLE)
    assert a.garbage_tokens == 1
    assert a.html_entity_bugs == ["&OP;"]
    assert a.roles[0].titles_collapsed


def test_keyword_coverage_word_bounded():
    cov = keyword_coverage("Python, SQL and Power BI", {"sql": ["sql"], "r": ["r"], "power bi": ["power bi"]})
    assert cov == {"sql": True, "r": False, "power bi": True}


def test_education_entries_are_not_parsed_as_jobs():
    lines = """Alex Muster
EXPERIENCE
Gamma GmbH, Switzerland — Retail 01/2020 – 12/2023
Data Analyst
• Built dashboards.
EDUCATION
MSc Statistics — University of Zurich 09/2018 – 09/2019
• Thesis on forecasting.
""".splitlines()
    a = analyse_cv_lines(lines)
    assert [r.title for r in a.roles] == ["Data Analyst"]
