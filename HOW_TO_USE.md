# How to use and update the job engine yourself

## Start here: the menu

Open PowerShell in the `swiss-job-engine` folder and type:

```
.\job
```

A numbered menu appears. Type a number and press Enter; the menu asks you everything else.

| # | What it does | Cost |
|---|---|---|
| 1 | **Tailor my CV + cover letter for a job.** Paste the posting (end with `END`), or pick a saved file, a job in the tracker, or a file from the old `2 - Agent\jobs` folder. It offers a quick fit check first (about $0.07). After the CV is written, it shows the Critic's requested changes and offers to apply them, then asks "anything else you want changed?" — type it in your own words. | about $0.50–2, each change about $0.20–0.50 (it asks first) |
| 2 | Improve or re-check a CV you already tailored: same "apply the Critic's changes / tell it what to change" steps, or just re-check after you edited the files yourself | about $0.10–0.50 |
| 3 | Applications: I applied / I heard back / find applications I sent elsewhere (reads Gmail read-only for LinkedIn Easy Apply and "thank you for applying" emails, lists the ones missing from the Excel tracker, adds the ones you pick). Close the Excel file first. | free; Gmail search ~$0.01–0.05 |
| 4 | Find jobs: read alerts (free), screen saved postings (about $0.07 each), show the shortlist | see menu |
| 5 | Rebuild the four master CVs and the LinkedIn texts after editing them | free |
| 6 | Outreach briefing + German draft message for one company (never sent) | about $0.30–1 |
| 7 | Weekly plan, market analysis, follow-ups due, money spent so far | see menu |
| 8 | Open a folder: tailored CVs, profile, Excel tracker, this guide | free |
| 9 | Label my job emails in Gmail: finds recent emails about applications and networking, shows the list, and after you say yes adds the labels `JobEngine/Applications` and `JobEngine/Networking`. Only adds labels; nothing is sent, moved or deleted. Needs Gmail connected (recipe N). | about $0.01–0.05 |

**Posting files.** Once a posting from `to_add` is in the tracker (fit check or tailoring), the file
moves to `to_add\done`. If you edit a posting and run it again, the edited text is stored as a new
version of that job and the new version is the one used.

**Two CVs per job.** Every tailoring makes a standard CV (`<Name>_CV_EN.pdf`) and a detailed one
(`<Name>_CV_EN_detailed.pdf`, more results per role). Both are checked and both fit 2 pages; you pick
which to send. Changes you ask for are made in both.

**Answering the Critic.** The menu lists its suggestions numbered. Answer in your own words:
"apply all", "apply 1 and 3, not 2", "apply 2 but keep the word Lean", "apply all and shorten the summary".

**Two different scores.** *Fit* (from the fit check, e.g. 6/10 stretch) = how well your experience
matches the job; tailoring can't change it. *CV grade* = how well the documents present you for it.

**The grade (0–10).** The Critic grades how likely the documents are to get you an interview for
that job, judging the company, who reads it first (agency, in-house recruiter/ATS, hiring manager)
and the job description, with one sentence on each. You always see it as *before → now*: your
untailored master CV → the tailored one, and after every change, the grade before → after it.
Scale: 0–3 wrong fit · 4–5 likely pass · 6–7 real chance with gaps · 8–9 strong · 10 nothing to improve.

Anything that costs money tells you roughly how much and waits for `y`. Nothing is ever sent.
`Ctrl+C` cancels the current step and takes you back to the menu.

Everything below is reference: how the files fit together and how to change them by hand.
You don't need it for day-to-day use.

---

A practical guide: how the files connect, and step-by-step recipes for the things you will want
to change without help. (For the technical design, see `README.md`.)

---

## 1. The big picture — how the files connect

