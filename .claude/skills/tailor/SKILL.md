---
name: tailor
description: Create a CV and cover letter for one job in the tracker, reviewed by the Critic until they pass. Use with a job id, e.g. /tailor 42 or /tailor 42 de.
---

Run the Tailor for the job id in the arguments (optional second argument: `de` or `en`):

```
.\job tailor <job_id> [--language de|en]
```

This uses the API key and costs about $0.50 to $2. If no job id was given, run `.\job jobs` and ask which one.

Then show the verdict, what changed against the master CV, every honest gap in `critic_report.md`, the cost and the folder. If it didn't pass, list the required edits; don't call the documents ready, and don't edit them to force a pass. Numbers can't be added unless they are in `1_my_profile/profile.yaml`. Nothing is ever sent: she reads and sends the documents herself.
