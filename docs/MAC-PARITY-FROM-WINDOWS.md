# From the Windows PC to the Mac: what to review and match

For the agent working on the Mac. Branch `windows-fixes` was made on a real Windows 11 PC
(December 2026). The details and causes are in [WINDOWS-AUDIT.md](WINDOWS-AUDIT.md). This note
says which of those changes the Mac already has, and which behaviours the Mac must now match.
Review the branch (`git log main..windows-fixes`), run the tests on the Mac, then do part B
in the same branch or one cut from it.

## install.sh installs Python with Homebrew, after a yes (16 Dec 2026)

Like install.ps1 with winget: when no Python 3.11+ is found (JA_PYTHON, python3.14..3.11,
python3, Homebrew's own folder), a Mac with Homebrew is offered `brew install python@3.12`:
asked at the prompt; with no prompt (Claude Code or Codex running it) it stops with "Homebrew
can install it. Ask first, then run: JA_INSTALL_PYTHON=1 ./install.sh", and AGENTS.md step 1
tells the agent to ask the user. Never in CI or with JA_NO_AUTO_INSTALL; Linux and a Mac
without Homebrew get the exact line to run. Written and tried on Windows with stand-in
programs only: please run `tests/test_install_python.py` and one real install on the Mac.

## The form card: what is yours, suggested answers, the AI's trouble, Fill with AI (16 Dec 2026)

Shared code only (`fill.js`, `handoff.py`, `hosts.py`, `screening.py`, `app.py`); nothing
system-specific. What the candidate sees on the card in Visaly's browser:

- **What is theirs, plainly:** "You need to fill these (outlined in orange)", up to 8 listed.
- **A suggested answer for each** (`POST /api/filler/suggest/{app}`, prompt
  `skill/prompts/suggest_answer.md`, routing `suggest_answer: standard`): the AI's best answer
  from the candidate's facts, with one line on what it rests on ("a guess: ..."). Never put in
  by itself: a Use button puts it in, outlined in blue as the AI's. Codes, passwords and
  sensitive questions (screening.sensitive_category) get none; a choice is copied exactly.
  Asked once per question.
- **The AI's trouble, said at once** (a red panel, "The AI is not working"): no writer set
  up, signed out, used up (from `hosts.ready()` in the form's data, at the start); a call that
  failed (`ai_failed` from screening.resolve, with `writer` and `do` steps); and, 30 seconds
  in, an AI that has **not started** on the form (no form call note in `hosts.ai_calls()`,
  sent as `started`/`doing` on each pending reply) or runs 30 s past its usual time. Each
  says what to do. Cleared only when the AI answers again.
- **Fill with AI** (the card's button, `POST /api/filler/priority/{app}`): when a writer is
  ready, `hosts.hold_for_form()` makes every other AI call not yet started wait (up to 10
  minutes; a call already running finishes), then every empty box is asked for again, past
  what the AI gave up on before and optional ones too (`again` -> `resolver_for(again=True)`,
  `resolve(eager=True)`), and filled; `{done: true}` lifts the hold. When no writer is ready,
  it says why and what to do instead.

Check on the Mac: `tests/test_filler.py` (pages `yours`; HelperRulesTests for priority and
suggest), with `JA_TEST_RENDER=1`.

## Merged on the Mac (15 Dec 2026)

`windows-fixes` (up to b59377e) is merged into the Mac's branch and `main`. Where both sides had
made the batches faster, the Windows version was kept (remembered cards, `db.reading`). Kept
from the Mac: s1jobs (Scotland's own job site) beside EURES, queued by Find jobs when the UK is
one of the candidate's countries; Find jobs at most once every 24 hours, pressed or scheduled
(`daily.wait_until`), one search at a time. Unit tests 565 OK on the Mac. Part B (the install)
is not done on the Mac yet.

## Start here (15 Dec 2026)

`windows-fixes` already holds everything on `main` (merged up to f5648df). `main` holds none of
`windows-fixes`: about 40 commits, all shared code, none Mac-only. To give the Mac these
changes, merge `windows-fixes` into the Mac's branch (`git fetch && git merge
origin/windows-fixes`), run the unit tests and the bench on the Mac, and check the items below.
The newest, not yet written up further down:

| Commit | Change | Check on the Mac |
|---|---|---|
| 7e5ab61 | Task output goes to a file, not a pipe read at the end. A batch of five filled Windows' 4 KB pipe and writer and Visaly waited on each other for ever; a Mac's 64 KB pipe only hides it for larger batches | `tests/test_web_batch_writes.py` (ChildOutputTests) |
| 8d90331 | A batch's CVs and letters are written in calls side by side: one call per employer, up to `routing.yaml` `limits.parallel_writes` (4) at once; then up to 3 jobs' PDFs at once (`DOCUMENTS_AT_ONCE`). 4 jobs: 172 s of writing became about 40 s. About 5-20% more input tokens per job (the fixed part of the prompt is sent per call); `parallel_writes: 1` gives the single call back. Shared files (letter history, crystal bank, lessons) are written one job at a time | `tests/test_cloud_batch.py` (SideBySideTests); time a real batch and compare tokens in `writer/out/*/report.json` |
| 72cf6df | Settings' "Countries to work in" drives every search (`state.search_countries` reads `discovery.countries` first) and keeps `targets.countries` in step | Change countries in Settings, press Find jobs: Workable, EURES and the board check use them |
| dc85f7c | Country flags are SVG images (flag-icons, MIT, `web/public/flags`, 42 countries): Windows draws no flag emoji. Batches and the Jobs country tabs show flag + count instead of the name (name on hover and for screen readers). Also: below the wide layout, Jobs, an application and the writing review sat in a one-column grid with no width, so job cards ran off the right edge; the column now fits | Jobs page in a narrow window: flags, nothing cut off |
| 66ae542 | Jobs page batches in 0.7 s (was 8 s): the job list is built once instead of once per country, skill tags are cached (`kb._tag`), pages that only read use `db.reading` (read-only, never waits for the writer's lock), and the batches are worked out in the background 5 s after start (`tasks._warm`). Same jobs, same batches | `tests/test_reading.py`, `tests/test_collar.py`; open Jobs while a search is saving |
| (next commit) | Live, the page was still 4-6 s: every request rebuilt all 2,500 job cards, sharing the processor with the board check that runs in the same process. Each card and parsed job is now remembered until the job, its saved state, its employer's openings or the candidate's categories change (`app._vacancy_card`, `_parsed`). Repeat requests: job list 0.09 s, batches 0.3 s | `tests/test_reading.py` (CardMemoryTests) |
| (next commit) | Forms that would not open. (1) A page that offers "Autofill with Resume" or "Apply Manually" (Workday and others): Visaly presses Apply Manually (it fills the form itself) and never an autofill, "Use my last application" or "Apply with LinkedIn" button; in a chooser it takes the dialog's button, not the Apply button behind it. (2) Cookie banners: declined where the banner allows it (more wordings, other languages, EURES' "Accept only essential cookies", banners in shadow roots); a banner that offers no way to decline is accepted after a few seconds, since it blocks the form; "I agree" without the word cookie is never pressed. Both in `fill.js` (Visaly's browser) and `forms.decline_cookies` (automatic sending). (3) EURES has no form: `applylinks.resolve` opens the route its posting names (France Travail, the German job agency, an employer's job page); with only an email or a named portal, Visaly says so instead of opening the EURES page. Generic Apply labels in French, German, Dutch, Italian, Spanish and Portuguese (`portals.json`) | `tests/test_apply_routes.py`; `JA_TEST_RENDER=1` `tests/test_filler.py` (chooser, OK-only and essential-cookies pages) |

## The form databases (15 Dec 2026)

A stress run on 25 live job forms (fake data, nothing sent, uploads blocked; screenshots kept on
the PC) found three kinds of failure: the form never reached (8), the form reached but a field
type not handled (2), and, worst, "The form is filled in" said of a search box, a sign-up step
or an empty form (5). What was built, all shared code:

- **Platform database**: `skill/standards/form-types.yaml`, the 25 platforms, each now with
  `start` (its form-opening buttons, several languages), `form_path` (the form's own page, opened
  at once: Lever `/apply`, Ashby `/application`, Workable `/apply/`, Recruitee `/c/new`, also on an
  employer's own domain that Recruitee serves), `gate` (none, account, email_first, code,
  robot_check), `fields` (its field types) and `checked` (the last live result). Read by
  `formtypes.starts`, `formtypes.form_page`, `applylinks.resolve` and `forms.recipe_for`.
- **Field-type database**: `skill/standards/field-types.yaml`, 19 types (text, phone with a
  country picker, type-and-pick, page-drawn lists, drawn choices, consent boxes, date parts,
  uploads, boxes in shadow DOM, ...), each with how it is recognised, filled, checked and when
  it is left for the candidate, and the `fill.js` functions that do it.
  `tests/test_field_types.py` keeps the two files and the code in step.
- **Honest outcome** (`fill.js` `pageKind`): a page is filled only when it is an application form
  (an upload, or two of name, email, phone, or three boxes that are not a search); an email-only
  step with Continue is a sign-up gate, left for the candidate like a sign-in; a job search is
  never filled. Nothing filled means "could not fill anything", never "filled in".
- **New field handling**: boxes inside shadow DOM are read and filled (`forms.INSPECT` searches
  open shadow roots; Playwright locators already pierce them); type-and-pick boxes get a picked
  suggestion, checked in the hidden twin that keeps it, or are left for the candidate.

- **The AI where the rules fail, in Visaly's browser** (the automatic sender already had the
  first): `handoff.guide` (`/api/filler/guide/<app>`) picks the button that opens the form when no
  known name is on the page, from the visible controls minus `forms.AVOID`, never one that
  sends; the button that opened it is kept for the site (`forms.remember_start`, the AI's picks
  for every site). `handoff.choose` (`/api/filler/choose/<app>`, new prompt
  `skill/prompts/choose_option.md`, routing `choose_option: small`) matches an answer to the
  options a page-drawn list or a type-and-pick box showed ("Munich" to "München, Bayern").
  Both only while no other Visaly task uses the AI.
- **Unread required boxes** (`fill.js` `unread`): outlined and listed, "Visaly could not read
  this box". An upload-only form now needs its upload area on screen (a hidden one is a form
  that has not opened yet).

- **Second stress run, 68 live forms on 43 providers** (15 Dec 2026): every result is in
  `form-types.yaml` (`checked`), with 22 new platforms (Rippling, JazzHR, Gem, Dover, Comeet,
  Jobylon, softgarden, d.vinci, Factorial, HiBob, Freshteam, Zoho Recruit, Manatal, Polymer,
  Cornerstone, Avature, Eightfold, Paylocity, Umantis, rexx, NHS Jobs, GC Jobs). Fixes from it:
  a robot check and a data-consent step before the form are said as such and left for the
  candidate (`fill.js` `robotCheck`, `consentStep`; handoff messages); an opening button matches
  whatever mark follows its name ("Jetzt bewerben!", "Apply now »"); iCIMS postings shown in a
  frame are opened as the page; Nordic cookie banners are declined.

- **`ja formcheck`, the stress test as part of Visaly** (`src/ja/formcheck.py`, seeds in
  `skill/standards/formcheck.yaml`): finds open jobs afresh from employers' public boards
  (Greenhouse, Lever, Ashby, Recruitee, SmartRecruiters, Workable, Breezy, Personio, BambooHR)
  plus single pages on 30 other systems, runs the real helper with a made-up candidate (answers
  in nine languages), the real AI steps through the candidate's writer, blocks every request
  that could send or upload, and writes screenshots, `results.json` and `report.md` to
  `<data>/form-checks/<date>/`. `--record` writes each platform's result into
  `form-types.yaml` (`checked`), in a checkout. Run it on the Mac the same way:
  `PYTHONPATH=src python3 -m ja formcheck --per 2` (a visible Chromium window; `--headless`
  without). Not scheduled: it visits employers' sites, so it runs when a developer asks.

- **What the first `ja formcheck` run found (106 live forms, 38 systems; 57 filled before the
  fixes, 66 after):**
  - JazzHR lists open on "-- No answer --" with a value of its own; they read as answered, so
    up to 17 questions a form were skipped without a word. A list on its prompt is now empty,
    whatever its value (`unpicked` in forms.INSPECT, `empty` in fill.js).
  - Teamtailor draws its lists as a button that opens a menu of `menuitemradio` choices, with
    a hidden box beside it. Read now by the button's `aria-labelledby` label (not its own
    "Select an option"), its choices given to the answer service, picked from the menu, and its
    choice read past the prompt (`shownValue`).
  - An icon's fallback text ("SVGs not supported by this browser", Workable) is never a label.
  - `unkept` in fill.js: a required box (or a label marked `*`, "Required", "requis",
    "Pflichtfeld") still empty when a step is done is outlined and listed for the candidate,
    never left behind "the form is filled in".
  - The check answers a file the page sends as soon as it is attached (Workable) as if stored,
    so the page goes on; the file never leaves the computer.

Check on the Mac: `tests/test_field_types.py`, `tests/test_form_ai.py`, `tests/test_formcheck.py`; `JA_TEST_RENDER=1`
`tests/test_filler.py` (new pages: shadow, suggest, gate, search, aiopen, aisuggest, robot, bang, german, consent, closed, menu, noanswer).

## A. Already shared: the Mac gets these by merging, check that nothing broke

| Commit | Change | Check on the Mac |
|---|---|---|
| 646d426 | Side panel from 640 px (was 768), menu drawer and "More" below that | At 1280 px and wider nothing changes; narrow the window below 768 px and the panel stays |
| a6e9da6 | Still globe (SVG) when WebGL is missing or lost | The live globe still turns on the Mac |
| 53fc846 | Desk matches write tasks by job id ("working on N applications") | `tests/test_desk.py` |
| 0b11036 | "Apply to the next batch" scrolls to `#batches` | Press it |
| f16dab3 | Form questions reach the writer while a search runs; only writer tasks hold it | `tests/test_desk.py` |
| 3e1aa45 | Find jobs and the daily search also queue Workable and 40 more employers' boards | `tests/test_find_jobs.py`; a search takes longer now |
| 90b6e49 | Job Bank retries a dropped page, then skips only that province | `tests/test_find_jobs.py` |
| 768748c | "your computer", not "your Mac", in the page and app-install text | none |

Added later, shared as well:

| Commit | Change | Check on the Mac |
|---|---|---|
| 1ba8203 | `desktop.replace`: a saved file is swapped in again on Windows while another thread reads the old one | Mac unchanged (swaps at once) |
| efdc194 | `python -m ja.web.reset --yes`: deletes found jobs, applications and tasks, keeps the set-up and the answer bank, copies everything to `writer/backups/reset-<time>` first | `tests/test_reset.py` |
| 6524e6f | EURES (the EU's job portal) in Find jobs: flagged postings, then the candidate's titles; occupations named in English; 10 s between requests, five tries on its frequent 5xx answers | `tests/test_find_jobs.py`; Today shows "Read EURES (EU job portal) jobs" |
| 6524e6f | Employer boards: 120 employers a search while fewer than 50 boards are known in the candidate's countries, else 40 | A Mac with its boards keeps 40 |

**To do on the Mac first: ship its employer boards.** Most of the Mac's jobs come from the
boards in its `~/job-apply-data/seeds.json` and those it found over weeks (registers.db), which
no other computer has. Run, on the Mac, from the repository:

    .venv/bin/python -m ja.boards export --seeds ~/job-apply-data/seeds.json

then commit `src/ja/known_boards.json` and push. It holds public employer job boards only
(adapter, board, company, country), no candidate data. Every search on every computer reads
the boards in it for the candidate's countries (`boards.seeds`), so Windows and new installs
search the Mac's boards from their first day. Run it again whenever the Mac finds more.

Also shared: every search covers the candidate's goal countries (`state.search_countries`:
`targets.countries`), where the daily search used fixed defaults (CA, IE, GB, NL, FI) and
Workable, EURES and the boards check the dashboard's list; Job Bank saves each posting as it
reads it (a restart used to lose all it had read, and mark it read).

Windows only, nothing to do on the Mac: f05cd71 (certificates checked through Windows itself
with `truststore`, which let the Dutch IND register load; it failed on Windows because ind.nl
leaves out the middle certificate of its chain), cab5f3d (installer Python check on PowerShell 5.1),
babcae4 (Store Codex and the Claude app's copy, `winreg`), a3409ef (PowerShell by full path),
20f48b6 (Chromium in `.venv\ms-playwright`; `desktop.browsers_here` returns at once on a Mac).

## B. The install: Windows now does this, the Mac should too

The aim, as the owner put it: installing Visaly should feel like installing software. Someone
gives the repository to Claude Code or Codex, or runs one file, and everything is installed and
started with no part fetched by hand. Windows has this now: `install.ps1`, `Install Visaly.cmd`
and `bootstrap.ps1` (commits c85968f and the one after it). What `install.ps1` does, in order:

1. **Python.** If no Python 3.11+ is found: `winget install -e --id Python.Python.3.12 --scope
   user --silent --accept-package-agreements --accept-source-agreements`, then search again.
   Skipped when `JA_NO_AUTO_INSTALL` or `CI` is set.
   *Mac:* `brew install python@3.12` when Homebrew is there. Without Homebrew, a clear message:
   installing Homebrew asks for the Mac's password, which is the user's to type.
2. **Visaly, the browser part, the skill links, `ja`/`visaly`, the desktop shortcut.** The
   Mac already does this.
3. **The writer.** Choose one: `-Writer codex|claude|both|none`. If none is given and a person
   is at the keyboard, the installer asks "1 = ChatGPT (Codex), 2 = Claude, 3 = both". If none
   is given and an agent runs it, the agent's own writer is used: `CLAUDECODE` set means
   claude; `CODEX_THREAD_ID`, `CODEX_SANDBOX`, `CODEX_SANDBOX_NETWORK_DISABLED` or `CODEX_CI`
   means codex. Otherwise nothing is installed. The writer is installed only when no writer is
   ready and the chosen one is missing. Claude: the official installer, run in a child shell.
   Codex: Node.js LTS with winget if `npm` is missing, then `npm install -g @openai/codex`.
   *Mac:* a `--writer` option. Claude: `curl -fsSL https://claude.ai/install.sh | bash`.
   Codex: `brew install codex`, else npm.
4. **Sign-in.** For a writer that is found but not signed in (and was chosen, or none was
   chosen), open `codex login` or `claude auth login` in a window of its own. Use the full
   path from `python -m ja.writer_check --json` (`writers.<name>.path`). The user signs in in
   the browser; nothing reads or types a password. The installer does not wait, because
   Visaly's Writer step checks again by itself.
   *Mac:* a Terminal window through `osascript -e 'tell application "Terminal" to do script
   "..."'`, or inline when a person runs it in a terminal.
5. **Start Visaly** unless `-NoStart` (Mac: `--no-start`) or `CI`. If something already
   listens on `VISALY_PORT` (default 8765), leave it alone and say so: a running copy may have
   queued tasks. Otherwise start it; Windows runs the desktop starter, which opens the browser.
   *Mac:* `nohup ~/.local/bin/visaly >/dev/null 2>&1 &` (visaly opens the browser itself).
6. **One step on a new computer.** `bootstrap.ps1` installs Git with winget if needed. If
   `~/.local/bin/visaly.cmd` shows a copy is already installed, it updates that copy with
   `git pull --ff-only`. Otherwise it clones into `%USERPROFILE%\Visaly`, or `VISALY_HOME`.
   Then it runs the installer, passing `-Writer`/`-NoStart` on.
   *Mac:* a `bootstrap.sh` doing the same. On a Mac, Git comes with the Command Line Tools
   (`xcode-select --install`, the user's click).
7. **Double-click.** `Install Visaly.cmd` runs `install.ps1` with `-ExecutionPolicy Bypass`.
   `.gitattributes` keeps `*.cmd` with CRLF line endings.
   *Mac:* an `Install Visaly.command` file (executable bit set) that runs `install.sh`.

AGENTS.md was changed for Windows. Step 1 has nothing to check, and step 4 runs the installer
and nothing else, in the background or with a long timeout and with network access. Step 5 has
no separate "ask before installing" on Windows. When the Mac does the same, make AGENTS.md say
it for both and drop the "Mac/Linux" exceptions. Keep these rules: sign-in stays the user's,
and nothing asks for, reads or types a password, token or API key.

Tests: `tests/test_windows.py`, class `InstallerTests`, checks the installer's text, because a
real install cannot run in the tests. Add the same checks for `install.sh` (they run on every
system), and run `bash -n install.sh`.

## Not yet run anywhere

- On Windows, these parts have only been read, not run: installing Python and a writer on a
  clean PC, and the sign-in window. On this PC every piece was already there. The happy path
  was run: everything found, a running Visaly left alone.
- The repository is private, so `irm …/bootstrap.ps1 | iex` works only once it is public or
  with a GitHub sign-in. Until then: download the ZIP, then `Install Visaly.cmd`.
- Starting Visaly by itself at Windows sign-in was asked about and set aside for later.

## Windows check of the Mac's seven changes (15 Dec 2026)

1. Recruitee forms open at once: works (a real posting resolves to `/c/new`, which loads its
   form; not run through a full application, none was written for Recruitee).
2. Greenhouse uploads: the bench's upload page holds 7/7 (CV and letter attached) on Windows;
   not tried on a real Greenhouse form (no CV is sent to a real employer in a check).
3. AI first for an open form: works. Fixed (90a441a): a note left by a killed Visaly blocked
   the form's AI for up to 7 minutes; Visaly now clears left-over notes as it starts.
4. Note card: reads well in Chromium on Windows (Segoe UI) at 100, 125 and 150% scale,
   1366x768, nothing outside the window or cut. The "Left for you" rows were not tried (the
   bench pages leave nothing for the candidate).
5. Flags: Windows drew two bare letters. Fixed for every system (e467b6c): the country code
   in a small outlined chip.
6. Questions answered ahead: Codex is found as for writing. Fixed (a779dd2): every Greenhouse
   job stored here (803) links through the employer's own site (`?gh_jid=`), so none was
   answered ahead; the board the job was found on now names it (live: MobSquad, 11 questions).
7. Bench: 33/33 on Windows.

Also fixed (7e5ab61), found while writing: a batch of five stalled for ever on Windows. Task
output went through a pipe read only at the end; Windows gives a pipe 4 KB, and five reports
filled it. Output now goes to a file. The Mac's 64 KB pipe hid it; a larger batch would stall
there too.

Tests on Windows: unit 505 OK (71 skipped); bench 33/33; filler, forms and portal in a real
browser 76, of which 2 fail as before this merge: the CV is not attached on the automatic
(Playwright) submit path, `test_multi_step_workday_style_flow_submits_once` and
`test_reviewed_values_and_attachment_advance_only_when_clicked` (filename="" on Windows).

## The Mac's new countries and places, on Windows (15 Dec 2026)

Merged eac936c, 61475cc, 97fa20a and cde1442 (c056503); 522 unit tests pass on Windows.

- Fixed (72cf6df): Settings' "Countries to work in" saves `discovery.countries`, but Windows'
  `state.search_countries` read the goal countries first, so a Settings change never reached
  Workable, EURES or the board check. Settings' choice now comes first, and `set_countries`
  also updates `targets.countries`.
- EURES (Windows' EU job portal source) already covers the new European countries (DE, SE,
  NO, DK, LU, PT); the Gulf states are not in EURES.
- Denmark's certified-companies page (nyidanmark.dk) refuses connections from this PC's network
  (TCP to 188.64.159.75:443 times out; other European sites connect). Visaly records the error
  and keeps the rest of the search going; not a Windows problem. If the Mac could load it, it
  is on another network.
- Arbeitnow's visa-sponsorship list (370 jobs, 26 marked) and Workable both answer from Windows.

## f5648df (fields read and typed as browsers do), on Windows (15 Dec 2026)

Merged with no Windows change needed (one import line joined in screening.py). Unit 528 OK;
bench 45/45 in Chromium on Windows (labels 8/8, typing 4/4, the rest as before); helper
browser tests 58 OK.