```
   FACTS                         WORDING                          RESULT
   (what is true)                (how it is said)                 (what you send)

   1_my_profile/                 3_tailored_cvs_and_letters/
   profile.yaml  ───────────┬──► master_cv_en/cv_content.yaml          ──► <Name>_CV_EN.pdf
   (titles, dates, numbers, │    master_cv_en/cv_content_detailed.yaml ──► <Name>_CV_EN_detailed.pdf
    skills, evidence)       ├──► master_cv_de/cv_content.yaml          ──► <Name>_CV_DE.pdf
                            │    master_cv_de/cv_content_detailed.yaml ──► <Name>_CV_DE_detailed.pdf
                            │                                              (job cv build …)
                            ├──► <date>_<company>_<job>/               ──► CV + cover letter for one job
                            │    (made by job tailor, starts from          (job tailor / job critic)
                            │     the master CV in the job's language)
                            └──► linkedin_profile/                     ──► linkedin_profile_en/de/pt.md
                                 linkedin_content.yaml                     (job linkedin build …)
```

Each content file gets its own PDF, named after the file: `cv_content.yaml` → `_CV_EN.pdf`,
`cv_content_detailed.yaml` → `_CV_EN_detailed.pdf`. Copy a file to `cv_content_short.yaml` and you get
a third version, `_short.pdf`, without overwriting the others.

**Three rules hold everything together:**

1. **`profile.yaml` is the only source of facts.** Job titles, employers, dates, cities, team
   sizes, education, certificates and contact details are typed **only there**. The CV and
   LinkedIn copy them automatically — so if a date is wrong, you fix it once in the profile and
   both documents follow.
2. **Content files hold only wording.** `cv_content.yaml` and `linkedin_content.yaml` contain the
   summary and the bullet texts. Each bullet lists its `sources:` — the profile entries it is
   based on.
3. **The build checks before it produces anything.** Every number you write in a bullet must
   exist in the profile entries listed in its `sources:`. If not, the PDF is **not** created and
   you get a message saying which number and which bullet. This is what stops an inflated or
   mistyped number from ever reaching a recruiter.

So the order of work is always: **fact first (profile) → wording second (content file) → build.**

---

## 2. Opening the terminal (once per session)

1. Open the `swiss-job-engine` folder in File Explorer.
2. Right-click an empty area → **Open in Terminal** (this opens PowerShell in the right folder).
3. Type commands as shown below, starting with `.\job`.

`.\job` is a shortcut file in this folder (`job.cmd`). It starts Python with the right settings,
so you never need to type the long commands.

**The API key.** `tailor`, `critic`, `score`, `connector`, `curator`, `strategist` and the email reading
call Claude and need your key. It is saved in your Windows user settings, so every **new** terminal has
it. If you ever get a new key, set it once and then open a new terminal:
```
setx ANTHROPIC_API_KEY "paste-the-key-here"
```
`cv build`, `linkedin build`, `jobs`, `applications`, `database` and `privacy-check` work without it.

---

## 2b. Your routine at a glance

| When | What | Recipe |
|---|---|---|
| Every morning (10 min) | `.\job daily`, then open the listings worth it and paste the good ones | K, H |
| When a job is worth applying | `.\job tailor <id>` → read `critic_report.md` → fix → `.\job critic <folder>` → read it yourself → send it yourself | G |
| Right after you apply | `.\job applications add …` | L |
| When you hear back | `.\job applications update …` | L |
| Weekly (Monday) | `.\job strategist run`, `.\job connector due` | Q, M |
| Every two weeks | `.\job market run`, `.\job curator run` | P |
| After any change to a fact | edit `profile.yaml`, then rebuild all CVs and LinkedIn | D, A, B |

---

## 3. Recipes

Each recipe is one task, with a letter so the other sections can point to it:

| | Task | | Task |
|---|---|---|---|
| **A** | Rebuild the CVs | **K** | The daily routine (and what it costs) |
| **B** | Rebuild the LinkedIn texts | **L** | Record an application and its outcome |
| **C** | Change the wording on a CV | **M** | Prepare outreach to people |
| **D** | Change a fact in the profile | **N** | Connect Gmail (one-time setup) |
| **E** | Add a new number | **O** | Change watched companies and agencies |
| **F** | Remove something but keep it | **P** | Market analysis and what to learn |
| **G** | CV + cover letter for one job | **Q** | The weekly plan |
| **H** | Add a job posting you found | **R** | See what the agents cost |
| **I** | See what's in the tracker | **S** | Use the agents from Claude Code |
| **J** | Publish code changes to GitHub | | |

