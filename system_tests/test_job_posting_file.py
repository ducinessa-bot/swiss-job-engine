from swiss_job_engine.parsing.job_posting_file import parse_jd_text

SAMPLE = """COMPANY: acme_analytics
ROLE_TITLE: Data Analyst (m/w/d)
MARKET: CH
DATE_FOUND: 2026-09-06
SOURCE: Linkedin
JD_TEXT:
Data Analyst (m/w/d)

Zurich, Zurich, Switzerland

About the job
You will build dashboards in Power BI and write SQL for our finance team.
Fluent in English; German is a plus.
"""


def test_headers_parsed():
    jd = parse_jd_text(SAMPLE)
    assert jd.company == "acme_analytics"
    assert jd.role_title == "Data Analyst (m/w/d)"
    assert jd.date_found == "2026-09-06"


def test_source_normalised():
    assert parse_jd_text(SAMPLE).source == "LinkedIn"


def test_body_excludes_headers():
    jd = parse_jd_text(SAMPLE)
    assert "COMPANY:" not in jd.text
    assert jd.text.startswith("Data Analyst")


def test_location_and_canton():
    jd = parse_jd_text(SAMPLE)
    assert jd.location == "Zurich, Zurich, Switzerland"
    assert jd.canton == "ZH"


def test_language_fields():
    jd = parse_jd_text(SAMPLE)
    assert jd.posting_language == "en"
    assert jd.language_requirements == {"en": "fluent", "de": "plus"}


def test_stable_id_depends_on_body_only():
    a = parse_jd_text(SAMPLE)
    b = parse_jd_text(SAMPLE.replace("DATE_FOUND: 2026-09-06", "DATE_FOUND: 2026-10-01"))
    assert a.jd_id == b.jd_id
