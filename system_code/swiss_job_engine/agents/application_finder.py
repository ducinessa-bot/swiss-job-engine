"""Application Finder: applications she sent outside the engine (LinkedIn Easy Apply, company sites).

It reads Gmail with the Scout's read-only permission, looks for "your application was sent" /
"thank you for applying" emails and her own sent applications, extracts company, role and date with
the cheap model, and lists the ones that are not in the Excel tracker yet. Nothing is added until she
confirms; nothing in Gmail changes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from email.utils import parsedate_to_datetime

from swiss_job_engine.agents.llm import LLM, STR, arr, obj, prompt

# Read-only: the same token the Scout uses for job alerts.
TOKEN_FILE = "gmail_token.json"
SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]

QUERIES = [
    # LinkedIn Easy Apply confirmations
    'from:jobs-noreply@linkedin.com subject:("application was sent" OR "Bewerbung wurde" OR "candidatura foi enviada")',
    # Company and ATS confirmations (Workday, SuccessFactors, Greenhouse, ...)
    '-from:me ("thank you for applying" OR "thanks for applying" OR "thank you for your application" OR '
    '"we have received your application" OR "application received" OR "received your application" OR '
    '"Vielen Dank für Ihre Bewerbung" OR "Vielen Dank für deine Bewerbung" OR "Eingang Ihrer Bewerbung" OR '
    '"Eingangsbestätigung" OR "Bewerbung erhalten")',
    # Applications she sent by email herself
    'in:sent subject:(application OR applying OR Bewerbung OR candidatura) has:attachment',
]

CHANNELS = ["easy_apply", "company_ats", "agency_direct", "email", "other"]


@dataclass
class Mail:
    id: str
    sender: str
    to: str
    subject: str
    date: str          # YYYY-MM-DD of the first message
    snippet: str
    body: str = ""     # start of the plain-text body (LinkedIn confirmations only)


@dataclass
class Found:
    thread_id: str
    company: str
    title: str
    applied: str       # YYYY-MM-DD
    channel: str
    location: str
    subject: str
    link: str = ""


def gmail_service():
    from swiss_job_engine import gmail_auth

    return gmail_auth.service(TOKEN_FILE, SCOPES)


def _day(header_date: str) -> str:
    try:
        return parsedate_to_datetime(header_date).date().isoformat()
    except (TypeError, ValueError):
        return ""


def find_mails(service, days: int, limit: int = 300) -> list[Mail]:
    ids: list[str] = []
    for base in QUERIES:
        page = None
        while True:
            res = service.users().threads().list(userId="me", q=f"newer_than:{days}d ({base})", maxResults=100,
                                                 pageToken=page).execute()
            ids += [t["id"] for t in res.get("threads", []) if t["id"] not in ids]
            page = res.get("nextPageToken")
            if not page or len(ids) >= limit:
                break
    mails = []
    for tid in ids[:limit]:
        data = service.users().threads().get(userId="me", id=tid, format="metadata",
                                             metadataHeaders=["From", "To", "Subject", "Date"]).execute()
        first = data.get("messages", [{}])[0]
        head = {h["name"].lower(): h["value"] for h in first.get("payload", {}).get("headers", [])}
        body = ""
        if "linkedin.com" in head.get("from", "").lower() and first.get("id"):
            full = service.users().messages().get(userId="me", id=first["id"], format="full").execute()
            body = _plain_text(full.get("payload", {}))
        mails.append(Mail(tid, head.get("from", ""), head.get("to", ""), head.get("subject", ""),
                          _day(head.get("date", "")), first.get("snippet", "")[:400], body))
    return mails


def _plain_text(payload: dict) -> str:
    import base64

    if payload.get("mimeType") == "text/plain" and payload.get("body", {}).get("data"):
        return base64.urlsafe_b64decode(payload["body"]["data"]).decode("utf-8", "replace")
    for part in payload.get("parts", []) or []:
        text = _plain_text(part)
        if text:
            return text
    return ""


_JOB_LINK = re.compile(r"linkedin\.com/comm/jobs/view/(\d+)")


def parse_linkedin(mail: Mail) -> Found | None:
    """LinkedIn Easy Apply confirmation: 'Your application was sent to X', then title, company, location,
    'View job: <link>'. Everything after 'Applied on' is 'similar jobs' and is ignored."""
    text = re.split(r"Applied on|Now, take these next steps|View similar jobs", mail.body)[0]
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines or not re.match(r"(?i)your application was sent to", lines[0]):
        return None
    rest = [ln for ln in lines[1:] if not ln.startswith("-")]
    view = next((i for i, ln in enumerate(rest) if ln.lower().startswith("view job")), len(rest))
    info = rest[:view]
    if len(info) < 2:
        return None
    m = _JOB_LINK.search(text)
    return Found(mail.id, info[1], info[0], mail.date, "easy_apply", info[2] if len(info) > 2 else "", mail.subject,
                 f"https://www.linkedin.com/jobs/view/{m.group(1)}/" if m else "")


def extract(llm: LLM, mails: list[Mail], batch: int = 40) -> list[Found]:
    """One entry per real application (confirmations and her own sent applications); the rest is dropped."""
    schema = obj(results=arr(obj(id=STR, is_application={"type": "boolean"}, company=STR, title=STR,
                                 channel={"type": "string", "enum": CHANNELS}, location=STR)))
    out: list[Found] = []
    rest: list[Mail] = []
    for m in mails:  # LinkedIn confirmations have a fixed layout: read them directly, free and exact
        f = parse_linkedin(m) if m.body else None
        if f:
            out.append(f)
        else:
            rest.append(m)
    mails = rest
    for i in range(0, len(mails), batch):
        chunk = {m.id: m for m in mails[i:i + batch]}
        listing = "\n\n".join(f"id: {m.id}\nfrom: {m.sender}\nto: {m.to}\nsubject: {m.subject}\ndate: {m.date}\n"
                              f"snippet: {m.snippet}" for m in chunk.values())
        result = llm.json("extraction", prompt("application_finder"), f"<emails>\n{listing}\n</emails>", schema)
        for r in result["results"]:
            m = chunk.get(r["id"])
            if m and r["is_application"] and r["company"].strip() and r["title"].strip():
                out.append(Found(m.id, r["company"].strip(), r["title"].strip(), m.date, r["channel"],
                                 r["location"].strip(), m.subject))
    return dedupe(out)


# --- matching against the tracker -------------------------------------------------------------

_SUFFIX = re.compile(r"\b(ag|sa|gmbh|ltd|plc|inc|llc|group|holding|schweiz|switzerland|suisse|ch)\b")
_GENDER = re.compile(r"\((?:m|w|f|d|x|h|n)(?:\s*/\s*(?:m|w|f|d|x|h|n))+\)|\b\d{2,3}\s*-?\s*\d{0,3}\s*%")


def norm_company(name: str) -> str:
    s = re.sub(r"[^a-z0-9äöüéèàç ]", " ", name.lower())
    return " ".join(_SUFFIX.sub(" ", s).split())


def title_words(title: str) -> set[str]:
    s = _GENDER.sub(" ", title.lower())
    return {w for w in re.findall(r"[a-zäöüéèàç0-9]+", s) if len(w) > 2}


def same_application(company_a: str, title_a: str, company_b: str, title_b: str) -> bool:
    ca, cb = norm_company(company_a), norm_company(company_b)
    if not ca or not cb or not (ca == cb or ca in cb or cb in ca):
        return False
    ta, tb = title_words(title_a), title_words(title_b)
    if not ta or not tb:
        return True  # same company, title unreadable: treat as the same to avoid a duplicate row
    return len(ta & tb) / min(len(ta), len(tb)) >= 0.6


def dedupe(items: list[Found]) -> list[Found]:
    kept: list[Found] = []
    for f in sorted(items, key=lambda x: x.applied):
        if not any(same_application(f.company, f.title, k.company, k.title) for k in kept):
            kept.append(f)
    return kept


def missing_from(found: list[Found], tracked: list[tuple[str, str]]) -> list[Found]:
    """Applications not yet in the tracker (tracked = (company, title) pairs from Excel and the database)."""
    return [f for f in found if not any(same_application(f.company, f.title, c, t) for c, t in tracked)]


def tracked_pairs(excel_path, conn) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    if excel_path.exists():
        import openpyxl

        from swiss_job_engine.database.excel_tracker import FIRST_ROW, SHEET

        ws = openpyxl.load_workbook(excel_path, read_only=True)[SHEET]
        for row in ws.iter_rows(min_row=FIRST_ROW, min_col=3, max_col=4, values_only=True):
            if row[0]:
                pairs.append((str(row[0]), str(row[1] or "")))
    for r in conn.execute("SELECT c.name AS company, a.title FROM applications a JOIN companies c ON c.id = a.company_id"):
        pairs.append((r["company"], r["title"]))
    return pairs
