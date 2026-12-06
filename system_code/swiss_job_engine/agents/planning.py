"""Connector, Curator and Strategist: the agents that read the shared data and write a Markdown brief.

Nothing here sends anything. The Connector drafts; she reads, edits, sends by hand, then logs it.
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import yaml

from swiss_job_engine.agents.llm import LLM, language_guide, profile_for_llm, prompt
from swiss_job_engine.database import queries as db
from swiss_job_engine.job_postings.ingest import PostingStore
from swiss_job_engine.job_postings.text_normalization import normalize_company
from swiss_job_engine.paths import (DATABASE_PATH, DIAGNOSIS_DIR, JOB_POSTINGS_DIR, MARKET_INSIGHTS_DIR, NETWORKING_DIR, PROFILE_PATH,
                                    TAILORED_DOCUMENTS_DIR, WEEKLY_PLAN_DIR)

# People-search pages stay out of reach: LinkedIn is searched by hand, never by an agent.
BLOCKED_DOMAINS = ["linkedin.com"]
SCOUT_CONFIG = JOB_POSTINGS_DIR / "scout_config.yaml"
_CHANNEL_GROUP = {"company_ats": "direct", "easy_apply": "direct", "email": "direct", "other": "direct",
                  "agency_direct": "agency", "referral": "referral"}


def channel_group(channel: str, company_kind: str) -> str:
    """Who was approached, not how: an Easy Apply to a recruiter is the agency channel. A referral stays a referral."""
    return "agency" if company_kind == "agency" and channel != "referral" else _CHANNEL_GROUP[channel]
_REPLIED = {"rejected", "screen", "assessment", "interview", "offer", "accepted"}
_SCREEN_PLUS = {"screen", "interview", "offer", "accepted"}  # an online assessment isn't a conversation with anyone
SEPTEMBER_PREFIX = "2026-09:"
_INTERVIEW_PLUS = {"interview", "offer", "accepted"}


def _slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", plain).strip("_")[:40]


# --- Connector ---------------------------------------------------------------------------------


def run_connector(conn: sqlite3.Connection, store: PostingStore, llm: LLM, profile: dict, company: str, job_id: int | None = None) -> Path:
    request = f"Today is {date.today()}.\nCompany: {company}\n"
    if job_id:
        job = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if job is None:
            raise ValueError(f"no job with id {job_id}")
        record = json.loads((store.dir / f"{job['jd_id']}.json").read_text(encoding="utf-8"))
        request += f"\nShe is interested in this posting:\n<posting>\nTitle: {job['title']}\n\n{record['text']}\n</posting>\n"
    key = normalize_company(company)
    known = conn.execute("SELECT co.name, co.title, co.relationship FROM contacts co JOIN companies c ON c.id=co.company_id"
                         " WHERE c.normalized_name=?", (key,)).fetchall()
    if known:
        request += "\nPeople already in her contact log at this company:\n" + "\n".join(f"- {r['name']}, {r['title']} ({r['relationship']})" for r in known)
    earlier = conn.execute("SELECT a.title, a.applied_at, a.status FROM applications a JOIN companies c ON c.id=a.company_id"
                           " WHERE c.normalized_name=?", (key,)).fetchall()
    if earlier:
        request += ("\nShe has applied here before. The brief and the draft must take this into account:\n"
                    + "\n".join(f"- {r['title']}, {r['applied_at'][:10]}: {r['status']}" for r in earlier))
    system = f"{prompt('connector')}\n\n# Candidate profile\n\n{profile_for_llm(profile)}" + language_guide("de")  # drafts are German
    text = llm.text("writing", system, request, web_search=10, blocked_domains=BLOCKED_DOMAINS)
    NETWORKING_DIR.mkdir(parents=True, exist_ok=True)
    out = NETWORKING_DIR / f"{date.today()}_{_slug(company)}.md"
    out.write_text(f"<!-- Draft only. Read, edit, send by hand, then run `connector log`. -->\n\n{text}\n", encoding="utf-8")
    return out


def log_outreach(conn: sqlite3.Connection, *, name: str, company: str, kind: str, summary: str, title: str | None = None,
                 direction: str = "out", follow_up_days: int | None = 7, occurred: str | None = None) -> int:
    """Records what she actually sent (or received). The only way anything enters the outreach log."""
    company_id = db.get_or_create_company(conn, company)
    contact_id = db.get_or_create_contact(conn, name, company_id, title=title, source="connector log")
    when = occurred or date.today().isoformat()
    follow_up = (date.fromisoformat(when) + timedelta(days=follow_up_days)).isoformat() if follow_up_days and direction == "out" else None
    interaction = db.add_interaction(conn, contact_id=contact_id, kind=kind, direction=direction, occurred_at=when,
                                     summary=summary, follow_up_on=follow_up)
    conn.commit()
    return interaction


def follow_ups_due(conn: sqlite3.Connection, today: str | None = None) -> list[sqlite3.Row]:
    """Follow-ups that have come due, unless that person has replied or been contacted again since."""
    return conn.execute(
        "SELECT i.*, c.name, co.name AS company FROM interactions i JOIN contacts c ON c.id=i.contact_id"
        " LEFT JOIN companies co ON co.id=c.company_id WHERE i.follow_up_on <= ? AND NOT EXISTS"
        " (SELECT 1 FROM interactions later WHERE later.contact_id=i.contact_id AND later.occurred_at > i.occurred_at)"
        " ORDER BY i.follow_up_on", (today or date.today().isoformat(),)).fetchall()


# --- Curator -----------------------------------------------------------------------------------


def run_curator(llm: LLM, today: date | None = None) -> Path:
    today = today or date.today()
    path = MARKET_INSIGHTS_DIR / "gap_list.yaml"
    if not path.exists():
        raise FileNotFoundError("no gap list yet: run `market run` first")
    months = llm.cfg.get("curator_runway_months", 3)
    gaps = yaml.safe_load(path.read_text(encoding="utf-8"))
    gaps["gaps"] = gaps["gaps"][:10]
    request = (f"Today is {today}. Runway: {months} months from today. She lives in Zurich.\n\n"
               f"Gap list:\n{yaml.safe_dump(gaps, allow_unicode=True, sort_keys=False)}")
    out = MARKET_INSIGHTS_DIR / f"{today}_curator.md"
    out.write_text(llm.text("judgement", prompt("curator"), request, web_search=15), encoding="utf-8")
    return out


# --- Strategist --------------------------------------------------------------------------------


def _stage_counts(statuses: list[str]) -> dict:
    return {"applied": len(statuses), "replied": sum(s in _REPLIED for s in statuses),
            "screening_or_better": sum(s in _SCREEN_PLUS for s in statuses),
            "interview_or_better": sum(s in _INTERVIEW_PLUS for s in statuses),
            "offer": sum(s in {"offer", "accepted"} for s in statuses)}


def funnel(conn: sqlite3.Connection) -> dict:
    """Conversion by stage and channel. The September batch is kept apart: it was the failed hypothesis."""
    rows = conn.execute("SELECT a.app_key, a.channel, a.status, c.kind FROM applications a JOIN companies c ON c.id=a.company_id").fetchall()
    september = [r for r in rows if r["app_key"].startswith(SEPTEMBER_PREFIX)]
    current = [r for r in rows if not r["app_key"].startswith(SEPTEMBER_PREFIX)]

    def by_channel(group: list[sqlite3.Row]) -> dict:
        channels: dict[str, list[str]] = {}
        for row in group:
            channels.setdefault(channel_group(row["channel"], row["kind"]), []).append(row["status"])
        return {k: _stage_counts(v) for k, v in channels.items()}

    return {"september_batch": _stage_counts([r["status"] for r in september]), "september_by_channel": by_channel(september),
            "since_engine": _stage_counts([r["status"] for r in current]), "since_engine_by_channel": by_channel(current)}


def _shortlist(conn: sqlite3.Connection, limit: int = 20) -> list[dict]:
    rows = conn.execute(
        "SELECT j.id, j.title, COALESCE(c.name, a.name) company, s.score, s.verdict, s.rationale FROM jobs j"
        " JOIN scores s ON s.job_id=j.id LEFT JOIN companies c ON c.id=j.company_id LEFT JOIN companies a ON a.id=j.agency_id"
        " WHERE j.status='shortlisted' AND s.verdict IN ('apply','stretch') ORDER BY s.score DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def _document_state() -> dict:
    """What already exists, so the plan doesn't ask for it again."""
    folders = sorted(p.name for p in TAILORED_DOCUMENTS_DIR.iterdir() if p.is_dir()) if TAILORED_DOCUMENTS_DIR.exists() else []
    return {"master_cv_built": any((TAILORED_DOCUMENTS_DIR / "master_cv_en").glob("*.pdf")),
            "linkedin_texts_written": any((TAILORED_DOCUMENTS_DIR / "linkedin_profile").glob("linkedin_profile_*.md")),
            "tailored_folders": [f for f in folders if f[:2] == "20"]}


