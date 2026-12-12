# Swiss Job Engine

A personal job-search system for the Zurich data market: **one private state store, a few small
single-purpose agents on top of it, and two hard rules: nothing is invented, and nothing is sent
automatically.**

I built it after 17 applications to Swiss data roles produced zero screening calls. Instead of
building a faster way to send applications, the first milestone was a diagnosis of why the
existing ones failed. Everything after that is designed around what the diagnosis found.

---

## Using it: one command, one menu

Everything runs from a numbered menu. You don't need to remember any commands.

**Windows** (in the `swiss-job-engine` folder):

```powershell
.\job
```

**macOS / Linux:**

```bash
uv run job-engine
```

Type a number, press Enter, and the menu asks for everything else: which job, which language,
whether to apply the reviewer's suggestions. Anything that costs money says roughly how much and
waits for your `y`. `Ctrl+C` takes you back to the menu.

| # | Menu option | What happens | Typical cost |
|---|---|---|---|
| 1 | **Tailor my CV + cover letter for a job** | Paste a posting or pick a saved one. Optional fit check first, then a tailored CV (standard and detailed) and cover letter, reviewed by the Critic until they pass. You can then ask for changes in your own words. | $0.50–2 |
| 2 | **Improve or re-check a CV I already tailored** | Apply the Critic's suggestions, ask for your own changes, or re-check after editing by hand. | $0.10–0.50 |
| 3 | **Applications** | Logs applications and outcomes in the database and the Excel tracker, and finds applications sent elsewhere (LinkedIn Easy Apply, company sites) in Gmail so they can be added. | free; Gmail search ~$0.01–0.05 |
| 4 | **Find jobs** | Reads job-alert emails and official career-page feeds, screens new postings, shows the shortlist. | ~$0.07 per posting screened |
| 5 | **Rebuild my master CVs and LinkedIn texts** | After you edit them: every number re-checked against the profile, PDFs rebuilt. | free |
| 6 | **Prepare outreach to a company** | Company briefing, who to look for, a German draft message. You send it yourself. | $0.30–1 |
| 7 | **Weekly plan, market, costs** | Weekly plan from the funnel, market skill gaps, follow-ups due, API spend. | varies |
| 8 | **Open a folder or file** | Tailored CVs, profile, tracker, the guide. | free |
| 9 | **Label my job emails in Gmail** | Sorts recent emails into `JobEngine/Applications` and `JobEngine/Networking`. Shows the list first; only adds labels. | $0.01–0.05 |

Every CV comes out as a **PDF and an editable Word copy** side by side. Edit the Word file for last
touches before sending. Changes you want the engine to keep go through options 1 and 2, or the
CV's YAML file.

**Day-to-day guide:** [`HOW_TO_USE.md`](HOW_TO_USE.md) has step-by-step recipes for everything
the menu does, plus how to edit the profile, CVs and settings by hand.

---

## Setup (once)

