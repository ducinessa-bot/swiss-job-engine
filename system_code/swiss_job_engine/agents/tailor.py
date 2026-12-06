"""Tailor + Critic: a CV and cover letter for one job, reviewed before she sees them.

Tailor writes wording only; facts are filled in from the profile by the CV builder. Every output
goes through automatic checks (numbers traced to the profile, PDF re-read like an ATS, page limits)
and then the adversarial Critic. Failures go back to the Tailor, up to a set number of rounds.
"""

from __future__ import annotations

import json
import re
import sqlite3
import tempfile
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import pdfplumber
import yaml

from swiss_job_engine.agents.llm import BOOL, INT, LLM, STR, arr, language_guide, obj, profile_for_llm, prompt
from swiss_job_engine.agents.scorer import _company_name
from swiss_job_engine.database import queries as db
from swiss_job_engine.documents.cover_letter import render_cover_letter
from swiss_job_engine.documents.cv_content import _numbers, _source_texts, _with_rounding, check_traceability, load_cv_content, normalise_numbers, style_problems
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
    experience=arr(obj(role=STR, title_descriptor=BOOL, show_team=BOOL, scope_text=STR, scope_sources=arr(STR), bullets=arr(ITEM),
                       extra_bullets=arr(ITEM))),
    education_notes=arr(obj(degree=STR, display_degree=STR, bullets=arr(ITEM))), footer=STR,
    cover_letter=obj(subject=STR, salutation=STR, paragraphs=arr(STR), closing=STR),
)
CRITIC_SCHEMA = obj(
    verdict={"type": "string", "enum": ["pass", "fail"]}, honesty_issues=arr(STR), keyword_gaps=arr(STR),
    convention_issues=arr(STR), language_issues=arr(STR), skim_impression=STR, honest_gaps=arr(STR), required_edits=arr(STR), grade=INT, grade_reason=STR,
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


def to_content(draft: dict, language: str, master: dict, detailed: bool = False) -> dict:
    """Tailor's JSON -> the CV content format, keeping the photo and declared derivations from the master CV.

    The detailed version is the standard one plus each role's extra bullets."""
    experience = []
    master_scopes = {r["role"]: r["scope"] for r in master.get("experience") or [] if r.get("scope")}
    for role in draft["experience"]:
        bullets = role["bullets"] + (role.get("extra_bullets") or [] if detailed else [])
        block: dict = {"role": role["role"], "title_descriptor": role["title_descriptor"], "show_team": role["show_team"],
                       "bullets": bullets}
        if (role.get("scope_text") or "").strip():
            block["scope"] = {"text": role["scope_text"], "sources": role["scope_sources"]}
        elif role["role"] in master_scopes:  # never ship a role without its scope: fall back to the master CV's line
            block["scope"] = dict(master_scopes[role["role"]])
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


CV_FILES = {"standard": "cv_content.yaml", "detailed": "cv_content_detailed.yaml"}


def _dump(data, path: Path) -> None:
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=100), encoding="utf-8")


def build_documents(draft: dict, language: str, folder: Path, profile: dict, master: dict) -> tuple[list[str], dict[str, str]]:
    """Write the standard CV, the detailed CV and the letter, then check them. Returns (problems, CV texts as parsed)."""
    folder.mkdir(parents=True, exist_ok=True)
    permit = (profile.get("work_authorisation") or {}).get(f"cv_statement_{language}")
    for variant, detailed in (("standard", False), ("detailed", True)):
        content = to_content(draft, language, master, detailed=detailed)
        if permit:  # the candidate's approved wording, never the model's paraphrase
            content["permit_statement"] = permit
        _dump(content, folder / CV_FILES[variant])
    _dump(draft["cover_letter"], folder / "cover_letter.yaml")
    return render_and_check(folder, profile, language)


