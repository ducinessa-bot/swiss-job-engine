"""Normalisation, classification, dedup and repository round-trips — synthetic data only."""

import json

import pytest

from swiss_job_engine.job_postings.role_classification import looks_like_agency_posting, role_family, seniority
from swiss_job_engine.job_postings.ingest import PostingStore, ingest_posting
from swiss_job_engine.job_postings.text_normalization import jaccard, jd_id_for, normalize_company, shingles
from swiss_job_engine.database import queries as db

JD_A = """Data Analyst (m/w/d)
Zurich, Zurich, Switzerland
You will own our Power BI reporting, write SQL against the warehouse and partner with finance
and supply chain on KPI definitions. 3+ years in analytics, fluent English, German is a plus.
We offer hybrid work, a modern office near the lake and a generous training budget."""

# Same posting re-published by an agency with a header and a footer changed.
JD_A_AGENCY = """For our client, a Zurich retailer, we are looking for a
Data Analyst (m/w/d)
Zurich, Zurich, Switzerland
You will own our Power BI reporting, write SQL against the warehouse and partner with finance
and supply chain on KPI definitions. 3+ years in analytics, fluent English, German is a plus.
We offer hybrid work, a modern office near the lake and a generous training budget."""

JD_B = """Senior Data Engineer
Basel, Basel-City, Switzerland
Build streaming pipelines in Kafka and Spark on Azure; own CI/CD, Terraform and data contracts.
5+ years in data engineering. Fluent German and English required."""


# --- normalisation ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Wüest Partner AG", "wuest partner"),
        ("SIDLER SA", "sidler"),
        ("Johnson & Johnson", "johnson and johnson"),
        ("Endress+Hauser Group", "endress hauser"),
        ("unknown_ai_technology_company", None),
        ("not_specified", None),
        ("", None),
    ],
)
def test_normalize_company(raw, expected):
    assert normalize_company(raw) == expected


def test_jd_id_ignores_whitespace_and_case():
    assert jd_id_for("Data  Analyst\n\nZurich") == jd_id_for("data analyst zurich")


def test_near_duplicate_similarity_is_high_and_distinct_is_low():
    assert jaccard(shingles(JD_A), shingles(JD_A_AGENCY)) > 0.8
    assert jaccard(shingles(JD_A), shingles(JD_B)) < 0.1


# --- classification -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "title, family",
    [
        ("Data Analyst", "data_analyst"),
        ("Senior Business Analytics & Insights", "data_analyst"),
        ("Junior Analytics Engineer", "bi_engineer"),
        ("Senior BI Consultant (Data & Cloud)", "bi_engineer"),
        ("(Senior) Data Scientist 80-100%", "data_scientist"),
        ("MLOps Field Engineer", "ml_engineer"),
        ("LLM Application Engineer", "ml_engineer"),
        ("Data Engineer", "data_engineer"),
        ("Business Analyst CFAO (H/F)", "business_analyst"),
        ("Supply Chain Coordinator (f/m/d) - part time 80%", "ops_coordinator"),
        ("External Supply Planner", "supply_chain"),
        ("Expert Global Production Master Data", "supply_chain"),
        ("AI & Data Consultant", "consulting"),
        ("Operations Strategy Consultant", "consulting"),
        ("Office Manager", "other"),
    ],
)
def test_role_family(title, family):
    assert role_family(title) == family


@pytest.mark.parametrize(
    "title, level",
    [
        ("Associate Data Scientist", "junior"),
        ("(Senior) Data Scientist", "senior"),
        ("Procurement Data Analytics Senior Manager", "lead"),
        ("Principal Data Scientist", "lead"),
        ("Data Analyst", "mid"),
    ],
)
def test_seniority(title, level):
    assert seniority(title) == level


def test_agency_marker():
    assert looks_like_agency_posting(JD_A_AGENCY)
    assert not looks_like_agency_posting(JD_A)


# --- database + ingestion -----------------------------------------------------------------


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    db.init_db(c)
    return c


def test_init_db_is_idempotent(conn):
    db.init_db(conn)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION


def test_company_get_or_create_dedupes_and_upgrades_kind(conn):
    a = db.get_or_create_company(conn, "Acme AG")
    b = db.get_or_create_company(conn, "ACME", kind="agency")
    assert a == b
    assert conn.execute("SELECT kind FROM companies WHERE id=?", (a,)).fetchone()[0] == "agency"
    assert db.get_or_create_company(conn, "unknown") is None


