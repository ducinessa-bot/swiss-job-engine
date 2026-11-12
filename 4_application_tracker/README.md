# Step 4 — Application tracker

**What this is:** `job_search.db`, the database every step reads and writes. It holds:

- **companies** — employers and recruitment agencies
- **jobs** — every posting from step 2, with its score
- **applications** — what you sent, where, with which CV, and what happened
- **contacts** and **interactions** — people and every message or call, in both directions
- **scores** — the screening verdict for each posting, with the reasons
- **runs** — AI usage and cost per agent run

**Optional: `application_tracker.xlsx`** — your own readable tracker (sheet "Application Tracker",
columns B–M: #, Company, Role Title, Market, Source, Date Applied, Recruiter, Recruiter LinkedIn,
Status, CV Version, Link, OBS). When it exists, `applications add` appends a row and
`applications update` sets the Status and adds a dated note. Rows are matched on company + role title.
Close it in Excel before running those commands.

**What you do here:** record applications with `job-engine applications add|update`; use
`job-engine database summary` to see the counts. Anything the commands can't match, edit in Excel.
Full table definitions: `system_code/swiss_job_engine/database/schema.sql`.

🔒 Private — only this README is published.

**Next:** ➡️ `5_networking/` — reach people at the companies you are targeting.
