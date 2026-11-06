"""Thin repository layer over sqlite3. No ORM: each function is one statement or a get-or-create.

Agents call these functions; nothing else writes to the database.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path
from typing import Any, Iterator

from swiss_job_engine.job_postings.text_normalization import normalize_company

SCHEMA_VERSION = 2


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(path: Path | str) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """Idempotent: creates missing tables, records the schema version."""
    sql = resources.files("swiss_job_engine.database").joinpath("schema.sql").read_text(encoding="utf-8")
    conn.executescript(sql)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.commit()


def _json(value: Any) -> str | None:
    return None if value is None else json.dumps(value, ensure_ascii=False)


# --- companies -------------------------------------------------------------------------------


def get_or_create_company(conn: sqlite3.Connection, name: str, kind: str = "unknown", **fields: Any) -> int | None:
    """Returns None for placeholder names ('unknown', 'not specified')."""
    key = normalize_company(name)
    if key is None:
        return None
    row = conn.execute("SELECT id, kind FROM companies WHERE normalized_name = ?", (key,)).fetchone()
    if row:
        if row["kind"] == "unknown" and kind != "unknown":
            conn.execute("UPDATE companies SET kind = ? WHERE id = ?", (kind, row["id"]))
        if fields:
            sets = ", ".join(f"{k} = COALESCE({k}, ?)" for k in fields)
            conn.execute(f"UPDATE companies SET {sets} WHERE id = ?", (*fields.values(), row["id"]))
        return int(row["id"])
    cols = ["name", "normalized_name", "kind", *fields]
    cur = conn.execute(
        f"INSERT INTO companies ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
        (name, key, kind, *fields.values()),
    )
    return int(cur.lastrowid)


# --- jobs ------------------------------------------------------------------------------------


def job_by_jd_id(conn: sqlite3.Connection, jd_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM jobs WHERE jd_id = ?", (jd_id,)).fetchone()


def insert_job(conn: sqlite3.Connection, **job: Any) -> int:
    for k in ("language_requirements", "requirements"):
        if k in job and not isinstance(job[k], (str, type(None))):
            job[k] = _json(job[k])
    cols = list(job)
    cur = conn.execute(
        f"INSERT INTO jobs ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(job.values())
    )
    return int(cur.lastrowid)


def set_job_status(conn: sqlite3.Connection, job_id: int, status: str) -> None:
    conn.execute("UPDATE jobs SET status = ? WHERE id = ?", (status, job_id))


# --- applications ----------------------------------------------------------------------------


def upsert_application(conn: sqlite3.Connection, app_key: str, **fields: Any) -> int:
    row = conn.execute("SELECT id FROM applications WHERE app_key = ?", (app_key,)).fetchone()
    if row:
        if fields:
            sets = ", ".join(f"{k} = ?" for k in fields)
            conn.execute(f"UPDATE applications SET {sets} WHERE id = ?", (*fields.values(), row["id"]))
        return int(row["id"])
    cols = ["app_key", *fields]
    cur = conn.execute(
        f"INSERT INTO applications ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
        (app_key, *fields.values()),
    )
    return int(cur.lastrowid)


# --- contacts & interactions -----------------------------------------------------------------


def get_or_create_contact(conn: sqlite3.Connection, name: str, company_id: int | None, **fields: Any) -> int:
    row = conn.execute(
        "SELECT id FROM contacts WHERE name = ? AND company_id IS ?", (name, company_id)
    ).fetchone()
    if row:
        return int(row["id"])
    cols = ["name", "company_id", *fields]
    cur = conn.execute(
        f"INSERT INTO contacts ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
        (name, company_id, *fields.values()),
    )
    return int(cur.lastrowid)


def add_interaction(conn: sqlite3.Connection, **fields: Any) -> int:
    """Idempotent on (kind, occurred_at, evidence_ref/summary)."""
    row = conn.execute(
        "SELECT id FROM interactions WHERE kind = ? AND occurred_at = ? AND "
        "COALESCE(evidence_ref, summary, '') = COALESCE(?, ?, '')",
        (fields["kind"], fields["occurred_at"], fields.get("evidence_ref"), fields.get("summary")),
    ).fetchone()
    if row:
        return int(row["id"])
    cols = list(fields)
    cur = conn.execute(
        f"INSERT INTO interactions ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
        tuple(fields.values()),
    )
    return int(cur.lastrowid)


# --- scores ----------------------------------------------------------------------------------


def add_score(conn: sqlite3.Connection, job_id: int, **fields: Any) -> int:
    for k in ("knockouts", "matched", "missing"):
        if k in fields and not isinstance(fields[k], (str, type(None))):
            fields[k] = _json(fields[k])
    existing = conn.execute(
        "SELECT id FROM scores WHERE job_id = ? AND scorer = ? AND rubric_version = ?",
        (job_id, fields["scorer"], fields["rubric_version"]),
    ).fetchone()
    if existing:
        sets = ", ".join(f"{k} = ?" for k in fields)
        conn.execute(f"UPDATE scores SET {sets} WHERE id = ?", (*fields.values(), existing["id"]))
        return int(existing["id"])
    cols = ["job_id", *fields]
    cur = conn.execute(
        f"INSERT INTO scores ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
        (job_id, *fields.values()),
    )
    return int(cur.lastrowid)


# --- token spend -----------------------------------------------------------------------------


class RunLog:
    """Accumulates token usage for one agent run; written on exit (also on error)."""

    def __init__(self, conn: sqlite3.Connection, agent: str, model: str | None = None) -> None:
        self.conn, self.agent, self.model = conn, agent, model
        self.input_tokens = self.output_tokens = self.cache_read_tokens = self.cache_write_tokens = 0
        self.items_processed = 0
        self.notes: list[str] = []
        self.id: int | None = None

    def add_usage(self, usage: Any) -> None:
        """Accepts an Anthropic SDK `usage` object or a dict with the same field names."""
        get = (lambda k: usage.get(k, 0)) if isinstance(usage, dict) else (lambda k: getattr(usage, k, 0) or 0)
        self.input_tokens += get("input_tokens")
        self.output_tokens += get("output_tokens")
        self.cache_read_tokens += get("cache_read_input_tokens")
        self.cache_write_tokens += get("cache_creation_input_tokens")


@contextmanager
def run_log(conn: sqlite3.Connection, agent: str, model: str | None = None) -> Iterator[RunLog]:
    log = RunLog(conn, agent, model)
    cur = conn.execute("INSERT INTO runs (agent, started_at, model) VALUES (?, ?, ?)", (agent, utcnow(), model))
    log.id = int(cur.lastrowid)
    conn.commit()
    status = "ok"
    try:
        yield log
    except Exception as exc:
        status = "error"
        log.notes.append(f"{type(exc).__name__}: {exc}")
        raise
    finally:
        conn.execute(
            "UPDATE runs SET finished_at=?, input_tokens=?, output_tokens=?, cache_read_tokens=?, "
            "cache_write_tokens=?, items_processed=?, status=?, notes=? WHERE id=?",
            (utcnow(), log.input_tokens, log.output_tokens, log.cache_read_tokens, log.cache_write_tokens,
             log.items_processed, status, "\n".join(log.notes) or None, log.id),
        )
        conn.commit()
