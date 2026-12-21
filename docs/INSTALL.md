# Installing Visaly

This guide is for a Mac or Linux computer. **On Windows, follow [WINDOWS.md](WINDOWS.md)**
instead (same steps, Windows commands).

It takes about 15 minutes, once. You need no administrator password: everything goes into your
own user folder. Memory: 8 GB is enough, because the writing happens in the cloud through your
Claude or ChatGPT plan.

## 1. What you need first

| What | Why | How to check |
|---|---|---|
| Python 3.11 or newer | runs Visaly | `python3 --version` |
| git | downloads Visaly and its updates | `git --version` |
| Google Chrome | PDFs and the forms you sign in to | open it once |
| Claude Code **or** Codex, signed in | writes your CVs, letters and answers | `claude --version` or `codex --version` |

**Python and git on a Mac.** If `python3 --version` shows 3.10 or older, or the Mac offers to
install "command line developer tools", accept that offer (it brings git), then install Python
from <https://www.python.org/downloads/> or, with Homebrew, `brew install python@3.12 git`.
On Linux use your package manager (for example `sudo apt install python3 python3-venv git`).

**A writer: Claude Code or Codex.** You need one (both is fine). Each uses the plan you already
pay for; there is no API key to create.

- **Claude Code** (Claude Pro or Max plan):

  ```bash
  curl -fsSL https://claude.ai/install.sh | bash
  claude
  ```

  In Claude Code, type `/login` and sign in in the browser window that opens, then `/exit`.

- **Codex** (ChatGPT Plus, Pro or Business plan): install Node.js LTS from <https://nodejs.org>
  (or `brew install node`), then

  ```bash
  npm install -g @openai/codex
  codex login
  ```

Sign in once; Visaly reuses that sign-in. If you install a writer after Visaly, run the
installer again so the Rolecraft skill is linked into it.

## 2. Download and install Visaly

```bash
git clone https://github.com/hamxa9696/visaly-app.git ~/Visaly
cd ~/Visaly
./install.sh
```

The installer:

- makes a private Python environment in `~/Visaly/.venv` and installs Visaly into it;
- downloads the browser Visaly uses to fill in forms (Chromium, about 150 MB);
- adds two commands to `~/.local/bin`: `visaly` (the app) and `ja` (the engine);
- links the Rolecraft skill into Claude Code (`~/.claude/skills/rolecraft`) and Codex
  (`~/.codex/skills/rolecraft`, `~/.agents/skills/rolecraft`), whichever you have;
- makes your private data folder, `~/job-apply-data`;
- checks that everything works, and ends with "Rolecraft and Visaly are installed".

If it says `Add ~/.local/bin to PATH`, either use the full path (`~/.local/bin/visaly`) or add
this line to `~/.zshrc` (Mac) or `~/.bashrc` (Linux) and open a new terminal:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

The installer finds a Python 3.11 or newer by itself (and installs one with Homebrew when there
is none); to choose one: `JA_PYTHON=/opt/homebrew/bin/python3.12 ./install.sh`.

## 3. Start Visaly and set yourself up

The installer starts Visaly and opens it for you (`./install.sh --no-start` only installs).
Next time, start it with:

```bash
visaly
```

Your browser opens <http://127.0.0.1:8765> (if not, open it yourself). Keep the terminal
window open while you use Visaly; `Ctrl+C` stops it. In Chrome you can also install it as an
app (the install icon in the address bar) to get its own window.

The first time, Visaly asks, one step at a time: who you are, your documents (CVs, past
letters, certificates), your goals, your writer, then shows the profile it built from your
documents for you to check and confirm, and asks whether it may send applications for you.

Prefer chatting? Open Claude Code and type `/rolecraft set me up`, or Codex and `$rolecraft set
me up`. Prefer a terminal? `ja setup`.

## 4. Optional

- **Read employer replies directly from your mailbox** (faster than the Mac Mail app, and the
  only way on Linux and Windows): Replies page → "Read Gmail directly instead" shows the one
  command to store your app password in your computer's password store. Visaly never sees it.
- **Run every day in the background:** `ja schedule install` (stop with `ja schedule remove`).
- **Sign in to a portal once** (for example Workday): `ja portal login --url <a job link>`;
  you type the password in the browser window that opens.

## Updating and removing

```bash
cd ~/Visaly && git pull && ./install.sh     # update, then restart Visaly
./uninstall.sh                              # remove (your ~/job-apply-data is kept)
```

## If something goes wrong

| What you see | What to do |
|---|---|
| `Visaly needs Python 3.11 or later` | install a newer Python, or set `JA_PYTHON` as above |
| `Visaly is already installed in <folder>` | update that copy: `cd "<folder>" && git pull && ./install.sh` |
| `404` from GitHub | use `https://github.com/hamxa9696/visaly-app` |
| `Existing path needs to be moved before installation` | another copy of Visaly is installed; run `uninstall.sh` in that copy first, or move the path named |
| `command not found: visaly` | use `~/.local/bin/visaly`, or add `~/.local/bin` to PATH |
| Visaly says no writer is signed in | run `claude` then `/login`, or `codex login`, then try again |
| `busy` (exit 7) from `ja` | another run is going (the app, a schedule or a chat): wait for it |
| The page does not open | Visaly may already be running in another window: open <http://127.0.0.1:8765> |
| Anything else | `ja doctor` shows what is installed and what is missing |
