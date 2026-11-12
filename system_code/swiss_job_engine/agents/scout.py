"""Scout: finds Swiss data roles without scraping job boards.

- Job-alert emails (Gmail API, read-only) carry only title, company, city and link, so they become
  `listings`, filtered by title. Full postings are added by hand with `postings add`.
- Official career feeds (Greenhouse, Lever, SmartRecruiters public APIs) carry the full text, so
  they go straight into the posting store.
Nothing here logs in to, or fetches pages from, LinkedIn or a job board.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import re
import sqlite3
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from swiss_job_engine.agents.llm import LLM, STR, arr, obj, prompt
from swiss_job_engine.database import queries as db
from swiss_job_engine.job_postings.ingest import IngestResult, PostingStore, ingest_posting, ingest_posting_file
from swiss_job_engine.job_postings.role_classification import role_family
from swiss_job_engine.job_postings.text_normalization import normalize_company
from swiss_job_engine.paths import DATABASE_PATH, JOB_POSTINGS_DIR

CONFIG_PATH = JOB_POSTINGS_DIR / "scout_config.yaml"
TO_ADD_DIR = JOB_POSTINGS_DIR / "to_add"
DEFAULT_GMAIL_QUERY = "from:(jobmail@jobs.ch OR info@jobs.ch OR jobs@mail.xing.com OR jobup.ch OR ostjob.ch OR jobalerts-noreply@linkedin.com OR indeed.com) newer_than:3d"
EXCLUDED_FAMILIES = {"data_scientist", "ml_engineer", "data_engineer", "ops_coordinator"}
_TOO_SENIOR = re.compile(r"\b(principal|head of|director|chief|vp|vice president|leiter(?:in)? )\b", re.I)
_TOO_JUNIOR = re.compile(r"\b(junior|graduate|trainee|intern|internship|praktik\w*|working student|werkstudent\w*|lehrling|lernende\w*)\b", re.I)
_RELEVANT = re.compile(r"data|daten|analy|insight|\bbi\b|business intelligence|reporting|controlling|kpi|demand plan|supply plan|bedarfsplan", re.I)
_ANALYST_TITLE = re.compile(r"analyst|analytiker|analytics|analyse", re.I)
_JOB_URL = re.compile(
    r"https?://[^\s<>\"]*(?:jobs\.ch/[^\s<>\"]*vacancies/detail|jobup\.ch/[^\s<>\"]*detail|jobscout24\.ch/[^\s<>\"]*(?:job|detail)"
    r"|ostjob\.ch/[^\s<>\"]*job|xing\.com/jobs/|linkedin\.com/(?:comm/)?jobs/view|indeed\.[a-z.]+/[^\s<>\"]*(?:viewjob|rc/clk|pagead/clk))[^\s<>\"]*", re.I)


@dataclass
class Listing:
    title: str
    company: str
    location: str
    url: str
    source: str


def canonical_url(url: str) -> str:
    """Removes the tracking parameters (they include a personal user id). Click-tracker links keep theirs: it's all they have."""
    parts = urlsplit(url)
    return url if len(parts.path.rstrip("/")) < 8 else f"{parts.scheme}://{parts.netloc}{parts.path}"


def listing_key(item: "Listing") -> str:
    """Same job, same key. Tracker links differ per email and share a path, so those compare title and company."""
    parts = urlsplit(item.url)
    path = parts.path.rstrip("/").lower()
    identity = f"{parts.netloc.lower()}{path}" if len(path) >= 8 else f"{item.title}|{item.company}".lower()
    return hashlib.sha1(identity.encode()).hexdigest()


def html_to_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
    raw = re.sub(r'(?is)<a\b[^>]*href="([^"]+)"[^>]*>(.*?)</a>', lambda m: f"\n{m.group(2)}\n{m.group(1)}\n", raw)
    raw = re.sub(r"(?i)<(br|/p|/div|/tr|/li|/h\d)\b[^>]*>", "\n", raw)
    return html.unescape(re.sub(r"<[^>]+>", " ", raw))


def parse_alert_text(text: str, source: str = "email") -> list[Listing]:
    """Two real formats: 'Title - link' or a title on the line before the link; 'Company, City' on the line after."""
    lines = [ln.strip() for ln in html.unescape(text).splitlines() if ln.strip()]
    found: dict[str, Listing] = {}
    for i, line in enumerate(lines):
        match = _JOB_URL.search(line)
        if not match:
            continue
        same_line = line[: match.start()].strip(" -–|:")
        if not same_line and i == 0:
            continue
        title = same_line or lines[i - 1]
        after = lines[i + 1] if i + 1 < len(lines) else ""
        if "://" in after or after.startswith(">>"):
            after = ""
        parts = re.split(r"\s+·\s+|,\s+(?=[^,]*$)", after, maxsplit=1)
        company, location = (parts + [""])[:2]
        if "://" in title or len(title) < 4:
            continue
        item = Listing(title, company, location, canonical_url(match.group(0)), source)
        found.setdefault(listing_key(item), item)
    return list(found.values())


