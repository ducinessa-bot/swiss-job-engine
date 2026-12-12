"""`job-engine` command-line tool.

    job-engine database setup            create (or upgrade) 4_application_tracker/job_search.db
    job-engine database summary          row counts, postings by role family
    job-engine daily                     Scout + Scorer + what deserves your attention today
    job-engine scout run|list|dismiss    job alerts and official career feeds
    job-engine postings add [PATH...]    add postings (default folder: 2_job_postings_found/to_add)
    job-engine score                     screen every new posting
    job-engine jobs [--id N]             the shortlist, or one job's full verdict
    job-engine tailor JOB_ID             CV + cover letter, reviewed by the Critic until they pass
    job-engine tailor --file POSTING.txt same, straight from a posting file (no Scout, no Scorer)
    job-engine critic FOLDER             re-check a tailored folder after editing it by hand
    job-engine connector brief|log|due   company briefing + German draft; log what you sent
    job-engine applications add|update   record applications and their outcomes
    job-engine market run                skills, languages and gaps across stored postings
    job-engine curator run               gap list -> courses, certificates, meetups
    job-engine strategist run            one-page weekly plan + four-month roadmap
    job-engine costs                     API spend per agent
    job-engine postmortem load           load the September 2026 post-mortem into the database
    job-engine postmortem tables         regenerate the post-mortem evidence tables
    job-engine cv build CONTENT.yaml     check a CV content file against the profile, render the PDF,
                                         and re-read it the way an applicant-tracking system would
    job-engine linkedin build CONTENT.yaml  LinkedIn profile text per language (checked like the CV)
    job-engine privacy-check             fail if any file git would commit contains private data
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from datetime import date
from pathlib import Path

from swiss_job_engine.paths import DATABASE_PATH, EVIDENCE_DIR, JOB_POSTINGS_DIR, PROFILE_PATH


def _open_database():
    from swiss_job_engine.database import queries as db

    conn = db.connect(DATABASE_PATH)
    db.init_db(conn)
    return conn


def database_setup(_: argparse.Namespace) -> int:
    _open_database()
    print(f"database ready: {DATABASE_PATH}")
    return 0


def database_summary(_: argparse.Namespace) -> int:
    conn = _open_database()
    for table in ("companies", "jobs", "applications", "contacts", "interactions", "scores", "runs"):
        n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"{table:13} {n}")
    print("\npostings by role family (near-duplicates excluded):")
    for row in conn.execute(
        "SELECT role_family, COUNT(*) n FROM jobs WHERE duplicate_of IS NULL GROUP BY role_family ORDER BY n DESC"
    ):
        print(f"  {row['role_family']:18} {row['n']}")
    dups = conn.execute("SELECT COUNT(*) FROM jobs WHERE duplicate_of IS NOT NULL").fetchone()[0]
    print(f"  (near-duplicates linked to an original: {dups})")
    return 0


def _profile() -> dict:
    import yaml

    return yaml.safe_load(PROFILE_PATH.read_text(encoding="utf-8"))


def _llm(conn, agent: str):
    from swiss_job_engine.agents.llm import LLM

    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit("ANTHROPIC_API_KEY is not set in this terminal. Open a new terminal, or set the key, and run again.")
    return LLM(conn, agent)


def _store():
    from swiss_job_engine.job_postings.ingest import PostingStore

    return PostingStore(JOB_POSTINGS_DIR)


def _spent(llm) -> None:
    print(f"API cost of this run: ${llm.spent_usd:.3f}")


def postings_add(args: argparse.Namespace) -> int:
    from swiss_job_engine.agents.scout import TO_ADD_DIR, add_posting_text

    conn, store = _open_database(), _store()
    files: list[Path] = []
    for p in map(Path, args.paths or [TO_ADD_DIR]):
        if not p.exists() and (TO_ADD_DIR / p).exists():
            p = TO_ADD_DIR / p  # a bare file name means the file in to_add
        if not p.exists():
            print(f"not found: {p} (looked here and in {TO_ADD_DIR})")
            return 1
        files.extend(sorted(p.glob("*.txt")) if p.is_dir() else [p])
    if not files:
        print(f"nothing to add: paste each posting into its own .txt file in {TO_ADD_DIR}")
        return 0
    llm = _llm(conn, "scout")
    for f in files:
        r = add_posting_text(conn, store, llm, f, url=args.url)
        extra = f" (copy of job {r.duplicate_of}, similarity {r.similarity})" if r.duplicate_of else ""
        print(f"{r.status:16} job {r.job_id}  {f.name}{extra}")
        if args.listing:
            conn.execute("UPDATE listings SET status='added', job_id=? WHERE id=?", (r.job_id, args.listing))
        if f.resolve().parent == TO_ADD_DIR.resolve():
            done = TO_ADD_DIR / "done"
            done.mkdir(exist_ok=True)
            shutil.move(str(f), done / f.name)
    conn.commit()
    return 0


def _print_listings(conn, include_maybe: bool = True) -> None:
    triage = ("open", "maybe") if include_maybe else ("open",)
    marks = ",".join("?" * len(triage))
    rows = conn.execute(f"SELECT * FROM listings WHERE status='new' AND triage IN ({marks}) ORDER BY triage DESC, first_seen DESC", triage).fetchall()
    if not rows:
        print("no listings waiting")
    for r in rows:
        tag = " [agency]" if r["is_agency"] else ""
        print(f"#{r['id']:<4} {r['triage']:5} {r['title']} | {r['company'] or '?'}, {r['location'] or '?'}{tag}\n      {r['url']}")


def _run_scout(conn, store, args) -> None:
    from swiss_job_engine.agents import scout

    config = scout.load_config()
    if not config:
        print(f"no Scout settings at {scout.CONFIG_PATH}: copy system_example_data/scout_config.yaml there")
    llm = _llm(conn, "scout")
    if getattr(args, "from_file", None):
        text = Path(args.from_file).read_text(encoding="utf-8")
        found = scout.listings_from_email(llm, text, args.source or "email")
        print(f"email file: {len(found)} listings, {scout.store_listings(conn, found, config)} new")
    elif scout.gmail_available():
        total, new = scout.scan_gmail(conn, llm, config)
        print(f"Gmail: {total} listings in alert emails, {new} new")
    else:
        print("Gmail: not connected yet (see HOW_TO_USE.md). Skipped.")
    for line in scout.scan_feeds(conn, store, config):
        print(line)


def scout_run(args: argparse.Namespace) -> int:
    conn = _open_database()
    _run_scout(conn, _store(), args)
    print()
    _print_listings(conn)
    return 0


def scout_list(_: argparse.Namespace) -> int:
    _print_listings(_open_database())
    return 0


def scout_dismiss(args: argparse.Namespace) -> int:
    conn = _open_database()
    conn.executemany("UPDATE listings SET status='dismissed' WHERE id=?", [(i,) for i in args.ids])
    conn.commit()
    print(f"dismissed {len(args.ids)}")
    return 0


def _run_scorer(conn, store, job_ids: list[int] | None = None, limit: int | None = None):
    from swiss_job_engine.agents.scorer import jobs_to_score, score_job

    jobs = jobs_to_score(conn, job_ids)
    if limit:
        jobs = jobs[:limit]
    if not jobs:
        print("no new postings to score")
        return []
    llm, profile, outcomes = _llm(conn, "scorer"), _profile(), []
    for job in jobs:
        o = score_job(conn, store, llm, profile, job)
        outcomes.append(o)
        print(f"{o.verdict:8} {'' if o.score is None else o.score:>3}  job {o.job_id}  {o.title} | {o.company}\n         {o.why}")
    _spent(llm)
    return outcomes


def score(args: argparse.Namespace) -> int:
    _run_scorer(_open_database(), _store(), args.ids or None, args.limit)
    return 0


def _print_job(conn, job_id: int) -> int:
    from swiss_job_engine.agents.scorer import _company_name

    job = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if job is None:
        print(f"no job {job_id}")
        return 1
    print(f"job {job_id}: {job['title']} | {_company_name(conn, job)} | {job['location'] or '?'} | {job['status']}\n{job['source_url'] or ''}")
    for s in conn.execute("SELECT * FROM scores WHERE job_id=? ORDER BY id DESC LIMIT 1", (job_id,)):
        fit = f"{round(s['score'] / 10)}/10" if s["score"] is not None else "?"
        print(f"\nFit for this job: {fit} ({s['verdict']})  —  how well your experience matches it; tailoring can't change this."
              f"\n{s['rationale']}")
        for label, key in (("Knockouts", "knockouts"), ("Matched", "matched"), ("Missing", "missing")):
            items = json.loads(s[key]) if s[key] else []
            if items:
                print(f"\n{label}:\n" + "\n".join(f"  - {i}" for i in items))
    return 0


def jobs(args: argparse.Namespace) -> int:
    conn = _open_database()
    if args.id:
        return _print_job(conn, args.id)
    from swiss_job_engine.agents.planning import _shortlist

    rows = _shortlist(conn, 50)
    if not rows:
        print("shortlist is empty")
    for r in rows:
        print(f"job {r['id']:<4} {r['verdict']:8} {r['score']:>3}  {r['title']} | {r['company']}")
    return 0


def daily(args: argparse.Namespace) -> int:
    from swiss_job_engine.agents.market import due
    from swiss_job_engine.agents.planning import follow_ups_due

    conn, store = _open_database(), _store()
    _run_scout(conn, store, args)
    print()
    outcomes = _run_scorer(conn, store)
    kept = [o for o in outcomes if o.verdict != "skip"]
    print(f"\n=== Today: {len(kept)} of {len(outcomes)} new postings worth your time ===")
    for o in kept:
        print(f"job {o.job_id}  {o.verdict} {o.score}  {o.title} | {o.company}")
    print("\nNew alert listings (open the link; if it looks right, paste the posting into to_add):")
    _print_listings(conn, include_maybe=False)
    due_now = follow_ups_due(conn)
    if due_now:
        print("\nFollow-ups due:")
        for r in due_now:
            print(f"  {r['name']}, {r['company']} (due {r['follow_up_on']})")
    if due(date.today()):
        print("\nMarket analysis is due: run  market run")
    return 0


def tailor(args: argparse.Namespace) -> int:
    from swiss_job_engine.agents.tailor import run_tailor

    conn = _open_database()
    job_id = args.job_id
    if args.file:  # one posting file (e.g. from the old "2 - Agent\jobs" folder): add it, skip the Scorer
        from swiss_job_engine.agents.scout import add_posting_text

        job_id = _posting_from_file(conn, Path(args.file))
    if job_id is None:
        print("give a job number (from: jobs) or --file <posting.txt>")
        return 2
    llm = _llm(conn, "tailor")
    result = run_tailor(conn, _store(), llm, _profile(), job_id, args.language)
    print(result.report)
    print(f"\nFolder: {result.folder}")
    print("PASSED: read it yourself, then send." if result.passed else f"NOT PASSED after {result.rounds} rounds: see the report above.")
    _spent(llm)
    return 0 if result.passed else 1


def critic(args: argparse.Namespace) -> int:
    from swiss_job_engine.agents.tailor import run_critic_on_folder

    conn = _open_database()
    llm = _llm(conn, "critic")
    print(run_critic_on_folder(conn, _store(), llm, _profile(), Path(args.folder)))
    _spent(llm)
    return 0


def revise(args: argparse.Namespace) -> int:
    """Apply the Critic's required edits and/or your own changes, then rebuild and re-check."""
    from swiss_job_engine.agents.tailor import critic_edits, revise_folder, run_critic_on_folder

    folder = Path(args.folder)
    suggestions = critic_edits(folder) if args.critic_edits else []
    instruction = "\n".join(args.change or []) or None
    if not suggestions and not instruction:
        print("nothing to change: the report has no required edits and no --change was given")
        return 0
    conn = _open_database()
    llm = _llm(conn, "tailor")
    done, not_done = revise_folder(llm, _profile(), folder, suggestions, instruction)
    print("Changed:" if done else "Nothing was changed.")
    print("\n".join(f"  - {d}" for d in done))
    if not_done:
        print("Not changed:\n" + "\n".join(f"  - {n}" for n in not_done))
    if done:
        print("\nRebuilding the PDFs and re-checking...\n")
        print(run_critic_on_folder(conn, _store(), llm, _profile(), folder))
    _spent(llm)
    return 0


