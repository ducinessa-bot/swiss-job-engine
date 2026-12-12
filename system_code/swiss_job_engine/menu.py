"""Interactive menu: type `.\\job` with nothing after it.

Every choice runs one of the normal commands (the same ones HOW_TO_USE describes), so the menu and
the commands always behave the same. Choices that call the API say roughly what they cost and ask
first. Nothing is ever sent: the menu only writes files on this computer.
"""

from __future__ import annotations

import os
import re
import sqlite3
import sys
from datetime import date
from pathlib import Path

from swiss_job_engine.paths import DATABASE_PATH, JOB_POSTINGS_DIR, TAILORED_DOCUMENTS_DIR, WORKSPACE

TO_ADD = JOB_POSTINGS_DIR / "to_add"
OLD_AGENT_JOBS = WORKSPACE.parent.parent / "2 - Agent" / "jobs"
EXCEL = DATABASE_PATH.parent / "application_tracker.xlsx"

RESET, BOLD, DIM = "\033[0m", "\033[1m", "\033[2m"
CYAN, GREEN, YELLOW, RED = "\033[96m", "\033[92m", "\033[93m", "\033[91m"


def c(colour: str, text: str) -> str:
    return f"{colour}{text}{RESET}"


def run(*argv: str) -> int:
    """Run a normal command, e.g. run('tailor', '31')."""
    from swiss_job_engine.cli import main

    print(c(DIM, f"\n  > job {' '.join(argv)}\n"))
    try:
        return main(list(argv))
    except SystemExit as exc:  # argparse or a stop message
        if exc.code not in (0, None):
            print(c(RED, f"  {exc.code}" if isinstance(exc.code, str) else "  Stopped."))
        return 1


def ask(prompt: str) -> str:
    return input(f"  {prompt}").strip()


def yes(prompt: str) -> bool:
    return ask(f"{prompt} [y/n] ").lower() in ("y", "yes", "j", "ja", "s", "sim")


def pause() -> None:
    input(c(DIM, "\n  Press Enter to go back to the menu..."))


def pick(items: list[str], heading: str) -> int | None:
    """Numbered list; returns the index chosen, or None for Enter / 0."""
    if not items:
        return None
    print(c(YELLOW, f"\n  {heading}\n"))
    for i, item in enumerate(items, 1):
        print(f"   {c(CYAN, f'{i:>2}')}  {item}")
    raw = ask("\n  Number (Enter to go back): ")
    if raw.isdigit() and 1 <= int(raw) <= len(items):
        return int(raw) - 1
    return None


def open_path(path: Path) -> None:
    if hasattr(os, "startfile"):
        os.startfile(path)  # noqa: S606 — opens Explorer / Excel on Windows
    else:
        print(f"  {path}")


def load_api_key() -> None:
    """Terminals opened before the key was saved don't have it; read it from the Windows user settings."""
    if os.environ.get("ANTHROPIC_API_KEY") or sys.platform != "win32":
        return
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            os.environ["ANTHROPIC_API_KEY"] = winreg.QueryValueEx(key, "ANTHROPIC_API_KEY")[0]
    except OSError:
        pass


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _recent_jobs(limit: int = 20) -> list[sqlite3.Row]:
    return _db().execute(
        "SELECT j.id, j.title, j.status, COALESCE(c.name, a.name, '?') AS company FROM jobs j "
        "LEFT JOIN companies c ON c.id = j.company_id LEFT JOIN companies a ON a.id = j.agency_id "
        # one line per job: its latest version (an edited posting is stored as a new version of the first)
        "WHERE NOT EXISTS (SELECT 1 FROM jobs n WHERE n.id > j.id AND "
        "(n.duplicate_of = j.id OR (j.duplicate_of IS NOT NULL AND n.duplicate_of = j.duplicate_of))) "
        "ORDER BY j.id DESC LIMIT ?", (limit,)).fetchall()


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:60] or "posting"


# --- 1. tailor ---------------------------------------------------------------------------------