def excluded_family(title: str, family: str) -> bool:
    """A mixed title such as 'Data Analyst / Data Scientist' is still an analyst role: only the posting can tell."""
    return family in EXCLUDED_FAMILIES and not (_ANALYST_TITLE.search(title) and family != "bi_engineer")


def triage(title: str) -> tuple[str, str]:
    """Title-only filter. 'skip' is only for clear mismatches: a title can't prove a good fit."""
    family = role_family(title)
    if excluded_family(title, family):
        return "skip", f"excluded family: {family}"
    if family in EXCLUDED_FAMILIES:
        return "open", f"mixed title, read the posting: also {family}"
    if _TOO_SENIOR.search(title):
        return "skip", "title above target level"
    if _TOO_JUNIOR.search(title):
        return "skip", "title below target level"
    if family == "other":
        return ("maybe", "unclear from title") if _RELEVANT.search(title) else ("skip", "not a data or analytics title")
    return ("maybe", "consulting: stretch at most") if family == "consulting" else ("open", family)


def is_data_market(title: str) -> bool:
    """Worth storing for the market statistics, even if the role isn't one she'd apply to."""
    return role_family(title) not in ("other", "consulting", "ops_coordinator") or bool(_RELEVANT.search(title))


def load_config() -> dict:
    config = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) if CONFIG_PATH.exists() else {}
    for entry in config.get("watchlist", []) + config.get("agencies", []):
        if not isinstance(entry["name"], str):  # YAML reads a bare On, Yes or No as true/false
            raise ValueError(f"{CONFIG_PATH.name}: put quotes around the company name that YAML read as {entry['name']!r}")
    return config


def _agency_names(config: dict) -> set[str]:
    return {normalize_company(a["name"]) for a in config.get("agencies", [])}


def store_listings(conn: sqlite3.Connection, listings: list[Listing], config: dict | None = None) -> int:
    agencies = _agency_names(config or {})
    new = 0
    for item in listings:
        verdict, note = triage(item.title)
        cur = conn.execute(
            "INSERT OR IGNORE INTO listings (url_key, title, company, location, url, source, is_agency, triage, triage_note)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (listing_key(item), item.title, item.company, item.location, item.url, item.source,
             int(normalize_company(item.company) in agencies), verdict, note))
        new += cur.rowcount
    conn.commit()
    return new


def listings_from_email(llm: LLM, text: str, source: str, rich_text: str = "") -> list[Listing]:
    """Deterministic parser first; the cheap model only for formats it can't read.

    `rich_text` is the HTML part as text: some boards (JobScout24) leave the job titles out of the plain part.
    """
    parsed = parse_alert_text(text, source) or parse_alert_text(rich_text, source)
    body = rich_text or text
    if parsed or "://" not in body:
        return parsed
    schema = obj(jobs=arr(obj(title=STR, company=STR, location=STR, url=STR)))
    result = llm.json("extraction", prompt("extract_listings"), f"<email>\n{body[:40000]}\n</email>", schema)
    return [Listing(j["title"], j["company"], j["location"], canonical_url(j["url"]), source)
            for j in result["jobs"] if j["url"].startswith("http") and j["title"]]


# --- Gmail (read-only) -----------------------------------------------------------------------


def _gmail_service():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    scopes = ["https://www.googleapis.com/auth/gmail.readonly"]
    folder = DATABASE_PATH.parent
    token, secrets = folder / "gmail_token.json", folder / "gmail_credentials.json"
    creds = Credentials.from_authorized_user_file(str(token), scopes) if token.exists() else None
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    elif not creds or not creds.valid:
        creds = InstalledAppFlow.from_client_secrets_file(str(secrets), scopes).run_local_server(port=0)
    token.write_text(creds.to_json(), encoding="utf-8")
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def _body_text(payload: dict) -> tuple[str, str]:
    """(plain-text part, HTML part converted to text)."""
    parts, plain, rich = [payload], "", ""
    while parts:
        part = parts.pop()
        parts.extend(part.get("parts", []))
        data = part.get("body", {}).get("data")
        if data:
            decoded = base64.urlsafe_b64decode(data).decode("utf-8", "replace")
            if part.get("mimeType") == "text/plain":
                plain += decoded
            elif part.get("mimeType") == "text/html":
                rich += decoded
    return plain, html_to_text(rich)


def gmail_available() -> bool:
    folder = DATABASE_PATH.parent
    return (folder / "gmail_token.json").exists() or (folder / "gmail_credentials.json").exists()


