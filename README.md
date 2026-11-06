# Swiss Job Engine

A personal job-search system for the Zurich data market: **one private state store, a few small
single-purpose agents on top of it, and two hard rules — nothing is invented, and nothing is sent
automatically.**

I built it after 17 applications to Swiss data roles produced zero screening calls. Instead of
building a faster way to send applications, the first milestone was a diagnosis of why the
existing ones failed. Everything after that is designed around what the diagnosis found.

> **Using it day to day?** Start with [`HOW_TO_USE.md`](HOW_TO_USE.md) — how the files connect and
> step-by-step recipes (on Windows, run every command as `.\job <command>`).

> Status: all eight agents exist and have run on real postings. The Gmail connection needs the
> user's own OAuth client and hasn't yet run live; the dashboard isn't built.

---

## The problem, and what the diagnosis found

Seventeen applications in September 2026 → ten rejections, seven silences, no calls. A recruiter
screening each posting against the CV actually sent (rubric in
[`system_agent_instructions/screening_rubric.md`](system_agent_instructions/screening_rubric.md)), plus outcome timestamps from the
mailbox, showed:

| Finding | Evidence |
|---|---|
| Most applications were unwinnable on paper | 9 of 16 postings stated a hard requirement the CV did not meet (fluent German, *n* years in a named discipline, principal level, a mandatory system) |
| The target role was barely tested | only 1 of 17 applications was for the role family now being targeted |
| Fast rejections matched stated knockouts | all 3 rejections within 3 days lined up with a requirement quoted in the posting |
| Work authorisation was invisible | 10 of 16 CVs sent did not state the permit at all |
| Channel mattered | applications to recruitment agencies: 0 of 5 got any response; direct: 11 of 12 did |
| CV formatting was a minor factor | ATS keyword coverage was decent (median 0.63); parse defects were real but not decisive |

Conclusion: the main problem was **which roles were chosen**, not how the CV looked. So the
system's first job is to *stop* weak applications (the Scorer), not to produce more of them.

---

## Architecture

```
        ┌───────────────────── private workspace (gitignored) ─────────────────────┐
        │ 1_my_profile/          4_application_tracker/      2_job_postings_found/ │
        │ (only source of facts) (job_search.db: all state)  (every posting)       │
        └───────────▲──────────────────────▲────────────────────────▲────────────┘
                        │                  │                    │
   Scout ──► Scorer ──► (you decide) ──► Tailor ⇄ Critic ──► you send by hand
     │                                                           │
     └──► Market analyst ──► Curator          Connector (drafts only) ──► logs what you sent
                       └────────► Strategist (weekly plan, funnel metrics) ◄────┘
```

| Agent | Job | Status |
|---|---|---|
| **Scout** | Collects postings from job-alert emails, official career-page feeds and agency listings (no scraping). Deduplicates. | built |
| **Scorer** | Screens every posting against the profile like a strict Swiss recruiter; only `apply`/`stretch` reach the candidate. | built |
| **Tailor** | CV + cover letter per role, from the profile only; German or English. | built |
| **Critic** | Adversarial review of every Tailor output: every claim traced to the profile, ATS parse, Swiss conventions. Loops until pass. | built |
| **Market analyst** | Skill/tool frequency by role family, changes since last run, German-requirement share. | built |
| **Curator** | Turns the market gap list into courses, certificates, meetups within the runway. | built |
| **Connector** | Company research and **drafted** outreach. Never sends. Logs what the candidate sent. | built |
| **Strategist** | Weekly plan from funnel metrics, by channel. | built |

---

## Where to start — the folders follow the workflow

The numbered folders are the job search itself, in the order you use them. Each has a README
saying what it holds, what to do there, and what comes next.

| Step | Folder | What happens here | Status |
|---|---|---|---|
| 0 | [`0_diagnosis_sept_2026/`](0_diagnosis_sept_2026/) | Why the first applications failed — read the report first | ✅ done |
| 1 | [`1_my_profile/`](1_my_profile/) | **Start here.** Career facts with sources; the only facts agents may use | ✅ done |
| 2 | [`2_job_postings_found/`](2_job_postings_found/) | Every posting collected (applied to or not), de-duplicated | ✅ |
| 3 | [`3_tailored_cvs_and_letters/`](3_tailored_cvs_and_letters/) | CV + cover letter per role, checked before you see it | ✅ |
| 4 | [`4_application_tracker/`](4_application_tracker/) | The database: postings, scores, applications, contacts, costs | ✅ done |
| 5 | [`5_networking/`](5_networking/) | Company briefings and outreach **drafts** — you send them yourself | ✅ |
| 6 | [`6_market_insights/`](6_market_insights/) | What the market asks for, and the skill gaps to close | ✅ |
| 7 | [`7_weekly_plan/`](7_weekly_plan/) | Weekly plan and funnel metrics; then the cycle repeats from step 2 | ✅ |

