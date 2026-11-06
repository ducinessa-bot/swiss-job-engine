---
name: critic
description: Re-check a tailored CV and cover letter folder after hand edits (honesty, ATS, Swiss conventions, German, 30-second skim). Use with a folder in 3_tailored_cvs_and_letters.
---

Run the Critic on the folder in the arguments:

```
.\job critic <folder>
```

This uses the API key and costs about $0.10 to $0.30. It rebuilds the PDFs from `cv_content.yaml` and `cover_letter.yaml`, so hand edits belong in those files, not in the PDFs.

Show the report as it is. An honesty issue blocks sending, whatever the rest says. Don't soften a finding or resolve one by changing a fact: facts change only in `1_my_profile/profile.yaml`, and only when true.