def paste_posting() -> Path | None:
    print(c(YELLOW, "\n  Paste the whole job posting below (title, company and text)."))
    print(c(DIM, "  When you're done, type END on a new line and press Enter.\n"))
    lines: list[str] = []
    while True:
        line = input()
        if line.strip().upper() == "END":
            break
        lines.append(line)
    text = "\n".join(lines).strip()
    if len(text) < 200:
        print(c(RED, "\n  That's too short to be a posting. Cancelled."))
        return None
    name = ask("A short name for this file (e.g. 'migros data analyst'): ") or f"posting {date.today()}"
    TO_ADD.mkdir(parents=True, exist_ok=True)
    path = TO_ADD / f"{_slug(name)}.txt"
    path.write_text(text, encoding="utf-8")
    print(c(GREEN, f"  Saved: {path.relative_to(WORKSPACE)}"))
    return path


def choose_posting() -> tuple[str, str] | None:
    """Returns ('file', path) or ('job', id)."""
    sources = ["Paste a new job posting",
               f"A file waiting in 2_job_postings_found\\to_add ({len(list(TO_ADD.glob('*.txt')))} files)",
               "A job already in the tracker",
               "A file from my old agent (2 - Agent\\jobs)"]
    choice = pick(sources, "Which job?")
    if choice == 0:
        path = paste_posting()
        return ("file", str(path)) if path else None
    if choice == 1:
        files = sorted(TO_ADD.glob("*.txt"))
        i = pick([f.name for f in files], "Files waiting in to_add:")
        return ("file", str(files[i])) if i is not None else None
    if choice == 2:
        jobs = _recent_jobs()
        i = pick([f"job {j['id']:<4} {j['title']}  |  {j['company']}  ({j['status']})" for j in jobs], "Most recent jobs:")
        return ("job", str(jobs[i]["id"])) if i is not None else None
    if choice == 3:
        word = ask("Type part of the company or role name (Enter for all): ").lower()
        files = [f for f in sorted(OLD_AGENT_JOBS.glob("*.txt")) if word in f.name.lower()]
        i = pick([f.name for f in files[:40]], "Old agent job files:")
        return ("file", str(files[i])) if i is not None else None
    return None


TAILOR_QUESTION = "\n  Tailor a CV for this job? (2–5 minutes, about $0.60 to $2)"


def score_first(target: tuple[str, str]) -> tuple[tuple[str, str] | None, bool]:
    """Optional fit check before paying for a CV.

    Returns (the job to tailor, or None to stop; whether she already said yes to tailoring it)."""
    from swiss_job_engine.cli import add_and_score

    if target[0] == "job" and _db().execute("SELECT 1 FROM scores WHERE job_id=?", (int(target[1]),)).fetchone():
        if yes("This job was already scored. See the fit check?"):
            run("jobs", "--id", target[1])
            return (("job", target[1]), True) if yes(TAILOR_QUESTION) else (None, False)
        return target, False
    if not yes("Check how well this job fits you first? (about $0.07)"):
        return target, False
    try:
        if target[0] == "file":
            job_id = add_and_score(target[1])
        else:
            job_id = int(target[1])
            run("score", "--ids", target[1])
            run("jobs", "--id", target[1])
    except SystemExit as exc:
        print(c(RED, f"  {exc.code}"))
        return None, False
    except Exception as exc:  # noqa: BLE001 — show it, don't crash the menu
        print(c(RED, f"  Stopped: {exc}"))
        return None, False
    return (("job", str(job_id)), True) if yes(TAILOR_QUESTION) else (None, False)


def tailored_folders() -> list[Path]:
    """Tailored application folders, most recently changed first."""
    return sorted((p for p in TAILORED_DOCUMENTS_DIR.iterdir() if p.is_dir() and (p / "cover_letter.yaml").exists()),
                  key=lambda p: p.stat().st_mtime, reverse=True)


