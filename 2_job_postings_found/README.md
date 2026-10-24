# Step 2 — Job postings found

**What this is:** every job posting collected — applied to or not. One JSON file per posting
(full text, company, role family, seniority, language requirements). This is the market dataset.

**How postings get here:**
- automatically from job-alert emails and career-page feeds (Scout agent — *coming in Milestone 2*);
- by hand: save a posting as a text file and run `job-engine postings add <file or folder>`
  (format: see `system_example_data/job_postings/`).

Re-posts and agency copies of the same job are detected and linked to the original, so they
are not counted twice.

**What you do here:** nothing directly. Each posting is then scored (Scorer agent); only
those worth applying to are shown to you.

🔒 Private — only this README is published.

**Next:** ➡️ `3_tailored_cvs_and_letters/` — for a posting you decide to apply to.
