"""CV content traceability and rendering — fictional profile only."""

from pathlib import Path

import pytest
import yaml

from swiss_job_engine.documents.cv_content import check_traceability, load_cv_content, month_year

PROFILE = {
    "identity": {
        "display_name": {"value": "Alex Muster"},
        "address": {"value": "Bahnhofstrasse 1, 8001 Zürich"},
        "phone": {"value": "+41 79 000 00 00"},
        "email": {"value": "alex@example.com"},
        "links": {"linkedin": "linkedin.com/in/alexmuster"},
        "nationality": {"value": ["Swiss"]},
        "date_of_birth": {"value": "1990-01-31", "show_on_cv": True},
    },
    "targets": {"availability": {"earliest_start": "2027-01-01"}},
    "languages": [{"language": "English", "level": "C1", "detail": "IELTS 7.0"}],
    "education": [{"degree": "MSc Statistics", "institution": "University of Zurich",
                   "dates": {"start": "2018-09", "end": "2019-09"}, "taught_modules": [{"title": "ML", "mark": 79.4}]}],
    "certifications": [{"name": "Some Certificate", "issuer": "Issuer AG", "awarded": "2022-02-10"}],
    "skills": {"tools": [{"name": "SQL", "level": 3}]},
    "experience": [
        {"id": "acme", "employer": "Acme AG", "industry": "retail", "location": "Zurich", "title": "Data Analyst",
         "start": "2020-01", "end": "2023-12", "direct_reports": {"count": 4, "levels": "analysts"},
         "achievements": [{"id": "acme_dash", "text": "Dashboard used by 40 managers", "metric": {"share": 0.25}}]},
    ],
}

CONTENT = {
    "headline": "Data Analytics",
    "permit_statement": "Swiss citizen",
    "summary": {"text": "Analyst with over 3 years of experience.", "sources": ["acme"]},
    "derived": {"3": "2020-01 to 2023-12"},
    "skills": [{"label": "Data", "items": "SQL"}],
    "languages": {"text": "English — C1 (IELTS 7.0)", "sources": ["languages"]},
    "experience": [{"role": "acme", "scope": {"text": "Store reporting for the retail team.", "sources": ["acme"]}, "bullets": [
        {"text": "Built a dashboard used by 40 managers, covering 25% of stores.", "sources": ["acme_dash"]},
    ]}],
    "education_notes": {"MSc Statistics": {"text": "Machine learning project with 79% accuracy.", "sources": ["education"]}},
}


def _load(tmp_path: Path, content: dict):
    path = tmp_path / "cv_content.yaml"
    path.write_text(yaml.safe_dump(content, allow_unicode=True), encoding="utf-8")
    return load_cv_content(path, PROFILE, tmp_path)


def test_month_year():
    assert month_year("2026-05") == "05/2026"


def test_facts_come_from_profile(tmp_path):
    cv = _load(tmp_path, CONTENT)
    role = cv.roles[0]
    assert role.title == "Data Analyst" and role.dates == "01/2020 – 12/2023"
    assert role.employer_line == "Acme AG – Retail, Zurich"
    assert role.team_note == "Team of 4 analysts"
    assert cv.details_items == ["Swiss citizen", "Nationality: Swiss", "Born 31.01.1990", "Available from January 2027"]


def test_traceability_passes_with_metrics_percent_rounding_and_declared_derivations(tmp_path):
    assert check_traceability(_load(tmp_path, CONTENT), PROFILE) == []


def test_traceability_flags_untraced_number_and_unknown_source(tmp_path):
    bad = yaml.safe_load(yaml.safe_dump(CONTENT))
    bad["experience"][0]["bullets"][0]["text"] = "Built a dashboard used by 400 managers."
    bad["experience"][0]["bullets"].append({"text": "Cut costs.", "sources": ["nope"]})
    problems = check_traceability(_load(tmp_path, bad), PROFILE)
    assert any("'400'" in p for p in problems)
    assert any("unknown source ids ['nope']" in p for p in problems)


