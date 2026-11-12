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
    "experience": [{"role": "acme", "bullets": [
        {"text": "Built a dashboard used by 40 managers, covering 25% of stores.", "sources": ["acme_dash"]},
    ]}],
    "education_notes": {"MSc Statistics": {"text": "Machine learning module (79%).", "sources": ["education"]}},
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
    assert role.employer_line == "Acme AG — Retail, Zurich"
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
