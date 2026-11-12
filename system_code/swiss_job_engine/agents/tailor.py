"""Tailor + Critic: a CV and cover letter for one job, reviewed before she sees them.

Tailor writes wording only; facts are filled in from the profile by the CV builder. Every output
goes through automatic checks (numbers traced to the profile, PDF re-read like an ATS, page limits)
and then the adversarial Critic. Failures go back to the Tailor, up to a set number of rounds.
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import pdfplumber
import yaml

from swiss_job_engine.agents.llm import BOOL, LLM, STR, arr, obj, profile_for_llm, prompt
from swiss_job_engine.agents.scorer import _company_name
from swiss_job_engine.database import queries as db
from swiss_job_engine.documents.cover_letter import render_cover_letter
from swiss_job_engine.documents.cv_content import _numbers, _source_texts, _with_rounding, check_traceability, load_cv_content, normalise_numbers
from swiss_job_engine.documents.cv_pdf import render_cv_pdf
from swiss_job_engine.job_postings.ingest import PostingStore
from swiss_job_engine.parsing.cv_parser import load_cv_pdf
from swiss_job_engine.paths import EVIDENCE_DIR, TAILORED_DOCUMENTS_DIR

MASTER_CONTENT = TAILORED_DOCUMENTS_DIR / "master_cv_en" / "cv_content.yaml"


def master_content_path(language: str, base: Path = TAILORED_DOCUMENTS_DIR) -> Path:
    """Baseline wording for the Tailor: master_cv_<lang>/cv_content.yaml when it exists, else the English one."""
    own = base / f"master_cv_{language}" / "cv_content.yaml"
    return own if own.exists() else base / "master_cv_en" / "cv_content.yaml"
ITEM = obj(text=STR, sources=arr(STR))
TAILOR_SCHEMA = obj(
    headline=STR, permit_statement=STR, summary=ITEM, skills=arr(obj(label=STR, items=STR)), languages=ITEM,
    experience=arr(obj(role=STR, title_descriptor=BOOL, show_team=BOOL, scope_text=STR, scope_sources=arr(STR), bullets=arr(ITEM))),
    education_notes=arr(obj(degree=STR, display_degree=STR, bullets=arr(ITEM))), footer=STR,
    cover_letter=obj(subject=STR, salutation=STR, paragraphs=arr(STR), closing=STR),
)
CRITIC_SCHEMA = obj(
    verdict={"type": "string", "enum": ["pass", "fail"]}, honesty_issues=arr(STR), keyword_gaps=arr(STR),
    convention_issues=arr(STR), language_issues=arr(STR), skim_impression=STR, honest_gaps=arr(STR), required_edits=arr(STR),
)


@dataclass
class TailorResult:
    folder: Path
    passed: bool
    rounds: int
    report: str


def _slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", plain).strip("_")[:40]


def to_content(draft: dict, language: str, master: dict) -> dict:
    """Tailor's JSON -> the CV content format, keeping the photo and declared derivations from the master CV."""
    experience = []
    for role in draft["experience"]:
        block: dict = {"role": role["role"], "title_descriptor": role["title_descriptor"], "show_team": role["show_team"],
                       "bullets": role["bullets"]}
        if role["scope_text"]:
            block["scope"] = {"text": role["scope_text"], "sources": role["scope_sources"]}
        experience.append(block)
    notes = {n["degree"]: {"display_degree": n["display_degree"] or n["degree"], "bullets": n["bullets"]} for n in draft["education_notes"]}
    return {"language": language, "headline": draft["headline"], "permit_statement": draft["permit_statement"],
            "photo": master.get("photo"), "summary": draft["summary"], "derived": master.get("derived") or {},
            "skills": draft["skills"], "languages": draft["languages"], "experience": experience,
            "education_notes": notes, "footer": draft["footer"]}


def letter_problems(letter: dict, language: str, profile: dict) -> list[str]:
    """Numbers in the letter must exist somewhere in the profile; the letter must fit one page."""
    pool = _with_rounding(_numbers(" ".join(_source_texts(profile).values()))) | {"10"}
    text = " ".join(letter["paragraphs"])
    problems = [f"cover letter: number '{n}' is not in the profile" for n in sorted(_numbers(normalise_numbers(text, language))) if n not in pool]
    if len(text.split()) > 330:
        problems.append("cover letter: too long for one page, cut it to under 300 words")
    return problems


