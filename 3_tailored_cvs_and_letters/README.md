# Step 3 — Tailored CVs and cover letters

**What this is:** the CV and cover letter generated for each role you decide to apply to — in
the posting's language (German or English), following Swiss CV conventions, built only from
`1_my_profile/`. Every document is reviewed by an independent checker (Critic) before you see it:
claims traced to the profile, ATS readability, conventions, German grammar.

**Status:** ✅ master CV in English (`master_cv_en/`). Per-role tailoring and the full Critic
arrive in Milestone 3.

Each document has its own folder with:
- `cv_content.yaml` — the wording only (summary, skills, bullets). Every bullet lists the profile
  entries it is based on. Titles, employers, dates, education and contact details are **not**
  typed here — they come from `1_my_profile/profile.yaml`.
- the PDF, produced by `job-engine cv build <folder>/cv_content.yaml`. It first checks that every
  number traces to the profile, then re-reads the PDF the way an applicant-tracking system would
  and reports any problem.

To change the CV: edit `cv_content.yaml` (or the profile, for facts) and rebuild.

**What you do here:** read, adjust if needed, and send the application yourself.

🔒 Private — only this README is published.

**Next:** ➡️ `4_application_tracker/` — record that you applied.
