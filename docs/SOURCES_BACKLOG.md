# Sources and search backlog

Triage of the December 2026 research brief ("International Visa-Sponsored Job Opportunity
Search") against what Visaly already does. Status: **done**, **next**, **later**, **no**.

## Already in place (the brief confirms the design)

- Sponsor-first search: UK and NL sponsor registers, Irish permits by company, Canada positive
  LMIA, Atlantic Immigration Program employers, NB Critical Worker Pilot, imported FI/NB/PEI lists.
- Employer ATS feeds: Greenhouse, Lever, Ashby, SmartRecruiters, Recruitee, Workable, Workday.
- Vacancy-first search: Arbeitnow, JobTech (SE), Adzuna (key), careers-page JSON-LD reader.
- Evidence tiers 1–5; only an explicit restriction excludes; missing wording is never a refusal.
- Country rules (`standards/routes.json`): salary floors and ineligible levels flag, not drop.
- Human review before submission (review mode).

## Done from this brief (2026-12-11)

- **Exclusion phrases**: "must have the right to work…", "existing … work authorization
  required", "only candidates based/residing in…" now count as explicit restrictions.
- **Support phrases**: "visa/work permit/immigration support available", "international
  applicants welcome", "open to overseas candidates" now count as an explicit offer.
- "Relocation assistance" alone is deliberately **not** a sponsorship signal.

## Next (high value, fits the current engine)

1. **Make it in Germany job listings**: every listing is from an employer that accepts
   applications from abroad. That's a strong signal for Germany with no "sponsorship" wording needed.
2. **Canada Job Bank, "foreign candidates" and TFW vacancies**: keep the *Approved LMIA* /
   *LMIA requested* status as evidence (approved ranks above requested; neither guarantees
   overseas hiring).
3. **EURES**: one feed for EU public employment services (DE, NL, FI, FR, IE, IT, ES).
4. **Work in Finland open jobs**: international-talent listings.
5. **Seed the employer watchlist** with the brief's researched employers (Kota, n8n, Ramp,
   Anthropic, Datadog, Trulioo, ClickUp, Rippling, Tines, MaintainX, LaunchDarkly, Mistral, Dust,
   Photoroom, Bending Spoons, The Exploration Company, Capgemini, Bittium, KONE, Nokia, Wärtsilä,
   …): resolve each to its ATS board so it becomes a direct source.
6. **Hard eligibility checks** before scoring: local driving licence, regulated licence,
   language level above the candidate's confirmed level, in-country residence. Flag for review;
   never claim legal eligibility from a title.
7. **Evidence record per vacancy**: quote, URL, source type, checked-at date (partly there
   via register sources; extend to ad-level quotes).
8. **Multilingual phrase rules**: DE (Visum, Arbeitserlaubnis, internationale Bewerber),
   NL (kennismigrant, erkend referent, werkvergunning), FR (recrutement international, permis
   de travail), IT (Carta Blu UE, nulla osta), ES (permiso de trabajo).

## Later

- Similar-employer discovery (from a good vacancy → competitors → their boards). Needs a
  company-similarity source; consider after the watchlist grows.
- International-hiring signals (funding, new offices) as "investigate next" hints.
- Australia (482/494/186, DAMA) and New Zealand (accredited employer list + job check):
  Tier 2 markets, not in the candidate's target list yet.
- Teamtailor / Personio public feeds (forms already handled; discovery not yet).
- Query generator for a web-search provider (boolean templates per country and family).
- Source-quality metrics (precision, freshness, duplicate rate, conversion by source).
- Separate lane for operational roles (hospitality, logistics, farm), never mixed into the
  professional ranking.

## No (or not as described)

- LinkedIn, Indeed, SEEK and similar: terms forbid automated collection. Use them by hand, or
  paste a job link into Visaly.
- ApplyWave, SponsorPilot, HiringCafe labels as verification: at most leads; the
  original employer page and official registers remain the evidence.
- Supabase/Next.js rebuild: Visaly stays local (FastAPI + SQLite + PWA) so the local model
  and the candidate's data stay on this machine.
- 0–100 opportunity score shown as a single number: keep tiers plus the reasons, so a
  hard failure can never hide behind a high score.