def scan_gmail(conn: sqlite3.Connection, llm: LLM, config: dict) -> tuple[int, int]:
    service = _gmail_service()
    query = config.get("gmail_query", DEFAULT_GMAIL_QUERY)
    found = service.users().messages().list(userId="me", q=query, maxResults=100).execute().get("messages", [])
    total = new = 0
    for ref in found:
        msg = service.users().messages().get(userId="me", id=ref["id"], format="full").execute()
        headers = {h["name"].lower(): h["value"] for h in msg["payload"].get("headers", [])}
        source = re.sub(r".*@", "", headers.get("from", "email")).strip("> ")
        plain, rich = _body_text(msg["payload"])
        listings = listings_from_email(llm, plain, source, rich)
        total += len(listings)
        new += store_listings(conn, listings, config)
    return total, new


# --- official career feeds ---------------------------------------------------------------------


def _get_json(url: str) -> dict | list:
    request = urllib.request.Request(url, headers={"User-Agent": "swiss-job-engine (personal job search)"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def fetch_feed(feed: dict) -> list[dict]:
    """Normalised postings from one official feed: title, url, location, text."""
    kind, board = feed["type"], feed["board"]
    if kind == "greenhouse":
        data = _get_json(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true")
        return [{"title": j["title"], "url": j["absolute_url"], "location": j.get("location", {}).get("name", ""),
                 "text": html_to_text(html.unescape(j.get("content", "")))} for j in data["jobs"]]
    if kind == "lever":
        data = _get_json(f"https://api.lever.co/v0/postings/{board}?mode=json")
        return [{"title": j["text"], "url": j["hostedUrl"], "location": j.get("categories", {}).get("location", ""),
                 "text": j.get("descriptionPlain", "")} for j in data]
    if kind == "smartrecruiters":
        base = f"https://api.smartrecruiters.com/v1/companies/{board}/postings"
        out = []
        for j in _get_json(f"{base}?limit=100").get("content", []):
            loc = j.get("location", {})
            if loc.get("country", "").lower() != "ch":
                continue
            detail = _get_json(f"{base}/{j['id']}")
            sections = detail.get("jobAd", {}).get("sections", {})
            body = "\n\n".join(html_to_text(s.get("text", "")) for s in sections.values())
            out.append({"title": j["name"], "url": detail.get("postingUrl", ""), "location": loc.get("city", ""), "text": body})
        return out
    raise ValueError(f"unknown feed type: {kind}")


_SWISS = re.compile(r"\b(switzerland|schweiz|suisse|svizzera|z[uü]rich|zurich|basel|bern|geneva|gen[eè]ve|lausanne|luzern|lucerne|zug|winterthur|st\.? gallen|schlieren|aarau|baden)\b", re.I)


def scan_feeds(conn: sqlite3.Connection, store: PostingStore, config: dict) -> list[str]:
    report = []
    for company in config.get("watchlist", []):
        feed = company.get("feed")
        if not feed:
            continue
        try:
            postings = fetch_feed(feed)
        except Exception as exc:  # one broken feed must not stop the daily run
            report.append(f"{company['name']}: feed failed ({type(exc).__name__}: {exc})")
            continue
        swiss = [p for p in postings if _SWISS.search(p["location"]) and p["text"].strip() and is_data_market(p["title"])]
        added = 0
        for p in swiss:
            res = ingest_posting(conn, store, text=p["title"] + "\n" + p["location"] + "\n\n" + p["text"], title=p["title"],
                                 company=company["name"], source=f"{feed['type']} feed", source_url=p["url"],
                                 date_found=db.utcnow()[:10])
            added += res.status != "exact_duplicate"
            conn.execute("UPDATE jobs SET location=? WHERE id=?", (p["location"], res.job_id))  # the feed knows better than a text search
        db.get_or_create_company(conn, company["name"], kind="direct", on_watchlist=1)
        report.append(f"{company['name']}: {len(postings)} postings in feed, {len(swiss)} data roles in Switzerland, {added} new")
    conn.commit()
    return report


# --- adding a posting by hand ------------------------------------------------------------------


def add_posting_text(conn: sqlite3.Connection, store: PostingStore, llm: LLM, path: Path, url: str | None = None) -> IngestResult:
    """A text file with the header format, or simply the pasted posting (the cheap model reads the title and employer)."""
    raw = path.read_text(encoding="utf-8")
    if re.match(r"\s*COMPANY:", raw):
        return ingest_posting_file(conn, store, path)
    schema = obj(title=STR, employer=STR, agency=STR, source=STR)
    meta = llm.json("extraction", prompt("extract_posting"), f"<posting>\n{raw}\n</posting>", schema, max_tokens=2000)
    return ingest_posting(conn, store, text=raw.strip(), title=meta["title"] or path.stem, company=meta["employer"] or None,
                          agency=meta["agency"] or None, source=meta["source"] or "pasted", source_url=url,
                          date_found=db.utcnow()[:10], origin=path.name)