def render_and_check(folder: Path, profile: dict, language: str) -> tuple[list[str], dict[str, str]]:
    """Render every CV variant in the folder and the letter; run the automatic checks (both CVs max 2 pages)."""
    problems: list[str] = []
    texts: dict[str, str] = {}
    name = None
    for variant, file in CV_FILES.items():
        path = folder / file
        if not path.exists():
            continue
        label = "CV" if variant == "standard" else "detailed CV"
        try:
            content = load_cv_content(path, profile, EVIDENCE_DIR)
        except KeyError as exc:
            return [f"{label}: unknown role id {exc}: use the ids from the profile"], {}
        name = content.name
        suffix = "" if variant == "standard" else "_detailed"
        pdf = folder / f"{name.replace(' ', '_')}_CV_{language.upper()}{suffix}.pdf"
        render_cv_pdf(content, pdf)
        document = load_cv_pdf(pdf)
        texts[variant] = document.text
        problems += [f"{label}: {p}" for p in check_traceability(content, profile)]
        problems += [f"{label}: {d}" for d in document.analysis.defects]
        if document.pages > 2:
            problems.append(f"{label} is {document.pages} pages: cut it to 2")
        if len(document.analysis.roles) != len(content.roles):
            problems.append(f"{label}: parser recovered {len(document.analysis.roles)} of {len(content.roles)} roles")
    letter = yaml.safe_load((folder / "cover_letter.yaml").read_text(encoding="utf-8"))
    problems += letter_problems(letter, language, profile)
    problems += [f"cover letter: {a}" for a in style_problems(yaml.safe_dump(letter, allow_unicode=True), language)]
    ident = profile["identity"]
    sender = [ident["address"]["value"], ident["phone"]["value"], ident["email"]["value"], ident.get("links", {}).get("linkedin", "")]
    letter_path = render_cover_letter(letter, name, sender, language, folder / f"{name.replace(' ', '_')}_Cover_Letter_{language.upper()}.pdf")
    with pdfplumber.open(letter_path) as pdf:
        if len(pdf.pages) > 1:
            problems.append("cover letter runs over one page: shorten it")
    return problems, texts


def review(llm: LLM, profile: dict, posting: str, cv_text: str, letter: dict | None, detailed_text: str | None = None,
           language: str | None = None) -> dict:
    system = (f"{prompt('critic')}\n\n# Candidate profile (the only source of truth)\n\n{profile_for_llm(profile)}"
              + language_guide(language))
    letter_text = ("\n\n".join([letter["subject"], letter["salutation"], *letter["paragraphs"], letter["closing"]])
                   if letter else "(no cover letter: grade the CV alone)")
    detailed = (f"<cv_detailed_as_parsed>\n{detailed_text}\n</cv_detailed_as_parsed>\n\n" if detailed_text else "")
    user = (f"{posting}\n\n<cv_as_parsed>\n{cv_text}\n</cv_as_parsed>\n\n{detailed}<cover_letter>\n{letter_text}\n</cover_letter>\n\n"
            "Job titles, employer lines, dates, education and certificate lines are filled in from the profile by code and stay "
            "in their official English form, even in a German CV. Don't flag or edit them.")
    return llm.json("judgement", system, user, CRITIC_SCHEMA)


def baseline_review(llm: LLM, profile: dict, posting: str, language: str) -> dict:
    """The Critic's view of the untailored master CV for this job: the 'before' grade."""
    content = load_cv_content(master_content_path(language), profile, EVIDENCE_DIR)
    with tempfile.TemporaryDirectory() as tmp:
        pdf = Path(tmp) / "master.pdf"
        render_cv_pdf(content, pdf)
        text = load_cv_pdf(pdf).text
    return review(llm, profile, posting, text, None, language=language)


GRADE_LINE = re.compile(r"^\*\*(?:CV )?[Gg]rade:.*?(\d+)/10\*\*", re.M)
GRADE_NOTE = ("_CV grade = how well these documents present you for this job (tailoring changes it). "
              "Fit = how well your experience matches the job (the fit check; tailoring can't change it)._")


def report_grade(report: str) -> int | None:
    """The current grade in a Critic report (the last number on its grade line)."""
    m = GRADE_LINE.search(report)
    return int(m.group(1)) if m else None


def _grade_lines(verdict: dict | None, before: int | None, before_label: str, fit: str | None = None) -> list[str]:
    if not verdict:
        return []
    head = (f"**CV grade: {before_label} {before}/10 → now {verdict['grade']}/10**" if before is not None
            else f"**CV grade: {verdict['grade']}/10**")
    lines = [head, ""]
    if fit:
        lines += [f"Fit for this job: {fit}", ""]
    return lines + [verdict["grade_reason"], "", GRADE_NOTE, ""]


def fit_text(conn: sqlite3.Connection, job_id: int) -> str | None:
    """The fit check's result on the same 0-10 scale as the CV grade, e.g. '6/10 (stretch)'."""
    s = conn.execute("SELECT verdict, score FROM scores WHERE job_id=? ORDER BY id DESC LIMIT 1", (job_id,)).fetchone()
    return f"{round(s['score'] / 10)}/10 ({s['verdict']})" if s and s["score"] is not None else None


