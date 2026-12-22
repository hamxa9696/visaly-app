# Visaly (with the Rolecraft skill)

This repository is **one product**: the Visaly app, the Rolecraft skill for Claude Code and
Codex, and the engine (`ja`) both use. One installer sets up all three. Never install the skill
on its own, never copy `skill/` somewhere by hand, and never run the app from a second copy.

## If you were asked to install or run this for a user

"Run this project on my computer", "install this", "start Visaly": **follow [RUN.md](RUN.md)
now, without asking first.** In short:

1. Already in this folder (cloned, or unzipped as `visaly-app-main`: the installer connects a
   ZIP copy to git so it can update; move it out of Downloads first, see RUN.md)? Go on. If not: `git clone https://github.com/hamxa9696/visaly-app.git
   ~/Visaly` (never into `~/job-apply-data`). If `~/.local/bin/visaly` (Windows:
   `%USERPROFILE%\.local\bin\visaly.cmd`) points into another folder, Visaly is installed
   there: `git pull` and install in that folder instead.
2. Install and start, one command, with network access and a 15-minute timeout (Codex: outside
   its sandbox): Mac/Linux `./install.sh`; Windows `powershell -ExecutionPolicy Bypass -File
   .\install.ps1`. It finds or installs Python, installs every package into `.venv`, downloads
   the form browser, links the Rolecraft skill into Claude Code and Codex, checks the writer,
   then **starts Visaly and opens http://127.0.0.1:8765 in the browser**. It ends with
   "Visaly is running". Exit 2 or 4: the message says what to fix; RUN.md has a table.
3. Writer sign-in is the user's (*user*): if the check says not signed in, ask them to run
   `claude auth login` or `codex login` themselves. Never ask for, read or type a password,
   token or API key.
4. Set-up happens in the browser and is the user's (*user*): their name, documents, goals,
   writer, consent. Tell them it is open, and that next time they start it with `visaly`
   (Windows: the desktop icon) or talk to it with `/rolecraft` / `$rolecraft`.

## If the user asks you to apply for jobs, find jobs or report

Use the Rolecraft skill: follow [skill/SKILL.md](skill/SKILL.md). Run `ja` commands; don't
draft CVs or letters by hand. Exit 6 / `"status": "needs_session"` means you do the model work
described in the prompt files; exit 7 / `"status": "busy"` means another run is going: wait.
Candidate data stays in `~/job-apply-data`; never commit it, never handle passwords, never get
past CAPTCHAs or robot checks, and stop for sign-ins.

## Developing

From a checkout, `PYTHONPATH=src python3 -m ja` is the same as the installed `ja`. Use Python
3.11 or later, a separate data folder for tests (`JA_DATA_HOME`), and a second port
(`VISALY_PORT`) to run a test copy of the app beside a user's own. Don't restart a user's
running Visaly while it has queued or running tasks. The current contracts and phase schedule
are in [the execution plan](docs/EXECUTION-PLAN.md); [docs/README.md](docs/README.md) lists the
other design notes. The development profiles under `skill/standards/` support the offline
benchmark.

## Every user, every computer

Visaly is used by many job seekers, each on their own computer (Mac or Windows PC, 8 GB of memory
or more), run locally; there is no server deployment. So:

- **Anything built for the Mac is built for Windows in the same change.** A Mac-only tool
  (osascript, the Mail app, Keychain, launchd, Finder, `open`, `ps`, `memory_pressure`) gets a
  Windows path (Credential Manager, Task Scheduler, File Explorer, PowerShell, SMTP/IMAP with
  the candidate's own app password), or a clear message when there is none. Linux follows where
  it is cheap. Put system differences in `src/ja/desktop.py` and `src/ja/keystore.py`, and
  import Unix-only modules (`fcntl`, `termios`, `pwd`) inside the function that needs them.
- **Test both.** Each Windows branch gets a test in `tests/test_windows.py` with
  `sys.platform` patched; the import check there must stay green. List what still needs a real
  Windows PC in `docs/WINDOWS.md`. Fixing Visaly on a Windows PC: start with
  [docs/WINDOWS-PARITY.md](docs/WINDOWS-PARITY.md).
- **Words the candidate reads** say "your computer", "its folder", "your mailbox", not "Mac",
  "Finder" or "Keychain", unless the text is shown only on that system.
- **Nothing about one candidate in the code.** Names, employers and cities in prompts, examples
  and defaults are neutral (e.g. "Northwind Ltd"); everything personal comes from the
  candidate's own onboarding data under `~/job-apply-data`.
- Text files are read and written as UTF-8 (`encoding="utf-8"`), never the system default.
