"""Scorer: kills weak applications. Runs on every full posting.

Cheap first: the small model extracts the requirements, then clear mismatches (excluded role family,
wrong level, fluent German required) are skipped by rule, with no expensive call. Only what survives
goes to the larger model, using the same rubric as the September diagnosis.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass

from swiss_job_engine.agents.llm import BOOL, INT, LLM, STR, arr, obj, profile_for_llm, prompt, settings
from swiss_job_engine.agents.scout import _TOO_JUNIOR, _TOO_SENIOR, excluded_family
from swiss_job_engine.database import queries as db
from swiss_job_engine.job_postings.ingest import PostingStore

RUBRIC_VERSION = "screening_rubric m0-v1 + scorer v1"
_BLOCKING_GERMAN = {"native", "C2", "C1", "fluent"}

REQUIREMENTS_SCHEMA = obj(
    hard_skills=arr(STR), tools=arr(STR), years_required=INT, degree=STR, domain=STR, seniority=STR,
    german_level={"type": "string", "enum": ["native", "C2", "C1", "fluent", "B2", "B1", "plus", "none"]}, german_required=BOOL, german_quote=STR, english_level=STR, french_level=STR,
    work_permit_mentioned=BOOL, location=STR,
)
VERDICT_SCHEMA = obj(
    score=INT, verdict={"type": "string", "enum": ["apply", "stretch", "skip"]},
    level_fit={"type": "string", "enum": ["under", "fit", "over"]},
    knockouts=arr(STR), matched=arr(STR), missing=arr(STR), why=STR, fix=STR, impression_30s=STR,
)


@dataclass
class Outcome:
    job_id: int
    title: str
    company: str
    score: int | None
    verdict: str
    why: str
    knockouts: list[str]


def pre_screen(title: str, family: str, requirements: dict) -> tuple[str, list[str]] | None:
    """Rule-based skip, or None if the posting deserves a full judgement."""
    if excluded_family(title, family):
        return f"Role family {family} is excluded from your targets.", []
    if _TOO_SENIOR.search(title):
        return "Title is above your target level.", []
    if _TOO_JUNIOR.search(title):
        return "Title is below your target level.", []
    if requirements["german_required"] and requirements["german_level"] in _BLOCKING_GERMAN:
        return "Requires German above your B2.", [requirements["german_quote"]] if requirements["german_quote"] else []
    return None


def apply_caps(result: dict, family: str, thresholds: dict) -> dict:
    """Enforce the verdict rules whatever the model said."""
    verdict = result["verdict"]
    if result["knockouts"] or result["score"] < thresholds["stretch"]:
        verdict = "skip"
    elif result["score"] < thresholds["apply"] and verdict == "apply":
        verdict = "stretch"
    if family == "consulting" and verdict == "apply":  # kept "just in case": stretch at most
        verdict = "stretch"
    return {**result, "verdict": verdict}


def _company_name(conn: sqlite3.Connection, job: sqlite3.Row) -> str:
    for cid in (job["company_id"], job["agency_id"]):
        if cid:
            return conn.execute("SELECT name FROM companies WHERE id=?", (cid,)).fetchone()["name"]
    return "(not named)"


def score_job(conn: sqlite3.Connection, store: PostingStore, llm: LLM, profile: dict, job: sqlite3.Row) -> Outcome:
    record = json.loads((store.dir / f"{job['jd_id']}.json").read_text(encoding="utf-8"))
    posting = f"<posting>\nTitle: {job['title']}\n\n{record['text']}\n</posting>"
    requirements = llm.json("extraction", prompt("extract_requirements"), posting, REQUIREMENTS_SCHEMA)
    conn.execute("UPDATE jobs SET requirements=? WHERE id=?", (json.dumps(requirements, ensure_ascii=False), job["id"]))
    company = _company_name(conn, job)

    rule = pre_screen(job["title"], job["role_family"], requirements)
    if rule:
        why, knockouts = rule
        db.add_score(conn, job["id"], rubric_version=RUBRIC_VERSION, scorer="rules", score=None, verdict="skip",
                     knockouts=knockouts, rationale=why)
        db.set_job_status(conn, job["id"], "skipped")
        conn.commit()
        return Outcome(job["id"], job["title"], company, None, "skip", why, knockouts)

    thresholds = settings()["score_thresholds"]
    system = f"{prompt('screening_rubric')}\n\n{prompt('scorer')}\n\n# Candidate profile\n\n{profile_for_llm(profile)}"
    user = (f"Thresholds: apply at {thresholds['apply']}, stretch at {thresholds['stretch']}.\n"
            f"Role family by title: {job['role_family']}.\nExtracted requirements: {json.dumps(requirements, ensure_ascii=False)}\n\n{posting}")
    result = apply_caps(llm.json("judgement", system, user, VERDICT_SCHEMA), job["role_family"], thresholds)
    db.add_score(conn, job["id"], rubric_version=RUBRIC_VERSION, scorer=llm.cfg["models"]["judgement"], score=result["score"],
                 verdict=result["verdict"], level_fit=result["level_fit"], knockouts=result["knockouts"],
                 matched=result["matched"], missing=result["missing"],
                 rationale=f"{result['why']} | Fix: {result['fix']} | Skim: {result['impression_30s']}")
    db.set_job_status(conn, job["id"], "skipped" if result["verdict"] == "skip" else "shortlisted")
    conn.commit()
    return Outcome(job["id"], job["title"], company, result["score"], result["verdict"], result["why"], result["knockouts"])


def jobs_to_score(conn: sqlite3.Connection, job_ids: list[int] | None = None) -> list[sqlite3.Row]:
    if job_ids:
        marks = ",".join("?" * len(job_ids))
        return conn.execute(f"SELECT * FROM jobs WHERE id IN ({marks})", job_ids).fetchall()
    return conn.execute("SELECT * FROM jobs WHERE status='new' AND duplicate_of IS NULL ORDER BY id").fetchall()