def add_detailed(args: argparse.Namespace) -> int:
    import yaml

    from swiss_job_engine.agents.tailor import add_detailed_version, run_critic_on_folder

    folder = Path(args.folder)
    language = yaml.safe_load((folder / "application.yaml").read_text(encoding="utf-8"))["language"]
    conn = _open_database()
    llm = _llm(conn, "tailor")
    print(f"written: {add_detailed_version(llm, _profile(), folder, language)}\n\nRebuilding and re-checking both CVs...\n")
    print(run_critic_on_folder(conn, _store(), llm, _profile(), folder))
    _spent(llm)
    return 0


def _posting_from_file(conn, path: Path) -> int:
    """Add one posting file and return the job to work on.

    An edited copy of a posting already in the tracker is stored as a new version (linked to the first one
    for market counts), and that new version is the one used, so your edits are what the agents read.
    A file from the to_add folder moves to to_add/done once it is in the tracker.
    """
    from swiss_job_engine.agents.scout import TO_ADD_DIR, add_posting_text

    r = add_posting_text(conn, _store(), _llm(conn, "scout"), path)
    conn.commit()
    job_id = r.job_id
    if r.status == "near_duplicate":
        print(f"posting updated: job {job_id} (your edited version of job {r.duplicate_of})")
    elif r.status == "exact_duplicate":
        print(f"posting already in the tracker unchanged: job {job_id}")
    else:
        print(f"posting added: job {job_id}")
    if path.resolve().parent == TO_ADD_DIR.resolve():
        done = TO_ADD_DIR / "done"
        done.mkdir(exist_ok=True)
        shutil.move(str(path), done / path.name)
        print(f"moved {path.name} to to_add\\done")
    return job_id