def improve(folder: Path) -> None:
    """After a Critic report: apply its edits, then ask what else to change, until she's happy."""
    from swiss_job_engine.agents.tailor import CV_FILES, critic_edits

    if not (folder / CV_FILES["detailed"]).exists() and yes(
            "\n  This application has only the standard CV. Create the detailed one too? (about $0.30 to $0.60)"):
        run("detailed", str(folder))
    edits = critic_edits(folder)
    if edits:
        print(c(YELLOW, f"\n  The Critic suggests {len(edits)} change(s):\n"))
        for i, e in enumerate(edits, 1):
            print(f"   {c(CYAN, str(i))}. {e}\n")
        print(c(DIM, "  Tell me what to do in your own words, for example:"
                     "\n    'apply all'   ·   'apply 1 and 3, not 2'   ·   'apply 2 but keep the word Lean'"
                     "\n    'apply all, and also shorten the summary'"
                     "\n  Enter = apply all · 'none' = skip them. Each round costs about $0.20 to $0.50."))
        answer = ask("Your answer: ")
        if answer.lower() not in ("none", "no", "n", "skip", "0", "nein", "nao", "não"):
            run("revise", str(folder), "--critic-edits", *([f"--change={answer}"] if answer and answer.lower() != "apply all" else []))
    while True:
        print(c(DIM, "\n  Anything else you want changed? Say it in your own words, e.g."
                     "\n  'shorten the summary' or 'mention Power BI in the first bullet of my latest role'."))
        wish = ask("Your change (Enter = I'm done): ")
        if not wish:
            break
        run("revise", str(folder), f"--change={wish}")
    pdfs = sorted(p.name for p in folder.glob("*_CV_*.pdf"))
    if pdfs:
        print(c(GREEN, "\n  Your CVs (pick the one to send):"))
        for name in pdfs:
            print(f"   - {name}" + ("   (detailed: more results per role)" if "_detailed" in name else "   (standard)"))
    if yes("Open the folder with the CVs and letter?"):
        open_path(folder)


def tailor() -> None:
    target = choose_posting()
    if not target:
        return
    target, confirmed = score_first(target)
    if not target:
        return
    if not confirmed and not yes(TAILOR_QUESTION):  # one yes per tailoring, never two
        return
    lang = {"1": [], "2": ["--language", "de"], "3": ["--language", "en"]}.get(
        ask("Language: 1 = same as the posting, 2 = German, 3 = English  [1]: ") or "1", [])
    print(c(DIM, "\n  Writing a standard and a detailed CV and a cover letter from your full profile and master CV;"
                 "\n  the Critic then checks and grades them 0–10 (your master CV first, then the tailored one)."))
    argv = ["tailor", "--file", target[1]] if target[0] == "file" else ["tailor", target[1]]
    run(*argv, *lang)
    folders = tailored_folders()
    if folders:
        improve(folders[0])


# --- 2. re-check -------------------------------------------------------------------------------


def recheck() -> None:
    folders = tailored_folders()
    i = pick([f.name for f in folders[:25]], "Which application? (most recent first)")
    if i is None:
        return
    choice = pick(["Make changes (the Critic's, or tell it what you want)",
                   "Only re-check: I edited the files myself (about $0.10 to $0.30)"], "What do you want to do?")
    if choice == 1:
        run("critic", str(folders[i]))
    if choice is not None:
        improve(folders[i])


# --- 3. applications ---------------------------------------------------------------------------

CHANNELS = [("company_ats", "Company website / application form"), ("easy_apply", "LinkedIn Easy Apply"),
            ("agency_direct", "Through a recruitment agency"), ("referral", "Referral (someone recommended me)"),
            ("email", "By email"), ("other", "Other")]
OUTCOMES = ["screen", "assessment", "interview", "offer", "accepted", "rejected", "withdrawn", "silent"]
OUTCOME_LABELS = ["Recruiter screening call", "Assessment / test", "Interview", "Offer", "Offer accepted",
                  "Rejected", "I withdrew", "No reply (giving up on it)"]


