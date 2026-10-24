"""Load the September 2026 post-mortem into the database.

Re-runnable: rebuilds job rows from 2_job_postings_found/ and (re)writes applications, screening
scores, contacts and interactions from 0_diagnosis_sept_2026/inputs/*.yaml. Nothing is duplicated.
"""

from __future__ import annotations

import json
import sqlite3

import yaml

from swiss_job_engine.database import queries as db
from swiss_job_engine.job_postings.ingest import IngestResult, PostingStore, ingest_posting
from swiss_job_engine.paths import DIAGNOSIS_INPUTS_DIR

_STATUS = {"rejected": "rejected", "silent": "silent", "assessment_passed_then_silent": "assessment"}
_RUBRIC = "screening_rubric v1"


def _load(name: str) -> dict:
    return yaml.safe_load((DIAGNOSIS_INPUTS_DIR / name).read_text(encoding="utf-8"))


def _iso(value) -> str | None:
    if value is None:
        return None
    s = str(value).replace(" ", "T")
    return s if "T" in s else f"{s}T00:00:00Z"


def _agency_name(company: str) -> str:
    """'SIDLER SA (client: …)' -> 'SIDLER SA'."""
    return company.split("(")[0].strip()


def load_postmortem(conn: sqlite3.Connection, store: PostingStore) -> dict[str, int]:
    apps = _load("applications.yaml")["applications"]
    screening = _load("screening_scores.yaml")
    by_posting_file = {a["jd_file"]: a for a in apps if a.get("jd_file")}
    counts = {"new": 0, "near_duplicate": 0, "exact_duplicate": 0, "applications": 0, "scores": 0, "interactions": 0}

    # 1. every saved posting (applied or not) gets a row in `jobs`, in original file order
    records = [json.loads(f.read_text(encoding="utf-8")) for f in store.dir.glob("*.json")]
    results: dict[str, IngestResult] = {}
    for rec in sorted((r for r in records if r.get("origin")), key=lambda r: r["origin"]):
        app = by_posting_file.get(rec["origin"])
        company, agency = rec.get("company"), rec.get("agency")
        if app and app["company_type"] == "agency":
            company, agency = None, _agency_name(app["company"])
        elif app:
            company = app["company"]
        res = ingest_posting(
            conn, store, text=rec["text"], title=rec["title"], company=company, agency=agency,
            source=rec.get("source"), date_found=rec.get("date_found"), origin=rec["origin"],
        )
        results[rec["origin"]] = res
        counts[res.status] += 1

    # 2. applications + their mailbox events
    for a in apps:
        kind = "agency" if a["company_type"] == "agency" else "direct"
        company_name = _agency_name(a["company"]) if kind == "agency" else a["company"]
        company_id = db.get_or_create_company(conn, company_name, kind=kind, industry=a.get("industry"))
        job = results.get(a.get("jd_file") or "")
        app_id = db.upsert_application(
            conn,
            f"2026-09:{a['app_id']}",
            job_id=job.job_id if job else None,
            company_id=company_id,
            title=a["role_title"],
            channel=a["channel"],
            ats=a.get("ats"),
            applied_at=_iso(a["applied_at"]),
            cv_version=a.get("cv_file"),
            cover_letter=a.get("cover_letter"),
            cover_letter_language=a.get("cover_letter_language"),
            status=_STATUS[a["outcome"]],
            outcome_at=_iso(a.get("outcome_at")),
            rejection_reason=a.get("rejection_reason_stated"),
            notes=a.get("notes"),
        )
        counts["applications"] += 1
        if job:
            db.set_job_status(conn, job.job_id, "applied")
        for ev in a.get("evidence", []):
            ref, _, what = ev.partition(" ")
            if len(ref) != 16:  # not a Gmail thread id (e.g. 'screenshot …')
                continue
            is_outcome = any(w in what for w in ("rejection", "rejected", "Assessment"))
            db.add_interaction(
                conn,
                application_id=app_id,
                kind="application_event",
                direction="in",
                occurred_at=_iso(a["outcome_at"] if is_outcome and a.get("outcome_at") else a["applied_at"]),
                summary=what or None,
                evidence_ref=ref,
            )
            counts["interactions"] += 1

        # 3. manual screening -> scores
        s = screening.get(a["app_id"])
        if job and s:
            db.add_score(
                conn,
                job.job_id,
                rubric_version=_RUBRIC,
                scorer="manual:m0",
                score=s["score"],
                verdict=s["verdict"],
                level_fit=s["level_fit"],
                knockouts=s.get("knockouts", []),
                missing=s.get("risks", []),
                rationale=f"{s['impression_30s']} | Fix: {s['top_fix']}",
            )
            counts["scores"] += 1

    # 4. outreach & networking (names live in contacts.yaml, never in code)
    network_file = DIAGNOSIS_INPUTS_DIR / "contacts.yaml"
    network = yaml.safe_load(network_file.read_text(encoding="utf-8")) if network_file.exists() else {}
    for c in network.get("contacts", []):
        company_id = db.get_or_create_company(conn, c["company"], kind=c.get("company_kind", "unknown"))
        contact_id = db.get_or_create_contact(
            conn, c["name"], company_id, title=c.get("title"), relationship=c.get("relationship"), source=c.get("source")
        )
        app_row = (
            conn.execute("SELECT id FROM applications WHERE app_key = ?", (c["application"],)).fetchone()
            if c.get("application") else None
        )
        for i in c.get("interactions", []):
            db.add_interaction(
                conn,
                contact_id=contact_id,
                application_id=app_row["id"] if app_row else None,
                kind=i["kind"],
                direction=i["direction"],
                occurred_at=i["at"],
                summary=i.get("summary"),
                evidence_ref=str(i.get("evidence")) if i.get("evidence") else None,
            )
            counts["interactions"] += 1

    conn.commit()
    return counts