def _scout_state() -> dict:
    config = yaml.safe_load(SCOUT_CONFIG.read_text(encoding="utf-8")) if SCOUT_CONFIG.exists() else {}
    return {"alert_query": config.get("gmail_query"), "gmail_connected": (DATABASE_PATH.parent / "gmail_token.json").exists(),
            "watchlist": [c["name"] for c in config.get("watchlist", [])],
            "agencies_listed_not_yet_contacted": [a["name"] for a in config.get("agencies", []) if not a.get("last_contact")]}


def planning_facts(conn: sqlite3.Connection) -> dict:
    outreach = conn.execute(
        "SELECT i.occurred_at, i.kind, i.direction, i.summary, c.name, co.name company FROM interactions i JOIN contacts c ON c.id=i.contact_id"
        " LEFT JOIN companies co ON co.id=c.company_id WHERE i.kind != 'application_event' ORDER BY i.occurred_at DESC LIMIT 30").fetchall()
    listings = Counter(r["triage"] for r in conn.execute("SELECT triage FROM listings WHERE status='new'"))
    agencies = conn.execute("SELECT COUNT(*) FROM contacts c JOIN companies co ON co.id=c.company_id WHERE co.kind='agency'").fetchone()[0]
    return {"funnel": funnel(conn), "shortlist": _shortlist(conn), "listings_waiting": dict(listings),
            "outreach_log": [dict(r) for r in outreach], "agency_contacts": agencies,
            "documents": _document_state(), "scout": _scout_state(),
            "follow_ups_due": [{"name": r["name"], "company": r["company"], "due": r["follow_up_on"]} for r in follow_ups_due(conn)]}