def build_documents(draft: dict, language: str, folder: Path, profile: dict, master: dict) -> tuple[list[str], str]:
    """Write and check the files. Returns (problems, text of the CV as a parser reads it)."""
    folder.mkdir(parents=True, exist_ok=True)
    content_path = folder / "cv_content.yaml"
    content_path.write_text(yaml.safe_dump(to_content(draft, language, master), allow_unicode=True, sort_keys=False, width=100), encoding="utf-8")
    (folder / "cover_letter.yaml").write_text(yaml.safe_dump(draft["cover_letter"], allow_unicode=True, sort_keys=False, width=100), encoding="utf-8")
    try:
        content = load_cv_content(content_path, profile, EVIDENCE_DIR)
    except KeyError as exc:
        return [f"unknown role id {exc}: use the ids from the profile"], ""
    problems = check_traceability(content, profile) + letter_problems(draft["cover_letter"], language, profile)
    stem = content.name.replace(" ", "_")
    render_cv_pdf(content, folder / f"{stem}_CV_{language.upper()}.pdf")
    document = load_cv_pdf(folder / f"{stem}_CV_{language.upper()}.pdf")
    problems += [f"CV: {d}" for d in document.analysis.defects]
    if document.pages > 2:
        problems.append(f"CV is {document.pages} pages: cut it to 2")
    if len(document.analysis.roles) != len(content.roles):
        problems.append(f"CV: parser recovered {len(document.analysis.roles)} of {len(content.roles)} roles")
    ident = profile["identity"]
    links = ident.get("links", {})
    sender = [ident["address"]["value"], ident["phone"]["value"], ident["email"]["value"], links.get("linkedin", "")]
    letter_path = render_cover_letter(draft["cover_letter"], content.name, sender, language, folder / f"{stem}_Cover_Letter_{language.upper()}.pdf")
    with pdfplumber.open(letter_path) as pdf:
        letter_pages = len(pdf.pages)
    if letter_pages > 1:
        problems.append("cover letter runs over one page: shorten it")
    return problems, document.text


def review(llm: LLM, profile: dict, posting: str, cv_text: str, letter: dict) -> dict:
    system = f"{prompt('critic')}\n\n# Candidate profile (the only source of truth)\n\n{profile_for_llm(profile)}"
    letter_text = "\n\n".join([letter["subject"], letter["salutation"], *letter["paragraphs"], letter["closing"]])
    user = (f"{posting}\n\n<cv_as_parsed>\n{cv_text}\n</cv_as_parsed>\n\n<cover_letter>\n{letter_text}\n</cover_letter>\n\n"
            "Job titles, employer lines, dates, education and certificate lines are filled in from the profile by code and stay "
            "in their official English form, even in a German CV. Don't flag or edit them.")
    return llm.json("judgement", system, user, CRITIC_SCHEMA)


def _report(job_title: str, company: str, language: str, rounds: int, problems: list[str], verdict: dict | None) -> str:
    passed = not problems and bool(verdict) and verdict["verdict"] == "pass"
    lines = [f"# Critic report: {job_title} at {company}", "",
             f"**{'PASS' if passed else 'NOT PASSED: do not send without fixing the points below'}** after {rounds} round(s). Language: {language}.", ""]
    if problems:
        lines += ["## Automatic checks failed", *[f"- {p}" for p in problems], ""]
    if verdict:
        lines += ["## 30-second skim", verdict["skim_impression"], ""]
        for label, key in [("Honesty", "honesty_issues"), ("Missing keywords", "keyword_gaps"), ("Swiss conventions", "convention_issues"),
                           ("Language", "language_issues"), ("Required edits", "required_edits"),
                           ("Honest gaps (the documents can't close these; prepare for them)", "honest_gaps")]:
            if verdict[key]:
                lines += [f"## {label}", *[f"- {x}" for x in verdict[key]], ""]
    return "\n".join(lines)