The contents of steps 0–7 are private (only their READMEs are published). The `system_` folders
are the machinery:

| Folder | What it is |
|---|---|
| [`system_code/`](system_code/swiss_job_engine/) | All code: `database/` (schema + queries), `job_postings/` (adding, de-duplicating, classifying), `parsing/` (CVs, posting files, language detection), `documents/` (CV and LinkedIn building and checks), `postmortem/` (step 0), `privacy_check.py`, `cli.py` (the `job-engine` command) |
| [`system_agent_instructions/`](system_agent_instructions/) | Versioned instructions for the agents (e.g. the screening rubric) |
| [`system_example_data/`](system_example_data/) | Fictional postings to try the pipeline without private data |
| [`system_tests/`](system_tests/) | Unit tests (synthetic data only) |

---

## Data model

`system_code/swiss_job_engine/database/schema.sql` is the full definition; the file lives in `4_application_tracker/job_search.db`. In short:

- **companies** — employer or recruitment agency (`kind`), watchlist flag.
- **jobs** — every posting seen, applied to or not; role family, seniority, language
  requirements; `duplicate_of` links re-posts and agency copies to the original.
- **applications** — what was sent, through which channel, with which CV, and what happened.
- **contacts** / **interactions** — every touchpoint in either direction. Outgoing messages are
  logged here *after* the candidate sends them by hand.
- **scores** — Scorer verdicts, with the rubric version and the quoted knockout sentences.
- **runs** — token usage per agent run, so cost is visible.

---

