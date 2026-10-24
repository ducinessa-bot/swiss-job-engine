# Step 4 — Application tracker

**What this is:** `job_search.db`, the database every step reads and writes. It holds:

- **companies** — employers and recruitment agencies
- **jobs** — every posting from step 2, with its score
- **applications** — what you sent, where, with which CV, and what happened
- **contacts** and **interactions** — people and every message or call, in both directions
- **scores** — the screening verdict for each posting, with the reasons
- **runs** — AI usage and cost per agent run

**What you do here:** nothing by hand — use `job-engine database summary` to see the counts.
Full table definitions: `system_code/swiss_job_engine/database/schema.sql`.

🔒 Private — only this README is published.

**Next:** ➡️ `5_networking/` — reach people at the companies you are targeting.