def _report(job_title: str, company: str, language: str, rounds: int, problems: list[str], verdict: dict | None,
            before: int | None = None, before_label: str = "before", fit: str | None = None) -> str:
    passed = not problems and bool(verdict) and verdict["verdict"] == "pass"
    lines = [f"# Critic report: {job_title} at {company}", "",
             f"**{'PASS' if passed else 'NOT PASSED: do not send without fixing the points below'}** after {rounds} round(s). Language: {language}.", "",
             *_grade_lines(verdict, before, before_label, fit)]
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
    master_path = master_content_path(language)
    master_text = master_path.read_text(encoding="utf-8")
    master = yaml.safe_load(master_text)
    detailed_path = master_path.with_name("cv_content_detailed.yaml")
    detailed_text = detailed_path.read_text(encoding="utf-8") if detailed_path.exists() else ""
    score = conn.execute("SELECT missing, matched FROM scores WHERE job_id=? ORDER BY id DESC LIMIT 1", (job_id,)).fetchone()
    posting = f"<posting>\nTitle: {job['title']}\nCompany: {company}\n\n{record['text']}\n</posting>"
    system = (f"{prompt('tailor')}\n\n# Candidate profile\n\n{profile_for_llm(profile)}\n\n# Baseline CV wording\n\n{master_text}"
              + (f"\n\n# Baseline wording, detailed version (more bullets per role)\n\n{detailed_text}" if detailed_text else "")
              + language_guide(language))
    base = f"Write in: {'German' if language == 'de' else 'English'}.\n\n{posting}"
    if score and score["missing"]:
        base += f"\n\nKnown gaps from the Scorer (don't hide them with invented claims): {score['missing']}"

    baseline = baseline_review(llm, profile, posting, language)
    edits: list[str] = []
    previous: dict | None = None
    problems: list[str] = []
    verdict: dict | None = None
    rounds = 0
    max_rounds = llm.cfg["tailor_max_loops"]
    for rounds in range(1, max_rounds + 1):
        if verdict and not problems:
            # The draft passed the automatic checks and the Critic asked for specific changes: apply exactly
            # those (a full rewrite fixes them but tends to introduce new problems), then rebuild and re-check.
            revise_folder(llm, profile, folder, verdict["required_edits"])
            problems, verdict = check_folder(llm, profile, folder, language, posting)
        else:
            user = base
            if previous:
                user += f"\n\nYour previous draft:\n{json.dumps(previous, ensure_ascii=False)}\n\nRequired edits:\n" + "\n".join(f"- {e}" for e in edits)
            draft = llm.json("writing", system, user, TAILOR_SCHEMA)
            problems, texts = build_documents(draft, language, folder, profile, master)
            verdict = None
            if not problems:  # the expensive review only runs on documents that pass the automatic checks
                verdict = review(llm, profile, posting, texts["standard"], draft["cover_letter"], texts.get("detailed"), language)
            previous = draft
        if not problems and verdict and verdict["verdict"] == "pass" and not verdict["required_edits"]:
            break
        edits = problems or (verdict["required_edits"] if verdict else [])
    report = _report(job["title"], company, language, rounds, problems, verdict, baseline["grade"], "your master CV",
                     fit_text(conn, job_id))
    (folder / "critic_report.md").write_text(report, encoding="utf-8")
    meta = {"job_id": job_id, "language": language, "company": company, "title": job["title"], "grade_master_cv": baseline["grade"]}
    (folder / "application.yaml").write_text(yaml.safe_dump(meta, allow_unicode=True), encoding="utf-8")
    return TailorResult(folder, not problems and bool(verdict) and verdict["verdict"] == "pass" and not verdict["required_edits"], rounds, report)


EDIT_SCHEMA = obj(edits=arr(obj(
    action={"type": "string", "enum": ["replace", "add_bullet_after", "remove_bullet"]},
    file={"type": "string", "enum": ["cv", "letter"]}, find=STR, replace=STR, sources=arr(STR))), not_done=arr(STR))


def _bullet_lists(data):
    """Every list of bullets ({text, sources} items) in a CV structure: role bullets, extra bullets, education notes."""
    if isinstance(data, dict):
        for v in data.values():
            yield from _bullet_lists(v)
    elif isinstance(data, list):
        if data and all(isinstance(x, dict) and "text" in x for x in data):
            yield data
        for x in data:
            yield from _bullet_lists(x)


