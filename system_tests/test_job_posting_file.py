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


LONG = SAMPLE + "".join(f"Responsibility {i}: build and explain reports for the finance team every month.\n" for i in range(30))


def test_edited_posting_is_used_and_file_moves_to_done(tmp_path, monkeypatch):
    """Re-running a posting after editing it must use the edited text; to_add files move to to_add/done."""
    from swiss_job_engine import cli
    from swiss_job_engine.agents import scout
    from swiss_job_engine.database import queries as db
    from swiss_job_engine.job_postings.ingest import PostingStore

    conn = db.connect(":memory:")
    db.init_db(conn)
    store = PostingStore(tmp_path / "corpus")
    to_add = tmp_path / "to_add"
    to_add.mkdir()
    monkeypatch.setattr(scout, "TO_ADD_DIR", to_add)
    monkeypatch.setattr(cli, "_store", lambda: store)
    monkeypatch.setattr(cli, "_llm", lambda *a: None)  # header-format files need no API call

    (to_add / "acme.txt").write_text(LONG, encoding="utf-8")
    first = cli._posting_from_file(conn, to_add / "acme.txt")
    assert not (to_add / "acme.txt").exists() and (to_add / "done" / "acme.txt").exists()

    (to_add / "acme.txt").write_text(LONG.replace("Power BI", "Tableau"), encoding="utf-8")
    second = cli._posting_from_file(conn, to_add / "acme.txt")
    assert second != first
    stored = store.dir / f"{conn.execute('SELECT jd_id FROM jobs WHERE id=?', (second,)).fetchone()[0]}.json"
    assert "Tableau" in stored.read_text(encoding="utf-8")

    (to_add / "acme.txt").write_text(LONG.replace("Power BI", "Tableau"), encoding="utf-8")
    assert cli._posting_from_file(conn, to_add / "acme.txt") == second  # unchanged text: same job