def add_and_score(path: str) -> int:
    """Add one posting file and score it. Returns the job number (used by the menu)."""
    from swiss_job_engine.agents.scout import add_posting_text

    conn = _open_database()
    job_id = _posting_from_file(conn, Path(path))
    _run_scorer(conn, _store(), [job_id], None)
    _print_job(conn, job_id)
    return job_id


def connector_brief(args: argparse.Namespace) -> int:
    from swiss_job_engine.agents.planning import run_connector

    conn = _open_database()
    llm = _llm(conn, "connector")
    print(f"written: {run_connector(conn, _store(), llm, _profile(), args.company, args.job)}")
    print("Nothing was sent. Read and edit the draft, send it yourself, then record it with: connector log")
    _spent(llm)
    return 0


def connector_log(args: argparse.Namespace) -> int:
    from swiss_job_engine.agents.planning import log_outreach

    conn = _open_database()
    log_outreach(conn, name=args.name, company=args.company, kind=args.kind, summary=args.summary, title=args.title,
                 direction=args.direction, follow_up_days=args.follow_up_days)
    print(f"logged: {args.kind} {args.direction}, {args.name} at {args.company}")
    return 0


def connector_due(_: argparse.Namespace) -> int:
    from swiss_job_engine.agents.planning import follow_ups_due

    rows = follow_ups_due(_open_database())
    print("\n".join(f"{r['name']}, {r['company']} (due {r['follow_up_on']}): {r['summary']}" for r in rows) or "no follow-ups due")
    return 0


