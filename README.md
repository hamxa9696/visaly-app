# Visaly

**Repository status:** This is the source-of-truth repository for Visaly. The independent [Muse working repository](https://github.com/hamxa9696/muse-visaly) has its own history and may contain different changes. Existing Muse installations should keep their current update path until a tested migration is published. Do not change a checkout's Git remote or replace its data folder as an update.

Visaly finds jobs that can sponsor a work visa, writes a CV and cover letter for each one to that
country's standard, fills in the application forms, and tracks the replies employers send.
It runs on your own computer (Mac, Windows or Linux). The writing is done by **Claude** or
**Codex**, signed in with your own Claude or ChatGPT plan, so **no API key is needed**.

There are two ways to use it, and one installer sets up both:

| | What it is | How you start it |
|---|---|---|
| **Visaly app** | A dashboard in your browser: set-up, jobs, documents, forms, replies | `visaly` (Windows: the Visaly icon on the desktop) |
| **Rolecraft skill** | The same engine, used by talking to Claude Code or Codex ("find jobs", "apply", "give me the report") | `/rolecraft` in Claude Code, `$rolecraft` in Codex |

Both use the same engine (the `ja` command) and the same private data folder, so you can switch
between them at any time.

## Quick start

**The easy way:** open Claude Code or Codex and say

> Run https://github.com/hamxa9696/visaly-app on my computer

It installs everything, starts Visaly and opens it in your browser at the first set-up question.
You only sign in to your writer and answer the set-up questions. The steps it follows are in
[RUN.md](RUN.md).

**Want it to guide you all the way to your first applications?** Paste the prompt in
[SETUP-PROMPT.md](SETUP-PROMPT.md) into Claude Code or Codex instead: it installs Visaly, then
walks you through set-up, email applications, the first job search and the first applications.

**By hand:**

You need: **Python 3.11 or newer**, **Google Chrome**, **git**, and **Claude Code or Codex**
signed in once. [docs/INSTALL.md](docs/INSTALL.md) explains how to get each, step by step.

**Mac or Linux**

```bash
git clone https://github.com/hamxa9696/visaly-app.git ~/Visaly
cd ~/Visaly
./install.sh          # installs, starts Visaly and opens it in your browser
```

**Windows 10 or 11** (PowerShell, in the cloned folder; full guide in [docs/WINDOWS.md](docs/WINDOWS.md))

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

then double-click **Visaly** on the desktop.

**Downloaded the ZIP instead?** Unzip it, move the folder somewhere it can stay (for example
`~/Visaly`, not Downloads), and run the installer in it as above. The installer connects the
folder to this repository, so updates reach it like a cloned copy.

Visaly opens at <http://127.0.0.1:8765> and walks you through set-up the first time: who you
are, your CVs and documents, your goals (countries, roles, sponsorship, notice period, salary),
your writer (Claude or Codex), your profile (built from your documents, checked by you), and
whether Visaly may send applications for you or prepares them for you to check.

### Asking Claude Code or Codex to install it

Say "run this project on my computer" to Claude Code or Codex. The agent follows
[RUN.md](RUN.md): it clones the repo, runs the installer (which installs every dependency and the
Rolecraft skill), starts Visaly in your browser and leaves the sign-ins and set-up answers to
you. There is nothing else to install separately.

## Everyday use

- **In the app:** Today shows what Visaly is doing; Jobs lists what it found; Applications holds
  each CV, letter and form; Replies shows what employers answered. Forms open in Visaly's own
  browser window, already filled in. Sign-ins, CAPTCHAs and anything Visaly can't answer stay
  with you; it never presses Submit on a form it opened for you.
- **In Claude Code or Codex:** `/rolecraft` (Claude Code) or `$rolecraft` (Codex), then speak
  normally: "set me up", "find jobs and apply", "give me the report", "my notice period is one
  month", "pause".
- **In a terminal:**

| Command | What it does |
|---|---|
| `visaly` | start the app and open it (`visaly --no-browser` to only start it) |
| `ja setup` | first-time set-up in the terminal instead of the app |
| `ja run --phase all` | find jobs, prepare documents and apply now |
| `ja report` | what happened, what needs you, and every application's status |
| `ja answer --label "Notice period" --value "1 month"` | answer a question that stopped an application |
| `ja retry ID...` | put skipped applications back in the queue |
| `ja portal login --url LINK` | sign in once to a portal such as Workday (you type the password) |
| `ja schedule install` / `remove` | run daily in the background, or stop |
| `ja pause` / `ja resume` | pause or resume everything |
| `ja doctor` | health check |

**Employer replies** are read from your inbox every 30 minutes while applications are waiting.
On a Mac it can use the Mail app; everywhere it can read your mailbox directly (read-only) once
you store an app password yourself: the Replies page shows how. Any reply it misses can be
pasted on the Replies page.

## Updating

Visaly shows an **Update now** button at the top of the app when a newer version is out, and restarts itself. By hand:

```bash
cd ~/Visaly && git pull && ./install.sh
```

(Windows: `git pull`, then run `install.ps1` again.) Restart Visaly afterwards. Your data is
not touched. A copy downloaded as a ZIP is connected to git the first time its installer runs;
if it was offline then, run the installer again first.

## Your documents folder

Visaly keeps a readable copy of everything in `~/job-apply-data/candidates/<you>/Documents`
(Documents page → "Open my documents folder"): your own CVs, letters and certificates sorted by
kind, and every application's CV, cover letter and answers under the company and job, grouped
as Ready to send, Sent - waiting for a reply, Interviews and tests, Offers and Not selected.
You can give Visaly whole folders of documents during set-up or on the Documents page.

## Your data and privacy

Everything about you lives in `~/job-apply-data` (change it with `JA_DATA_HOME`), private to
your user account. It is never put in this repository. Visaly never stores or types passwords:
portals reuse a browser session you signed in to yourself, and a mailbox app password goes in
your computer's own password store (Keychain on a Mac, Credential Manager on Windows). Visaly
never gets past CAPTCHAs or robot checks, and it declines cookie banners.

## Removing it

`./uninstall.sh` (Windows: `uninstall.ps1`) removes the program, the commands and the skill
links. Your data folder is kept; delete `~/job-apply-data` yourself if you want it gone.

## Repository layout

| Path | What is there |
|---|---|
| `install.sh`, `install.ps1` | the installers (Mac/Linux, Windows) |
| `src/ja/` | the engine and the `ja` command: job search, ranking, CV and letter writing, form answers, email, database |
| `src/ja/web/` | the Visaly app's server, form-filling helper and built pages (`static/`) |
| `web/` | the app's page sources (React); only needed to change the pages |
| `skill/` | the Rolecraft skill for Claude Code and Codex: `SKILL.md`, prompts, market standards, CV template |
| `tests/` | the tests |
| `docs/` | install guides, how it works, design notes: see [docs/README.md](docs/README.md) |

## Development

```bash
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -q
JA_TEST_RENDER=1 PYTHONPATH=src .venv/bin/python -m unittest tests.test_filler   # browser tests
cd web && npm install && npm run build   # after changing the pages
```

Use a separate data folder for experiments (`JA_DATA_HOME=/tmp/visaly-test`) and a second port
(`VISALY_PORT=8799`) to run a second copy beside your own. Contributor rules are in
[AGENTS.md](AGENTS.md).

People install from the public repository, `hamxa9696/visaly-app`, which holds the code without
this repository's history. After pushing to main, update it with `scripts/publish-public.sh`
(it refuses keys, candidate data and any words you list in `VISALY_PUBLISH_BLOCK`).
