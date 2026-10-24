"""Evidence tables for the September 2026 post-mortem.

    uv run job-engine postmortem tables

Reads (private, gitignored):
  0_diagnosis_sept_2026/inputs/applications.yaml  what was sent, when, through which channel, outcome
  0_diagnosis_sept_2026/inputs/posting_requirements.yaml  requirements read from each posting + ATS keywords
  0_diagnosis_sept_2026/inputs/screening_scores.yaml  simulated 30-second recruiter screening
  0_diagnosis_sept_2026/inputs/documents_sent.jsonl  text snapshot of every CV / cover letter sent
  2_job_postings_found/*.json  the postings themselves
Writes:
  0_diagnosis_sept_2026/evidence_tables.md
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict

import yaml

from swiss_job_engine.parsing.cv_parser import CVDocument, analyse_cv_lines, keyword_coverage
from swiss_job_engine.parsing.job_posting_file import JDRecord
from swiss_job_engine.parsing.language_detection import detect_language, language_requirements, language_shares
from swiss_job_engine.paths import DIAGNOSIS_DIR, DIAGNOSIS_INPUTS_DIR, JOB_POSTINGS_DIR
from swiss_job_engine.postmortem.statistics import (
    business_days_between,
    crosstab,
    days_between,
    markdown_crosstab,
    prob_zero_successes,
    speed_bucket,
    to_datetime,
)

OUTPUT = DIAGNOSIS_DIR / "evidence_tables.md"
_CV_PREFIX = re.compile(r"^[^_]*_CV[^_]*_")


def _short(cv_file: str) -> str:
    """'ATS_CV <Name>_Acme.pdf' -> 'Acme' — keeps the candidate's name out of tables."""
    return _CV_PREFIX.sub("", cv_file).removesuffix(".pdf")


SPEED_ORDER = ["fast", "medium", "slow", "no_response", "assessment_passed_then_silent"]


def _load_yaml(name: str) -> dict:
    return yaml.safe_load((DIAGNOSIS_INPUTS_DIR / name).read_text(encoding="utf-8"))


def load_postings_by_origin() -> dict[str, JDRecord]:
    """Postings keyed by the file name they were originally saved under."""
    out: dict[str, JDRecord] = {}
    for f in sorted(JOB_POSTINGS_DIR.glob("*.json")):
        rec = json.loads(f.read_text(encoding="utf-8"))
        if not rec.get("origin"):
            continue
        text = rec["text"]
        out[rec["origin"]] = JDRecord(
            jd_id=rec["jd_id"], file=rec["origin"], company=rec.get("company") or "", role_title=rec["title"],
            market="CH", date_found=rec.get("date_found") or "", source=rec.get("source") or "", text=text,
            posting_language=detect_language(text), language_shares=language_shares(text),
            language_requirements=language_requirements(text), location=rec.get("location"), canton=rec.get("canton"),
        )
    return out


def load_cvs_sent() -> dict[str, CVDocument]:
    out: dict[str, CVDocument] = {}
    for line in (DIAGNOSIS_INPUTS_DIR / "documents_sent.jsonl").read_text(encoding="utf-8").splitlines():
        d = json.loads(line)
        if d["kind"] != "cv":
            continue
        out[d["file"]] = CVDocument(
            file=d["file"], producer=d.get("producer"), pages=d.get("pages", 0), photo_on_page1=d.get("photo_on_page1", False),
            fonts=d.get("fonts", []), text=d["text"], analysis=analyse_cv_lines(d["text"].splitlines()),
        )
    return out


def build() -> dict:
    ledger = _load_yaml("applications.yaml")["applications"]
    reqs = _load_yaml("posting_requirements.yaml")
    screening = _load_yaml("screening_scores.yaml")
    jds = load_postings_by_origin()
    cvs = load_cvs_sent()

    apps: list[dict] = []
    for a in ledger:
        jd = jds.get(a.get("jd_file") or "")
        cv = cvs.get(a.get("cv_file") or "")
        req = reqs.get(a.get("jd_file") or "", {})
        scr = screening.get(a["app_id"], {})
        days = days_between(a.get("applied_at"), a.get("outcome_at")) if a["outcome"] == "rejected" else None
        cov = keyword_coverage(cv.text, req["keywords"]) if (cv and req.get("keywords")) else {}
        apps.append({
            **{k: v for k, v in a.items() if k != "evidence"},
            "applied_date": str(to_datetime(a["applied_at"]).date()),
            "days_to_outcome": days,
            "business_days_to_outcome": business_days_between(a["applied_at"], a["outcome_at"])
            if a["outcome"] == "rejected" else None,
            "speed": speed_bucket(a["outcome"], days),
            "posting_language": jd.posting_language if jd else None,
            "german_required": _german_required(req.get("languages") or {}),
            "cv_permit_line": cv.analysis.permit_line_index if cv else None,
            "cv_permit_visible_top6": bool(cv and cv.analysis.permit_line_index and cv.analysis.permit_line_index <= 6),
            "keyword_coverage": round(sum(cov.values()) / len(cov), 2) if cov else None,
            "keywords_missing": sorted(k for k, v in cov.items() if not v),
            "sim_verdict": scr.get("verdict"),
            "sim_score": scr.get("score"),
            "level_fit": scr.get("level_fit"),
        })
    return {"apps": apps, "jds": jds, "cvs": cvs, "reqs": reqs}