EXCEL_TRACKER = DATABASE_PATH.parent / "application_tracker.xlsx"


def _excel(action, **kwargs) -> None:
    """Mirror the change in the Excel tracker, if there is one. Never fails the command."""
    if not EXCEL_TRACKER.exists():
        return
    try:
        row = action(EXCEL_TRACKER, **kwargs)
    except PermissionError:
        print(f"Excel tracker not updated: close {EXCEL_TRACKER.name} in Excel and update that row by hand")
        return
    print(f"Excel tracker: row {row}" if row else "Excel tracker: no row with this company and role title — update it by hand")


def _job_for_excel(conn, job) -> dict:
    org = conn.execute("SELECT name FROM companies WHERE id=?", (job["company_id"] or job["agency_id"],)).fetchone()
    return {"company": org["name"] if org else "?", "title": job["title"]}


def applications_add(args: argparse.Namespace) -> int:
    from swiss_job_engine.database import queries as db

    conn = _open_database()
    job = conn.execute("SELECT * FROM jobs WHERE id=?", (args.job_id,)).fetchone()
    if job is None or not (job["company_id"] or job["agency_id"]):
        print(f"job {args.job_id} not found, or it has no company")
        return 1
    key = f"job:{args.job_id}"
    db.upsert_application(conn, key, job_id=args.job_id, company_id=job["company_id"] or job["agency_id"], title=job["title"], channel=args.channel,
                          applied_at=args.date or date.today().isoformat(), status="applied", cv_version=args.folder, notes=args.notes)
    db.set_job_status(conn, args.job_id, "applied")
    conn.commit()
    print(f"recorded application {key}")
    from swiss_job_engine.database import excel_tracker

    _excel(excel_tracker.add_application, **_job_for_excel(conn, job),
           market=f"CH - {job['location']}" if job["location"] else None, channel=args.channel,
           applied=date.fromisoformat(args.date) if args.date else date.today(), cv_version=args.folder,
           link=job["source_url"], note=args.notes)
    return 0


