# Job Acquisition Skill — Build Plan v1

> This is the summary. The full detail is in [docs/EXECUTION-PLAN.md](docs/EXECUTION-PLAN.md): schemas, commands, prompts, validators, adapters, tests, task-by-task schedule and acceptance criteria.

Drafted 2026-12-09. Status: **awaiting approval**.

## 0. Agreed constraints

1. **Runs inside Claude Code or Codex. No other AI or API services.**
   - The host agent is the only model.
   - Scripts are plain Python and make no AI calls.
2. **One skill, two hosts.**
   - The same `SKILL.md` and scripts work in both.
   - An installer links the skill into `~/.claude/skills/` and `~/.codex/skills/`.
   - An `AGENTS.md` fallback covers Codex builds without skill support.
3. **Works for any candidate.**
   - Each candidate has their own data folder.
   - The candidate confirms their facts once, at intake, never per application.
4. **Fully automated through submission.**
   - A single application is set aside only for a CAPTCHA, MFA, or a question with no truthful answer.
   - The batch never stops.
5. **No fabrication.**
   - Gaps are filled only by inference from the candidate's own materials.
   - Every claim traces to an evidence ID.
6. **House writing style** (best practice, not the candidate's own style), natural and specific.
7. **Market rules are locked** in `standards/market-standards.yaml` v1.0.
8. **Recruiter's first look.** The CV must win the 6-second scan while staying ATS-safe.

## 0.1 Target countries and market profiles

There are 9 target countries. They become 13 market profiles, because some countries need regional or language variants. Each profile is a block in `standards/market-standards.yaml`.

| # | Country | Market profile(s) | Paper | Document language |
|---|---|---|---|---|
| 1 | Canada | `canada_en` (English Canada), `quebec` (French; English-language Quebec ads use `canada_en`) | Letter | en-CA / fr-CA |
| 2 | United Kingdom | `uk` | A4 | en-GB |
| 3 | Scotland | `scotland` (same as UK; public-sector application forms go to the form workflow) | A4 | en-GB |
| 4 | Ireland | `ireland` | A4 | en-IE |
| 5 | Finland | `finland`, `finland_sv` (Swedish-language ads) | A4 | fi-FI / sv-FI / en |
| 6 | Netherlands | `netherlands` | A4 | nl-NL / en |
| 7 | Switzerland | `switzerland_de`, `switzerland_fr`, `switzerland_it` | A4 | de-CH / fr-CH / it-CH / en |
| 8 | Italy | `italy` | A4 | it-IT / en |
| 9 | France | `france` | A4 | fr-FR / en |

Local-language documents switch on only where the candidate is at B2 or above in that language. Otherwise the market uses its English variant: the same structure, personal-data rules and formality, with English wording.

## 0.2 Template inventory

The templates are built as one rendering engine with fixed layouts, combined with each market's settings and language file. That avoids 13 hand-made copies that drift apart.

### CV layouts (5), each in A4 and Letter

| Layout | Used by | What's distinctive |
|---|---|---|
| `cv-standard` | uk, scotland, ireland, canada_en | Target-title line, Selected Achievements (3), Harvard-style bullets, skills line, no personal data |
| `cv-understated` | netherlands, finland, finland_sv, italy | Key Results (2), understated bullets, CEFR languages. Italy adds the privacy-clause block, place and date, and typed name. |
| `cv-swiss` | switzerland_de / _fr / _it | Personal-data block (date of birth, nationality, work permit), optional photo slot, gap-free timeline, task-style bullets, no "ß", unsigned |
| `cv-quebec` | quebec | Mixed format: career objective (1–2 sentences), skills summary, at most 5 duty lines per role, last 10 years |
| `cv-france` | france | Target job title as the headline, short introduction (*accroche*), one paragraph per role, specific interests |

### Cover letter layouts (5), each in A4 and Letter

| Layout | Used by | Header and closing |
|---|---|---|
| `letter-anglo` | uk, scotland, ireland, canada_en | Sender, date, recipient, role/reference. Named → "Yours sincerely" / "Sincerely"; unknown → "Yours faithfully" (UK/IE). |
| `letter-french` | quebec, france, switzerland_fr | Sender left, recipient right, place and date, *Objet*, "Madame, Monsieur,", full formal closing; Quebec adds an enclosure note. |
| `letter-nordic-dutch` | netherlands, finland, finland_sv | Sender, recipient, place and date, subject line (*Betreft* / *Hakemus*); simple modern closing; Finland has no bullet lists. |
| `letter-swiss-de` | switzerland_de (and the base for switzerland_it) | Place and date with the month spelled out, bold subject line, "Freundliche Grüsse" / "Distinti saluti". |
| `letter-italian` | italy | Date, sender, "Spettabile {company}", address, "c.a. {name}", *Oggetto*, formal *Lei*, "Distinti saluti". |

### Language files (12)

en-GB, en-IE, en-CA, fr-CA, fr-FR, fr-CH, de-CH, it-CH, it-IT, nl-NL, fi-FI and sv-FI. Each holds:
- section headings and the word for "Present"
- the date words used in letter headers
- the references line
- the salutation and closing formulas
- the relocation line

### Extra building blocks

| Block | Used by |
|---|---|
| Italian privacy clause | italy |
| Swiss dossier builder (diplomas and work certificates combined into one PDF) | switzerland_* |
| Photo slot, off by default; on for email dossiers or when the ad asks | switzerland_* |
| Certificate library selection, by relevance to the job | all |
| Scotland / UK public-sector supporting statement (form text, not a letter) | scotland, uk; built in Phase 3 |

**Phase 1 delivers all 5 CV layouts, all 5 letter layouts and all 12 language files.** They're checked against one benchmark job ad for each of the 13 market profiles.

## 1. Token design: compile once, fill many

Structure is never re-worked. Every decision that doesn't depend on the specific job is made once and stored.

### Tier A: once per candidate, at intake (the only expensive step, roughly 30–60k tokens, one time)

The agent turns the candidate's documents into a **compiled profile**:
- **Evidence bank:** every role, achievement, project, certification and initiative as a separate item. Each item gets an ID, skills, tags and the source document it came from.
- **Pre-written bullet variants per item**, in every style the candidate's markets need:
  - `harvard`: UK, IE, CA
  - `understated`: NL, FI, IT
  - `swiss_task`: CH
  - `quebec_duties`: Quebec
  - `france_paragraph`: France

  Each style is also written in every language the candidate is at B2 or above.
- **3–4 summary variants per positioning.**
- **Motivation angles:** the candidate's interests and initiatives linked to the kinds of companies and roles they'd fit.
- **Skills vocabulary**, with synonyms for keyword matching.

### Tier B: once per candidate per market (0 tokens)

Code renders a base CV for each enabled market from the compiled profile.

### Tier C: per job

**Code does this (0 tokens):**
1. **Resolve the market:** job country and city → market ID; the ad's language → locale variant.
2. **Load the template and rules** for that market.
3. **Rank the candidate's evidence against the job** by keyword and synonym overlap. This is deterministic, not AI.
4. **Select:** a summary variant, the top bullet variants, the skills order, the target-title line and relevant certificates.
5. **Render the CV.** No AI writing.
6. **Build the cover-letter brief:**
   - the 2–3 strongest matches, with their evidence IDs
   - one company fact with its source
   - one motivation angle
   - the market's paragraph slots, each with a word budget

**The agent does only this:**

| Task | Approx. tokens |
|---|---|
| Extract requirements from the job text (skipped when the ATS feed already provides structured data; done in batches of 5 jobs per turn) | ~1.5k in / 300 out per job |
| Write the letter's body paragraphs as JSON slots. Header, salutation, closing and sign-off are filled by code. | ~2.5k in / 450 out |
| Rewrite only a paragraph that fails validation (when needed) | ~800 / 150 |
| Answer a new screening question (usually 0–2 per application) | ~600 / 100 each |

**Target: at most 6k tokens per application.** A token ledger records actual use, and a test enforces the target.

### How the agent and scripts divide the work

The script runs the pipeline and the agent only answers small tasks:

```
loop:
  task = `ja next`          # script returns the next task that needs judgement, with a compact payload
  if none: break
  agent answers task        # strict JSON, minimal context, loads one prompt file
  `ja done <task> <json>`   # script validates, stores, continues the pipeline
```

- The agent never sees the full profile, the full job description or the market rules.
- Prompts are fixed files under `prompts/`. They're loaded only when their task type comes up, and they stay identical every time, which keeps them cacheable.
- Matching against previously answered questions uses fuzzy text matching plus a synonym table (rapidfuzz). It runs on the computer and costs no tokens.

## 2. CV design for the 6-second scan (ATS-safe)

**Top third of page 1, where the recruiter's eye lands:**
1. **Name** in 18 pt, then a **target-title line** aligned to the job title. It's taken only from the candidate's approved positionings.
2. **One contact line:** city · relocation line · phone · email · LinkedIn.
3. **Summary,** 2–3 lines: years of experience, field, and the 1–2 strongest numbers relevant to this job.
4. **"Selected Achievements":** 3 bullets with the number up front.
   - UK, IE, CA: full achievement style.
   - NL, FI, CH, IT: a 2-bullet understated "Key Results".
   - France: folded into the short introduction (*accroche*).
   - Quebec: replaced by the skills summary of the mixed CV.
5. **Core skills line:** 8–12 skills that match the job, separated by `|`.

**Body:**
- **Role header:** **Title**, Company, City, with dates on the same line, right-aligned using a tab stop. No tables.
- **Bold** for role titles and one key number per bullet at most. Headings may use one dark accent colour; everything else is black.
- **Bullets** at most 2 lines each. Consistent spacing and generous white space.

**Validators:**
- **First-look check:** the top third must contain the target title, at least 2 numbers and at least 5 of the job's keywords.
- **Parsing check:** text extracted from the PDF must keep role, company and dates together in reading order. This is how the tab-stop dates are verified.

## 3. Folder structure

```
job-acquisition-skill/                  repo (to move out of the old shared workspace)
  skill/                                linked into both hosts
    SKILL.md                            short: purpose, entry points, run loop, rules, done criteria
    standards/                          market-standards.yaml, research-decisions.md
    references/
      writing-style.md                  house style, banned phrases, rhythm rules, tone per market
      letter-rubric.md
      intake.md                         how to compile a candidate
      ats-adapters.md
    prompts/                            compile_profile.md, extract_job.md, letter.md, screening_answer.md
    templates/                          cv.html.j2 + cv.css (A4 / Letter), letter.html.j2, docx builders
    scripts/ja/                         Python package + CLI `ja`
  install.sh                            venv, deps, Playwright Chromium, links into ~/.claude/skills + ~/.codex/skills
  AGENTS.md                             Codex fallback
  tests/                                unit tests + benchmark job ads (13 market profiles)

~/job-apply-data/                       never inside the skill
  candidates/<id>/
    sources/                            original CV, letters, certificates, photo
    profile.db                          SQLite: compiled profile, jobs, applications, answers, ledger
    policy.yaml                         markets, caps, toggles, standing answers to sensitive questions
    applications/<app-id>/              exact files submitted, screenshots, confirmation
  shared/portal-recipes.db              saved form mappings per ATS and employer (no personal data)
```

**Rendering:** one document model (JSON), which is turned into HTML and printed to PDF with Playwright's Chromium, and also built into DOCX with python-docx. Both files come from the same source, so they always match.

**Dependencies** (in a virtual environment inside the skill): python-docx, jinja2, pyyaml, playwright, pypdf, rapidfuzz.

## 4. Data model (SQLite, one database per candidate)

| Table | Holds |
|---|---|
| `evidence` | roles, achievements, projects, certificates, initiatives (ID, type, dates, metrics, skills, source) |
| `bullet_variants` | evidence_id × style × language → text |
| `summaries`, `positionings`, `motivation_angles` | compiled once at intake |
| `jobs` | normalised vacancy, content hash, market, language, ATS, status |
| `job_extractions` | requirements JSON, keyed by content hash |
| `companies` | cached facts with source URL and expiry date |
| `applications` | state machine, documents, idempotency key, confirmation evidence |
| `events` | timeline per application |
| `answers` | answers to previous screening questions, with normalised question key |
| `tasks` | queue of tasks for the agent |
| `token_ledger` | estimated tokens per task, application and day |

## 5. Pipeline for each application

```
discover → dedupe → resolve market → hard filters (country, language, sponsorship, seniority)
→ rank → prepare (code) → letter task (agent) → validate → render → apply (adapter)
→ confirm (page, reference or email) → track
```

**Application states:**
- Main path: Discovered → Qualified → Documents Ready → Applying → Submitted → Acknowledged → Interview → Offer.
- Side states: Parked (CAPTCHA, MFA, no truthful answer), Skipped, Expired, Rejected.

## 6. Phases

### Phase 1: Documents engine (no browser)
**Builds:**
- Candidate intake and compiled profile, plus the confirmation step at intake.
- Market resolver and renderer: A4 and Letter, PDF and DOCX, the 6-second layout.
- All validators and the cover-letter task loop.
- Token ledger, installer for both hosts, and a test candidate.

**Done when:**
- 13 benchmark job ads (one per market profile) produce a CV and letter that pass every validator.
- Job-time use is at most 6k tokens per application.
- It runs in both Claude Code and Codex.

### Phase 2: Job discovery and ranking
**Builds:**
- **Public job-board feeds:** Greenhouse, Lever, Ashby, SmartRecruiters, Recruitee, Teamtailor, Personio and Workable.
- **Saved career pages** for Workday and other employers.
- **Sponsorship evidence:**
  - UK register of licensed sponsors
  - Netherlands IND recognised sponsors
  - wording in the ad itself for markets with no public register
- **Dedupe, ranking and a daily cap.**

**Done when:** a daily run finds new jobs without reprocessing old ones, and every rejection has a recorded reason.

### Phase 3: Application automation
**Builds:**
- **Browser setup:** a persistent Playwright profile, and recognition of which ATS a page uses.
- **Adapters:** Greenhouse, Lever and Ashby first, then a generic adapter that reads form labels in 7 languages.
- **Answers:** the 4-level screening-question answering.
- **Uploads:** the upload router and certificate selection.
- **Reliability:**
  - checkpoints and resume
  - saved navigation patterns per employer
  - confirmation capture
  - parking an application without stopping the batch

**Done when:** real applications are submitted end to end on Greenhouse, Lever and Ashby, with confirmation evidence saved and no duplicates.

### Phase 4: Email, tracking and digest
**Builds:**
- **Reading confirmation emails** to confirm submissions.
- **Following portal verification links.**
- **Classifying replies:** rejection, interview, assessment.
- **Daily digest.**

**Open question:** which Gmail route to use. Claude has a Gmail connector. Codex would need Gmail access set up locally (Google's own API, not an AI service).

### Phase 5: Reporting and learning
**Builds:**
- **Local HTML report:** pipeline, results by market, tokens per interview.
- **Outcome tracking** by positioning, market and template.

## 7. Needed at build time (not now)

- **Test candidate:** CV, example CV and letters, certificates, and a photo (optional; Swiss email dossiers only). Needed at the start of Phase 1.
- **Python:** confirm Python 3.11+ on the machine, and that installing a local virtual environment and Playwright's Chromium is acceptable.
- **Codex version:** `codex --version`, to check skill support (otherwise the `AGENTS.md` fallback is used).
- **Repo location:** a dedicated folder or private git repo instead of the old shared workspace.
- **Gmail:** the route for Phase 4.

## 8. Known limits

- **Stops for one application:** CAPTCHAs, MFA, and questions with no truthful answer. The batch continues.
- **Not automated:** LinkedIn Easy Apply and Indeed, because their terms forbid it.
- **Submission control:** under Codex, submission follows the candidate's settings. When Claude drives a run, it submits when the user tells it to in that run's request.
- **Workday and other custom portals** are the least reliable and improve as saved navigation patterns build up.
- **Blocked defaults** from the research (see `research-decisions.md`) are revisited when evidence turns up.
