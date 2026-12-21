# Onboarding (once per candidate)

Two equivalent ways:
- **In Claude Code or Codex** (this file): ask the questions in chat and run the commands below yourself.
- **In a terminal:** `ja setup --candidate ID` asks the same questions one by one, is resumable,
  and skips finished steps.

Run this the first time the skill is used, or when `ja onboard status --candidate ID` reports `ready: false`. Pick a short candidate ID (lowercase, hyphens).

1. **Documents.** Ask the candidate for one folder containing their CVs, cover letters and certificates (PDF, DOCX, TXT or MD). Run `ja onboard ingest DIR --candidate ID`.
2. **Questions.** Ask everything in one message, then write the answers to a private temporary JSON file and run `ja onboard answers FILE --candidate ID`:

```json
{
  "name": "Full name as on the CV",
  "email": "address used for applications",
  "phone": "+44 ...",
  "city": "Current city",
  "languages": {"en": "C1", "fr": "A2"},
  "nationality": "optional; required for Switzerland",
  "linkedin": "linkedin.com/in/...",
  "needs_sponsorship": {"default": true, "IE": true},
  "willing_to_relocate": true,
  "accept_privacy_notices": true,
  "target_countries": ["GB", "IE", "CA", "NL"],
  "target_cities": ["London", "Dublin"],
  "role_families": ["project_delivery", "business_development_sales"],
  "salary_floor": {"GBP": 40000},
  "notice_period": "1 month",
  "earliest_start": "2027-02-01",
  "sensitive_answers": {"gender": "Prefer not to say", "ethnicity": "Prefer not to say", "disability": "Prefer not to say"},
  "schedule": {"daily_at": "07:00", "slots": ["08:00", "13:00", "18:00"], "max_per_day": 30, "per_slot": 10},
  "host": "auto",
  "discovery": {"seeds": "~/job-apply-data/seeds.json", "allow_unspecified": false}
}
```

Required: name, email, city, languages, target_countries, role_families.

These answers also drive the screening-question engine. `needs_sponsorship` answers visa and right-to-work questions per country (`default` applies elsewhere). `sensitive_answers` answers diversity questions; without one, the engine picks a "prefer not to say" option or parks the application. Those questions are never sent to a model. `accept_privacy_notices: true` lets Rolecraft tick an employer's privacy or data-processing checkbox when applying. Set it only if the candidate agrees. A salary question with no `salary_floor` for that currency parks the application rather than guessing. If the CV has few figures, ask for real ones (clients, projects, team size, proposals) and add them to a short text file in the documents folder before compiling. Never estimate a number for the candidate.

3. **Profile.** Run `ja onboard compile --candidate ID`. This makes one call on the top model tier, then validates every claim and number against the source files and stages the profile.
4. **Confirmation.** Give the candidate the returned review file. Apply their corrections by editing `onboarding/profile-draft.json` and running `ja candidate stage --candidate ID --profile ... --sources .../onboarding/sources`. Then run `ja candidate confirm --candidate ID --digest DIGEST`.
5. **Consent.** Show the consent text printed by `ja candidate policy --candidate ID --submission auto`. If the candidate agrees, rerun with `--consent`. Never record consent for someone else.
6. **Schedule.** Run `ja schedule install --candidate ID`. The machine must be awake at the scheduled times; missed runs catch up at the next time.

Confirm `ja onboard status --candidate ID` shows `ready: true`. From then on, `ja run` does everything that is due: daily discovery and extraction, then letters and submissions slot by slot. Use `ja pause` / `ja resume` to stop and restart, and `ja usage` to see model calls by tier.
