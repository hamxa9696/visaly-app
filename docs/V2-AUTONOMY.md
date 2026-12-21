# Rolecraft v2: autonomous design

Drafted 2026-12-09. This design extends `EXECUTION-PLAN.md`. Where the two conflict, this document wins.

## 0. Decisions this design locks

1. **No per-application approval.** The candidate consents once at onboarding (`policy.json`, submission mode `auto`). Every automated check still runs before each click. *Built in this branch.*
2. **Candidate-agnostic, minimal input.** The skill needs CV files plus about 12 onboarding answers, nothing else.
3. **Crystallised templates.** Structure and wording are compiled once per candidate. Each job is filled by code. The model writes only the letter body and answers to new screening questions.
4. **Unattended runs.**
   - Discovery and preparation run once every 24 hours.
   - Submissions go out in slots spaced 5 hours apart, matching the hosts' usage windows.
5. **Automatic model routing.** The cheapest model that passes validation is used. The model is escalated only when validation fails.
6. **No external AI or API services.** All model work goes through the host CLI already signed in (Claude Code or Codex), using the subscription.

---

## 1. Onboarding (`/rolecraft onboard`, once per candidate)

The agent runs it as a short conversation backed by `ja onboard` commands. Output is a confirmed profile, `policy.json` and a schedule.

| Step | Input from candidate | Done by |
|---|---|---|
| 1. Materials | Drop CVs, cover letters, certificates (PDF/DOCX) or a LinkedIn export into one folder | `ja onboard ingest DIR`: hashes and extracts text (0 tokens) |
| 2. Questions (about 12, all at once) | Languages with CEFR levels · nationality · current city · target countries and cities · target role families · salary floor · notice period and earliest start · standing answers to sensitive questions (default "prefer not to say") · photo (optional; Swiss email dossiers only) · daily cap and slot times · email address for confirmations | `ja onboard answers FILE`, validated against `policy.schema.json` |
| 3. Profile compile | — | Top-tier model, once (about 30–60k tokens). It extracts evidence items, writes bullet variants for every style and language the enabled markets need, summaries per positioning, motivation angles, and an answer bank seeded from the profile. |
| 4. One confirmation | Candidate reviews one sheet (evidence with source quotes, inferred items marked, positionings) | `ja candidate confirm --digest`. A correction produces a new digest. |
| 5. Consent and schedule | Candidate agrees to the auto-submit text | `ja candidate policy --submission auto --consent` then `ja schedule install` |

**Gap questions are asked only when needed.** If the CV has no figures, onboarding asks for real ones: clients, projects, team size, proposals. Values are never invented.

**Readiness gate:** onboarding is complete only when the candidate has:
- at least 1 approved positioning
- complete bullet variants for the enabled markets
- every required policy field
- consent recorded

---

## 2. Crystallisation: compile once, fill many

| Layer | Built | Cost per job |
|---|---|---|
| Market rules, layouts, locales | Shipped (locked v1.0) | 0 |
| Role playbooks | Shipped (v0.1) | 0 |
| Candidate evidence, bullet variants, summaries, angles | Onboarding | 0 |
| Base CV per enabled market | Rendered once after onboarding, then re-rendered only when the profile changes | 0 |
| Per-job CV | Code: rank evidence → pick variants and summary → reorder skills → render | 0 |
| Per-job letter | Model writes the body slots from a brief of about 2.3k tokens. Code adds header, salutation, closing and sign-off | about 3k |
| Requirement extraction | Skipped when the feed is structured. Otherwise batched 5 jobs per call on the small model | about 400 per job |
| Screening questions | Answer bank → profile rules → small model only for new questions | 0–600 |

**Target: at most 6k tokens per application.** The ledger enforces it, and an application that goes over is parked, not submitted.

---

## 3. Model routing (automatic)

### 3.1 Tiers

| Tier | Claude Code | Codex | Tasks |
|---|---|---|---|
| T0 | — (code) | — | Discovery, ranking, CV, validation, form filling from recipes, tracking |
| T1 small | `--model haiku` | profile `rolecraft-low` (`model_reasoning_effort = "low"`) | `extract_job` (batched), `classify_email`, `map_fields`, short factual screening answers |
| T2 standard | `--model sonnet` | profile `rolecraft-medium` | `write_letter`, competency answers |
| T3 top | `--model opus` | profile `rolecraft-high` | Onboarding compile; escalations |

