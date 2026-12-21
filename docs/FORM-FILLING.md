# Filling any job application form

Visaly fills job application forms only. Employers use a few dozen hiring platforms and
thousands of their own career sites, so form filling is built in three layers that do not
depend on which site a form is on, plus the AI working ahead so a form fills at once.

## Layer 1: what the form asks (question kinds)

Whatever the wording or language, a job form asks one of about forty kinds of question:
identity (names, email, phone, address), links, the right to work and sponsorship, terms
(salary, notice, start date, relocation, travel), background (years, degree, school,
employers, skills asked as yes/no, languages, licences), motivation (why us, cover letter
text, a time when…), legal (record, previous employment here, conflicts), diversity questions
(always "prefer not to say" unless the candidate chose otherwise), consent and declarations,
documents, and how the candidate heard of the job.

- The kinds live in `src/ja/screening.py` (identity, visa, salary, notice) and
  `skill/standards/question-types.yaml` (the rest); `common-questions.yaml` holds wordings
  answered for every new candidate from their documents.
- A wording seen once is kept with its answer (the answer bank), so it is never asked again.
- **A field's name** is read in the order screen readers use (WAI-ARIA accname): its label,
  `aria-labelledby`, `aria-label`, the `title` a pointer shows, then its placeholder; with
  none, the words in its own box (a table row, "City <input>"), which make it a real question
  even when the box carries only a coded name.
