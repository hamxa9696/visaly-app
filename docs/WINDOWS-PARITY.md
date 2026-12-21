# Windows parity: what Visaly must do on a Windows PC, exactly as on the Mac

This is the brief for an agent (Claude Code or Codex) fixing Visaly **on a real Windows PC**.
The Mac is the reference: everything below works there today. The goal is that a new user who
installs Visaly on Windows, gives it a CV, a cover letter and any certificates, and answers a
few questions, gets the same experience with the same look, the same automation and the same
results.

## Before you change anything

Read these, in this order:

1. `AGENTS.md`: the rules (Mac and Windows in the same change, UTF-8, no personal data in code,
   never handle passwords, never get past robot checks, candidate data stays in `~/job-apply-data`).
2. `docs/WINDOWS.md`: what is already ported and what still needs a real Windows PC.
3. `docs/VISALY_APP.md`: the app's pages and how they fit together.
4. `docs/EXECUTION-PLAN.md`: the contracts (tasks, writers, the knowledge base).
5. The code for the flow you are fixing (each section below names its files).

Then get the app into a known state:

```powershell
git checkout main; git pull; git checkout -b windows-fixes
powershell -ExecutionPolicy Bypass -File .\install.ps1
.venv\Scripts\python -m ja.writer_check
.venv\Scripts\python -m playwright install chromium
```

Start Visaly with the desktop shortcut or `visaly`, then open <http://127.0.0.1:8765>. Keep
Visaly's log open: the window it runs in, or `Activity` in the app.

## How to work

- Work on the branch `windows-fixes` only. Never push to `main`. Commit each fix on its own
  with a clear message, and push the branch.
- Change shared code or the Windows-only places (`src/ja/desktop.py`, `src/ja/keystore.py`,
  `src/ja/hosts.py`, a `sys.platform == "win32"` branch). Never change what the Mac does.
- Each Windows fix gets a test in `tests/test_windows.py` with `sys.platform` patched, where it
  can be tested. Before every push run `.venv\Scripts\python -m unittest discover -s tests -q`.
  GitHub runs the same checks on Windows and Mac on every push (`.github/workflows/checks.yml`).
- Find the cause before fixing: the browser console (F12 in the Visaly page), Visaly's log, and
  the `web_tasks` table (`Activity` page) say what failed.
- Never edit files in `~/job-apply-data` by hand; go through the app or `ja` commands.
- Never press Submit or Next on a real employer's form; never get past a CAPTCHA.
- When done, write a short report: what was wrong, what you changed (commits), what is left.

## The behaviours to match

Each item says what the Mac does. Check it on Windows; if it differs, find out why and fix it.

### 1. The look (`web/src`)

- **Side panel.** A dark green panel on the left (232 px): the Visaly mark, the pages, "Ask
  Visaly", and the running task at the bottom (`components/Layout.tsx`). It shows only when the
  window is at least 768 px wide (`md:flex`). Windows display scaling (125 %, 150 %) makes the
  page narrower in CSS pixels, so on a laptop it may be hidden: check `window.innerWidth` in the
  console first. If that is the cause, the panel must still show (a narrower panel, or a lower
  breakpoint), and on a truly small window a menu button must open it.
- **The globe and the moving borders.** `Today` and `Jobs` show a turning globe of the
  candidate's countries and a light running along the edge of the main cards
  (`components/magic.tsx`: `Globe` uses WebGL through `cobe`, `BorderBeam` uses CSS). If WebGL
  is off (old graphics driver, Remote Desktop, a browser setting), show a still picture of the
  globe instead of an empty space, never a blank box.
- **Flags.** Countries show as flag pictures, not two letters (a flag font is bundled and loaded
  in `main.tsx`). Check the Jobs list, the goals and the batch cards.
- **Type and colour.** The same fonts, sizes and colours as the Mac. Windows already gets thin
  scrollbars and slightly firmer text and edges (`.os-windows` in `index.css`); nothing should
  look rough, blurry or cut off at 100 %, 125 % and 150 % scaling.

### 2. Set-up for a brand-new user (`pages/Setup.tsx`, `src/ja/web/firstrun.py`, `autofill.py`)

The steps: You → Documents → Goals → Writer → Profile → What Visaly knows → Sending.

- **Documents.** The candidate drops a CV, a cover letter and any certificates. Visaly reads
  them and fills the next steps by itself (`autofill.py`: city, languages and levels, notice
  period, salary estimate, target countries and roles) so the candidate mostly confirms.
- **Writer.** Three cards: Codex, Claude, On this computer. Each says Ready, Sign in needed,
  Not installed or Needs a one-time set-up, with copyable steps for Windows
  (`components/WriterPicker.tsx`, `src/ja/hosts.py`). On Windows check that Claude installed by
  the official installer, by the Claude desktop app (also the Microsoft Store one) and Codex
  installed by npm are all found, and that the sign-in state is right. "On this computer" sets up
  Ollama's small model with one click once Ollama is installed.
