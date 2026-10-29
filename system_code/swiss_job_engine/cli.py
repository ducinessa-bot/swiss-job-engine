"""`job-engine` command-line tool.

    job-engine database setup            create (or upgrade) 4_application_tracker/job_search.db
    job-engine database summary          row counts, postings by role family
    job-engine postings add PATH...      add job-posting text files (or folders of them)
    job-engine postmortem load           load the September 2026 post-mortem into the database
    job-engine postmortem tables         regenerate the post-mortem evidence tables
    job-engine cv build CONTENT.yaml     check a CV content file against the profile, render the PDF,
                                         and re-read it the way an applicant-tracking system would
    job-engine linkedin build CONTENT.yaml  LinkedIn profile text per language (checked like the CV)
    job-engine privacy-check             fail if any file git would commit contains private data
"""

from __future__ import annotations

import argparse
import sys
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


def postings_add(args: argparse.Namespace) -> int:
    from swiss_job_engine.job_postings.ingest import PostingStore, ingest_posting_file

    conn, store = _open_database(), PostingStore(JOB_POSTINGS_DIR)
    files: list[Path] = []
    for p in map(Path, args.paths):
        files.extend(sorted(p.glob("*.txt")) if p.is_dir() else [p])
    for f in files:
        r = ingest_posting_file(conn, store, f)
        extra = f" (copy of job {r.duplicate_of}, similarity {r.similarity})" if r.duplicate_of else ""
        print(f"{r.status:16} {r.jd_id}  {f.name}{extra}")
    conn.commit()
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

    out = content_path.parent / f"{content.name.replace(' ', '_')}_CV_{content.language.upper()}.pdf"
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
    add = postings.add_parser("add", help="add posting text files or folders")
    add.add_argument("paths", nargs="+")
    add.set_defaults(fn=postings_add)

    pm = sub.add_parser("postmortem", help="September 2026 diagnosis").add_subparsers(dest="action", required=True)
    pm.add_parser("load", help="load post-mortem data into the database").set_defaults(fn=postmortem_load)
    pm.add_parser("tables", help="regenerate the evidence tables report").set_defaults(fn=postmortem_tables)

    cv = sub.add_parser("cv", help="CV documents").add_subparsers(dest="action", required=True)
    build = cv.add_parser("build", help="check, render and re-read a CV from a content file")
    build.add_argument("content", help="path to cv_content.yaml")
    build.add_argument("--force", action="store_true", help="render even if traceability fails (preview only)")
    build.set_defaults(fn=cv_build)

    li = sub.add_parser("linkedin", help="LinkedIn profile text").add_subparsers(dest="action", required=True)
    lib = li.add_parser("build", help="check and write LinkedIn texts from a content file")
    lib.add_argument("content", help="path to linkedin_content.yaml")
    lib.add_argument("--force", action="store_true", help="write even if checks fail (preview only)")
    lib.set_defaults(fn=linkedin_build)

    sub.add_parser("privacy-check", help="scan committable files for private data").set_defaults(fn=privacy_check)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