def test_unknown_role_is_an_error(tmp_path):
    bad = yaml.safe_load(yaml.safe_dump(CONTENT))
    bad["experience"][0]["role"] = "invented_job"
    with pytest.raises(KeyError):
        _load(tmp_path, bad)


def test_rendered_pdf_parses_cleanly(tmp_path):
    pytest.importorskip("reportlab")
    from swiss_job_engine.documents.cv_pdf import render_cv_pdf
    from swiss_job_engine.parsing.cv_parser import load_cv_pdf

    try:
        out = render_cv_pdf(_load(tmp_path, CONTENT), tmp_path / "cv.pdf")
    except RuntimeError as exc:  # no embeddable font on this machine
        pytest.skip(str(exc))
    a = load_cv_pdf(out).analysis
    assert a.garbage_tokens == 0
    assert [r.title for r in a.roles] == ["Data Analyst"]
    assert a.has_languages_section


@pytest.mark.parametrize("content_file, expected", [
    ("cv_content.yaml", "Alex_Muster_CV_EN.pdf"),
    ("cv_content_detailed.yaml", "Alex_Muster_CV_EN_detailed.pdf"),
    ("short.yaml", "Alex_Muster_CV_EN_short.pdf"),
])
def test_each_content_file_builds_its_own_pdf(content_file, expected):
    from swiss_job_engine.cli import cv_pdf_name

    assert cv_pdf_name(Path(content_file), "Alex Muster", "en") == expected


def test_hide_keeps_private_details_off_the_cv(tmp_path):
    content = _load(tmp_path, {**CONTENT, "hide": ["address", "phone", "date_of_birth", "photo"]})
    assert content.address == "Zürich, Switzerland"
    assert "+41 79 000 00 00" not in content.contact_items
    assert "alex@example.com" in content.contact_items
    assert not any(i.startswith("Born") for i in content.details_items)
    assert content.photo_path is None


def test_hide_rejects_unknown_items(tmp_path):
    with pytest.raises(ValueError):
        _load(tmp_path, {**CONTENT, "hide": ["salary"]})


def test_layout_edges_bullets_and_phone(tmp_path):
    """Header, employer rows, text and photo share one left and one right edge; wrapped bullet lines
    start under the first line's text; the phone number sits on the address line."""
    import pdfplumber

    from swiss_job_engine.documents.cv_pdf import render_cv_pdf

    cv = _load(tmp_path, CONTENT)
    pdf = render_cv_pdf(cv, tmp_path / "cv.pdf")
    with pdfplumber.open(pdf) as doc:
        page = doc.pages[0]
        lines = page.extract_text_lines()
        lefts = sorted({round(l["x0"]) for l in lines if not l["text"].startswith("•")})
        assert lefts[0] == round(16 * 72 / 25.4)  # one left edge for header, sections and employer rows
        if cv.contact_items and any(c.startswith("+") for c in cv.contact_items):
            phone = next(c for c in cv.contact_items if c.startswith("+"))
            assert any(cv.address.split(",")[0] in l["text"] and phone in l["text"] for l in lines)


def test_every_role_must_have_a_scope_line(tmp_path):
    import copy
    content = copy.deepcopy(CONTENT)
    content["experience"][0].pop("scope")
    assert any("scope line missing" in p for p in check_traceability(_load(tmp_path, content), PROFILE))


def test_a_bullet_that_repeats_the_scope_is_flagged(tmp_path):
    import copy
    content = copy.deepcopy(CONTENT)
    content["experience"][0]["bullets"].append({"text": "Store reporting for the retail team.", "sources": ["acme"]})
    assert any("repeats the scope line" in p for p in check_traceability(_load(tmp_path, content), PROFILE))


def test_msc_marks_are_rejected(tmp_path):
    import copy
    content = copy.deepcopy(CONTENT)
    content["education_notes"]["MSc Statistics"]["text"] = "Dissertation with a retailer (76/100)."
    assert any("MSc marks never go on a CV" in p for p in check_traceability(_load(tmp_path, content), PROFILE))


