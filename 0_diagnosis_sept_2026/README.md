# Step 0 — Diagnosis of the first applications (done once, September 2026)

**Why this step exists:** before automating anything, find out why the first applications got
no interview calls. The rest of the workflow is designed around what this found.

**Status:** ✅ done.

| File | What it is |
|---|---|
| `diagnosis_report.md` | The findings and the ranked list of reasons, with a fix for each. **Read this first.** |
| `evidence_tables.md` | The numbers behind the report (regenerate with `job-engine postmortem tables`) |
| `inputs/applications.yaml` | Each application sent: company, role, date, channel, CV used, outcome |
| `inputs/posting_requirements.yaml` | What each posting asked for, read by hand |
| `inputs/screening_scores.yaml` | A simulated 30-second recruiter screening of each application |
| `inputs/contacts.yaml` | People contacted during that period |
| `inputs/documents_sent.jsonl` | Text of every CV and cover letter that was sent |

🔒 Private — only this README is published.

**Next:** ➡️ `1_my_profile/` — fix the facts the diagnosis found inconsistent.
