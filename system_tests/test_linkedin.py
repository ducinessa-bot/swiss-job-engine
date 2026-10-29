"""LinkedIn builder: localized number checks and character limits — fictional profile."""

import yaml

from swiss_job_engine.documents.linkedin import build_linkedin, normalise_numbers

PROFILE = {
    "identity": {}, "skills": {}, "education": [],
    "experience": [{"id": "acme", "employer": "Acme AG", "location": "Zurich", "title": "Analyst",
                    "start": "2020-01", "end": "2023-12",
                    "achievements": [{"id": "acme_kpi", "text": "15,000 goals classified", "metric": {"accuracy": 0.95}}]}],
}


def _content(desc_de: str, about_en: str = "About.") -> dict:
    return {"languages": ["en", "de"], "headline": {"en": "H", "de": "H"}, "headline_sources": ["skills"],
            "about": {"sources": ["acme"], "text": {"en": about_en, "de": "Info."}},
            "experience": [{"role": "acme", "sources": ["acme_kpi"],
                            "description": {"en": "Classified 15,000 goals (95% accuracy).", "de": desc_de}}],
            "skills": ["SQL"]}


def _build(tmp_path, content):
    path = tmp_path / "c.yaml"
    path.write_text(yaml.safe_dump(content, allow_unicode=True), encoding="utf-8")
    return build_linkedin(path, PROFILE)


def test_normalise_german_numbers():
    assert normalise_numbers("15.000 Ziele, 0,95 Genauigkeit", "de") == "15000 Ziele, 0.95 Genauigkeit"


def test_german_numbers_trace(tmp_path):
    texts, problems = _build(tmp_path, _content("15.000 Ziele klassifiziert (95 % Genauigkeit)."))
    assert problems == [] and "### Analyst" in texts["de"] and "Jan. 2020" in texts["de"]


def test_wrong_german_number_and_limit_flagged(tmp_path):
    _, problems = _build(tmp_path, _content("16.000 Ziele klassifiziert.", about_en="x" * 2601))
    assert any("'16000'" in p for p in problems)
    assert any("LinkedIn limit 2600" in p for p in problems)