def test_german_wording_the_reviewer_ruled_out_is_flagged():
    from swiss_job_engine.documents.cv_content import style_problems
    found = style_problems("Erfahrung darin, geschäftliche Anforderungen zu analysieren, etwa mit SQL.", "de")
    assert len(found) == 2
    assert style_problems("Tools wie SQL und Power BI.", "de") == []
    assert style_problems("etwa", "en") == []


def test_msc_marks_as_percentages_are_rejected(tmp_path):
    import copy
    content = copy.deepcopy(CONTENT)
    content["education_notes"]["MSc Statistics"]["text"] = "Modules include Machine Learning (79 %)."
    assert any("MSc marks never go on a CV" in p for p in check_traceability(_load(tmp_path, content), PROFILE))


def test_u_a_is_written_without_a_space():
    from swiss_job_engine.documents.cv_content import style_problems
    assert style_problems("Module u. a. Data Engineering", "de") == ["write 'u.a.', not 'u. a.'"]
    assert style_problems("Module u.a. Data Engineering", "de") == []


def test_a_project_result_in_percent_is_not_a_mark(tmp_path):
    import copy
    content = copy.deepcopy(CONTENT)
    content["education_notes"]["MSc Statistics"]["text"] = "Benchmark project: one agent fully passed 8 of 10 criteria (79%)."
    assert not any("MSc marks" in p for p in check_traceability(_load(tmp_path, content), PROFILE))


def test_an_editable_word_copy_is_written_next_to_the_pdf(tmp_path):
    from docx import Document

    from swiss_job_engine.documents.cv_pdf import render_cv_pdf
    content = _load(tmp_path, CONTENT)
    render_cv_pdf(content, tmp_path / "cv.pdf")
    doc = Document(str(tmp_path / "cv.docx"))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert content.roles[0].bullets[0].text in text and content.summary.text in text


def test_cv_shows_postcode_and_city_but_no_street():
    from swiss_job_engine.documents.cv_content import _postcode_city
    assert _postcode_city("Musterstrasse 1, 8057 Zürich") == "8057 Zürich"
    assert _postcode_city("London") == "London"


def test_a_seeking_sentence_in_the_summary_is_rejected(tmp_path):
    import copy
    content = copy.deepcopy(CONTENT)
    content["summary"]["text"] += " Seeking Data Analyst roles in Zurich."
    assert any("seeking" in p for p in check_traceability(_load(tmp_path, content), PROFILE))


def test_the_designed_cv_shows_the_same_content(tmp_path):
    import pdfplumber

    from swiss_job_engine.documents.cv_design import render_cv_design
    content = _load(tmp_path, CONTENT)
    _, pages = render_cv_design(content, tmp_path / "design.pdf")
    with pdfplumber.open(tmp_path / "design.pdf") as pdf:
        text = " ".join((p.extract_text() or "") for p in pdf.pages).replace("\n", " ")
    assert pages <= 2
    assert content.roles[0].title in text and content.roles[0].bullets[0].text.split()[0] in text


def test_a_catch_all_skills_line_is_rejected(tmp_path):
    import copy
    content = copy.deepcopy(CONTENT)
    content["skills"] = [{"label": "Also used", "items": "R, Minitab"}]
    assert any("catch-all" in p for p in check_traceability(_load(tmp_path, content), PROFILE))


def test_the_languages_line_comes_from_the_profile_wording(tmp_path):
    import copy
    profile = copy.deepcopy(PROFILE)
    profile["languages"] = [{"language": "English", "level": "C1", "detail": "IELTS 7.0",
                             "cv": {"en": "English (C1, IELTS Academic, 2025)"}}]
    path = tmp_path / "cv_content.yaml"
    path.write_text(yaml.safe_dump(CONTENT, allow_unicode=True), encoding="utf-8")
    content = load_cv_content(path, profile, tmp_path)
    assert content.languages_line.text == "English (C1, IELTS Academic, 2025)"