def record_application() -> None:
    jobs = _recent_jobs()
    i = pick([f"job {j['id']:<4} {j['title']}  |  {j['company']}  ({j['status']})" for j in jobs],
             "Which job did you apply to? (not listed: add it first with option 1 or 5)")
    if i is None:
        return
    ch = pick([label for _, label in CHANNELS], "How did you apply?")
    if ch is None:
        return
    folders = sorted((p.name for p in TAILORED_DOCUMENTS_DIR.iterdir() if p.is_dir() and p.name[:4].isdigit()), reverse=True)
    f = pick(folders[:15], "Which tailored CV did you send? (Enter if none)")
    argv = ["applications", "add", str(jobs[i]["id"]), "--channel", CHANNELS[ch][0]]
    if f is not None:
        argv += ["--folder", folders[f]]
    when = ask(f"Date you applied, YYYY-MM-DD (Enter = today, {date.today()}): ")
    if when:
        argv += ["--date", when]
    run(*argv)


def record_outcome() -> None:
    rows = _db().execute(
        "SELECT a.job_id, a.title, a.status, c.name AS company FROM applications a JOIN companies c ON c.id = a.company_id "
        "WHERE a.job_id IS NOT NULL ORDER BY a.applied_at DESC LIMIT 25").fetchall()
    i = pick([f"{r['title']}  |  {r['company']}  ({r['status']})" for r in rows],
             "Which application? (older ones you typed in Excel: update them in Excel)")
    if i is None:
        return
    o = pick(OUTCOME_LABELS, "What happened?")
    if o is None:
        return
    argv = ["applications", "update", str(rows[i]["job_id"]), OUTCOMES[o]]
    if OUTCOMES[o] == "rejected" and (reason := ask("Reason, if they gave one (Enter to skip): ")):
        argv += ["--reason", reason]
    run(*argv)


def find_applications() -> None:
    print(c(DIM, "  Reads your Gmail (read-only) for application confirmations, e.g. LinkedIn \"your application\n"
                 "  was sent\" or \"thank you for applying\", and lists the ones missing from your tracker. You choose\n"
                 "  which to add. Nothing in Gmail changes (about $0.01-0.05). Close the Excel file first."))
    days = ask("How many days back? [Enter = 90] ").strip()
    run("applications", "find", "--days", days if days.isdigit() else "90")


def applications() -> None:
    choice = pick(["I applied to a job", "I heard back from a company",
                   "Find applications I sent elsewhere (LinkedIn Easy Apply, company sites) and add them",
                   "Open my Excel tracker"], "Applications")
    if choice == 0:
        record_application()
    elif choice == 1:
        record_outcome()
    elif choice == 2:
        find_applications()
    elif choice == 3:
        open_path(EXCEL) if EXCEL.exists() else print(c(RED, "  No Excel tracker found in 4_application_tracker."))


# --- 4–9 ---------------------------------------------------------------------------------------


def find_jobs() -> None:
    choice = pick(["Check my job alerts and company career pages (free)",
                   "Screen the postings I saved in to_add (about $0.07 each)",
                   "Show my shortlist", "Full daily routine: alerts + screening + follow-ups"], "Find jobs")
    if choice == 0:
        run("scout", "run")
    elif choice == 1:
        n = len(list(TO_ADD.glob("*.txt")))
        if n == 0:
            print(c(YELLOW, "  Nothing waiting in to_add. Use menu option 1 to paste a posting, or save .txt files there."))
        elif yes(f"{n} file(s) waiting: add and screen them (about ${0.07 * n:.2f})?"):
            run("postings", "add")
            run("score")
    elif choice == 2:
        run("jobs")
        if (j := ask("Job number to see the details (Enter to skip): ")).isdigit():
            run("jobs", "--id", j)
    elif choice == 3:
        run("daily")


def rebuild() -> None:
    files = sorted(TAILORED_DOCUMENTS_DIR.glob("master_cv_*/cv_content*.yaml"))
    choice = pick([f"All master CVs ({len(files)}) and LinkedIn texts",
                   *[f"{f.parent.name}\\{f.name}" for f in files]], "Rebuild (free)")
    if choice == 0:
        for f in files:
            run("cv", "build", str(f))
        run("linkedin", "build", str(TAILORED_DOCUMENTS_DIR / "linkedin_profile" / "linkedin_content.yaml"))
    elif choice is not None:
        run("cv", "build", str(files[choice - 1]))
        if yes("Open the folder?"):
            open_path(files[choice - 1].parent)