def run_strategist(conn: sqlite3.Connection, llm: LLM, today: date | None = None) -> Path:
    today = today or date.today()
    WEEKLY_PLAN_DIR.mkdir(parents=True, exist_ok=True)
    profile = yaml.safe_load(PROFILE_PATH.read_text(encoding="utf-8"))
    targets = {k: profile.get("targets", {}).get(k) for k in ("german", "availability")}
    parts = [f"Today is {today}.", "Facts from the tracker:", json.dumps(planning_facts(conn), ensure_ascii=False, indent=1),
             f"Her stated plans:\n{yaml.safe_dump(targets, allow_unicode=True)}"]
    sources = [("September diagnosis", DIAGNOSIS_DIR / "diagnosis_report.md"), ("Gap list", MARKET_INSIGHTS_DIR / "gap_list.yaml")]
    earlier = [p for p in sorted(WEEKLY_PLAN_DIR.glob("20*.md")) if p.stem != today.isoformat()]
    if earlier:
        sources.append(("Last week's plan", earlier[-1]))
    for label, path in sources:
        parts.append(f"<{label}>\n{path.read_text(encoding='utf-8')}\n</{label}>" if path.exists() else f"{label}: not available yet.")
    out = WEEKLY_PLAN_DIR / f"{today}.md"
    out.write_text(llm.text("judgement", prompt("strategist"), "\n\n".join(parts)), encoding="utf-8")
    return out
