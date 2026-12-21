# Handover: Visaly (Rolecraft dashboard), branch `poc/weak-writer`

State on 2026-12-12. Read `AGENTS.md` and `skill/SKILL.md` first.

## Run it

- App: `PYTHONPATH=src .venv/bin/python -m ja.web.app` (FastAPI, port 8765). Restart it after any
  Python change; check `web_tasks` for running `submit`/`write` tasks first (a restart cuts them).
- Frontend: `cd web && npm run build` (React, Vite, Tailwind); served by the app.
- Tests: `PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -q` (229 pass, 13 skipped).
- Candidate data: `~/job-apply-data/candidates/<id>/` (private, never committed). The database is
  `profile.db`. `state.folder()` returns the folder.
- Writer: Codex CLI (the candidate's ChatGPT plan); the Claude CLI is not signed in. Child
  processes get `ROLECRAFT_HOST` = the chosen writer (`tasks._child`).

## Map

| Area | Files |
| --- | --- |
| Run (country by country) | `src/ja/web/campaign.py` (shortlist, then apply; state in `dashboard-run.json`) |
| Task worker (one model task at a time, plus a slow thread for Job Bank) | `src/ja/web/tasks.py` |
| Sending | `src/ja/web/submit.py` → `ja/run.py` → `ja/portal.py` (Greenhouse, Lever, Ashby) or `ja/forms.py` |
| Form answers | `src/ja/screening.py` (bank, then rules, then model); `web/formanswers.py` |
| Stops shown as "needs you" | `src/ja/web/autopilot.py` (`plain_reason`, `_help`) |
| Job relevance and tags | `src/ja/web/places.py` (`category_of`, `collar_of`, `aimed_elsewhere`) |
| Job Bank (Canada) | `src/ja/web/jobbank.py` (robots Crawl-delay 5; slow site) |
| Email applications | `src/ja/web/mailer.py` (the candidate's Mail; auto-send setting under Settings) |
| Documents and knowledge base | `src/ja/web/vault.py`, `src/ja/writer/kb.py`, `writer/build.py` |
| Feedback into prompts | `src/ja/writer/feedback.py` → `writer/cloud.py` `brief()` |
| CV and letter rendering | `src/ja/render.py`, `skill/templates/standard.html` (Arial now) |
| Pages | `web/src/pages/{Run,Applications,ApplicationDetail,Documents,Jobs}.tsx` |

## Hard rules (do not change)

- Never get past CAPTCHAs or robot checks, and never make the automation look human to avoid
  them. When a site refuses (Greenhouse `428 captcha-failed`, Ashby's Submit sending nothing),
  stop with `CAPTCHA_REFUSED` and let the candidate submit.
- No passwords and no API keys. The candidate signs in themselves.
- Email is sent only with the candidate's standing consent (`dashboard.email_auto`).
- One Rolecraft run at a time; never edit candidate data by hand beyond what a task does.
- Commits end with the Co-Authored-By line from the session; push to `origin poc/weak-writer`.

## Done on 2026-12-12 (after the handover)

- Company name leads every run card. Clearance, citizenship and per-country sponsorship are
  answered by rule (`screening.citizen_answer`; no clearance on file means "None").
- Jobs that require citizenship or a security clearance are dropped (`places.restriction`), and
  the shortlist is ordered by `places.chance` (role match, route, employer size from open
  postings, seniority, freshness).
- Ready tabs (`src/ja/web/tabs.py`): a stop the candidate finishes in the browser opens the
  form in a tab of Visaly's own visible browser window, filled in. Visaly never presses Submit
  there. It watches for the confirmation, marks the application sent and saves answers the
  candidate typed. Employers whose robot check refused a send are remembered for 14 days
  (`robot-checks.json`): the form is read and answered, Submit is left to the candidate.
- CV and letter use Inter (fixed weights, embedded as TrueType; `skill/templates/fonts`). The
  DOCX export stays Arial, which every Word has.
- The writer's "no visas" rule no longer trips on business words such as "executive sponsor".

- **Pages**: Today (dashboard, `/api/stats`), Jobs with two steps (Find jobs `/jobs`, Apply
  `/jobs/apply`), Sent (`/applications`), Replies (`/replies`, `/api/replies`). Animations use
  Motion (`web/src/components/motion.tsx`) and respect reduced motion.
- **24-hour job search**: `web/daily.py` plus the `_schedule` thread in `web/tasks.py`; runs
  only while the app is open. `/api/find-jobs` turns it on or off and runs it now. Jobs carry
  `posted_at` and `closes_at` where the source gives them (older rows have none until re-read).
- **Question catalogue**: `skill/standards/question-types.yaml` + `src/ja/questions.py`.
  "Why are you interested", "why are you a fit", "about yourself" and "anything else" are
  written from the letter and CV already made for the job, with no AI call, inside the form's
  own length limit. Profile facts and standing answers (Profile, Form answers) cover the rest.
  A question with no sure answer still goes to the AI or to the candidate; never guess.
- **Form catalogue**: `skill/standards/form-types.yaml` + `src/ja/formtypes.py` (26 systems,
  how each is handled: automatic, ready tab, own account, email). Shown on the needs card.

- **Guided flow** (`web/src/components/Flow.tsx`): Jobs and Today show one step at a time:
  find jobs, apply, submit yours. The Apply page groups a run into "Your turn", "Being prepared
  and sent" and "Submitted". `POST /api/start-over` (`fresh.clear_queue`) sets every unsent
  application aside and puts the last run away; the backup is in `writer/backups/start-over-*`.
- **Animation components** come from Magic UI (MIT), adapted in `web/src/components/magic.tsx`:
  Globe (cobe), BorderBeam, Ripple, NumberTicker. Take further ones from there, don't hand-draw.

- **One Jobs page**: the step card, then "Today's applications" (`RunPanel` in
  `web/src/pages/Run.tsx`), then the job list. `/jobs/apply` redirects to `/jobs`. The job
  search is a once-a-day batch: no "search again" once it has run today.
- **Replies come from the inbox** (`web/inbox.py`, `mail.fetch_mailapp`): the Mac's Mail app,
  read every 30 minutes by rules only. Never record a rejection on "unfortunately" alone.
- **File names** (`naming.py`): stored files stay cv.pdf / letter.pdf (checksums); they are
  uploaded, attached and downloaded as "Name - CV - Company - Job title.pdf".

- **Batches** (`campaign.batches`, `campaign.start_batch`, `web/src/components/Batches.tsx`):
  every found job with a visa route, best chance first, cut into batches (size and per-company
  cap are settings). A batch runs through the normal run engine with an explicit shortlist.
  Jobs a run has taken are remembered in `dashboard.batched` and never batched again.

- **Lessons from the first real batch (2026-12-12, 8 GB Mac)**: the ad reader used to load a
  3 GB local model per job and was killed for memory; it now uses the cloud writer's small tier
  (`extract.read_ad`), local model only as fallback. No local draft under 16 GB. A run retries
  hiccups (busy database, writer timeout) twice, stops (not skips) when the writer is signed
  out or over its limit, and shows skip reasons in plain words (`campaign.skip_reason`). Jobs
  skipped for a hiccup return to the batches.

- **Fit before batching** (`web/fit.py`): a job enters a batch only if an approved title
  overlaps its title and three approved achievements support the dictionary skills found in
  the ad (the CV builder's own test, with no model call). Batches sort by title closeness,
  then CV matches plus chance. `batches()["left_out"]` says how many were dropped and why.
- **Codex hang, traced 2026-12-12**: `codex exec` sits on one open HTTPS connection after
  `turn.started` with no events and no child processes; the same prompt answers in ~35 s
  before and after. The service leaves the request unanswered and the CLI waits 5 minutes
  by default. `write_timeout_seconds` (120 s, +45 s per extra job) cuts and retries once.
- **Tokens**: an ad read through Codex costs about 13,300 input tokens (12,250 of them are
  Codex's own fixed instructions, uncached on the light model) and about 170 output. One write
  call is about 22,200 input (14,200 cached) and 1,350 output. Only jobs being applied to
  are read. Reading five ads in one call would cut the read to about 3,500 tokens per job.

- **A batch's ads are read in one call** (`extract.read_many`, task kind `read_ads`): measured
  23,400 input and 1,600 output tokens for 10 ads in 36 s, against 133,000 one by one. Readings
  are kept in `writer/ad-readings.json`; `extract.run` reuses one when the ad is unchanged and
  reads the ad alone when the shared reading gave under three requirements.

## Open work

1. **A wider employer pool.** Small and mid-size employers: UK sponsor register, Canada LMIA
   open data, Netherlands IND register, and the public job-board APIs of their ATS (Greenhouse,
   Lever, Ashby, Workable, SmartRecruiters, Recruitee, Teamtailor, Personio) for discovery.
2. **Language requirements.** "Dutch-speaking" titles still reach the Netherlands shortlist.
3. **Ready tabs, not yet seen live:** the confirmation watcher marking an application sent
   (needs a real Submit by the candidate), and bringing the window to the front on macOS.

## Wider pool (branch `poc/wider-pool`, 2026-12-12)

New sources without a model, their limits and what was left out: `docs/SOURCES.md`. Tasks
`workable` and `boards`; form questions about sponsorship are kept as employer evidence.

## Known facts

- Pool of relevant jobs with a visa route: Canada 10, UK 35, Netherlands 26; France, Italy and
  Ireland 0. Canada's blue-collar and programme jobs come from Job Bank (read in progress; it
  saves after every posting, `jobbank-seen.json`).
- Form-question calls use `gpt-6-luna` at low effort, lean mode; writing uses the default model
  at medium effort (`skill/standards/routing.yaml`). Every call is logged in `agent_calls`.
- A reset on 2026-12-12 moved earlier applications to `archive/reset-20261212-140136`.

## 2026-12-12: filled tabs, permit and salary answers, Jobs tabs

- A posting page is only "the form" when it has something to type or upload (`forms.is_form`);
  a feedback widget's round buttons used to pass for one, so Apply was never pressed.
- Two identical buttons (page and sticky bar) no longer stop the walker: the one inside the
  form wins; buttons that only open the form take the first.
- Workable: the CV upload is named by `data-ui`/`aria-labelledby`; styled Yes/No inputs are
  clicked through their label.
- `screening.permit_answer` reads work-permit questions by what they ask ("right to work
  without sponsorship" is No for someone who needs a visa) and writes a sentence in text boxes.
  `screening.salary_sentence` gives a range in a sentence, never a bare figure.
- Jobs has three tabs (`?tab=`): Find jobs, Application desk, Submitted. One count
  (`useYourTurn`) feeds every "needs you" badge. An empty open tab is filled again on click.

## 2026-12-12 (later): the Application desk, robot-checked forms, cheaper answers

- **Application desk** is one view from `GET /api/desk` (`src/ja/web/desk.py`, `web/src/components/Desk.tsx`):
  Working on now, Needs you, Submitted, then Skipped and the log. Every row has one code
  (`desk.CODES`): working, queued, answer, signin, robot, submit, email, confirm, sent,
  sent_you, skipped. Retries started from a card show under Working on now too.
- **Live step text**: a send writes its current step to the file named in `VISALY_STAGE_FILE`
  (`src/ja/stage.py`); `tasks._child` puts it in the task's progress.
- **Workable forms run a robot check when Submit is pressed** (Cloudflare Turnstile) and turn
  automated windows away, Visaly's Chrome included. The recipe has `"robot_check": true`: the
  walker fills the form, keeps every answer, does not press Submit and stops with
  `CAPTCHA_REFUSED_OWN`. The desk card then opens the form in the candidate's own browser
  (`POST /api/applications/{id}/open-own`), lists the answers with Copy buttons and shows the
  CV in Finder (`.../reveal`). Visaly never tries to pass the check.
- **"I already sent it" can be taken back**: `POST /api/applications/{id}/not-sent`
  (`tracking.take_back_self_report`) removes a self-reported send that has no proof.
- **Fewer model calls for questions**: willingness questions (travel, shifts, full time,
  background check, relocation, office) default to Yes; interview adjustments default to
  "none needed" (changeable under Profile, Form answers); answers already worked out are
  reused on a retry; a question the model could not answer is not asked again; optional
  questions alone never cause a call. Re-running four forms made no model call.
- When no confirmation shows after Submit, `after-submit.png` and `after-submit.txt` in the
  application folder hold the page, the site's replies and what the guard stopped.

## 2026-12-12 (night): a guide for stuck forms, and one-click fill in the candidate's own browser

- **A page left open reloads itself** when the server has a newer build (`/api/desk` carries
  `build`, `web/src/fresh.ts`), never while something is typed. The desk draws only actions it
  has a label for. Cause: an open page got new action names and drew blank buttons.
- **The model guides a stuck walker** (`src/ja/guide.py`, `forms.guided`, prompt
  `guide_browser`, tier small). When none of the walker's button names is on a page it sends
  the visible button texts, once, and uses the pick. A pick that proves right is saved by
  `forms.learn` in the site's recipe (`taught`) and in `portal_recipes/_shared.json` for every
  site (`forms.recipe_for`), so the next run needs no model. `forms.AVOID` lists controls that
  are never offered (sign-in, social apply, back, cancel, upload, cookies). One real call
  takes about 8 s and about 400 tokens of prompt plus Codex's fixed overhead.
- **Open the filled form** (`src/ja/web/handoff.py`, `src/ja/web/fill.js`; replaced the
  "Fill with Visaly" bookmark on 2026-12-13, which the candidate rejected: no setup steps).
  The button on a robot-check card queues task kind `handover`. The form opens in a plain
  browser that carries one small helper, an extension Visaly writes. No program drives that
  browser: when the employer's page has loaded, the helper asks the dashboard which postings
  Visaly has just opened (`/api/filler/pending`, addresses only, with a private pass); for a
  tab that shows one it fetches the answers (`/api/filler/pending/{app}`), has fill.js fill
  the form, and reports (`/api/filler/done`, with `/api/filler/hello` the only cross-origin
  POSTs the dashboard's guard lets through, and only with the pass). It never presses Submit
  and nothing touches the robot check; no flag hides or changes what the browser is.
  - **Two homes.** `chrome`: the candidate's own Google Chrome, which they asked for. Chrome
    refuses a helper added from outside (`--load-extension` does nothing in Chrome 158, with
    or without the feature switch), so the candidate adds it once: the desk card "Show me
    how" opens `chrome://extensions` and the folder `browser/visaly-chrome-helper` (Developer
    mode on, drag the folder in). The helper then says hello and filled forms open in Chrome.
    There it may see only the sites whose forms check for robots (`handoff.robot_sites`) and
    has no `tabs` permission. `window`: Visaly's own browser window (Playwright's Chrome for
    Testing, profile `browser/visaly-window`, helper `browser/filler`), used until then, and
    again if Chrome's helper stops answering.
  - **The helper is a small loader plus fill.js.** The browser reads fill.js from disk each
    time a form is filled, so a change to it needs no reload. This is the fix for the fault
    of 2026-12-13: a browser keeps its copy of a helper's service worker across restarts
    (a new manifest version did not replace it), so the first helper, whose filling code was
    inside the worker, kept running an old version that gave up when "Apply now" was not on
    the page yet. A changed loader reloads itself: the pending reply carries the build mark.
  - **Which tab gets which answers.** By the posting's address, not by site (two Workable
    jobs open at once each get their own). A tab that showed the posting keeps the
    application while it is being filled, so a form on another page, another site or in a
    new tab is followed. A page is filled once; the candidate's edits are not overwritten.
  - fill.js waits for the page to finish drawing, presses the posting's own Apply button
    when the form is behind it (a link that would open a new tab is followed in the same
    tab, because a browser blocks a new tab nobody clicked for), waits while the page is
    hidden, and after 36 s asks the candidate to open the form themselves and fills it when
    it appears (up to 130 s). A page with a password box is never filled: the candidate
    signs in. An upload that takes only pictures is never given the CV.
  - **Marked as sent without a click.** After a fill, agent.js keeps watching the page (and
    the page the form leads to). When the form has gone and the page says the application
    arrived (`handoff.RECEIPTS`, narrower than the walker's list: "thank you for your
    interest" also stands in adverts; words already on the page before do not count), it
    tells the dashboard (`/api/filler/sent`), which checks again (the form was handed over
    in the last 24 hours, `browser/handed.json`, and the page is on its site) and records it
    as sent by the candidate, as a filled tab does. Not yet seen on a live site: Workable's
    wording after Submit is unknown; if it does not match, "I already sent it" remains.
  - A window nobody can see (screen locked, or fully covered) draws pages slowly or not at
    all. Visaly's own window is started with `--disable-backgrounding-occluded-windows` (a
    drawing switch, nothing else) and `handoff._front` brings the browser forward by its
    process id. In the candidate's Chrome no switch is possible: fill.js waits while the
    page is hidden and the desk says to click the window.
  - **Tested**: `tests/test_filler.py` (rules, and with JA_TEST_RENDER the real helper in a
    real browser against fake employer pages, 15 cases: late Apply button, form on another
    page, another site, sign-in page, two jobs at once, opening one twice, photo upload,
    fill.js changed while the browser is open, the candidate's own Submit confirmed). Live, fill only: Fenergo (12 fields),
    Cluttons (11), White Rose (19) and SINE (9), one after the other in one window, each with
    its CV: through the desk button's own path in Visaly's window (3 to 13 s each), and with
    the Chrome helper in a test browser. **The candidate's own Submit does get past Workable's check: Fenergo,
    which they submitted on 2026-12-12 after the first helper had filled it, was confirmed
    by Workable's email (which window they pressed Submit in is not on record). Not yet
    tried: the helper inside the candidate's real Chrome (they add it once) and whether the
    window comes to the front by itself.**
- **Optional inputs that have only a `name`** (the inside of Workable's address box: city,
  postcode, country) are no longer written (`forms.inner`): they turned the address into
  "Lahore, Lahore, Pakistan +92".
- Workable's job board opens its form on the posting's own address, so there is no direct
  link to the form; fill.js opens it.

## 2026-12-13: a receipt is not an interview, and a sent form is not filled again

- **Replies: a receipt that mentions an interview.** Fenergo's "we have received your
  application ... if you meet our qualifications, we will reach out to schedule a phone/video
  interview" was recorded as an interview, because the rule took the bare word. `mail.rule_status`
  now leaves out sentences that only say what may happen (`MAYBE`) before a receipt is read as
  an invitation; if words of invitation stand elsewhere (`INVITING`), the model reads it. A
  real invitation that also thanks for applying is still an interview.
- **Putting a wrong record right.** `mail.reread_interviews(folder)` reads each reply once
  recorded as an interview again from the Mail app; when today's rules call it a receipt and
  nothing came after it, the interview is removed and the receipt kept. Run by hand after a
  rule change (not part of the daily check). Run once on 2026-12-13: Fenergo now shows as
  acknowledged.
- **A sent application's form is not filled in again** (`handoff.payload`): a second filled
  form would invite a second application.
- **The confirmation wording** (`handoff.RECEIPTS`) also takes Workable's "Your application for
  the ... job was submitted successfully" (their email's words; the page's own words are still
  unseen).
- One run of the plain unit suite failed once (one test, output not kept) and passed in the
  runs after it. Not found again; if it shows up, look for a test that depends on timing.

## 2026-12-13 (later): one Visaly browser for everything the candidate sees

The candidate asked for one browser. Every button that opens a form, a posting or a sign-in
(desk, run panel, application page, the older `/api/tabs/{id}/open` and `/api/browser/open`)
now goes to `handoff.open_filled`: Visaly's browser with its helper, where no program drives
the page. Automatic sending is unchanged and stays out of sight (the candidate chose this).

- **One lasting profile**, `browser/visaly-browser`: sign-ins made there are kept. The
  build-specific profiles are gone. A browser keeps its helper's loader while it runs, so
  when a running browser was started with an older loader (`visaly-browser.build`), the desk
  asks the candidate to quit it once (⌘Q); it starts again with the new loader and the same
  profile. A browser test proves both: restarted after a loader change, it fills and still
  has its cookies.
- **Retired:** the program-driven "ready tabs" window (`tabs.py` keeps only which boards turn
  automatic sends away), the streamed in-app browser (`browser.py`, the Browser page, its
  socket), and the Chrome helper (its card, routes and the `chrome` home). Nothing opens a
  window by itself after a blocked send any more; the desk's button does.
- `tidy()` removes the old `ready-tabs`, `visaly-window-*`, `visaly-chrome-helper` folders
  once no browser uses them. `filled-forms` (the very first helper's window) is left while
  it still runs.
- **Answers the candidate types by hand are kept** (as the ready-tabs window did). fill.js
  marks each field it left empty (`data-visaly-left`); agent.js tells Visaly what is typed
  there as it changes (`/api/filler/typed`, held in memory for a handed-over form only), and
  when the employer confirms the application they go to the answer bank as the candidate's
  own (`handoff.keep_typed`): never codes, passwords, IDs, protected questions or text over
  600 characters. Not kept if the application is never confirmed.
- Not yet tried live: a sign-in site (Salesforce on Workday) in Visaly's browser.

## 2026-12-13 (morning): safer, smarter filling in Visaly's browser

- **Safety**: fill.js never presses a button that sends a form (by its words, or a submit
  button of a form with fields), even if it is named as the posting's opener; cookie banners
  are only ever declined, and only by a button inside the banner; sign-in pages and password
  fields are never filled (unchanged). The note sits in a corner so it covers no button.
- **Missing questions are asked of Visaly** (`/api/filler/answer/{app}` → `handoff.more`):
  the answer bank, standing answers and rules, and the candidate's cloud writer only when
  nothing else knows, no other task is running and a required question is open. New
  answers go into the application's answers.json (good AI answers into the bank, as the
  walker does), so the next opening fills them at once.
- **Smarter filling**: values a page wipes while it redraws are put back; a list that opens
  on a click (`[role=option]`) gets its choice; follow-up questions and the next step the
  candidate moves to are filled as they appear (Visaly never presses Next), never touching
  what was filled or typed. Each question is known by its words, kind and place, so two
  uploads with the same label are told apart.
- A page nobody picked up within 20 s (a browser that just started or updated) is opened
  once more.
- Browser stress suite: 24 cases, green four runs in a row. Live, fill only: Cluttons 11,
  White Rose 18, SINE 9, CV attached each time; Salesforce stops at Workday's sign-in.

## 2026-12-13: the Visaly panel beside the form

- Visaly's browser has a side panel (`panel.html`, `panel.js`, written by `handoff.helper` and
  read from disk each time, like fill.js). It shows the form in front (filled answers, CV,
  what is left, a reminder that the candidate presses Submit), the other forms waiting
  with an Open button (`POST /api/filler/open/{app}` → the same handover task as the desk),
  and the latest sent. Data from `GET /api/filler/panel` (`handoff.panel`, from
  `desk.view`), both with the helper's pass.
- It opens from the "Show the Visaly panel" link in the note on a filled form (a person's
  click, as Chrome requires) or the toolbar's Visaly button. It never touches the form.
- The manifest gained `sidePanel`, an action and `side_panel`: the browser must be quit
  once (open_filled already says so) before the panel appears.
- Test trap: the dashboard sets `handoff.PORT` on import, so the browser tests never call
  the real desk (`Site.desk`), or every later form looks like an old helper's.
- Live failure (2026-12-13): the candidate's browser kept running a cached copy of an
  earlier loader from the same folder after a restart, so /pending gave it no forms and
  nothing was filled. Each build now loads from its own folder (`browser/helper-<build>`,
  earlier ones removed by tidy when the browser is closed), and a helper of an earlier
  build asking for forms makes open_filled say "close Visaly's browser once" at once.
- Workday (2026-12-13): an upload the page drops when it redraws is attached again (then
  dropped onto the drop zone) until it holds; work history and education the site guessed
  from the CV are set to the CV's own entries (`handoff.cv_entries` → payload `history`,
  `education`; fill.js `mendProfile`), unless the candidate changed that field. Choices on
  questions Visaly left (radio, select, open list) are kept like typed answers.
- The "unable to open database file" that stopped the task worker was a full disk.
- A form an employer's own site shows in a frame from a job board (Databricks shows
  Greenhouse's) is opened as the page itself and filled there (fill.js `embedded`).
- A posting that moves to another address as it loads (databricks.com/…/job?gh_jid=N →
  www.databricks.com/…/title-N) is still known as the job Visaly opened, by the job's number
  in the new address on the same site (agent.js `moved`).
- Greenhouse's new boards: a typing box that opens a list (react-select) is treated as a
  list (typed to narrow, then the option picked); its hidden twin is no question; tick boxes
  sharing a name and a legend are one question with choices; an upload labelled only
  "Attach" is told apart by the words around it ("Resume/CV", "Cover Letter").
- The answer bank keeps how each question was asked beside its answer: `kind` (dropdown,
  choice, tick boxes, text…), `options` and the question's own words (`asked`)
  (`screening.shape`). The helper reports the kind and choices of the questions it left
  (`data-visaly-kind`, `data-visaly-options`), so typed answers are kept the same way.
  Lists you type into are opened once to read their choices before Visaly is asked.
  Export-control tick boxes grouped into one question are answered by the same rules.
  "Are you Hispanic/Latino?" counts as an ethnicity question.
- `places.resolve`: a location naming a country outside the markets ("Sydney, Australia")
  resolves to nothing, instead of to a market city of the same name (Sydney, Nova Scotia).
  The Databricks Sydney job (APP-112fe62ca943a01e) was written for "Sydney, Canada" because
  of this; its CV and letter are wrong and it must not be submitted.
- A list you type into accepts a sentence answer by its first word ("No. I do not…" → No).
- A sign-in first (Workday): the helper reports it, then waits on the page (up to 30 min)
  for the candidate to sign in and fills the form by itself, also when the site moves on
  without a new page load or after a reload (`handoff._signin`, listed by `pending`).

## 2026-12-14: reasons for empty fields, phone boxes, internal jobs, current salary, documents

- **Why a field was left** is now said beside it, on the page and in the side panel: not in
  the candidate's profile or documents (only they know it), their saved answer is not one of
  the choices, the AI was busy, or the page refused the answer (`fill.js` `reasonFor`).
- **Phone boxes with a country-code menu** (react-phone-number-input on Recruitee): the menu
  is left alone; the number written with its +code sets the country. A tel field whose number
  the page wiped is written again.
- **Jobs only for a company's own staff** ("(Internal)", "internal candidates only") are never
  picked (`places.collar_of`).
- **Current salary** is its own rule category (`current_salary`): never answered with the
  expected range; left for the candidate, and stale answers are dropped (`screening.misplaced`).
- **Documents folder** (`library.py`): `<candidate>/Documents` holds the candidate's own
  documents by kind and each application's CV, letter (readable names) and answers under
  "Ready to send", "Sent - waiting for a reply", "Interviews and tests", "Offers", "Not
  selected". Hard links, rebuilt every minute; only files Visaly made are ever removed.
- **Whole folders** can be chosen or dropped in set-up and on the Documents page
  (`web/src/files.ts`); the folder name helps sort documents (`onboarding/folders.json`), and
  the same file given twice is skipped.

## 2026-12-14 (later): skippable set-up, new facts shown, folder view, strategy

- **Set-up can be skipped** ("Skip for now: look at jobs first"): the app opens with a banner
  naming what is still missing. `tasks.add` refuses prepare/write/write_ahead/submit/handover
  with `SetupNeeded` (HTTP 409) until documents, answers and a confirmed profile exist
  (`firstrun.apply_gap`); the campaign loop waits too. Searching is never blocked.
- **New knowledge items are visible**: facts carry no confirmed flag, so "new" is now worked
  out against `writer/kb-confirmed-items.json` (the wording of everything last confirmed).
  The Documents page shows "+N" on each tab, a New label per item and "Show only new".
- **Folder view in the app** (`/api/library`, `components/FolderView.tsx`): the Documents
  folder browsed with breadcrumbs; PDFs and text open in a tab, everything downloads. Paths
  are checked to stay inside the folder.
- **AI-readable text**: `onboard.extract_text` now tidies (one bullet style, joined
  hyphenation, no page numbers) and keeps Word headings (#), list items (-) and tables
  (a | b). Applies to new uploads; older extracted text is left as it was.
- **Who builds the facts**: `writer.build.choose_host` uses the writer chosen in set-up when
  its CLI is installed, else the other one, else the local model (`local_result`: one
  document at a time, facts kept only when their quoted words are in the document).
- **Strategy** (`writer/strategy.py`, prompt `career_strategy`, page /strategy): roles and
  industries with fit, reasons and the facts behind them, countries, what to lead with, what
  to avoid, next steps. One strong-model call on request; marked stale when the knowledge
  base is confirmed again.
