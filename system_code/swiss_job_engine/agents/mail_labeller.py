"""Mail Labeller: sorts job-search email threads into two Gmail labels.

It reads email metadata and adds labels. It never sends, deletes, archives, moves or marks anything:
the only write call in this module is `threads().modify` with `addLabelIds`. It uses its own Gmail
permission (token file) so the Scout's alert reading stays read-only.
"""

from __future__ import annotations

from dataclasses import dataclass

from swiss_job_engine.agents.llm import LLM, STR, arr, obj, prompt

LABELS = {"applications": "JobEngine/Applications", "networking": "JobEngine/Networking"}
CATEGORIES = ["applications", "networking", "other"]
# Adding labels to messages needs gmail.modify (gmail.labels only manages the label list itself).
SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]
TOKEN_FILE = "gmail_token_labels.json"

_NOT_LABELLED = " ".join(f"-label:{name.replace('/', '-')}" for name in LABELS.values())
CANDIDATE_QUERIES = [
    '(subject:(application OR applying OR Bewerbung OR candidatura OR interview OR Vorstellungsgespräch) OR '
    '"thank you for applying" OR "your application" OR "Ihre Bewerbung" OR "deine Bewerbung" OR unfortunately '
    'OR leider OR Absage OR "other candidates" OR "not to proceed")',
    "in:sent",
    "category:personal -in:sent",
    '(from:inmail-hit-reply@linkedin.com OR referral OR Empfehlung OR indicação OR "coffee chat")',
]


@dataclass
class Thread:
    id: str
    sender: str
    to: str
    subject: str
    date: str
    snippet: str
    messages: int


def gmail_service():
    from swiss_job_engine import gmail_auth

    return gmail_auth.service(TOKEN_FILE, SCOPES)


def find_candidates(service, days: int, limit: int = 200) -> list[Thread]:
    """Unlabelled threads from the last `days` days that could be about applications or networking."""
    ids: list[str] = []
    for base in CANDIDATE_QUERIES:
        q = f"newer_than:{days}d {_NOT_LABELLED} ({base})"
        for t in service.users().threads().list(userId="me", q=q, maxResults=100).execute().get("threads", []):
            if t["id"] not in ids:
                ids.append(t["id"])
    threads = []
    for tid in ids[:limit]:
        data = service.users().threads().get(userId="me", id=tid, format="metadata",
                                             metadataHeaders=["From", "To", "Subject", "Date"]).execute()
        msgs = data.get("messages", [])
        first, last = msgs[0], msgs[-1]
        head = {h["name"].lower(): h["value"] for h in first["payload"].get("headers", [])}
        last_head = {h["name"].lower(): h["value"] for h in last["payload"].get("headers", [])}
        threads.append(Thread(tid, last_head.get("from", head.get("from", "")), head.get("to", ""),
                              head.get("subject", ""), last_head.get("date", ""), last.get("snippet", "")[:300], len(msgs)))
    return threads


def classify(llm: LLM, threads: list[Thread], batch: int = 40) -> dict[str, tuple[str, str]]:
    """thread id -> (category, reason). Cheap model; unknown or missing answers count as 'other'."""
    schema = obj(results=arr(obj(id=STR, category={"type": "string", "enum": CATEGORIES}, reason=STR)))
    out: dict[str, tuple[str, str]] = {}
    for i in range(0, len(threads), batch):
        chunk = threads[i:i + batch]
        listing = "\n\n".join(f"id: {t.id}\nfrom: {t.sender}\nto: {t.to}\nsubject: {t.subject}\ndate: {t.date}\n"
                              f"messages: {t.messages}\nsnippet: {t.snippet}" for t in chunk)
        result = llm.json("extraction", prompt("mail_labeller"), f"<threads>\n{listing}\n</threads>", schema)
        known = {t.id for t in chunk}
        for r in result["results"]:
            if r["id"] in known:
                out[r["id"]] = (r["category"], r["reason"])
    return {t.id: out.get(t.id, ("other", "not classified")) for t in threads}


def ensure_labels(service) -> dict[str, str]:
    """category -> Gmail label id, creating the two labels if they don't exist yet."""
    existing = {lab["name"]: lab["id"] for lab in service.users().labels().list(userId="me").execute().get("labels", [])}
    ids = {}
    for category, name in LABELS.items():
        if name not in existing:
            created = service.users().labels().create(userId="me", body={
                "name": name, "labelListVisibility": "labelShow", "messageListVisibility": "show"}).execute()
            existing[name] = created["id"]
        ids[category] = existing[name]
    return ids


def apply_labels(service, plan: dict[str, str], label_ids: dict[str, str]) -> int:
    """Add the label for each thread's category. Returns how many threads were labelled."""
    done = 0
    for tid, category in plan.items():
        if category in label_ids:
            service.users().threads().modify(userId="me", id=tid, body={"addLabelIds": [label_ids[category]]}).execute()
            done += 1
    return done
