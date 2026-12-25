# Run Visaly on this computer

**For Claude Code, Codex or any coding agent.** When the user says anything like "run this
project on my computer", "install this", "set this up" or "start Visaly", do the steps below
**now, in order, without asking first**. The whole job is one command on Mac or Linux and one on
Windows; it ends with Visaly open in the user's browser at its set-up questions. It takes 3 to
10 minutes, mostly downloads.

Stop and hand over to the user only where a step says **(user)**: signing in to their writer,
and answering Visaly's set-up questions in the browser. Never ask for, read or type a password,
token or API key.

## What gets installed

Everything comes from this repository or is downloaded by the installer; nothing else needs
setting up by hand.

| Part | Where it comes from |
|---|---|
| Visaly's code, the Rolecraft skill and the built web pages | this repository (`src/`, `skill/`, `src/ja/web/static/`): nothing to build |
| Python packages (FastAPI, Playwright, PDF and Word readers, ...) | listed in `pyproject.toml`; the installer puts them in `.venv` inside this folder |
| The browser Visaly fills forms in (Chromium, about 150 MB) | downloaded by the installer (Playwright) |
| Python 3.11 or newer | Mac: found, or installed with Homebrew if missing. Windows: installed with winget |
| Git (Windows only, when missing) | installed with winget by `bootstrap.ps1` |
| The writer: Claude Code or Codex, on the user's own plan | already there when you are one of them; the installer checks it is signed in |

Node.js is **not** needed: the web pages are already built and committed.

## Step 1. Get the code

If you are already inside a folder that has `install.sh` and `AGENTS.md`, skip to step 2.

**Downloaded as a ZIP** (the folder is called `visaly-app-main` and has no `.git`)? That works:
the installer connects it to this repository (getting Git with winget on Windows when it is
missing), so Visaly can update itself like a cloned copy. If the folder is in Downloads or on
the Desktop, move it first, because Visaly runs from wherever it is installed: Mac/Linux
`mv ~/Downloads/visaly-app-main ~/Visaly && cd ~/Visaly`; Windows `Move-Item
$HOME\Downloads\visaly-app-main $HOME\Visaly; cd $HOME\Visaly`. Then step 2.

Otherwise clone it (never into `~/job-apply-data`, which is the user's data):

```bash
git clone https://github.com/hamxa9696/visaly-app.git ~/Visaly && cd ~/Visaly
```

Windows (PowerShell): `git clone https://github.com/hamxa9696/visaly-app.git $HOME\Visaly; cd $HOME\Visaly`.
If git is missing on Windows, run the one-line bootstrap instead, which gets git, the code and
does step 2 too:

```powershell
irm https://raw.githubusercontent.com/hamxa9696/visaly-app/main/bootstrap.ps1 | iex
```

**Already installed?** If `~/.local/bin/visaly` (Windows: `%USERPROFILE%\.local\bin\visaly.cmd`)
exists and points into another folder, Visaly is installed there: go to that folder, run
`git pull`, and do step 2 there. The installer also says so and names the folder.

## Step 2. Install and start (one command)

**Mac or Linux**, in the Visaly folder:

```bash
./install.sh
```

**Windows**, in PowerShell in the Visaly folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

How to run it as an agent:

- It downloads about 200 MB: allow **network access** and a **long timeout** (15 minutes), or
  run it in the background and wait for it to finish. Codex: run it outside the sandbox.
- It needs no administrator password; everything goes into the user's own folders.
- It ends by **starting Visaly in the background and opening <http://127.0.0.1:8765> in the
  browser**. Success is the line `Visaly is running: http://127.0.0.1:8765`.
- Exit codes: `0` done; `2` something to fix first (the message says what: no Python, or
  Visaly installed in another folder); `4` installed but did not start (the message gives the
  log file); anything else: a download or package failed, so show the user the last 20 lines.

## Step 3. The writer (user, only if asked)

Visaly writes CVs and letters through the user's own `claude` or `codex` command. The installer
ends with a writer check. If it says a writer is **not signed in**, ask the user to sign in
themselves, in their own terminal:

- Claude Code: `claude auth login` (or `claude`, then `/login`)
- Codex: `codex login`

Check again with `.venv/bin/python -m ja.writer_check` (Windows:
`.venv\Scripts\python -m ja.writer_check`); exit `0` means ready. Visaly's own Writer step
shows the same and also offers a free local backup writer, so set-up can go on meanwhile.

## Step 4. Hand over to the set-up questions (user)

Tell the user, in plain words:

> Visaly is installed and running at http://127.0.0.1:8765 (it should already be open in your
> browser). It now asks you, one step at a time: your name, your CV and documents, the
> countries and jobs you want, and your writer. Its last step, **Connect your email**, takes
> about 3 minutes: with it, every application email arrives in your Drafts with your CV and
> cover letter attached (Settings > Your email shows each step if you skip it now). Next time, start it with `visaly` (Windows: the
> Visaly icon on the desktop). In Claude Code you can also talk to it with `/rolecraft`, in
> Codex with `$rolecraft`.

The set-up questions are the user's to answer, in the browser. Don't answer them for the user,
and don't type their details in. Connecting their email needs an **app password** the user
creates at their provider and pastes themselves into Terminal or PowerShell (Visaly's page
gives the line and the steps; SETUP-PROMPT.md Phase 6 has them too). Never ask for it, read it
or type it.

## Check it is really running

```bash
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8765/api/setup   # 200 = running
```

If the browser did not open, open <http://127.0.0.1:8765> yourself (Mac `open URL`, Windows
`start URL`, Linux `xdg-open URL`).

## If something goes wrong

| What you see | What to do |
|---|---|
| `404` when cloning or opening the GitHub link | wrong address: use `https://github.com/hamxa9696/visaly-app` (`hamxa9696/visaly` is private) |
| `Visaly needs Python 3.11 or later` | Mac: install from <https://www.python.org/downloads/> (or `brew install python@3.12`), then `./install.sh` again. Linux: `sudo apt install python3.12 python3.12-venv`. Windows: `install.ps1` installs it |
| `Visaly is already installed in <folder>` | `cd "<folder>" && git pull && ./install.sh` |
| `Existing path needs to be moved` | a file that is not Visaly's is in the way; tell the user its path |
| `Visaly did not start` (exit 4) | read the log it names; often port 8765 is taken: `VISALY_PORT=8766 ./install.sh`, then open <http://127.0.0.1:8766> |
| A `404 Not Found` page at 127.0.0.1:8765 | another program is using port 8765, not Visaly: start Visaly on another port as above |
| The page does not load at all | Visaly is not running: `~/.local/bin/visaly` (Windows: `visaly`) |
| Chromium download fails | network or proxy: run `./install.sh` again; it resumes |
| `command not found: visaly` | use `~/.local/bin/visaly`, or add `~/.local/bin` to PATH |
| Anything else | `~/.local/bin/ja doctor` lists what is installed and what is missing |

## Next time

- Start: `visaly` (or `~/.local/bin/visaly`; Windows: the desktop icon). It opens the browser.
- Update: Visaly shows an **Update now** button at the top when a newer version is out. By hand: `cd ~/Visaly && git
  pull && ./install.sh` (Windows: `git pull`, then `install.ps1`). A ZIP copy is connected to
  git by its first install; if that could not happen (offline, or no git), run the installer
  again to connect it, then update.
- Remove: `./uninstall.sh` (Windows: `uninstall.ps1`). The user's data in `~/job-apply-data`
  is kept.
