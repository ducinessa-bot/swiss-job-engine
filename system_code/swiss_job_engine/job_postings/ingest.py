"""Adding job postings: one JSON file per posting in 2_job_postings_found/, one row in `jobs`.

Dedup policy
- exact duplicate (same normalised text -> same jd_id): skipped, reported.
- near duplicate (5-word-shingle Jaccard >= NEAR_DUP_THRESHOLD against any stored posting):
  stored, but `duplicate_of` points at the first copy, so the Market Analyst counts it once.
  Re-posts and agency copies of the same job are common in CH and are signal for Scout, noise
  for market statistics.

Scale note: near-dup search is a linear scan over cached shingle sets — fine to ~10k postings.
Swap in MinHash/LSH if the corpus outgrows that.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from swiss_job_engine.job_postings.role_classification import looks_like_agency_posting, role_family, seniority
from swiss_job_engine.job_postings.text_normalization import display_name, jaccard, jd_id_for, shingles
from swiss_job_engine.database import queries as db
from swiss_job_engine.parsing.job_posting_file import find_location, load_jd_file
from swiss_job_engine.parsing.language_detection import detect_language, language_requirements

NEAR_DUP_THRESHOLD = 0.80


@dataclass
class IngestResult:
    status: str  # new | near_duplicate | exact_duplicate
    jd_id: str
    job_id: int
    duplicate_of: int | None = None
    similarity: float | None = None


class PostingStore:
    def __init__(self, directory: Path) -> None:
        self.dir = directory
        self.dir.mkdir(parents=True, exist_ok=True)
        self._shingles: dict[str, set[str]] | None = None

    def _load(self) -> dict[str, set[str]]:
        if self._shingles is None:
            self._shingles = {}
            for f in self.dir.glob("*.json"):
                rec = json.loads(f.read_text(encoding="utf-8"))
                self._shingles[rec["jd_id"]] = shingles(rec["text"])
        return self._shingles

    def nearest(self, text: str, exclude: str | None = None) -> tuple[str | None, float]:
        """Most similar stored posting, ignoring `exclude` (the posting itself when rebuilding)."""
        sh = shingles(text)
        best_id, best = None, 0.0
        for jd_id, other in self._load().items():
            if jd_id == exclude:
                continue
            s = jaccard(sh, other)
            if s > best:
                best_id, best = jd_id, s
        return best_id, best

    def write(self, record: dict) -> None:
        (self.dir / f"{record['jd_id']}.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        self._load()[record["jd_id"]] = shingles(record["text"])


def ingest_posting(
    conn: sqlite3.Connection,
    store: PostingStore,
    *,
    text: str,
    title: str,
    company: str | None = None,
    agency: str | None = None,
    source: str | None = None,
    source_url: str | None = None,
    date_found: str | None = None,
    origin: str | None = None,
) -> IngestResult:
    jd_id = jd_id_for(text)
    existing = db.job_by_jd_id(conn, jd_id)
    if existing:
        return IngestResult("exact_duplicate", jd_id, int(existing["id"]))

    near_id, sim = store.nearest(text, exclude=jd_id)
    duplicate_of = None
    if near_id and sim >= NEAR_DUP_THRESHOLD:
        row = db.job_by_jd_id(conn, near_id)
        duplicate_of = int(row["duplicate_of"] or row["id"]) if row else None

    is_agency_post = agency is not None or looks_like_agency_posting(text)
    # A JD alone can't tell us whether the named company is the employer; only trusted sources
    # (the ledger, a career-page feed) set kind='direct'.
    company_id = db.get_or_create_company(conn, display_name(company)) if company else None
    agency_id = db.get_or_create_company(conn, agency, kind="agency") if agency else None
    location, canton = find_location(text)

    record = {
        "jd_id": jd_id,
        "title": title,
        "company": company,
        "agency": agency,
        "agency_posting": is_agency_post,
        "source": source,
        "source_url": source_url,
        "date_found": date_found,
        "location": location,
        "canton": canton,
        "posting_language": detect_language(text),
        "language_requirements": language_requirements(text),
        "role_family": role_family(title),
        "seniority": seniority(title),
        "origin": origin,
        "ingested_at": db.utcnow(),
        "text": text,
    }
    store.write(record)
    job_id = db.insert_job(
        conn,
        jd_id=jd_id,
        duplicate_of=duplicate_of,
        company_id=company_id,
        agency_id=agency_id,
        title=title,
        role_family=record["role_family"],
        seniority=record["seniority"],
        location=location,
        canton=canton,
        posting_language=record["posting_language"],
        language_requirements=record["language_requirements"],
        source=source,
        source_url=source_url,
        date_found=date_found,
    )
    status = "near_duplicate" if duplicate_of else "new"
    return IngestResult(status, jd_id, job_id, duplicate_of, round(sim, 3) if near_id else None)


_FROM_HEADER = object()


def ingest_posting_file(
    conn: sqlite3.Connection,
    store: PostingStore,
    path: Path,
    agency: str | None = None,
    company: str | None | object = _FROM_HEADER,
) -> IngestResult:
    """Header-format text file (COMPANY/ROLE_TITLE/.../JD_TEXT).

    `company` overrides the header — e.g. None when an agency hides its client and the header
    only holds a description like 'international_apparel_lifestyle_company'.
    """
    jd = load_jd_file(path)
    return ingest_posting(
        conn,
        store,
        text=jd.text,
        title=jd.role_title,
        company=jd.company if company is _FROM_HEADER else company,  # type: ignore[arg-type]
        agency=agency,
        source=jd.source,
        date_found=jd.date_found or None,
        origin=str(path.name),
    )
