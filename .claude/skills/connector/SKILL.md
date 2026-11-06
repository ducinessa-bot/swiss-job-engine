---
name: connector
description: Prepare outreach to one company (briefing, who to look for, German draft message), show follow-ups due, or log a message she sent. Use with a company name.
---

Briefing and draft (uses the API key, about $0.30 to $1):

```
.\job connector brief "<company>" [--job <job_id>]
```

Show the path of the file written in `5_networking/`, then the draft message and anything the briefing couldn't find.

After she says she sent something, log it. Use her description of what she sent:

```
.\job connector log --name "<person>" --company "<company>" --kind linkedin_note --summary "<what she sent>"
```

Follow-ups due: `.\job connector due`

Never send anything, and never open LinkedIn or use a browser to contact anyone or to search for people. She finds people and sends messages herself.