def applications_find(args: argparse.Namespace) -> int:
    """Applications sent outside the engine (LinkedIn Easy Apply, company sites), found in Gmail."""
    from swiss_job_engine.agents import application_finder as af
    from swiss_job_engine.database import excel_tracker
    from swiss_job_engine.database import queries as db

    if not (DATABASE_PATH.parent / "gmail_credentials.json").exists():
        print("Gmail is not connected yet: see HOW_TO_USE.md, recipe N.")
        return 1
    conn = _open_database()
    llm = _llm(conn, "application_finder")
    print("Reading Gmail (read-only)...")
    mails = af.find_mails(af.gmail_service(), args.days)
    if not mails:
        print(f"No application emails in the last {args.days} days.")
        return 0
    print(f"Reading {len(mails)} emails...")
    found = af.extract(llm, mails)
    missing = af.missing_from(found, af.tracked_pairs(EXCEL_TRACKER, conn))
    print(f"\nApplications found: {len(found)}. Already in your tracker: {len(found) - len(missing)}. "
          f"Missing: {len(missing)}.  Cost: ${llm.spent_usd:.3f}")
    if not missing:
        return 0
    channel_label = {"easy_apply": "LinkedIn Easy Apply", "company_ats": "company site", "agency_direct": "agency",
                     "email": "email", "other": "other"}
    for i, f in enumerate(missing, 1):
        print(f"  {i:>2}. {f.applied}  {f.company[:28]:28}  {f.title[:48]:48}  ({channel_label[f.channel]})")
    if args.yes:
        chosen = missing
    else:
        answer = input("\nAdd to the tracker: Enter = all, numbers like 1,3,5, or n = none: ").strip().lower()
        if answer in ("n", "no", "nein", "nao", "não"):
            print("Nothing added.")
            return 0
        if answer:
            picks = {int(x) for x in re.findall(r"\d+", answer)}
            chosen = [f for i, f in enumerate(missing, 1) if i in picks]
        else:
            chosen = missing
    for f in chosen:
        company_id = db.get_or_create_company(conn, f.company)
        if company_id is None:
            print(f"  skipped (no company name): {f.title}")
            continue
        db.upsert_application(conn, f"gmail:{f.thread_id}", job_id=None, company_id=company_id, title=f.title,
                              channel=f.channel, applied_at=f.applied or date.today().isoformat(), status="applied",
                              notes=f"found in Gmail: {f.subject[:120]}")
        conn.commit()
        _excel(excel_tracker.add_application, company=f.company, title=f.title, market=f.location or None,
               channel=f.channel, applied=date.fromisoformat(f.applied) if f.applied else date.today(),
               cv_version=None, link=f.link or None, note="Found in Gmail")
    print(f"Added {len(chosen)} application(s).")
    return 0


def applications_update(args: argparse.Namespace) -> int:
    from swiss_job_engine.database import queries as db

    conn = _open_database()
    key = f"job:{args.job_id}"
    if not conn.execute("SELECT 1 FROM applications WHERE app_key=?", (key,)).fetchone():
        print(f"no application recorded for job {args.job_id}")
        return 1
    db.upsert_application(conn, key, status=args.status, outcome_at=date.today().isoformat(),
                          **({"rejection_reason": args.reason} if args.reason else {}))
    conn.commit()
    print(f"{key}: {args.status}")
    job = conn.execute("SELECT * FROM jobs WHERE id=?", (args.job_id,)).fetchone()
    if job:
        from swiss_job_engine.database import excel_tracker

        _excel(excel_tracker.update_status, **_job_for_excel(conn, job), status=args.status, when=date.today(), reason=args.reason)
    return 0


def market_run(args: argparse.Namespace) -> int:
    from swiss_job_engine.agents.market import due, run_market

    if not args.force and not due(date.today()):
        print("the last analysis is recent: not due yet (use --force to run anyway)")
        return 0
    conn = _open_database()
    llm = None if args.no_external else _llm(conn, "market")
    print(f"written: {run_market(conn, _store(), _profile(), llm)}")
    if llm:
        _spent(llm)
    return 0


def curator_run(_: argparse.Namespace) -> int:
    from swiss_job_engine.agents.planning import run_curator

    conn = _open_database()
    llm = _llm(conn, "curator")
    print(f"written: {run_curator(llm)}")
    _spent(llm)
    return 0


def strategist_run(_: argparse.Namespace) -> int:
    from swiss_job_engine.agents.planning import run_strategist

    conn = _open_database()
    llm = _llm(conn, "strategist")
    print(f"written: {run_strategist(conn, llm)}")
    _spent(llm)
    return 0


def mail_label(args: argparse.Namespace) -> int:
    """Sort recent job-search emails into the Applications and Networking labels (labels only, never sends)."""
    from swiss_job_engine.agents import mail_labeller as ml

    if not (DATABASE_PATH.parent / "gmail_credentials.json").exists():
        print("Gmail is not connected yet: see HOW_TO_USE.md, recipe N.")
        return 1
    conn = _open_database()
    llm = _llm(conn, "mail_labeller")
    print("Opening Gmail (the first time, a browser asks you to allow labelling)...")
    service = ml.gmail_service()
    threads = ml.find_candidates(service, args.days)
    if not threads:
        print(f"No unlabelled job-search emails in the last {args.days} days.")
        return 0
    print(f"Sorting {len(threads)} email threads...")
    result = ml.classify(llm, threads)
    plan = {tid: cat for tid, (cat, _) in result.items() if cat in ml.LABELS}
    by_id = {t.id: t for t in threads}
    for category, label in ml.LABELS.items():
        rows = [tid for tid, cat in plan.items() if cat == category]
        print(f"\n{label}: {len(rows)}")
        for tid in rows:
            t = by_id[tid]
            print(f"  - {t.date[:16]:16}  {t.sender[:35]:35}  {t.subject[:70]}")
    skipped = len(threads) - len(plan)
    print(f"\nLeft unlabelled (alerts, newsletters, personal): {skipped}.  Cost so far: ${llm.spent_usd:.3f}")
    if not plan:
        return 0
    if not args.yes and input("\nAdd these labels in Gmail? Nothing else changes. [y/N] ").strip().lower() not in ("y", "yes", "j", "ja", "s", "sim"):
        print("Nothing labelled.")
        return 0
    done = ml.apply_labels(service, plan, ml.ensure_labels(service))
    print(f"Labelled {done} threads.")
    return 0