- **When the label says nothing** ("Field 3", a code), the field's own markup decides, as
  browsers' autofill does (`src/ja/fieldkind.py`): its `autocomplete` token (`given-name`,
  `email`, `tel`) or its coded name in several languages (`fname`, `vorname`, `achternaam`).
  Only for identity facts, and never over a label a rule can read ("Emergency contact number"
  is not the candidate's phone because the box is a phone box). The approach follows Chromium's
  and Firefox's autofill heuristics; the patterns are Visaly's own.

- **Questions asked in the negative** ("Are you NOT authorised to work…", "Do you not require
  sponsorship?", "Are you unable to…"): a rule answers the plain question and the yes/no
  choice is turned round; a written answer is parked for the candidate ("asked in the
  negative"). **Two questions in one** ("…the UK and do you require sponsorship?", or two
  question marks) are parked unless both parts get the same yes or no from the candidate's
  standing answers (`screening.guard`).
- **Details about someone else**: a name, email, phone or address box whose label names a
  referee, reference, emergency contact, next of kin or a manager to contact, or that sits under
  such a heading (the `section` the helper sends), never gets the candidate's own details or the
  AI's. It is parked ("about another person: only you can give their details"), left empty on
  the page and listed on the card as "Email (Referee)"; what the candidate types there is never
  kept as their own answer (`screening.another_person`, `aboutOther` in `fill.js`).
- **Who wrote each answer**: the resolver's report has a `sources` map per label (`bank`: the
  candidate's own saved answer, `rules`, `model`: the AI, also when the AI's answer was kept in
  the bank). `handoff.more()` returns it with the answers, and keeps it with the application's
  answers, so a form opened later knows which prepared answers the AI wrote (`ai` in its data).

## Layer 2: how the answer is put in (control types)

Forms are built from about fifteen kinds of control, made with a few dozen interface kits
(native HTML, React Select, MUI, Ant Design, Headless UI, Select2, Chosen, Workday's own…):
text and long text, native select, searchable drop-down (type, then pick), search-as-you-type
from the employer's server (city, school), radio buttons and checkboxes (also yes/no shown as
two buttons), dates (native, three selects, calendar pop-up), phone with a country code, file
upload (hidden input behind a button, drop area), rich text, "add another" employer or school,
consent ticks, typed signature, and multi-page forms.

- One driver per control type in `src/ja/web/fill.js`, found by how the control behaves (its
  role, its option list, a file input), never by which site it is on.
- **Typed as a person's keys are:** a text box gets its value through the browser's own
  editing (`execCommand('insertText')`, which sends the input event with the inserted text, as
  testing-library's `user-event` does), then is read back; only when that does not hold is the
  value set the way React reads it. Masks that build the value from each insertion take it.
- **Every field is read back after filling**: its visible value and any error beside it.
  Nothing is reported as done until the page shows it (the Greenhouse upload that showed
  "CV attached" while the page said "Cannot read properties of undefined" is the case this
  stops).
- **Choices are matched without the AI first** (`bestOption` in `fill.js` for radio groups,
  tick-box groups, native selects and lists that open; `option_match` in `forms.py` for the
  automatic walker, which then writes the form's own words). In order: the same words; a
  synonym (yes and "Yes, I do"; UK, United Kingdom, Great Britain, GB; US, USA, United States
  (of America); UAE, United Arab Emirates; "Prefer not to say", "Prefer not to answer",
  "Decline to self-identify", "I don't wish to answer", "Rather not say"); a choice that begins
  with the answer ("Yes" -> "Yes, I will require sponsorship") or that the answer begins with;
  most words in common. A one-word answer other than yes or no is never found inside a longer
  choice ("Male" never becomes "Female"), a choice that says the opposite ("No" and
  "Yes, ..."; "not") is never taken, prompts ("Select...", "-- No answer --") are skipped, and
  a tie goes to the AI, which also gets any answer that matched nothing.
- A list that opens is read until the wanted choice is there (no waiting for the whole list
  to settle); suggestion boxes are looked at every 75 ms and the pick checked in 50 ms steps
  (up to 400 ms); the check for a page that wiped what was written comes 350 ms after a
  step (200 ms for a later question).
- Files go in at once, except where the page prepares its uploads first: on a Greenhouse host,
  or a page that has asked Greenhouse for upload places (`presigned_fields`), the file waits
  until 900 ms after the last of those answers (looked at every 200 ms, at most 15 s).
- **The final check** (end of each step, before the card): every text box, list and date Visaly
  wrote is read again and compared with what it meant to write (letters and digits, a phone's
  last nine digits, the same date, the same number). A value the page wiped or changed is
  written once more; one the page still changes is listed for the candidate ("the page changed
  Visaly's answer") and not counted as filled. Required boxes still empty, and boxes with an
  answer that show the page's own error beside them, are listed too, so the card never says
  "The form is filled in" over them. A box the candidate typed in themselves is left alone.
- **Honeypots** (boxes a person cannot see or reach, set to catch programs) are never filled
  and never listed: a text, email, phone, URL, number or long-text box that is off the screen,
  faded out (opacity 0, `visibility:hidden`), smaller than 2 pixels, or inside a small
  `aria-hidden` box, when nothing visible stands for it (its label, the web component it lives
  in, a control that names it, or a control beside it in its own small box); and any box whose
  name or label says to leave it empty ("honeypot", "do not fill"). Hidden uploads, tick boxes,
  radio buttons and native boxes behind a styled list are never taken for one.
- **Answers the AI wrote** get a thin dashed blue outline and a note on hover, and are listed on
  the card under "Written by the AI: check these before you submit" (a click goes there). The
  candidate's own saved answers and the rules' answers are never marked.
- A control no driver recognises goes to the AI once, with that control's markup and what it
  looks like; the steps that worked are kept by the control's shape (its kit), so the next
  employer using the same kit is filled without the AI.

## Opening the form, and cookie banners

- **The posting's Apply** is found by a control's accessible name (`aria-labelledby`,
  `aria-label`, its words, its value, its `title`). "Apply manually" (where a page offers to
  read the CV instead) comes first; then the start labels known for the posting or its
  platform and labels learned for the site; then other wordings ("Apply for the Data Analyst
  role", "Apply for this job", "Start application", "Begin application",
  "Continue application", "Apply online",
  "Apply here", and the languages of `form-types.yaml`). Each is scored: links to `/apply` or
  a known ATS and buttons in a dialog or the page's main part count up; footers, navigation
  and side panels count down, links to sign in, share, save or refer further down, and any
  button in a "Similar jobs" or "Recommended" list is never pressed. A button already pressed
  is pressed again only when no other is left. Visaly never presses Submit, Send or Next,
  never a CV-reading or LinkedIn/Indeed autofill, never a robot check or a sign-in.
- **Cookie banners** are declined by pattern ("Reject all", "Reject non-essential cookies",
  "Essential cookies only", "Only necessary", "Continue without accepting", "Nur notwendige",
  and the other languages), read by accessible name, also inside open shadow roots. A banner
  that shows only an accept has its own Manage/Customise/Preferences opened once, and the
  decline behind it pressed (or its "Save my choices", which keeps what is optional off). An
  accept-only banner is accepted after a second look 250 ms later, since it covers the form.
  An "I agree" that is not in a cookie banner is never pressed.

## Layer 3: platform recipes

The platforms most jobs use get a recipe on top of the two layers: how to open the form, where
uploads go, their known quirks. They live in `skill/standards/form-types.yaml` and the site
recipes in `src/ja/forms.py`. First ten: Greenhouse, Lever, Ashby, Workable, SmartRecruiters,
Recruitee, Teamtailor, Personio, BambooHR, Workday.

## The AI working ahead

A form should fill the moment it opens, not wait for the AI then.

- **Questions known before the form opens.** Greenhouse publishes every question of a job
  with its choices (`boards-api.greenhouse.io/v1/boards/{board}/jobs/{id}?questions=true`),
  Recruitee its extra questions (`/api/offers/{slug}`); others to check: Ashby, Workable,
  SmartRecruiters, Lever. For an employer's own site, the questions seen there before
  (`form_questions`) stand in.
- These are answered while the CV and letter are written, in one AI call for the batch, and
  saved with the application, so the form fills from them at once.
- At the form, anything still open goes in one call for the whole page (never one per
  question), and an open form goes before batch work (see `hosts.calling`).

## Learning from each form (`src/ja/formlearn.py`)

**The step-by-step record.** Every form Visaly's browser fills is a row of `form_runs`
(application, site, start, end, outcome: `filled`, `needs_cv`, `signin`, `robot`, `consent`,
`gate`, `blocked`, `unfilled`, then `sent` once the employer confirms). Each question of each
step is a row of `field_events`: its words, a key (a hash of its normalised words and kind),
its kind, the control kit (below) for a box the reader could not read, where the answer came
from (`bank`, `rule`, `standing`, `model`, `candidate`, `learned`, `none`), what happened
(`filled`, `kept`, `left`, `refused`, `changed`), a short reason code for a left box
(`no_answer`, `nomatch`, `unknown`, `unread`, `operator_failed`, `cv_not_attached`...) and the
attempts. No answer, password, code or sensitive answer is stored. fill.js adds the source and
outcome to what it already sends to `/seen`; the server works out bank/rule/standing from the
answer bank. `changed` is sent once when the candidate changes a box Visaly filled (a trusted
change event, not one of Visaly's own writes). `done` ends the run; a CV that did not go in
adds a `cv_not_attached` event.

**The operator.** When `unread()` outlines a required box the reader cannot read, and its
question has an answer (saved, or from the same `/answer` call every other question uses),
fill.js takes a snapshot of up to 40 nodes around it: the box's own field (walked up while no
other visible box is inside), with tag, role, type, aria attributes, a short own text, class
names, parent index, drawn or not, read-only or not. Never a value or a script. It goes to
`/api/filler/operate/{app}` → `handoff.operate()` → AI task `operate_control` (prompt
`skill/prompts/operate_control.md`, `standard` tier), run as a job like `choose`. The AI
answers with at most six steps of `click`, `type` (text must be the literal `ANSWER`),
`select_option` (an option that is `ANSWER` or a visible text inside that node), `toggle`,
`wait_for`, `verify_value`. `formlearn.validate_plan` refuses any other verb, an index outside
the snapshot, invented text, a read-only or hidden box to type in, and any press on a control
that sends, moves on, signs in, uploads or leaves (`NEVER_PRESS`, `forms.AVOID`, submit
buttons, links). For a sensitive question (right to work, sponsorship, legal, salary,
diversity, "are you a bot") the AI is not given the answer and may choose only with `ANSWER`.
Passwords, codes, robot checks and file boxes are never operated. fill.js runs the plan with a
check before each step (the node is there and drawn), presses only what `sends()` allows, and
reads the box back at the end; on any failure it stops and the box stays left for the
candidate.

**Recipes.** A plan that read back is kept by the control's kit, a hash of the snapshot's
structure (tags, roles, types, class-name families, nesting; never its words, worked out the
same way in fill.js `opKit` and `formlearn.kit_of`), in `browser/recipes.json` in the
candidate's folder, with success and failure counts, the last day it worked, the site and
provenance `ai`. A choice named by the answer is kept as `ANSWER`; a plan that only fits this
answer (a click on the answer's own pill) is not kept. The form's payload carries the recipes
that are not quarantined; fill.js tries the kit's recipe before asking the AI and reports each
run (`/api/filler/operated/{app}`). A recipe that fails twice in a row is quarantined and the
AI is asked again; its new plan replaces it once it works.

**The compiler: `ja forms learn`** writes `learned.json` in the candidate's folder, three kinds
of rule, each with scope, counts, last-verified date and provenance, quarantined when anything
counts against it:
- label aliases (global, from the answer bank only): labels the candidate answered themselves
  with the same value of 4 or more characters that is not a yes/no, sharing a word of 4 or more
  letters ("LinkedIn profile", "LinkedIn URL"). Used in `/answer` for a wording the bank does
  not have, for typed boxes or where the value is one of the choices; never sensitive ones.
- option synonyms (global): the AI's `choose_option` picks (logged in `browser/choices.json`,
  never for sensitive questions) count once when the application was sent and the candidate did
  not change that question, against when they changed it; promoted at 2 with none against.
  Used in `/choose` before the AI.
- site traits: `upload_wait` where at least two runs ended with the CV not attached; fill.js
  then waits 4 seconds before the first file goes in. Two more such runs after it was set
  quarantine it.

**`ja forms report [--days 7]`**: the reasons fields were left most, the fill rate
(filled and kept over filled, kept and left), AI calls of the form kinds per form (from
`agent_calls`, all calls of those kinds in the period, answers written ahead included), forms
on sites seen before with nothing left for the candidate, and recipes in use or quarantined.

## The test bench

Fixes so far were made form by form, after a form broke for the candidate. The bench stops
that: one small page per control type in each common kit, plus one saved real form per
platform, filled by `fill.js` running exactly as in Visaly's browser (a content script, in
its own world, which is where the Greenhouse upload failure showed). Each page reports which
fields held. It runs on Windows and Mac on every push.

The bench lives in `tests/bench/` (one page per kind of control) and `tests/test_bench.py`;
it runs on Windows and Mac in the GitHub checks. Pages so far: native controls; searchable
lists (one fed from the server as you type); choices drawn as buttons, divs and a list behind
a button; dates as three lists, a typed date in a set shape, a phone with its code apart;
hidden and drop-area uploads, a rich text editor, a consent tick and a typed signature;
labels found the accname way (aria-labelledby, title, table rows, text beside the box);
a keystroke mask and a box that puts back its own state.
First run: 27 of 33 controls held; after the fixes, 33 of 33; with labels and typing, 45 of 45.

## Order of work

1. The AI working ahead (Greenhouse and Recruitee first, then the others).
2. The test bench: control pages per kit, then a saved form per platform; a score per control.
3. Drivers rebuilt behind the bench, with read-back after every field; AI for unknown controls.
4. Platform recipes for the first ten platforms, each with its saved form on the bench.
5. A weekly report of the controls and question kinds that failed most on real forms
   (`form_issues`), so the next fix goes where it helps most.

In the candidate's browser Visaly never presses Next or Submit; it stops for sign-ins and robot checks, and never creates
an employer account for the candidate.