Requires Python 3.11+, [uv](https://docs.astral.sh/uv/) and an Anthropic API key.

```bash
uv sync
uv run python -m pytest          # optional: the test suite uses synthetic data only
```

Set `ANTHROPIC_API_KEY` in your environment. On Windows, saving it once as a user variable is
enough: the menu picks it up even in terminals opened earlier.

Optional, for options 4 and 9: a Google Cloud OAuth client (Desktop app) saved as
`4_application_tracker/gmail_credentials.json`. Reading alerts uses a read-only permission; email
labelling asks once for a separate one and only ever adds labels. Publish the OAuth app (it can stay
unverified) or Google expires the sign-in every 7 days. Steps in `HOW_TO_USE.md`, recipe N.

**Try it without your own data:** point the engine at a scratch workspace and load the fictional
postings:

```bash
SWISS_JOB_ENGINE_WORKSPACE=/tmp/job-engine-demo uv run job-engine postings add system_example_data/job_postings
SWISS_JOB_ENGINE_WORKSPACE=/tmp/job-engine-demo uv run job-engine database summary
```

<details>
<summary>Direct commands (for scripting; the menu calls these)</summary>

Run any of them as `.\job <command>` on Windows or `uv run job-engine <command>` elsewhere.
`--help` on any command lists its options.

| Command | Does |
|---|---|
| `daily` | Scout, Scorer, and what deserves attention today |
| `scout run` · `postings add` · `score` · `jobs` | Collect postings / add files / screen / shortlist |
| `tailor JOB_ID` · `critic FOLDER` · `revise FOLDER` | Tailor, re-check, apply changes |
| `cv build FILE.yaml` · `linkedin build FILE.yaml` | Build a CV (PDF + Word) / LinkedIn texts, with traceability checks |
| `applications add\|update` | Application log and outcomes |
| `connector brief\|log\|due` | Outreach briefing and log (never sends) |
| `market run` · `curator run` · `strategist run` | Gap list / learning plan / weekly plan |
| `mail label` | Gmail labels (adds labels only) |
| `costs` · `database summary` · `privacy-check` | Spend per agent / counts / pre-commit privacy scan |

</details>

---

## The problem, and what the diagnosis found

Seventeen applications in September 2026 → ten rejections, seven silences, no calls. A recruiter
screening each posting against the CV actually sent (rubric in
[`system_agent_instructions/screening_rubric.md`](system_agent_instructions/screening_rubric.md)),
plus outcome timestamps from the mailbox, showed:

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
                    │                      │                        │
   Scout ──► Scorer ──► (you decide) ──► Tailor ⇄ Critic ──► you send by hand
     │                                                           │
     └──► Market analyst ──► Curator          Connector (drafts only) ──► logs what you sent
                       └────────► Strategist (weekly plan, funnel metrics) ◄────┘
                                  Mail Labeller (Gmail labels only)
```

| Agent | Job |
|---|---|
| **Scout** | Collects postings from job-alert emails, official career-page feeds and agency listings (no scraping). Deduplicates. |
| **Scorer** | Screens every posting against the profile like a strict Swiss recruiter; only `apply`/`stretch` reach the candidate. |
| **Tailor** | CV (standard + detailed) and cover letter per role, from the profile only; German or English. |
| **Critic** | Adversarial review of every Tailor output: every claim traced to the profile, ATS parse, Swiss conventions, a 0–10 grade. Loops until pass. |
| **Editor** | Applies the Critic's suggestions or the candidate's own changes: rewording, adding, splitting, moving or removing bullets. |
| **Market analyst** | Skill/tool frequency by role family, changes since last run, German-requirement share. |
| **Curator** | Turns the market gap list into courses, certificates, meetups within the runway. |
| **Connector** | Company research and **drafted** outreach. Never sends. Logs what the candidate sent. |
| **Strategist** | Weekly plan from funnel metrics, by channel. |
| **Mail Labeller** | Sorts job-search emails into two Gmail labels. Adds labels only. |

---

## Folders follow the workflow

| Step | Folder | What happens here |
|---|---|---|
| 0 | [`0_diagnosis_sept_2026/`](0_diagnosis_sept_2026/) | Why the first applications failed |
| 1 | [`1_my_profile/`](1_my_profile/) | Career facts with sources: the only facts agents may use |
| 2 | [`2_job_postings_found/`](2_job_postings_found/) | Every posting collected, de-duplicated |
| 3 | [`3_tailored_cvs_and_letters/`](3_tailored_cvs_and_letters/) | CV + cover letter per role, checked before you see it |
| 4 | [`4_application_tracker/`](4_application_tracker/) | The database and Excel tracker |
| 5 | [`5_networking/`](5_networking/) | Company briefings and outreach **drafts** |
| 6 | [`6_market_insights/`](6_market_insights/) | What the market asks for, and the skill gaps |
| 7 | [`7_weekly_plan/`](7_weekly_plan/) | Weekly plan and funnel metrics |

The contents of steps 0–7 are private (only their READMEs are published). The `system_` folders
are the machinery: [`system_code/`](system_code/swiss_job_engine/) (all code, including `menu.py`),
[`system_agent_instructions/`](system_agent_instructions/) (versioned agent prompts),
[`system_example_data/`](system_example_data/) (fictional postings) and
[`system_tests/`](system_tests/) (synthetic data only).

---

## Privacy design

This repository is public; the candidate's data is not.

- The contents of the numbered folders, all PDFs, Word files, databases and Gmail tokens are
  gitignored; only each folder's README is published.
- No personal name, contact, employer or company relationship appears in code: loaders read them
  from private files at run time.
- `job-engine privacy-check` builds its list of sensitive strings *from the private files* (so the
  list itself is never committed), scans everything git would commit, and also matches phone-number
  and Brazilian tax-ID patterns.
- No agent sends anything. Gmail access is read-only for alerts and add-labels-only for sorting.
  LinkedIn automation of any kind is out of scope by design.

---

## Design decisions

- **One state store, thin agents.** Every agent reads and writes the same SQLite file through
  `database/queries.py`, so the funnel is always queryable in one place.
- **A menu over a command line.** The person using it day to day isn't a developer. The menu asks
  questions in plain language, shows costs before spending, and calls the same commands a script
  would.
- **Deterministic first, LLM only where judgement is needed.** Parsing, language detection, role
  classification and deduplication are rules with tests. A small model handles extraction and
  classification; a larger one writing and review. Token spend is logged per run.
- **A profile with provenance.** Each fact in `profile.yaml` has a source document or is marked
  self-reported, plus wording rules and claims that must never be made. Swiss employers check work
  certificates and references, so inflation is a real risk, not a style issue.
- **CV wording separate from CV facts.** A CV content file holds only wording; titles, employers,
  dates and education come from the profile by id, and every number must appear in the profile
  entries it cites. Code also enforces the candidate's rules: every role keeps its scope line, no
  UK module marks, the exact permit wording, and wording a native German reviewer ruled out.
- **Native-speaker feedback as a style guide.** German corrections are kept in a private guide that
  every German-writing agent receives, and the hard rules are checked in code.
- **Versioned prompts.** Agent instructions live in `system_agent_instructions/`; their version is
  stored with every score.

## What worked, what didn't

- **Diagnosis before automation was the right call.** It changed the plan: filtering, not volume.
- **The simulated screening matched reality on 7 of 10 responses**, but it was scored with the
  outcomes known, so treat that as weak confirmation, not validation.
- **Prompt rules alone weren't enough.** Rules like "never drop a role's scope line" were broken
  until they became code checks that block the CV.
- **A text-replace-only editor was too limited.** Asked to move a project into its own bullet, it
  refused. It now has add, split, move and remove operations.
- **A privacy slip was caught in review**: contact names briefly ended up in source code. That is
  why `privacy-check` exists.

## Known limitations

- Near-duplicate search is a linear scan; fine to ~10k postings.
- Role classification is title-based; titles like "Data & AI Specialist" are ambiguous.
- Skill counts use a fixed vocabulary: transparent and free, but blind to what it doesn't list.
- Alert emails carry only title, company and link, so full postings from job boards are pasted by
  hand. This is the price of not scraping.
- Edits made in the Word copy aren't read back; the next rebuild overwrites them.
- Cost tracking covers tokens, not web-search fees.

---

### Note for Windows + OneDrive users

OneDrive locks files inside `.venv` while syncing, which breaks installs. Keep the virtual
environment outside the synced folder and let uv copy files instead of hard-linking them (the
`job.cmd` launcher sets both for you):

```powershell
setx UV_PROJECT_ENVIRONMENT "%USERPROFILE%\.venvs\swiss-job-engine"
setx UV_LINK_MODE copy
```

If Windows blocks the generated `job-engine` or `pytest` launchers (Smart App Control), run them
through Python: `uv run python -m swiss_job_engine.cli` and `uv run python -m pytest`.