def costs(_: argparse.Namespace) -> int:
    from swiss_job_engine.agents.llm import spend_summary

    rows = spend_summary(_open_database())
    for r in rows:
        print(f"{r['agent']:11} {r['model']:18} {r['calls']:>4} calls  ${r['usd']:.3f}")
    print(f"total: ${sum(r['usd'] for r in rows):.3f}")
    return 0


def postmortem_load(_: argparse.Namespace) -> int:
    from swiss_job_engine.job_postings.ingest import PostingStore
    from swiss_job_engine.postmortem.load_into_database import load_postmortem

    counts = load_postmortem(_open_database(), PostingStore(JOB_POSTINGS_DIR))
    print(", ".join(f"{k}={v}" for k, v in counts.items()))
    return 0


def postmortem_tables(_: argparse.Namespace) -> int:
    from swiss_job_engine.postmortem.evidence_tables import main

    main()
    return 0


def cv_pdf_name(content_file: Path, name: str, language: str) -> str:
    """Each content file gets its own PDF: cv_content_detailed.yaml -> <Name>_CV_EN_detailed.pdf."""
    variant = content_file.stem.removeprefix("cv_content").strip("_")
    suffix = f"_{variant}" if variant else ""
    return f"{name.replace(' ', '_')}_CV_{language.upper()}{suffix}.pdf"


def cv_build(args: argparse.Namespace) -> int:
    import yaml

    from swiss_job_engine.documents.cv_content import check_traceability, load_cv_content
    from swiss_job_engine.documents.cv_pdf import render_cv_pdf
    from swiss_job_engine.parsing.cv_parser import load_cv_pdf

    content_path = Path(args.content)
    profile = yaml.safe_load(PROFILE_PATH.read_text(encoding="utf-8"))
    content = load_cv_content(content_path, profile, EVIDENCE_DIR)

    problems = check_traceability(content, profile)
    print(f"traceability: {'OK' if not problems else f'{len(problems)} problem(s)'}")
    for prob in problems:
        print(f"  - {prob}")
    if problems and not args.force:
        print("not rendered — fix the content or the profile (or use --force to preview)")
        return 1

    out = content_path.parent / cv_pdf_name(content_path, content.name, content.language)
    render_cv_pdf(content, out)
    doc = load_cv_pdf(out)
    a = doc.analysis
    print(f"rendered: {out}")
    print(f"pages: {doc.pages}  |  words: {a.word_count}  |  photo: {'yes' if doc.photo_on_page1 else 'no'}")
    print(f"permit statement on line: {a.permit_line_index}  |  languages section: {a.has_languages_section}")
    print(f"roles recovered by parser: {len(a.roles)}  |  unreadable glyphs: {a.garbage_tokens}")
    for r in a.roles:
        ok = "ok " if r.start_ok and r.end_ok and r.bullets else "!! "
        print(f"  {ok}{r.title}  @  {r.company}  ({r.period}, {r.bullets} bullets)")
    print("parse defects: " + ("none" if not a.defects else ""))
    for d in a.defects:
        print(f"  - {d}")
    return 0 if not a.defects and doc.pages <= 2 else 1


def cv_design(args: argparse.Namespace) -> int:
    """Designed two-column CV (beige sidebar), on request: same checked content, other look."""
    import yaml

    from swiss_job_engine.documents.cv_content import check_traceability, load_cv_content
    from swiss_job_engine.documents.cv_design import render_cv_design

    content_path = Path(args.content)
    profile = yaml.safe_load(PROFILE_PATH.read_text(encoding="utf-8"))
    content = load_cv_content(content_path, profile, EVIDENCE_DIR)
    problems = check_traceability(content, profile)
    print(f"traceability: {'OK' if not problems else f'{len(problems)} problem(s)'}")
    for prob in problems:
        print(f"  - {prob}")
    if problems:
        return 1
    out = content_path.parent / cv_pdf_name(content_path, content.name, content.language).replace(".pdf", "_design.pdf")
    frame = (yaml.safe_load(content_path.read_text(encoding="utf-8")).get("photo") or {}).get("design_frame")
    _, pages = render_cv_design(content, out, photo_frame=frame)
    print(f"rendered: {out}\npages: {pages}")
    return 0 if pages <= 2 else 1


