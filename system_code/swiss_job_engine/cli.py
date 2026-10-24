"""`job-engine` command-line tool.

    job-engine database setup            create (or upgrade) 4_application_tracker/job_search.db
    job-engine database summary          row counts, postings by role family
    job-engine postings add PATH...      add job-posting text files (or folders of them)
    job-engine postmortem load           load the September 2026 post-mortem into the database
    job-engine postmortem tables         regenerate the post-mortem evidence tables
    job-engine privacy-check             fail if any file git would commit contains private data
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from swiss_job_engine.paths import DATABASE_PATH, JOB_POSTINGS_DIR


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

    sub.add_parser("privacy-check", help="scan committable files for private data").set_defaults(fn=privacy_check)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