def outreach() -> None:
    company = ask("Company name (Enter to go back): ")
    if not company:
        return
    print(c(DIM, "  Writes a briefing and a German draft message (about $0.30 to $1). Nothing is sent."))
    if yes("Go ahead?"):
        run("connector", "brief", company)
    print(c(DIM, "  After you send a message yourself, log it from the terminal:"
                 '\n  .\\job connector log --name "Name" --company "Company" --kind linkedin_note --summary "..."'))


def planning() -> None:
    choice = pick(["Weekly plan (about $0.20)", "Market analysis + what to learn (every two weeks, about $0.50)",
                   "Follow-ups due (free)", "What the agents have cost so far (free)"], "Plan and progress")
    if choice == 0:
        run("strategist", "run")
    elif choice == 1:
        run("market", "run")
        run("curator", "run")
    elif choice == 2:
        run("connector", "due")
    elif choice == 3:
        run("costs")


def folders() -> None:
    places = [("Tailored CVs and letters", TAILORED_DOCUMENTS_DIR), ("My profile and evidence", WORKSPACE / "1_my_profile"),
              ("Postings waiting (to_add)", TO_ADD), ("Excel tracker", EXCEL), ("Weekly plans", WORKSPACE / "7_weekly_plan"),
              ("Networking drafts", WORKSPACE / "5_networking"), ("How to use (guide)", WORKSPACE / "HOW_TO_USE.md")]
    i = pick([name for name, _ in places], "Open")
    if i is not None:
        open_path(places[i][1])


def label_emails() -> None:
    print(c(DIM, "  Finds recent emails about your applications and networking and adds the Gmail labels\n"
                 "  JobEngine/Applications and JobEngine/Networking. It only adds labels: nothing is sent,\n"
                 "  moved or deleted. You see the list before anything changes (about $0.01-0.05)."))
    days = ask("How many days back? [Enter = 30] ").strip()
    run("mail", "label", "--days", days if days.isdigit() else "30")


MENU = [
    ("Tailor my CV + cover letter for a job", tailor),
    ("Improve or re-check a CV I already tailored", recheck),
    ("Applications: I applied / I heard back / find ones I sent elsewhere (Excel tracker)", applications),
    ("Find jobs: alerts, screening, shortlist", find_jobs),
    ("Rebuild my master CVs and LinkedIn texts (free)", rebuild),
    ("Prepare outreach to a company", outreach),
    ("Weekly plan, market, costs", planning),
    ("Open a folder or file", folders),
    ("Label my job emails in Gmail (applications, networking)", label_emails),
]


def banner() -> None:
    os.system("cls" if os.name == "nt" else "clear")  # noqa: S605
    print(c(CYAN, BOLD + "\n  ╔══════════════════════════════════════════════════╗"
                         "\n  ║            SWISS JOB ENGINE  ·  main menu        ║"
                         "\n  ╚══════════════════════════════════════════════════╝" + RESET))
    print(c(DIM, "  Nothing is ever sent from here. You read, edit and send everything yourself.\n"))


def main() -> int:
    if os.name == "nt":
        os.system("")  # noqa: S605 — turns on colours in the Windows terminal
    load_api_key()
    while True:
        banner()
        for i, (label, _) in enumerate(MENU, 1):
            print(f"   {c(CYAN, str(i))}  {label}")
        print(f"   {c(CYAN, '0')}  Exit\n")
        try:
            choice = ask("Your choice: ")
        except (EOFError, KeyboardInterrupt):
            return 0
        if choice == "0" or choice.lower() in ("q", "exit"):
            print(c(DIM, "\n  Bye.\n"))
            return 0
        if choice.isdigit() and 1 <= int(choice) <= len(MENU):
            try:
                MENU[int(choice) - 1][1]()
            except KeyboardInterrupt:
                print(c(YELLOW, "\n  Cancelled."))
            except Exception as exc:  # noqa: BLE001 — show the problem, keep the menu open
                print(c(RED, f"\n  Something went wrong: {exc}"))
            except EOFError:
                return 0
            pause()