The mapping lives in `skill/standards/routing.yaml`, so model names can change without touching code.

### 3.2 Escalation rule (code-enforced)

1. Run the task on its default tier.
2. If the result fails validation, retry once on the same tier, passing only the validator errors.
3. If it fails again, escalate one tier and retry once.
4. If it still fails, park the application with `TASK_FAILED:<type>`. The batch continues.

The ledger records the tier used for every task, so the report shows the share of tasks completed on T1 or T2.

### 3.3 How the runner calls the host

The scheduled runner (`ja run`) is plain Python. It calls the host headlessly for each task batch:

- **Claude Code:**
  ```
  claude -p "/rolecraft task <task_id>" --model <tier> --output-format json \
      --json-schema <result schema> --permission-mode dontAsk --allowedTools "Bash(ja *)" "Read"
  ```
  - `dontAsk` mode plus a narrow allowlist means anything outside `ja` is denied, never auto-approved.
  - `--json-schema` returns structured output, so no prose costs tokens.
- **Codex:**
  ```
  codex exec --profile rolecraft-<tier> --sandbox workspace-write -o <result file> "<task prompt>"
  ```
  - Approval policy is `never` in the profile.
  - `ja doctor` checks `codex exec --help` for the installed version's flag names, which have changed between releases.
- **Host selection:** `policy.json → host: claude|codex|auto`. `auto` prefers whichever host is installed and signed in, and falls back to the other on a usage-limit error.

### 3.4 Skill locations

- **Claude Code:** `~/.claude/skills/rolecraft`.
- **Codex:** official discovery is `~/.agents/skills` (user scope) or `.agents/skills` (repo). The installer will link both `~/.agents/skills/rolecraft` and the existing `~/.codex/skills/rolecraft`.
- `AGENTS.md` stays as a fallback.

---

## 4. Schedule and submission slots

### 4.1 Platform facts this is designed around

- **Claude Pro/Max:** a 5-hour session limit plus a weekly limit, shared between Claude and Claude Code (support.claude.com).
- **Codex on ChatGPT plans:** a 5-hour limit plus a weekly limit. Allowance is needed in both (OpenAI help).
- **Exact quotas are plan-dependent and not published as fixed token numbers.** So the runner **measures instead of assuming**: the ledger records estimated tokens per task, and a usage-limit failure ends the current slot.

### 4.2 Daily cycle (local scheduler; the machine must be on)

| Time (default, editable) | Job | Tiers used |
|---|---|---|
| 07:00 | **Daily R&D:** discover (feeds), dedupe, sponsorship, hard filters, batched extraction, rank, build today's queue | T0, T1 |
| 08:00 | **Slot 1:** prepare and submit up to `per_slot` applications | T0, T2 (letters) |
| 13:00 | **Slot 2** | same |
| 18:00 | **Slot 3** | same |
| 21:00 | Mail sync and daily digest | T0, T1 |

`ja schedule install` writes a launchd agent on macOS, or a systemd user timer or cron entry on Linux. Missed runs (laptop asleep) run on wake. `ja schedule status` and `ja pause` / `ja resume` control it.

### 4.3 The 100-jobs question

There is no fixed cap from Rolecraft itself. The real limits are:
1. **The host's 5-hour and weekly allowance.** Handled by slots and measurement.
2. **Employer etiquette:** at most 2 applications per company per 30 days, and at least 2 minutes between submissions to the same ATS host.
3. **Quality:** only jobs scoring at or above `min_score` enter the queue.

Example with defaults:

| Setting | Default | 100 qualified jobs |
|---|---|---|
| `max_per_day` | 30 | Day 1: 30 · Day 2: 30 · Day 3: 30 · Day 4: 10 |
| `slots_per_day` | 3 (5 hours apart) | 10 per slot |
| Order | Closing date soonest first, then score | — |
| Estimated job-time tokens | about 6k per application | about 60k per slot, about 180k per day, mostly on T2 |

**Adaptive slot sizing.** After each slot the runner compares tokens used with the slot budget (`budget.tokens_per_slot`). If a usage-limit error occurred, it halves `per_slot` for the next slot. After three clean slots it restores the setting.