## Quick start

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pytest
```

Try it on the fictional postings, in a scratch workspace (your real folders are untouched):

```bash
SWISS_JOB_ENGINE_WORKSPACE=/tmp/job-engine-demo uv run job-engine postings add system_example_data/job_postings
SWISS_JOB_ENGINE_WORKSPACE=/tmp/job-engine-demo uv run job-engine database summary
```

### Commands

| Command | Does |
|---|---|
| `job-engine database setup` | Create or upgrade the database |
| `job-engine database summary` | Row counts and postings by role family |
| `job-engine daily` | Scout, Scorer, and what deserves attention today |
| `job-engine scout run\|list\|dismiss` | Alert emails (Gmail read-only) and official Greenhouse, Lever and SmartRecruiters feeds |
| `job-engine postings add [PATH…]` | Add posting text files; default folder `2_job_postings_found/to_add/` |
| `job-engine score` / `jobs` | Screen new postings / show the shortlist or one verdict |
| `job-engine tailor JOB_ID` / `critic FOLDER` | CV + cover letter, reviewed in a loop / re-check after hand edits |
| `job-engine connector brief\|log\|due` | Briefing + German draft (never sends) / outreach log |
| `job-engine applications add\|update` | Application log and outcomes |
| `job-engine market run` / `curator run` / `strategist run` | Gap list / learning plan / weekly plan |
| `job-engine costs` | API spend per agent |
| `job-engine postmortem load` | Load the September 2026 diagnosis into the database |
| `job-engine postmortem tables` | Regenerate the post-mortem evidence tables |
| `job-engine cv build CONTENT.yaml` | Check a CV content file against the profile (every number must trace to a cited source), render the PDF, and re-read it like an applicant-tracking system |
| `job-engine linkedin build CONTENT.yaml` | LinkedIn profile text (headline, About, roles, education) in each configured language — numbers traced to the profile in every language, LinkedIn character limits enforced |
| `job-engine privacy-check` | Fail if anything git would commit contains private data |

If your system blocks the generated `job-engine` launcher (e.g. Windows Smart App Control),
run any command as `uv run python -m swiss_job_engine.cli <command>` — same behaviour.

Posting text files use a small header followed by the posting text — see
[`system_example_data/job_postings/`](system_example_data/job_postings/).

---

## Privacy design

This repository is public; the candidate's data is not.

- The contents of the numbered folders (steps 0–7) and all PDFs/databases are gitignored from the
  first commit; only each folder's README is published.
- No personal name, contact or company relationship appears in code — loaders read them from
  private files at run time.
- `job-engine privacy-check` builds its list of sensitive strings *from the private files* (so
  the list itself is never committed), scans everything git would commit, and also matches
  phone-number and Brazilian tax-ID patterns. It was verified by planting a real address in a
  tracked file and confirming the check fails.
- No agent sends anything. LinkedIn automation of any kind is out of scope by design: it breaks
  the platform's terms and automated-looking outreach is part of what fails.

---

## Design decisions

- **One state store, thin agents.** Every agent reads and writes the same SQLite file through
  `database/queries.py`. No agent keeps its own state, so the funnel is always queryable in one place.
- **SQLite and plain functions, no ORM.** A single-user system with tens of thousands of rows at
  most; the schema is readable in one file.
- **Deterministic first, LLM only where judgement is needed.** Parsing, language detection, role
  classification and deduplication are rules with tests. Models are reserved for screening,
  writing and review — cheaper, reproducible, and easier to debug.
- **A profile with provenance.** Each fact in `profile.yaml` has a source document or is marked
  self-reported, plus wording rules (e.g. "designed and piloted", never "rolled out") and an
  explicit list of claims that must never be made. Swiss employers check work certificates and
  references, so inflation is a real risk, not a style issue.
- **Duplicates are kept, not dropped.** Re-posts and agency copies are linked to the original:
  useful signal for Scout, counted once by the Market analyst.
- **CV wording separate from CV facts.** A CV content file holds only wording; titles, employers,
  dates, education and contact details are pulled from the profile by id, and every number in a
  bullet must appear in the profile entries it cites. A CV cannot misstate a title or a metric.
- **Versioned prompts.** Agent instructions live in `system_agent_instructions/` and their version is stored with
  every score.

## What worked, what didn't

- **Diagnosis before automation was the right call.** It changed the plan: the system's priority
  is filtering, not volume.
- **The simulated screening matched reality on 7 of 10 responses** — but it was scored with the
  outcomes known, so treat that as weak confirmation, not validation.
- **Regex language-requirement extraction needed manual review**: postings mixing several
  languages in one sentence ("German and English fluent, French a plus") broke it until clauses
  were split. Final values in the diagnosis were reviewed by hand.
- **A privacy slip was caught in review**: contact names briefly ended up in source code. That is
  why `privacy-check` exists.
- **Rebuilding the database from stored postings exposed a duplicate-detection bug** (each
  posting matched itself). Now covered by a test.

## Known limitations

- Near-duplicate search is a linear scan; fine to ~10k postings, then needs MinHash/LSH.
- Role classification is title-based; titles like "Data & AI Specialist" are ambiguous.
- Skill counts use a fixed vocabulary and regular expressions: transparent and free, but they miss
  what the vocabulary doesn't list and can't tell "required" from "nice to have".
- Cost tracking covers tokens, not web-search fees ($0.01 per search).
- The disk cache makes reruns free, but an identical rerun also returns the identical answer.
- Alert emails carry only title, company and link, so full postings from job boards are pasted by hand.
  This is the price of not scraping.
- If an agency re-post is added before the employer's own posting, the agency copy becomes the
  "original".
- Running inside a OneDrive-synced folder causes file locks in `.venv` (see below).

## Roadmap

| Milestone | Scope | Status |
|---|---|---|
| 0 | Diagnosis of past applications | ✅ |
| 1 | Data layer: profile, database, job-posting store | ✅ |
| 2 | Scout + Scorer, daily | ✅ (Gmail needs the user's OAuth setup) |
| 3 | Tailor + Critic loop; Claude Code skills for interactive use | ✅ |
| 4 | Market analyst + Curator | ✅ |
| 5 | Connector | ✅ |
| 6 | Strategist ✅; dashboard, final write-up | open |

---

### Note for Windows + OneDrive users

OneDrive locks files inside `.venv` while syncing, which breaks installs. Keep the virtual
environment outside the synced folder and let uv copy files instead of hard-linking them:

```powershell
setx UV_PROJECT_ENVIRONMENT "%USERPROFILE%\.venvs\swiss-job-engine"
setx UV_LINK_MODE copy
```

Then open a new terminal and run `uv sync`.