### A. Rebuild the CV after any change
One version:
```
.\job cv build 3_tailored_cvs_and_letters\master_cv_en\cv_content.yaml
.\job cv build 3_tailored_cvs_and_letters\master_cv_en\cv_content_detailed.yaml
.\job cv build 3_tailored_cvs_and_letters\master_cv_de\cv_content.yaml
.\job cv build 3_tailored_cvs_and_letters\master_cv_de\cv_content_detailed.yaml
```
All four at once (do this after you change a fact in the profile):
```
Get-ChildItem 3_tailored_cvs_and_letters\master_cv_*\cv_content*.yaml | % { $_.FullName; .\job cv build $_.FullName | Select-String "traceability|pages|parse|number" }
```
Read the first lines of the output:
- `traceability: OK`, `pages: 2` and `parse defects: none` → done. The new PDF is next to the content file.
- `not rendered` → nothing was produced, and the old PDF is still there. The line above it says which
  number in which bullet; see **section 5**. (`--force` renders anyway, for a preview only. Don't send it.)

> Close the PDF in your viewer before rebuilding — Windows won't let the file be replaced while
> it is open.

### B. Rebuild the LinkedIn texts
```
.\job linkedin build 3_tailored_cvs_and_letters\linkedin_profile\linkedin_content.yaml
```
Then open `linkedin_profile_en.md` (or `_de`, `_pt`) and copy each block into the matching
LinkedIn field (Headline, About, each Experience entry, Education, Skills).

### C. Change how something is **worded** on the CV
1. Open `3_tailored_cvs_and_letters\master_cv_en\cv_content.yaml` (Notepad, VS Code…).
2. Find the role (`- role: rededor`, `- role: ipiranga_pmc`, …) and edit the `text:` of a bullet,
   or the `scope:` line.
3. Save and run recipe **A**.

The other three versions work the same way. A change you make in one is **not** copied to the others,
so if a wording is wrong in English, check the German and detailed versions too.

**German files.** Write Swiss German: "ss", never "ß" (gross, ausserhalb), and Swiss terms (innert,
Spital, Mitarbeitende). Numbers: thousands with an apostrophe (`15'000`), decimals with a comma (`0,95`),
and a space before `%` (`79 %`). The check understands these. A decimal point (`0.95`) breaks it. Before
you send a German CV for the first time, run `/linguist` on the file in Claude Code, or ask a
German speaker to read it.

**What the build adds by itself** (don't type it in a bullet, or it appears twice): job title, employer,
city, dates, the team line ("Team of 3 analysts" / "Team von 3 Analysten"), contact details, permit,
nationality, date of birth, availability, education dates and certificates. To hide the team line for
one role, add `show_team: false` under that `- role:`.

**Sender you don't trust yet?** Add this line near the top of the content file (under `language:`):
```
hide: [address, phone, date_of_birth, photo]
```
The CV then shows only your city (e.g. "Zürich, Schweiz"), email and LinkedIn. You can also hide `email`.
To use it: copy a master CV's content file into a new folder in `3_tailored_cvs_and_letters\`, add the line, and build.

### D. Change a **fact** (date, title, city, a result, a new certificate)
1. Open `1_my_profile\profile.yaml` and find the entry:
   - a job → under `experience:`, look for its `id:` (e.g. `id: americanas_dpc`)
   - a result → under that job's `achievements:` (each has its own `id:`, e.g. `am_green_belt`)
   - education / certificates / languages → their own sections near the top
2. Edit the value. If you have a document proving it, save it in `1_my_profile\evidence\` and
   mention it in the entry.
3. Run recipes **A** and **B** — both documents pick up the change.

*Example — when an official award document arrives:* save it in `1_my_profile\evidence\` (e.g.
`msc_award.pdf`). In `profile.yaml`, add a line under `evidence:` at the top
(`ev_msc_award: {file: "evidence/msc_award.pdf", kind: diploma, scope: "the degree and its classification"}`),
then under `education:` → MSc → `classification:`, change `source: [ev_msc_result]` to
`source: [ev_msc_award, ev_msc_result]` and `status: documented_provisional` to `status: documented`.
Nothing on the CV changes. The fact is now backed by the official document.

A fact can also change the wording rules. Some entries have a `wording:` line ("do not state this value…",
"say 'designed and piloted'"). The Critic enforces them, so read them before you write a bullet.

### E. Add a **new number** to a bullet
The number must exist in the profile first.
1. In `profile.yaml`, add it to the right achievement (in its `text:` or `metric:`).
2. In the content file, write the bullet and make sure its `sources:` lists that achievement's `id`.
3. Rebuild. If the check complains, the number in the text and the profile don't match exactly
   (a mark of 79.40 may be written as 79, and 0.79 as 79 %; anything else must match).

The check only tests **numbers**. A claim without a number ("delivered", "implemented", "led to a
promotion", "First-Class Honours") passes the build even if it isn't in the profile. The Critic
(recipe G) catches those, and you are the last check.

### F. Remove something from the CV but keep it for later
Delete the bullet from `cv_content.yaml`. It stays in `profile.yaml`, so it can come back in a
tailored CV when a job asks for it.

### G. Make a CV and cover letter for a specific job
```
.\job tailor 42
```
(`42` is the job number from `.\job jobs`. Add `--language de` or `--language en` to override the
posting's language.)

**Straight from a posting file, without the daily routine or the Scorer:**
```
.\job tailor --file "..\..\2 - Agent\jobs\some_company_data_analyst.txt"
.\job tailor --file 2_job_postings_found\to_add\some_job.txt --language de
```
Any `.txt` works: a posting you pasted, or a file from your old agent's `jobs` folder (its
`COMPANY:` / `ROLE_TITLE:` header is understood). The posting is added to the tracker, then tailored.
If it was already added, the existing job is reused. It starts from your master CV in that language (`master_cv_de` for German jobs,
`master_cv_en` otherwise), so improve the master CVs first and every tailored CV benefits.
Takes a few minutes and costs about $0.50 to $2. It writes a folder in
`3_tailored_cvs_and_letters\` with both PDFs and `critic_report.md`. Read the report's
**honest gaps**: they are what an interviewer will probe.

If it says NOT PASSED, the required edits are listed. Make them in the folder's `cv_content.yaml` or
`cover_letter.yaml` (never in the PDF), then re-check:
```
.\job critic 3_tailored_cvs_and_letters\<folder>
```
Running `tailor` again on the same job returns the same saved result, so edit by hand instead.
`critic` rebuilds both PDFs from the YAML files and re-checks them (about $0.10 to $0.30). Send only when
it says **PASSED**, and **always read the documents yourself before sending.** The checks can miss things.

### H. Add a job posting you found
1. Open the link from the alert and copy the posting's text from your browser.
2. Paste it into a new `.txt` file in `2_job_postings_found\to_add\`, one posting per file. No header
   is needed: the cheap model reads the title and employer.
3. Add and screen it. Type the command **exactly like this, with no file name**: it takes every
   `.txt` file waiting in `to_add`.
   ```
   .\job postings add
   .\job score
   ```
   To add just one of them, give its name: `.\job postings add JR26101319.txt` (the engine looks in
   `to_add` for it).
Files move to `to_add\done\`. Duplicates are detected. Add `--url <link>` to keep the link, or
`--listing 7` to mark alert listing #7 as handled. `score` costs about $0.07 per posting.
If you already know you want to apply, skip `score` and go straight to recipe G
(`.\job tailor --file 2_job_postings_found\to_add\<file>.txt`).

### I. See what is in the tracker
```
.\job database summary
```

### J. Publish code changes to GitHub
Only code, instructions and READMEs are ever published — your profile, CVs, letters and
database are excluded automatically. Before publishing, always run:
```
.\job privacy-check
```
It must say `privacy check: clean`. Then commit and push with GitHub Desktop, or in the terminal:
```
git status
git add system_code system_tests system_agent_instructions system_example_data README.md HOW_TO_USE.md
git commit -m "Short description of the change"
git push
```
`git status` should list only code and documentation files. If it ever shows `1_my_profile`, a CV or a
`.db` file, stop: something is wrong with `.gitignore`.

### K. The daily routine
```
.\job daily
```
Reads new alerts and career feeds, screens new postings, and shows only what deserves your time:
jobs worth applying to, alert listings to open, follow-ups due. Then:
```
.\job jobs            (the shortlist)
.\job jobs --id 42    (one job: why, what matches, what's missing)
.\job scout dismiss 3 5    (hide listings you've looked at)
```
Alerts contain only a title, company and link, and the engine doesn't visit job boards. So you decide
which listings to open, then use recipe H. Postings from career feeds arrive complete.

**What it costs.** Reading alerts is free (a rule-based parser; the cheap model only steps in for an
email format it can't read, at a fraction of a cent). Alert listings are **not** scored: they only have
a title. Scoring happens only for full postings (career feeds and the ones you paste in). A cheap
pre-screen drops obvious misfits for almost nothing, and a full score costs about **$0.07** per posting.
A normal day is a few cents. Check any time with `.\job costs`. To only read the alerts, with no scoring
at all, run `.\job scout run` instead of `daily`.

To run it automatically each morning, paste this once in a terminal in this folder. It's your
choice; I haven't registered it:
```
schtasks /Create /TN "Swiss Job Engine daily" /SC DAILY /ST 07:30 /TR "\"%CD%\job.cmd\" daily"
```
The task only runs while your computer is on and logged in. Output isn't saved, so running it by hand
is simpler at first. (GitHub Actions doesn't fit here: your data is deliberately not on GitHub.)

### L. After you apply, and when you hear back
```
.\job applications add 42 --channel company_ats --folder <tailored folder name>
.\job applications update 42 screen
```
Channels: `company_ats`, `easy_apply`, `agency_direct`, `referral`, `email`, `other`.
Outcomes: `silent`, `rejected`, `screen`, `assessment`, `interview`, `offer`, `accepted`, `withdrawn`.
The Strategist's numbers are only as good as this log.

**Your Excel tracker is updated at the same time.** It lives at `4_application_tracker\application_tracker.xlsx`.
`add` appends a row (number, company, role, market, source, date, status "Applied", CV folder, link).
`update` sets the Status dropdown and adds a dated note in OBS (`interview` twice → "Interview 2").
**Close the file in Excel first**, or the command tells you to update that row by hand.
Rows are matched on company + role title. Older rows typed by hand may be worded differently, so update
those in Excel directly. Recruiter name and LinkedIn are yours to fill in.

### M. Reach out to people
```
.\job connector brief "Company name"
.\job connector brief "Company name" --job 42
```
Writes a briefing and German draft in `5_networking\` (about $0.30 to $1). **Nothing is sent.** Check
each person's details on LinkedIn yourself, edit the draft, and send it by hand. Then log it:
```
.\job connector log --name "A Person" --company "Company name" --kind linkedin_note --summary "asked for advice on the MSCI work"
.\job connector due
```
A reply is logged the same way with `--direction in`, which cancels the reminder.

### N. Connect Gmail (once; only you can do this)
The Scout reads alert emails with read-only access; it can't send, delete or change anything.
1. At <https://console.cloud.google.com> create a project and enable the **Gmail API**.
2. Under *Google Auth Platform*: set the audience to External, add yourself as a test user, then create
   an OAuth client of type **Desktop app**. Download its JSON file.
3. Save it as `4_application_tracker\gmail_credentials.json`. Keep it private; this folder isn't published.
4. Run `.\job scout run`. A browser opens: sign in as your job-search Gmail and allow read access.

Menu option 9 (label job emails) asks once for a second, broader permission (Google's screen describes it as reading and changing your email): Google has no narrower permission that allows adding labels. The engine only ever adds the two JobEngine labels with it; it is stored separately (`gmail_token_labels.json`) so the Scout stays read-only.

In test mode, Google asks you to sign in again about every 7 days. Which emails count as alerts is the
`gmail_query` line in `2_job_postings_found\scout_config.yaml`. It currently reads jobs.ch (alerts and
recommendations), XING, jobup, ostjob, LinkedIn and Indeed. JobScout24 was removed: you unsubscribed, and
its emails put the job cards in images the engine can't read.
When you subscribe to a new board, add its sender address inside the `from:(… OR …)` list. Until Gmail is connected, the career feeds
still run; you can also test with one saved email: `.\job scout run --from-file alert.txt --source jobs.ch`.

### O. Change which companies and agencies are watched
Edit `2_job_postings_found\scout_config.yaml`. Companies with official Greenhouse, Lever or SmartRecruiters
feeds can be added with their `feed:`; others rely on alerts. Put quotes around a name like `"On"`, or YAML
reads it as true. The agencies listed are well-known names that **haven't been checked for a Zurich data
desk**: check them, and add your contact there.

### P. Every two weeks: the market and what to learn
```
.\job market run
.\job curator run
```
`market run` is free apart from a small web scan (about $0.10; add `--no-external` to skip it). It writes
`6_market_insights\<date>_market.md` and `gap_list.yaml`, which the Curator and Strategist
use. To track a new skill, add a line to `system_agent_instructions\skill_vocabulary.yaml`.
**Check the "Thin evidence" line before paying for any course or exam.**

### Q. Every week: the plan
```
.\job strategist run
```
Writes a one-page plan and four-month roadmap in `7_weekly_plan\` (about $0.20).

### R. See what the agents have cost
```
.\job costs
```
Models, effort and score thresholds are in `system_agent_instructions\settings.yaml`. Repeating an identical
request costs nothing because answers are saved. The cost excludes web searches ($0.01 each).

### S. Use the agents from Claude Code
In a Claude Code session in this folder: `/tailor 42`, `/critic <folder>`, `/connector Company` and
`/linguist` (paste German text for a grammar and register review). `/tailor`, `/critic` and `/connector`
run the commands above and use your API key; `/linguist` uses your Claude Code plan.

---

## 4. Editing a CV: three ways

1. **Ask the agent** (`.\job revise <folder> --change="..."`): it can reword text, add a new
   bullet, split one bullet into two, move or remove a bullet. Each change is checked against your
   profile and the CV is rebuilt.
2. **Edit the Word copy**: every CV build writes a `.docx` next to the PDF (same name). Open it in
   Word, change anything, then *File → Save As → PDF* to send it. The engine does not read Word
   edits back: the next rebuild of that CV overwrites the `.docx`, and Word changes are not checked
   against your profile. Use it for final touches just before sending.
3. **Edit the YAML** (`cv_content.yaml`), then `.\job cv build <file>`: permanent, and checked.

**Designed version (on request).** `.\job cv design <cv_content.yaml>` writes `<Name>_CV_<LANG>_design.pdf`:
the same checked content in a two-column layout with a beige sidebar and a round photo. It is not
rebuilt automatically. Send it to people (emails, networking, print); upload the standard PDF to
application portals, because screening software reads two-column layouts less reliably.

## 4b. Editing YAML files safely

`.yaml` files are plain text, but the spacing matters:

- **Indentation is meaning.** Use spaces, never tabs. Keep new lines aligned with their neighbours.
- **Long text** uses `text: >-` followed by indented lines — the lines are joined into one
  paragraph. Keep the same indentation on every line of the paragraph.
- **Quotes:** if a value contains a colon followed by a space (`: `), or starts with `[`, `{`,
  `#`, `*` or `&`, wrap it in double quotes: `"like this: example"`.
- **Lists of sources:** `sources: [am_green_belt, am_stockouts]` — ids separated by commas.
- **Comments** start with `#` and are ignored.

If you break the syntax, the build stops with a message like
`yaml.scanner.ScannerError … line 82, column 31` — go to that line and check spacing or quotes.

---

## 5. What the messages mean

| Message | Meaning | Fix |
|---|---|---|
| `number '14' not found in cited sources ['msc_predictive']` | A number in your text isn't in the profile entries listed in `sources:` | Correct the number, add the right id to `sources:`, or add the fact to the profile first (recipe E) |
| `cites unknown source ids ['xyz']` | A `sources:` id doesn't exist in the profile | Check the spelling against the `id:` in `profile.yaml` |
| `no sources cited` | A bullet has no `sources:` | Add the ids it is based on |
| `KeyError: 'some_role'` | `- role:` points to a job id that isn't in the profile | Use an existing `id:` from `experience:` |
| `characters > LinkedIn limit` | A LinkedIn text is too long for that field | Shorten it |
| `Permit status only appears on non-empty line …` / other `parse defects` | The PDF would be read badly by applicant-tracking systems | Usually caused by an unusually long header line — shorten it |
| `not rendered — fix the content or the profile` | A check above failed; no new PDF was made | Fix the line it names, rebuild |
| `pages: 3` | CV too long (German runs about 10 % longer than English) | Shorten bullets or remove one (recipe F); for a few lines, tighten the summary |
| `PermissionError` when building | The PDF is open in a viewer | Close it and run again |
| `ANTHROPIC_API_KEY is not set` | This terminal was opened before the key was saved | Open a new terminal; if it persists, set the key (section 2) |
| Critic: `appears nowhere in the profile` / `inflates scope` | A claim in the text isn't backed by the profile | Remove or reword it, or, if it is true, add it to the profile first (recipe D) |
| `Gmail: not connected yet` | Recipe N hasn't been done | Do recipe N; feeds still run meanwhile |
| `NOT PASSED after 3 rounds` | The Critic still wants changes | Make the listed edits in the folder's YAML files, then `.\job critic <folder>` |

---

## 6. Where everything is

| Folder / file | What it holds | You edit it? |
|---|---|---|
| `1_my_profile\profile.yaml` | All facts about your career | **Yes** — facts |
| `1_my_profile\career_history.md` | Readable version of your history (for you; not used by the builds) | Optional — keep in sync with the profile |
| `1_my_profile\evidence\` | Letters, diplomas, certificates, slides, photo | Add documents |
| `3_tailored_cvs_and_letters\master_cv_en\cv_content.yaml` | English CV wording, short version (also the Tailor's baseline for English jobs) | **Yes** — wording |
| `3_tailored_cvs_and_letters\master_cv_en\cv_content_detailed.yaml` | English CV wording, detailed version | **Yes** — wording |
| `3_tailored_cvs_and_letters\master_cv_de\cv_content.yaml` | German CV, short (the Tailor's baseline for German jobs) | **Yes** — wording |
| `3_tailored_cvs_and_letters\master_cv_de\cv_content_detailed.yaml` | German CV, detailed | **Yes** — wording |
| `3_tailored_cvs_and_letters\<date>_<company>_<job>\` | One application: CV, letter, `critic_report.md` | **Yes** — its two YAML files |
| `3_tailored_cvs_and_letters\linkedin_profile\linkedin_content.yaml` | LinkedIn wording, EN/DE/PT | **Yes** — wording |
| `2_job_postings_found\` | Saved postings (one file each) | No — use recipe H |
| `2_job_postings_found\scout_config.yaml` | Watched companies, agencies, alert senders | **Yes** — recipe O |
| `2_job_postings_found\to_add\` | Postings you paste in | **Yes** — recipe H |
| `system_agent_instructions\settings.yaml` | Models, thresholds, intervals | Optional |
| `4_application_tracker\job_search.db` | The tracker database | No — use the commands |
| `4_application_tracker\application_tracker.xlsx` | Your Excel tracker (updated by `applications add/update`) | **Yes** — recruiter names, notes, old rows |
| `0_diagnosis_sept_2026\` | The September diagnosis report | Read only |
| `system_code\`, `system_tests\`, `system_agent_instructions\` | The machinery | Only if you want to change how it works |
| `job.cmd` | The `.\job` shortcut | No |

---

## 7. What exists today

| Agent | Command | When | Tested on real data? |
|---|---|---|---|
| **Scout** | `scout run`, `daily` | daily | Real alert emails and live feeds yes; **Gmail connection not done yet** (recipe N); XING alerts are new: check the first run |
| **Scorer** | `score` | after Scout | Yes |
| **Tailor + Critic** | `tailor`, `critic` | when you choose a job | Yes, English and German |
| **Connector** | `connector brief`, `log`, `due` | when you choose a company | Yes |
| **Market analyst** | `market run` | every 2 weeks | Yes, but only a few postings so far |
| **Curator** | `curator run` | after each market run | Yes |
| **Strategist** | `strategist run` | weekly | Yes |

Not built: the dashboard. `.\job database summary`, `.\job jobs` and `.\job costs` cover it for now.