def test_ingest_new_exact_and_near_duplicate(conn, tmp_path):
    corpus = PostingStore(tmp_path / "corpus")
    r1 = ingest_posting(conn, corpus, text=JD_A, title="Data Analyst", company="Acme AG", source="jobs.ch")
    r2 = ingest_posting(conn, corpus, text=JD_A, title="Data Analyst", company="Acme AG")
    r3 = ingest_posting(conn, corpus, text=JD_A_AGENCY, title="Data Analyst", agency="Talent Partners AG")
    r4 = ingest_posting(conn, corpus, text=JD_B, title="Senior Data Engineer", company="Beta GmbH")

    assert r1.status == "new"
    assert r2.status == "exact_duplicate" and r2.job_id == r1.job_id
    assert r3.status == "near_duplicate" and r3.duplicate_of == r1.job_id
    assert r4.status == "new"

    rec = json.loads((tmp_path / "corpus" / f"{r1.jd_id}.json").read_text(encoding="utf-8"))
    assert rec["role_family"] == "data_analyst" and rec["canton"] == "ZH"
    agency_row = conn.execute("SELECT kind FROM companies WHERE normalized_name='talent partners'").fetchone()
    assert agency_row["kind"] == "agency"
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 3


def test_application_upsert_and_interaction_idempotent(conn):
    cid = db.get_or_create_company(conn, "Acme AG", kind="direct")
    a1 = db.upsert_application(conn, "t:1", company_id=cid, title="Data Analyst", channel="company_ats",
                                 applied_at="2026-10-01T09:00:00Z", status="applied")
    a2 = db.upsert_application(conn, "t:1", status="rejected", outcome_at="2026-10-03T09:00:00Z")
    assert a1 == a2
    assert conn.execute("SELECT status FROM applications WHERE id=?", (a1,)).fetchone()[0] == "rejected"

    kw = dict(application_id=a1, kind="application_event", direction="in",
              occurred_at="2026-10-03T09:00:00Z", evidence_ref="thread-1")
    assert db.add_interaction(conn, **kw) == db.add_interaction(conn, **kw)


def test_score_is_upserted_per_scorer_and_rubric(conn, tmp_path):
    r = ingest_posting(conn, PostingStore(tmp_path), text=JD_A, title="Data Analyst", company="Acme AG")
    s1 = db.add_score(conn, r.job_id, rubric_version="v1", scorer="manual", score=70, verdict="apply",
                        knockouts=[])
    s2 = db.add_score(conn, r.job_id, rubric_version="v1", scorer="manual", score=40, verdict="skip",
                        knockouts=["German C1"])
    assert s1 == s2
    row = conn.execute("SELECT score, knockouts FROM scores WHERE id=?", (s1,)).fetchone()
    assert row["score"] == 40 and json.loads(row["knockouts"]) == ["German C1"]


def test_run_log_records_usage_and_errors(conn):
    with db.run_log(conn, "scorer", model="test-model") as log:
        log.add_usage({"input_tokens": 100, "output_tokens": 20, "cache_read_input_tokens": 80})
        log.items_processed = 3
    with pytest.raises(ValueError):
        with db.run_log(conn, "scorer") as log:
            raise ValueError("boom")
    rows = conn.execute("SELECT status, input_tokens, cache_read_tokens, items_processed FROM runs ORDER BY id").fetchall()
    assert tuple(rows[0]) == ("ok", 100, 80, 3)
    assert rows[1]["status"] == "error"


def test_display_name():
    from swiss_job_engine.job_postings.text_normalization import display_name

    assert display_name("hico_group_ag") == "Hico Group AG"
    assert display_name("Wüest Partner") == "Wüest Partner"


def test_rebuild_from_existing_store_keeps_duplicate_links(tmp_path):
    """Re-creating the database from postings already on disk must re-detect near-duplicates."""
    store = PostingStore(tmp_path / "store")
    first = db.connect(":memory:"); db.init_db(first)
    ingest_posting(first, store, text=JD_A, title="Data Analyst", company="Acme AG")
    ingest_posting(first, store, text=JD_A_AGENCY, title="Data Analyst", agency="Talent Partners AG")

    rebuilt = db.connect(":memory:"); db.init_db(rebuilt)
    r1 = ingest_posting(rebuilt, PostingStore(tmp_path / "store"), text=JD_A, title="Data Analyst", company="Acme AG")
    r2 = ingest_posting(rebuilt, PostingStore(tmp_path / "store"), text=JD_A_AGENCY, title="Data Analyst")
    assert r1.status == "new"
    assert r2.status == "near_duplicate" and r2.duplicate_of == r1.job_id