def _german_required(langs: dict) -> str:
    de = str(langs.get("de", "none"))
    if de.startswith(("C1", "fluent", "native", "C2")):
        return "required (fluent/C1)"
    if de.startswith("B2"):
        return "required (B2)"
    if de.startswith("plus"):
        return "plus"
    return "not mentioned"


# --- report tables --------------------------------------------------------------------------


def render_tables(ctx: dict) -> str:
    apps, jds, cvs = ctx["apps"], ctx["jds"], ctx["cvs"]
    scored = [a for a in apps if a["sim_verdict"]]
    out: list[str] = ["# September 2026 post-mortem — evidence tables (generated by `job-engine postmortem tables`)\n"]

    out.append("## 1. Application ledger\n")
    out.append("| app | role family | channel | CV sent | permit line | outcome | days | speed | sim verdict | score | level | kw cov |")
    out.append("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for a in apps:
        cvname = _short(a["cv_file"] or "")
        out.append(
            f"| {a['app_id']} | {a['role_family']} | {a['channel']} | {cvname} ({a.get('cv_confidence')}) | "
            f"{a['cv_permit_line'] or '—'} | {a['outcome']} | {a['days_to_outcome'] or '—'} | {a['speed']} | "
            f"{a['sim_verdict'] or 'n/a'} | {a['sim_score'] or '—'} | {a['level_fit'] or '—'} | "
            f"{a['keyword_coverage'] if a['keyword_coverage'] is not None else '—'} |"
        )

    out.append("\n## 2. Simulated verdict vs real response speed\n")
    out.append(markdown_crosstab(crosstab(scored, "sim_verdict", "speed"), "simulated", SPEED_ORDER[:4]))
    responded = [a for a in scored if a["speed"] in {"fast", "medium", "slow"}]
    agree = sum(
        (a["sim_verdict"] == "fast_reject") == (a["speed"] == "fast") for a in responded
    )
    out.append(f"\nFast-vs-not agreement on the {len(responded)} applications that got a response: {agree}/{len(responded)}.")

    for key, label in [
        ("channel", "channel"),
        ("company_type", "company type"),
        ("role_family", "role family"),
        ("level_fit", "level fit (simulated)"),
        ("german_required", "German requirement"),
        ("cv_permit_visible_top6", "permit in first 6 CV lines"),
        ("posting_language", "posting language"),
        ("applied_date", "date applied"),
    ]:
        out.append(f"\n## By {label}\n")
        out.append(markdown_crosstab(crosstab(apps, key, "speed"), label, SPEED_ORDER))

    out.append("\n## 3. Language profile of all JDs in inbox/ (n={})\n".format(len(jds)))
    lang = Counter(j.posting_language for j in jds.values())
    out.append("Posting language: " + ", ".join(f"{k}={v}" for k, v in lang.most_common()))
    de_req = Counter(_german_required(_reviewed_langs(ctx, j)) for j in jds.values())
    out.append("\nGerman requirement (auto-extracted; reviewed values used where available): "
               + ", ".join(f"{k}={v}" for k, v in de_req.most_common()))

    out.append("\n## 4. CV versions\n")
    out.append("| file | headline | permit line | photo | words | roles parsed | orphan headers | defects |")
    out.append("|---|---|---|---|---|---|---|---|")
    for c in cvs.values():
        an = c.analysis
        out.append(
            f"| {_short(c.file)} | {an.headline or '(none)'} | {an.permit_line_index or 'absent'} | "
            f"{'yes' if c.photo_on_page1 else 'no'} | {an.word_count} | {len(an.roles)} | {len(an.orphan_role_headers)} | {len(an.defects)} |"
        )
    out.append("\n### Job titles shown for the same employers across CV versions\n")
    titles: dict[str, set[str]] = defaultdict(set)
    for c in cvs.values():
        for r in c.analysis.roles:
            key = re.split(r",", r.company)[0].strip()
            titles[key].add(r.title)
    for company, ts in sorted(titles.items()):
        out.append(f"- **{company}**: " + " / ".join(sorted(ts)))
    out.append("\n### ATS defects per CV version\n")
    for c in cvs.values():
        out.append(f"- **{_short(c.file)}**")
        for d in c.analysis.defects:
            out.append(f"  - {d}")

    out.append("\n## 5. JD keywords missing from the CV actually sent (count of applications)\n")
    miss = Counter(k for a in apps for k in a["keywords_missing"])
    out.append("| keyword | applications where missing |\n|---|---|")
    for k, n in miss.most_common(30):
        out.append(f"| {k} | {n} |")

    out.append("\n## 6. Base rates — how surprising is zero?\n")
    n = len(apps)
    out.append(f"P(0 screening calls in {n} applications) if each had an independent true screen rate p:\n")
    out.append("| p | P(0) |\n|---|---|")
    for p in (0.03, 0.05, 0.10, 0.15, 0.20, 0.30):
        out.append(f"| {p:.0%} | {prob_zero_successes(n, p):.0%} |")
    return "\n".join(out) + "\n"


def _reviewed_langs(ctx: dict, jd: JDRecord) -> dict:
    reviewed = ctx["reqs"].get(jd.file, {}).get("languages")
    return reviewed if reviewed is not None else jd.language_requirements


def main() -> None:
    ctx = build()
    DIAGNOSIS_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(render_tables(ctx), encoding="utf-8")
    print(f"applications: {len(ctx['apps'])}  postings: {len(ctx['jds'])}  CV versions: {len(ctx['cvs'])}")
    print(f"wrote {OUTPUT}")


if __name__ == "__main__":
    main()
