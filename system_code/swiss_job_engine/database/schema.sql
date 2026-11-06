-- swiss-job-engine state store. One SQLite file (data/applications.db), many thin agents.
-- Conventions: ISO-8601 UTC text timestamps; JSON stored as TEXT; no ORM.
-- Schema changes: bump user_version and add a migration in sje/db/repo.py.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS companies (
    id               INTEGER PRIMARY KEY,
    name             TEXT NOT NULL,                 -- display name as first seen
    normalized_name  TEXT NOT NULL UNIQUE,          -- dedupe key: lower, no legal suffix/punctuation
    kind             TEXT NOT NULL DEFAULT 'unknown'
                     CHECK (kind IN ('direct','agency','unknown')),
    industry         TEXT,
    size_band        TEXT,                          -- e.g. '1-50', '50-500', '500-5000', '5000+'
    careers_url      TEXT,
    on_watchlist     INTEGER NOT NULL DEFAULT 0,
    notes            TEXT,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

-- Every JD ever seen, applied to or not. Text lives in data/jd_corpus/<jd_id>.json.
CREATE TABLE IF NOT EXISTS jobs (
    id                     INTEGER PRIMARY KEY,
    jd_id                  TEXT NOT NULL UNIQUE,    -- sha1 of normalised text, 12 hex chars
    duplicate_of           INTEGER REFERENCES jobs(id),  -- near-duplicate of an earlier posting
    company_id             INTEGER REFERENCES companies(id),
    agency_id              INTEGER REFERENCES companies(id),  -- when posted by a recruiter for a client
    title                  TEXT NOT NULL,
    role_family            TEXT NOT NULL,           -- see sje/corpus/classify.py
    seniority              TEXT NOT NULL,
    location               TEXT,
    canton                 TEXT,
    posting_language       TEXT,
    language_requirements  TEXT,                    -- JSON {lang: level}
    requirements           TEXT,                    -- JSON (structured extraction; may be null until scored)
    source                 TEXT,                    -- LinkedIn | jobs.ch | company_website | agency | ...
    source_url             TEXT,
    date_found             TEXT,
    status                 TEXT NOT NULL DEFAULT 'new'
                           CHECK (status IN ('new','scored','shortlisted','applied','skipped','expired')),
    created_at             TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX IF NOT EXISTS ix_jobs_family ON jobs(role_family);
CREATE INDEX IF NOT EXISTS ix_jobs_company ON jobs(company_id);

-- Job-alert entries: title, company, city and link only. The full posting text is added by hand
-- (no scraping); it then becomes a row in `jobs`.
CREATE TABLE IF NOT EXISTS listings (
    id           INTEGER PRIMARY KEY,
    url_key      TEXT NOT NULL UNIQUE,   -- sha1 of the link without tracking parameters
    title        TEXT NOT NULL,
    company      TEXT,
    location     TEXT,
    url          TEXT,
    source       TEXT,
    is_agency    INTEGER NOT NULL DEFAULT 0,
    triage       TEXT NOT NULL CHECK (triage IN ('open','maybe','skip')),
    triage_note  TEXT,
    status       TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new','added','dismissed')),
    job_id       INTEGER REFERENCES jobs(id),
    first_seen   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE TABLE IF NOT EXISTS applications (
    id                     INTEGER PRIMARY KEY,
    app_key                TEXT NOT NULL UNIQUE,    -- stable human key, e.g. 'm0:sonova'
    job_id                 INTEGER REFERENCES jobs(id),   -- null when the JD was never captured
    company_id             INTEGER NOT NULL REFERENCES companies(id),
    title                  TEXT NOT NULL,
    channel                TEXT NOT NULL
                           CHECK (channel IN ('company_ats','easy_apply','agency_direct','referral','email','other')),
    ats                    TEXT,
    applied_at             TEXT NOT NULL,
    cv_version             TEXT,
    cover_letter           TEXT,
    cover_letter_language  TEXT,
    status                 TEXT NOT NULL
                           CHECK (status IN ('applied','silent','rejected','screen','interview','offer','accepted','withdrawn','assessment')),
    outcome_at             TEXT,
    rejection_reason       TEXT,
    notes                  TEXT,
    created_at             TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE TABLE IF NOT EXISTS contacts (
    id               INTEGER PRIMARY KEY,
    company_id       INTEGER REFERENCES companies(id),
    name             TEXT NOT NULL,
    title            TEXT,
    linkedin_url     TEXT,
    email            TEXT,
    relationship     TEXT,      -- recruiter | hiring_manager | peer | alumni | referrer | reference | ...
    source           TEXT,
    notes            TEXT,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    UNIQUE (name, company_id)
);

-- Every touchpoint: messages the candidate sent (logged by hand — nothing is ever sent by the
-- system), replies, calls, application events from the mailbox.
CREATE TABLE IF NOT EXISTS interactions (
    id               INTEGER PRIMARY KEY,
    contact_id       INTEGER REFERENCES contacts(id),
    application_id   INTEGER REFERENCES applications(id),
    kind             TEXT NOT NULL
                     CHECK (kind IN ('linkedin_note','linkedin_message','email','call','meeting','application_event','referral')),
    direction        TEXT NOT NULL CHECK (direction IN ('out','in','internal')),
    occurred_at      TEXT NOT NULL,
    summary          TEXT,
    evidence_ref     TEXT,      -- e.g. gmail thread id
    follow_up_on     TEXT,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE TABLE IF NOT EXISTS scores (
    id               INTEGER PRIMARY KEY,
    job_id           INTEGER NOT NULL REFERENCES jobs(id),
    rubric_version   TEXT NOT NULL,       -- prompts/<rubric> version
    scorer           TEXT NOT NULL,       -- 'manual:m0' | model id
    profile_version  TEXT,
    score            INTEGER CHECK (score BETWEEN 0 AND 100),
    verdict          TEXT NOT NULL CHECK (verdict IN ('apply','stretch','skip','fast_reject','slow_reject','plausible_screen')),
    level_fit        TEXT CHECK (level_fit IN ('under','fit','over')),
    knockouts        TEXT,                -- JSON list of quoted JD sentences
    matched          TEXT,                -- JSON
    missing          TEXT,                -- JSON
    rationale        TEXT,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX IF NOT EXISTS ix_scores_job ON scores(job_id);

-- Token spend per agent run (hard requirement: log cost of every LLM call batch).
CREATE TABLE IF NOT EXISTS runs (
    id                   INTEGER PRIMARY KEY,
    agent                TEXT NOT NULL,
    started_at           TEXT NOT NULL,
    finished_at          TEXT,
    model                TEXT,
    input_tokens         INTEGER NOT NULL DEFAULT 0,
    output_tokens        INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens    INTEGER NOT NULL DEFAULT 0,
    cache_write_tokens   INTEGER NOT NULL DEFAULT 0,
    items_processed      INTEGER NOT NULL DEFAULT 0,
    status               TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running','ok','error')),
    notes                TEXT
);