- **Profile.** The writer builds the profile from the documents; the candidate confirms.
- **What Visaly knows.** The writer organises facts, stories (achievements with numbers),
  values and motivation from the documents, starts at once after the profile, and the candidate
  presses "Yes, use this". Until then nothing is written: this was the KB_UNCONFIRMED failure.
- **Answers to common questions.** After set-up Visaly answers, from the documents and goals,
  the questions forms ask again and again (`skill/standards/common-questions.yaml`) and keeps
  them in the answer bank as "from your documents" (`FormAnswers` under Profile). Only what the
  documents cannot settle (salary, notice, consent to sign declarations, sensitive questions)
  is asked of the candidate. Every later form reuses these answers.

### 3. Finding jobs (`src/ja/web/tasks.py`, `daily.py`, `sources.py`, `jobbank.py`, `src/ja/boards.py`, `docs/SOURCES.md`)

On the Mac the daily search brings thousands of jobs across the candidate's countries: employer
job boards (Greenhouse, Lever, Ashby, Workable, SmartRecruiters), careers pages, and the job
banks; the list on Jobs is ranked by chance. A Windows PC that shows only a few dozen jobs is
wrong.

- Run the search (Jobs → search now) and watch `Activity`: each source must run
  and say how many jobs it found. Report every source that fails or finds nothing, with the
  error from the log.
- A restart (sleep, closing the window) must not end the search: it resumes by itself
  (`tasks.resume`). Check it once by closing Visaly mid-search and starting it again.
- Typical Windows causes to rule out: proxy or antivirus blocking requests, certificate errors
  (`ssl`), file paths with spaces or non-ASCII letters, text read without `encoding="utf-8"`,
  a long read cut off by the PC sleeping.

### 4. Applying in batches (`components/Batches.tsx`, `Flow.tsx`, `src/ja/web/campaign.py`)

- Jobs shows the next batches (best chance first). "Apply to this batch" starts it.
- While a batch runs, the **queue is shown**: each job in the batch with its step (writing the
  CV and letter, checking, ready to send, sent, needs you) and the one being worked on now,
  updating every few seconds (`useQueue`, `/api/queue`, `/api/run`). On Windows the user saw
  the work going on but no queue: find out whether `/api/queue` answers (open it in the
  browser), whether the page reads it, and fix it.
- A job that fails for a set-up reason (writer, knowledge base) stays available for the next
  batch; the empty state explains why rather than disappearing.

### 5. Opening a filled form (`src/ja/web/handoff.py`, `fill.js`, `agent.js`, `tabs.py`, `/api/filler/open/{id}`, the `handover` task)

- "Open the filled form" opens Visaly's own browser window (Chromium from Playwright, not the
  user's Chrome) at the employer's form, fills every field Visaly knows, attaches the CV and
  letter, and leaves Submit to the candidate. The candidate's answers to new questions are
  saved for next time.
- On Windows no window opens. Check, in order: Chromium is installed (`playwright install
  chromium`), the `handover` task in `Activity` and its error, Visaly's log, whether a window
  opens behind others or on another screen, and whether a Chrome profile lock or an antivirus
  stops it. Fix it so the window opens in front, and so a failure tells the candidate what to do.
- Questions the form asks are matched to the answer bank and the categories in
  `src/ja/screening.py`; what the bank cannot answer goes to the writer with the candidate's
  brief, and only what neither can settle is left for the candidate, marked in the window.

### 5a. Changed on the Mac, 15–16 December 2026 (and the form filler's learning, 16 December): check each on a real Windows PC

All of this is shared code (`fill.js`, `handoff.py`, `hosts.py`, `screening.py`,
`formanswers.py`), so a Windows PC gets it with `git pull`; nothing has a Mac-only branch. The
unit tests cover the logic with `sys.platform` patched where it matters. What a real PC must
still show, one job each:

| Change | What to check on Windows |
|---|---|
| Job boards that send you on (s1jobs "Apply on company website", then the employer's own button, e.g. SmartRecruiters "I'm interested") | Open an s1jobs job: the employer's form opens in a new tab and is filled there. |
| Answers asked once the candidate has signed in or confirmed their email | After the sign-in or email step, the form fills by itself without pressing anything. |
| A site that refuses the browser ("Access denied", "You have been blocked") | The card says the site refused Visaly's browser and to apply in your own browser; Visaly does not retry. |
| SmartRecruiters web components: City suggestions, the Resume upload (not the photo box or "Apply with resume"), "Message to the Hiring Team" gets the cover letter | City picks "Lahore, Punjab, Pakistan"-style suggestions; the CV shows under Resume; the card says "CV attached" only when the page shows the file. |
| A box the page refuses (its own error: a character, a length limit) | The AI corrects the answer; ";" becomes ","; a letter over the limit loses middle paragraphs, never the greeting, visa paragraph or sign-off. |
| Waits in a window the candidate is not looking at (minimised, behind others, another desktop) and the browser's switches `--disable-background-timer-throttling`, `--disable-renderer-backgrounding` (`browser_args`, tested in `tests/test_windows.py`) | Quit Visaly's browser, open a form, minimise the window at once: the form is filled at full pace (Windows throttles minimised windows hardest). |
| Answers the candidate types are kept at once (they were lost on restart) | Type an answer Visaly left, restart Visaly, open another form with that question: it is filled. |
| New standing answers: what you earn now, gender, ethnicity, religion, sexual orientation, disability, caring responsibilities | Settings → answers shows them; "Male" is picked as "Man" on a form that says Man/Woman. |
| The open form's AI: never waits behind batch work; questions run as jobs the form collects (no long request given up on); a failed call is tried again, then the other writer (Claude ↔ Codex); a used-up writer is passed over for an hour; the card says when no writer is ready | With both CLIs installed and signed in: sign one out, open a form, the other answers. With a batch writing, open a form: its questions are answered without "waiting for the AI". `agent_calls` now has `seconds` and `waited`. |
| Choices matched without the AI (synonyms, "Yes" -> "Yes, I will require sponsorship", UK/United Kingdom; "Male" never "Female") | A form with "Yes, I do"/"No, I don't" or a country list using "UK": filled without "waiting for the AI". |
| Apply buttons read by their accessible name, scored by place; "Similar jobs" buttons never pressed | A job page with several "Apply" buttons: the right form opens. |
| Cookie banners declined behind "Manage preferences"; an accept-only banner accepted after a short second look | A site with a Manage-preferences banner: optional cookies end off. |
| Shorter waits (lists, suggestions, uploads only wait on Greenhouse) | A Greenhouse form: the CV still attaches; a Workday or Lever form fills noticeably faster. |
| Final check before "filled": every box read back, a wiped one written again, a changed one listed | The card never says "The form is filled in" while a required box is empty or shows an error. |
| Honeypot boxes never filled; "not" questions answered the right way round or left; referee/emergency-contact boxes never get your own details | A form with a Referee section: its Email stays empty and is listed. |
| AI-written answers marked with a dashed blue outline and listed on the card | Hover shows the note; a click on its name on the card goes to the box. |
| Step-by-step record of each fill (`form_runs`, `field_events`, migration 0010; never answers) and `ja forms report` | `.venv\Scripts\python -m ja forms report` prints the fill rate and the reasons boxes were left. |
| Boxes Visaly cannot read: the AI plans a few safe steps (click, type the answer, pick, toggle, wait, check); a plan that worked is kept in `browser\recipes.json` and reused; `ja forms learn` writes `learned.json` | A second form on the same system fills that box without the AI. The three files are written through `desktop.replace` (retries on a Windows file lock): run `ja forms learn` while Visaly is open and check nothing is lost. |

**Checked on a Windows PC (16 Dec 2026, `main` at 4041acd merged into `windows-fixes`):**

- Unit tests 639 OK once two tests stopped depending on what an earlier test left behind (the
  local writer's status kept for five minutes per system: on a real Windows PC an earlier
  test's answer was still kept; a phone number kept by an earlier filler test). Browser tests:
  only the two Windows CV-file-name failures that were there before.
- Both writers found and signed in: Claude Code inside the desktop app's folder, Codex from
  the Microsoft Store (`WindowsApps\OpenAI.Codex_…\codex.exe`).
- `ja forms report` and `ja forms learn` run while Visaly is open; `learned.json` written.
- `ja formcheck` on 34 fresh live forms and 22 s1jobs jobs with this code: Greenhouse,
  Personio, Workable, JazzHR and Teamtailor forms fill through. s1jobs: most jobs ask for the
  candidate's email first ("Fast Access"), said as such and left to them; jobs with s1jobs's
  own form fill through. Found and fixed on the way:
  - a visible list whose question is the heading over it (s1jobs "Your location" over
    `select name=location`) was taken for a coded box and skipped, under "The form is filled
    in": now asked;
  - a page's own style text inside a label (Remix: `.remix-css-…{…}`) was read as the
    question: style and script text are left out of labels.
- Open: BambooHR's date picker ("Date Available", placeholder mm/dd/yyyy) drops a date set
  by script, even in its own shape; it is listed for the candidate ("the page changed
  Visaly's answer"), not silent. Typing it key by key would likely hold.
- Not yet checked on this PC: the items that need a real application of the candidate's
  (answers kept across a restart, a minimised window's pace, writer fall-back when one is
  signed out).

Windows specifics worth a look while checking: `hosts.signed_in` reads `%USERPROFILE%\.claude`
and `%USERPROFILE%\.codex` (or `CLAUDE_CONFIG_DIR`, `CODEX_HOME`); the Store and npm-shim Codex
paths in `hosts.binary` decide whether the other writer counts as installed for the fallback.

### 6. Replies and sending

- Sending uses the candidate's own mailbox: on Windows through SMTP/IMAP with an app password
  kept in Credential Manager (`keystore.py`), never the Mail app. Check the Settings → mailbox
  steps read well and that a reply is picked up.

## Done means

A new Windows user goes from install to a sent application with no step that only works on the
Mac, the screens match the Mac at 100 % and 150 % scaling, the unit tests and the GitHub
Windows check pass, and `docs/WINDOWS.md` lists anything still unverified.