def linkedin_build(args: argparse.Namespace) -> int:
    import yaml

    from swiss_job_engine.documents.linkedin import build_linkedin

    content_path = Path(args.content)
    profile = yaml.safe_load(PROFILE_PATH.read_text(encoding="utf-8"))
    texts, problems = build_linkedin(content_path, profile)
    print(f"checks: {'OK' if not problems else f'{len(problems)} problem(s)'}")
    for prob in problems:
        print(f"  - {prob}")
    if problems and not args.force:
        print("not written — fix the content or the profile (or use --force to preview)")
        return 1
    for lang, md in texts.items():
        out = content_path.parent / f"linkedin_profile_{lang}.md"
        out.write_text(md, encoding="utf-8")
        print(f"written: {out}")
    return 0


def privacy_check(_: argparse.Namespace) -> int:
    from swiss_job_engine.privacy_check import scan, tracked_files

    hits = scan(tracked_files())
    for h in hits:
        print(h)
    print("privacy check: " + ("FAILED" if hits else "clean"))
    return 1 if hits else 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="job-engine", description="Swiss job-search engine")
    sub = p.add_subparsers(dest="area", required=True)

    database = sub.add_parser("database", help="the SQLite state store").add_subparsers(dest="action", required=True)
    database.add_parser("setup", help="create or upgrade the database").set_defaults(fn=database_setup)
    database.add_parser("summary", help="row counts and postings by role family").set_defaults(fn=database_summary)

    postings = sub.add_parser("postings", help="job postings").add_subparsers(dest="action", required=True)
    add = postings.add_parser("add", help="add posting text files or folders (default: the to_add folder)")
    add.add_argument("paths", nargs="*")
    add.add_argument("--url", help="link to the posting")
    add.add_argument("--listing", type=int, help="the alert listing this posting came from")
    add.set_defaults(fn=postings_add)

    sub.add_parser("daily", help="Scout + Scorer + today's summary").set_defaults(fn=daily, from_file=None, source=None)
    sc = sub.add_parser("scout", help="alerts and official feeds").add_subparsers(dest="action", required=True)
    scr = sc.add_parser("run", help="read alerts and feeds")
    scr.add_argument("--from-file", help="read one saved alert email instead of Gmail")
    scr.add_argument("--source", help="board name, with --from-file")
    scr.set_defaults(fn=scout_run)
    sc.add_parser("list", help="listings waiting for you").set_defaults(fn=scout_list)
    scd = sc.add_parser("dismiss", help="hide listings by number")
    scd.add_argument("ids", nargs="+", type=int)
    scd.set_defaults(fn=scout_dismiss)

    sco = sub.add_parser("score", help="screen new postings")
    sco.add_argument("--ids", nargs="*", type=int, help="score these jobs, even if already scored")
    sco.add_argument("--limit", type=int, help="score at most this many")
    sco.set_defaults(fn=score)
    jo = sub.add_parser("jobs", help="the shortlist, or one job's verdict")
    jo.add_argument("--id", type=int)
    jo.set_defaults(fn=jobs)

    ta = sub.add_parser("tailor", help="CV + cover letter for one job")
    ta.add_argument("job_id", type=int, nargs="?")
    ta.add_argument("--file", help="a posting .txt (pasted text or the old agent's COMPANY:/ROLE_TITLE: format); added, then tailored")
    ta.add_argument("--language", choices=["de", "en"], help="default: the language of the posting")
    ta.set_defaults(fn=tailor)
    cr = sub.add_parser("critic", help="re-check a tailored folder")
    cr.add_argument("folder")
    cr.set_defaults(fn=critic)

    rv = sub.add_parser("revise", help="apply the Critic's edits and/or your changes to a tailored folder, then re-check")
    rv.add_argument("folder")
    rv.add_argument("--critic-edits", action="store_true", help="apply the 'Required edits' from critic_report.md")
    rv.add_argument("--change", action="append",
                    help="in your own words: which Critic edits to apply and anything else to change (repeatable)")
    rv.set_defaults(fn=revise)
    dv = sub.add_parser("detailed", help="add a detailed CV to a folder tailored before detailed CVs existed")
    dv.add_argument("folder")
    dv.set_defaults(fn=add_detailed)

    con = sub.add_parser("connector", help="briefings and the outreach log").add_subparsers(dest="action", required=True)
    cob = con.add_parser("brief", help="company briefing + German draft (never sends)")
    cob.add_argument("company")
    cob.add_argument("--job", type=int)
    cob.set_defaults(fn=connector_brief)
    col = con.add_parser("log", help="record a message you sent or received")
    col.add_argument("--name", required=True)
    col.add_argument("--company", required=True)
    col.add_argument("--kind", required=True, choices=["linkedin_note", "linkedin_message", "email", "call", "meeting", "referral"])
    col.add_argument("--summary", required=True)
    col.add_argument("--title")
    col.add_argument("--direction", choices=["out", "in"], default="out")
    col.add_argument("--follow-up-days", type=int, default=7)
    col.set_defaults(fn=connector_log)
    con.add_parser("due", help="follow-ups that are due").set_defaults(fn=connector_due)

    ap = sub.add_parser("applications", help="the application log").add_subparsers(dest="action", required=True)
    apa = ap.add_parser("add", help="record an application you sent")
    apa.add_argument("job_id", type=int)
    apa.add_argument("--channel", required=True, choices=["company_ats", "easy_apply", "agency_direct", "referral", "email", "other"])
    apa.add_argument("--date", help="YYYY-MM-DD, default today")
    apa.add_argument("--folder", help="the tailored documents used")
    apa.add_argument("--notes")
    apa.set_defaults(fn=applications_add)
    apu = ap.add_parser("update", help="record an outcome")
    apu.add_argument("job_id", type=int)
    apu.add_argument("status", choices=["silent", "rejected", "screen", "assessment", "interview", "offer", "accepted", "withdrawn"])
    apu.add_argument("--reason")
    apu.set_defaults(fn=applications_update)
    apf = ap.add_parser("find", help="find applications in Gmail that are not in the tracker (Easy Apply, company sites)")
    apf.add_argument("--days", type=int, default=90)
    apf.add_argument("--yes", action="store_true", help="add all without asking")
    apf.set_defaults(fn=applications_find)

    ma = sub.add_parser("market", help="market analysis").add_subparsers(dest="action", required=True)
    mar = ma.add_parser("run", help="analyse stored postings")
    mar.add_argument("--force", action="store_true", help="run even if not due")
    mar.add_argument("--no-external", action="store_true", help="skip the web scan (free)")
    mar.set_defaults(fn=market_run)
    cu = sub.add_parser("curator", help="gap list to actions").add_subparsers(dest="action", required=True)
    cu.add_parser("run").set_defaults(fn=curator_run)
    st = sub.add_parser("strategist", help="weekly plan").add_subparsers(dest="action", required=True)
    st.add_parser("run").set_defaults(fn=strategist_run)
    sub.add_parser("costs", help="API spend per agent").set_defaults(fn=costs)

    pm = sub.add_parser("postmortem", help="September 2026 diagnosis").add_subparsers(dest="action", required=True)
    pm.add_parser("load", help="load post-mortem data into the database").set_defaults(fn=postmortem_load)
    pm.add_parser("tables", help="regenerate the evidence tables report").set_defaults(fn=postmortem_tables)

    cv = sub.add_parser("cv", help="CV documents").add_subparsers(dest="action", required=True)
    build = cv.add_parser("build", help="check, render and re-read a CV from a content file")
    build.add_argument("content", help="path to cv_content.yaml")
    build.add_argument("--force", action="store_true", help="render even if traceability fails (preview only)")
    build.set_defaults(fn=cv_build)
    design = cv.add_parser("design", help="designed two-column PDF (beige sidebar), built on request only")
    design.add_argument("content", help="path to cv_content.yaml")
    design.set_defaults(fn=cv_design)

    li = sub.add_parser("linkedin", help="LinkedIn profile text").add_subparsers(dest="action", required=True)
    lib = li.add_parser("build", help="check and write LinkedIn texts from a content file")
    lib.add_argument("content", help="path to linkedin_content.yaml")
    lib.add_argument("--force", action="store_true", help="write even if checks fail (preview only)")
    lib.set_defaults(fn=linkedin_build)

    ml = sub.add_parser("mail", help="Gmail: label job-search emails").add_subparsers(dest="action", required=True)
    mll = ml.add_parser("label", help="sort recent emails into JobEngine/Applications and JobEngine/Networking")
    mll.add_argument("--days", type=int, default=30, help="how far back to look (default 30)")
    mll.add_argument("--yes", action="store_true", help="apply without asking")
    mll.set_defaults(fn=mail_label)

    sub.add_parser("privacy-check", help="scan committable files for private data").set_defaults(fn=privacy_check)
    return p


def main(argv: list[str] | None = None) -> int:
    if argv is None and len(sys.argv) == 1 or argv == ["menu"]:  # `.\job` alone opens the menu
        from swiss_job_engine.menu import main as menu

        return menu()
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except Exception as exc:
        import anthropic

        from swiss_job_engine.agents.llm import LLMError

        if isinstance(exc, anthropic.AuthenticationError):
            print("The API key was rejected. Check ANTHROPIC_API_KEY.")
        elif isinstance(exc, anthropic.APIConnectionError):
            print("Could not reach the Anthropic API. Check your connection.")
        elif isinstance(exc, (LLMError, FileNotFoundError, ValueError)):
            print(f"Stopped: {exc}")
        else:
            raise
        return 1


if __name__ == "__main__":
    sys.exit(main())