def add_bullet_after(data, anchor: str, text: str, sources: list[str]) -> int:
    """Insert a new bullet right after the bullet containing `anchor`. Returns how many lists changed."""
    hits = 0
    for items in list(_bullet_lists(data)):
        for i, item in enumerate(items):
            if isinstance(item.get("text"), str) and anchor in item["text"]:
                items.insert(i + 1, {"text": text, "sources": list(sources)})
                hits += 1
                break
    return hits


def remove_bullet(data, anchor: str) -> int:
    """Delete the bullet containing `anchor` (scope lines are not bullets and are never touched)."""
    hits = 0
    for items in list(_bullet_lists(data)):
        for i, item in enumerate(items):
            if isinstance(item.get("text"), str) and anchor in item["text"]:
                del items[i]
                hits += 1
                break
    return hits


def replace_in(data, find: str, new: str) -> tuple[object, int]:
    """Replace `find` inside the string values of a YAML structure (never in keys). Returns (data, hits)."""
    if isinstance(data, str):
        return (data.replace(find, new), 1) if find in data else (data, 0)
    if isinstance(data, list):
        out, hits = [], 0
        for x in data:
            y, h = replace_in(x, find, new)
            out.append(y)
            hits += h
        return out, hits
    if isinstance(data, dict):
        out, hits = {}, 0
        for k, v in data.items():
            out[k], h = replace_in(v, find, new)
            hits += h
        return out, hits
    return data, 0


def critic_edits(folder: Path) -> list[str]:
    """The 'Required edits' list from the folder's last Critic report."""
    report = folder / "critic_report.md"
    if not report.exists():
        return []
    section = re.search(r"## Required edits\n(.*?)(?:\n## |\Z)", report.read_text(encoding="utf-8"), re.S)
    return [line[2:].strip() for line in section.group(1).splitlines() if line.startswith("- ")] if section else []


def revise_folder(llm: LLM, profile: dict, folder: Path, suggestions: list[str],
                  instruction: str | None = None) -> tuple[list[str], list[str]]:
    """Apply exact changes to both CVs and the letter. Returns (what was changed, what wasn't and why).

    `suggestions` are the Critic's edits; `instruction` is the candidate's answer in their own words: it decides
    which suggestions to apply (and how) and can add changes of its own. Without it, every suggestion is applied.
    Only the wording changes; rebuild and re-check with check_folder / run_critic_on_folder afterwards.
    """
    paths = {"standard": folder / CV_FILES["standard"], "detailed": folder / CV_FILES["detailed"], "letter": folder / "cover_letter.yaml"}
    paths = {k: p for k, p in paths.items() if p.exists()}
    texts = {k: p.read_text(encoding="utf-8") for k, p in paths.items()}
    cv_shown = texts.get("detailed", texts["standard"])  # the detailed CV contains every sentence of the standard one
    language = (yaml.safe_load(texts["standard"]) or {}).get("language")
    system = (f"{prompt('editor')}\n\n# Candidate profile (the only source of truth)\n\n{profile_for_llm(profile)}"
              + language_guide(language))
    user = f"<cv>\n{cv_shown}\n</cv>\n\n<letter>\n{texts['letter']}\n</letter>\n\n"
    if suggestions:
        user += "The Critic's suggested changes:\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(suggestions, 1)) + "\n\n"
    user += (f"The candidate's instructions (these decide: apply only the suggestions they accept, the way they say, "
             f"plus anything they add):\n{instruction}" if instruction else "Apply every suggested change.")
    result = llm.json("writing", system, user, EDIT_SCHEMA)
    data = {k: yaml.safe_load(t) for k, t in texts.items()}
    done, not_done = [], list(result["not_done"])
    for e in result["edits"]:
        targets = [k for k in ("standard", "detailed") if k in data] if e["file"] == "cv" else ["letter"]
        action = e.get("action", "replace")
        hits = 0
        for k in targets:
            if action == "add_bullet_after":
                hits += add_bullet_after(data[k], e["find"], e["replace"], e.get("sources") or [])
            elif action == "remove_bullet":
                hits += remove_bullet(data[k], e["find"])
            else:
                data[k], h = replace_in(data[k], e["find"], e["replace"])
                hits += h
        label = "CV" if e["file"] == "cv" else "letter"
        what = {"add_bullet_after": f"new bullet '{e['replace']}' after '{e['find']}'",
                "remove_bullet": f"removed the bullet '{e['find']}'"}.get(action, f"'{e['find']}' -> '{e['replace']}'")
        if hits:
            done.append(f"{label}: {what}")
        else:
            not_done.append(f"{label}: couldn't find '{e['find']}' (change it by hand)")
    if done:
        for k, p in paths.items():
            _dump(data[k], p)
    return done, not_done