def run_tailor(conn: sqlite3.Connection, store: PostingStore, llm: LLM, profile: dict, job_id: int, language: str | None = None) -> TailorResult:
    job = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if job is None:
        raise ValueError(f"no job with id {job_id}")
    record = json.loads((store.dir / f"{job['jd_id']}.json").read_text(encoding="utf-8"))
    language = language or (job["posting_language"] if job["posting_language"] in ("de", "en") else "en")
    company = _company_name(conn, job)
    folder = TAILORED_DOCUMENTS_DIR / f"{db.utcnow()[:10]}_{_slug(company)}_{_slug(job['title'])}"
    master_text = master_content_path(language).read_text(encoding="utf-8")
    master = yaml.safe_load(master_text)
    score = conn.execute("SELECT missing, matched FROM scores WHERE job_id=? ORDER BY id DESC LIMIT 1", (job_id,)).fetchone()
    posting = f"<posting>\nTitle: {job['title']}\nCompany: {company}\n\n{record['text']}\n</posting>"
    system = f"{prompt('tailor')}\n\n# Candidate profile\n\n{profile_for_llm(profile)}\n\n# Baseline CV wording\n\n{master_text}"
    base = f"Write in: {'German' if language == 'de' else 'English'}.\n\n{posting}"
    if score and score["missing"]:
        base += f"\n\nKnown gaps from the Scorer (don't hide them with invented claims): {score['missing']}"

    edits: list[str] = []
    previous: dict | None = None
    problems: list[str] = []
    verdict: dict | None = None
    rounds = 0
    for rounds in range(1, llm.cfg["tailor_max_loops"] + 1):
        user = base
        if previous:
            user += f"\n\nYour previous draft:\n{json.dumps(previous, ensure_ascii=False)}\n\nRequired edits:\n" + "\n".join(f"- {e}" for e in edits)
        draft = llm.json("writing", system, user, TAILOR_SCHEMA)
        problems, cv_text = build_documents(draft, language, folder, profile, master)
        verdict = None
        if not problems:  # the expensive review only runs on documents that pass the automatic checks
            verdict = review(llm, profile, posting, cv_text, draft["cover_letter"])
            if verdict["verdict"] == "pass" and not verdict["required_edits"]:
                break
        edits = problems or (verdict["required_edits"] if verdict else [])
        previous = draft
    report = _report(job["title"], company, language, rounds, problems, verdict)
    (folder / "critic_report.md").write_text(report, encoding="utf-8")
    (folder / "application.yaml").write_text(yaml.safe_dump({"job_id": job_id, "language": language, "company": company, "title": job["title"]}, allow_unicode=True), encoding="utf-8")
    return TailorResult(folder, not problems and bool(verdict) and verdict["verdict"] == "pass" and not verdict["required_edits"], rounds, report)


def run_critic_on_folder(conn: sqlite3.Connection, store: PostingStore, llm: LLM, profile: dict, folder: Path) -> str:
    """Re-check a folder after you edit it by hand: rebuilds the documents, then runs every check and the Critic."""
    meta = yaml.safe_load((folder / "application.yaml").read_text(encoding="utf-8"))
    job = conn.execute("SELECT * FROM jobs WHERE id=?", (meta["job_id"],)).fetchone()
    record = json.loads((store.dir / f"{job['jd_id']}.json").read_text(encoding="utf-8"))
    content = load_cv_content(folder / "cv_content.yaml", profile, EVIDENCE_DIR)
    letter = yaml.safe_load((folder / "cover_letter.yaml").read_text(encoding="utf-8"))
    stem = content.name.replace(" ", "_")
    pdf = folder / f"{stem}_CV_{meta['language'].upper()}.pdf"
    render_cv_pdf(content, pdf)
    document = load_cv_pdf(pdf)
    ident = profile["identity"]
    sender = [ident["address"]["value"], ident["phone"]["value"], ident["email"]["value"], ident.get("links", {}).get("linkedin", "")]
    render_cover_letter(letter, content.name, sender, meta["language"], folder / f"{stem}_Cover_Letter_{meta['language'].upper()}.pdf")
    problems = check_traceability(content, profile) + letter_problems(letter, meta["language"], profile) + [f"CV: {d}" for d in document.analysis.defects]
    posting = f"<posting>\nTitle: {job['title']}\nCompany: {meta['company']}\n\n{record['text']}\n</posting>"
    verdict = review(llm, profile, posting, document.text, letter)
    report = _report(job["title"], meta["company"], meta["language"], 1, problems, verdict)
    (folder / "critic_report.md").write_text(report, encoding="utf-8")
    return report