Unsubmitted jobs stay queued. Jobs past their closing date expire automatically.

---

## 5. Presentation quality (recruiter first look)

ATS rules stay as they are: single column, no tables, text boxes or images, contact details in the body. Within those limits:
- **Typographic scale:** fixed per layout (name 18, title 11.5, headings 12, body 11, contact 9.5). Body text may shrink to 10 pt minimum when fitting.
- **Heading accent:** one dark colour (`#1F3864`) or black, set by `policy.documents.accent` (default `#1F3864`, as built).
- **Vertical rhythm:** consistent spacing before and after blocks, bullets of at most 2 lines, no orphaned role headers (`break-after: avoid`).
- **New checks:**
  - `CV_VISUAL`: no bullet wraps to a single orphan word; no role header at the bottom of a page; the last page is at least 15% filled.
  - A page-fitting loop trims items in a fixed order instead of failing.
- **Benchmark review:** the 13 benchmark documents are rendered to PNG and reviewed once, by the user, for the house style.

---

## 6. Robustness

- **Idempotency:** one application per canonical apply URL (built). Uncertain submissions are reconciled, never resent (built).
- **Checkpoints:** saved per form step, so a resumed run continues where it stopped.
- **Parking:** CAPTCHA, MFA, sign-in walls, fees, assessments and unanswerable questions park that one application. The batch continues.
- **Kill switch:** `ja pause` is checked before every network call and every click.
- **Health digest:** failing sources, adapter failures, the parked list and the token ledger.
- **Third-party candidates:** auto mode requires their own recorded consent (built). `ja candidate delete --purge` removes everything.

---

## 7. Build order

| # | Work | Status |
|---|---|---|
| 1 | Auto-submit policy | ✅ built |
| 2 | `routing.yaml` + host runner (`claude -p` / `codex exec`), escalation, `agent_calls` ledger | ✅ built (`hosts.py`) |
| 3 | `ja run` orchestrator: daily R&D + slots, quota, adaptive sizing, pause | ✅ built (`run.py`) |
| 4 | `ja schedule install/status/remove` (launchd on macOS, cron elsewhere), `ja pause/resume` | ✅ built (`schedule.py`) |
| 5 | Onboarding: ingest, answers, `compile_profile` on the top tier, readiness | ✅ built (`onboard.py`) |
| 6 | Automatic `extract_job` batching on the small tier | ✅ built (in `run.py`) |
| 7 | Screening engine: answer bank, profile rules, sensitive-question parking, batched model answers | ✅ built (`screening.py`) |
| 8 | Page-fitting loop, visual checks (stranded headings, last-page fill), orphan control, killable PDF worker | ✅ built (`fit.py`, `pdfworker.py`) |
| 9 | Sponsor register sync (UK Home Office CSV, NL IND register), weekly refresh, legal-form-insensitive matching, C→B upgrade | ✅ built (`sponsors.py`, `ja registers`) |
| 10 | Generic multi-step form walker (Workday, SmartRecruiters, Personio, Teamtailor, Recruitee, Workable, BambooHR, employer forms), radio groups, custom dropdowns, uploads, learned per-host recipes, saved sign-in sessions | ✅ built (`forms.py`, `portals.json`, `ja portal login|recipes`) |
| 11 | Read-only IMAP reply reading: UID cursor, employer matching, EN/DE/NL/FR rules, small-tier model only for unclear replies, forward-only outcomes | ✅ built (`mail.py`, `ja mail setup|check|status`) |
| 12 | Daily digest (HTML + Markdown, Mac notification), "Needs you" actions, `ja answer`, `ja retry` | ✅ built (`digest.py`) |

**First usable autonomous run:** items 2–6 (about 9 days). That covers Greenhouse, Lever and Ashby end to end. Items 7–12 widen coverage.

## 8. Known limits

- CAPTCHAs, MFA and SMS codes always park the application.
- LinkedIn Easy Apply and Indeed are excluded (terms forbid automation).
- The machine must be awake for local slots. Cloud scheduling isn't used, because candidate data stays local.
- How each host CLI reports a usage-limit hit in headless mode isn't documented. The runner treats a non-zero exit whose output mentions a usage or rate limit as end-of-slot, and logs the raw message for tuning.