EXTRA_SCHEMA = obj(roles=arr(obj(role=STR, extra_bullets=arr(ITEM))))


def add_detailed_version(llm: LLM, profile: dict, folder: Path, language: str) -> Path:
    """For folders tailored before detailed CVs existed: write cv_content_detailed.yaml = the standard CV + extra bullets."""
    standard = yaml.safe_load((folder / CV_FILES["standard"]).read_text(encoding="utf-8"))
    detailed_master = master_content_path(language).with_name("cv_content_detailed.yaml")
    posting = (folder / "posting.txt").read_text(encoding="utf-8") if (folder / "posting.txt").exists() else ""
    system = (f"{prompt('tailor')}\n\n# Candidate profile\n\n{profile_for_llm(profile)}\n\n"
              f"# Baseline wording, detailed version\n\n{detailed_master.read_text(encoding='utf-8') if detailed_master.exists() else ''}"
              + language_guide(language))
    user = (f"Write in: {'German' if language == 'de' else 'English'}.\n\n<posting>\n{posting}\n</posting>\n\n"
            f"<tailored_cv>\n{yaml.safe_dump(standard, allow_unicode=True, sort_keys=False)}\n</tailored_cv>\n\n"
            "This tailored CV is final. Give only the extra bullets per role for its detailed version (see 'extra_bullets' "
            "in your instructions): no repeats of existing bullets, every fact from the profile, and the detailed CV must still fit 2 pages.")
    extra = {r["role"]: r["extra_bullets"] for r in llm.json("writing", system, user, EXTRA_SCHEMA)["roles"]}
    for block in standard["experience"]:
        block["bullets"] = list(block.get("bullets", [])) + extra.get(block["role"], [])
    path = folder / CV_FILES["detailed"]
    _dump(standard, path)
    return path


def check_folder(llm: LLM, profile: dict, folder: Path, language: str, posting: str,
                 always_review: bool = False) -> tuple[list[str], dict | None]:
    """Rebuild every PDF from the folder's YAML files, run the automatic checks, then the Critic."""
    problems, texts = render_and_check(folder, profile, language)
    letter = yaml.safe_load((folder / "cover_letter.yaml").read_text(encoding="utf-8"))
    verdict = None
    if texts and (always_review or not problems):
        verdict = review(llm, profile, posting, texts["standard"], letter, texts.get("detailed"), language)
    return problems, verdict


def run_critic_on_folder(conn: sqlite3.Connection, store: PostingStore, llm: LLM, profile: dict, folder: Path) -> str:
    """Re-check a folder after you edit it by hand: rebuilds the documents, then runs every check and the Critic."""
    meta = yaml.safe_load((folder / "application.yaml").read_text(encoding="utf-8"))
    job = conn.execute("SELECT * FROM jobs WHERE id=?", (meta["job_id"],)).fetchone()
    record = json.loads((store.dir / f"{job['jd_id']}.json").read_text(encoding="utf-8"))
    posting = f"<posting>\nTitle: {job['title']}\nCompany: {meta['company']}\n\n{record['text']}\n</posting>"
    old = folder / "critic_report.md"
    before = report_grade(old.read_text(encoding="utf-8")) if old.exists() else None
    if before is None:  # reports written before grades existed: compare with the master CV instead
        before, label = meta.get("grade_master_cv"), "your master CV"
    else:
        label = "before this change"
    problems, verdict = check_folder(llm, profile, folder, meta["language"], posting, always_review=True)
    report = _report(job["title"], meta["company"], meta["language"], 1, problems, verdict, before, label,
                     fit_text(conn, meta["job_id"]))
    if meta.get("grade_master_cv") is not None and label != "your master CV":
        report += f"\n_CV grade of your untailored master CV for this job: {meta['grade_master_cv']}/10._\n"
    (folder / "critic_report.md").write_text(report, encoding="utf-8")
    return report
