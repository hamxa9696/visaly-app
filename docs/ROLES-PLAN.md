# Plan: Visaly for any kind of role

Status: plan, not started (2026-12-14). Branch to build on: `poc/windows-port`.

## Why

Visaly searches, scores, writes and answers forms for two kinds of roles only: project
delivery and business development/sales. A nurse, software engineer, accountant, welder or
chef can install it on a Mac or a Windows PC today, but Visaly filters their jobs out, finds
none of their skills in the ads and writes their letters as if they were in sales. Every
user should get the same quality their own profession gets from a specialist recruiter.

## What is built in today

| Where | What assumes the two kinds of roles |
|---|---|
| `skill/standards/role-playbooks.yaml` | The research per kind of role: titles in 7 languages, keywords, certifications per country, metric types, letter angles, mistakes. `roles.role_catalog` refuses any file without exactly these two. |
| `roles.resolve_family` | Matches a job title to one of the two by title lists. Used by the job filter (`discovery`, "Only my role families"), categories (`web/places.py`), fit (`web/fit.py`) and the writer. |
| `skill/standards/writer/skills.yaml` | The skills dictionary that reads an ad: sales and project words only. Fit needs three achievements matching skills found in the ad, so other professions never fit. |
| `writer/compose.py`, `tailor.py`, `kb.py`, `plan.py`, `bridges.py`, `writer/angles.yaml` | Stories are tagged `bd` or `project`; everything that is not project delivery is treated as sales. |
| `roles.sales_language_gate`, `web/fit.language_gap`, `models.py` | Local-language rule and "commercial evidence" for sales only. |
| `web/places.py` | Categories `sales`, `delivery`, `customer_success`, `coordination`; blue-collar jobs set aside. |
| `onboard.record_answers`, `setup.py`, `web/firstrun.py`, Setup page | Only these two can be chosen. |
| Job sources | Employer boards (Greenhouse, Lever, Ashby: mostly tech and business), Arbeitnow, JobTech, Adzuna, Job Bank. Hospitals, schools and trades hire elsewhere. |
| Visa checks | Sponsor registers and programmes are checked per employer, not per occupation. That is right for sales and project roles, which every route accepts. It is not right for many other jobs (see phase 4). |

## The idea

1. **The candidate's own targets drive everything.** At setup they pick the roles they
   want from a catalogue (any occupation, in their words, e.g. "Registered Nurse", "Backend
   Developer"). Their confirmed profile already holds the titles they can claim
   (`positionings`). The job filter, fit and categories use these, not two fixed lists.
2. **One open catalogue of occupations and skills: ESCO.** ESCO is the European Commission's
   free classification of about 3,000 occupations and 13,000 skills, with job titles in all
   EU languages and links to ISCO codes. It supplies: alternative titles per occupation (job
   matching in every market language), essential skills per occupation (the ad-reading
   dictionary for any profession) and the ISCO code (the bridge to each country's visa lists).
   It is downloaded once and bundled as a compact file; no network call at run time.
3. **Playbooks become a layer on top, not a gate.** A general playbook works for any
   occupation: the shared rules that already exist plus metric types and letter angles that
   suit any job. Researched playbooks (the two that exist now, then the most-wanted next ones)
   add titles, certifications and angles per country where they are sourced. No occupation
   is refused for lacking one.
4. **Occupation-aware visa checks.** Each market's work-permit route says which occupations
   qualify and at what salary. Visaly checks the job's occupation against that before it
   applies, so nobody wastes an application on a job that cannot be sponsored.
5. **Regulated professions are named, not guessed.** Nursing, medicine, teaching, law,
   engineering in some countries and many trades need a licence or registration in the
   destination country. Visaly asks whether the candidate has it (or has started it) and
   states it plainly in applications. It never claims a registration that is not in the
   documents.

## Phases

Each phase ships on its own, keeps the two current kinds of roles working exactly as now
(the existing benchmark and tests stay green), and is built for Mac and Windows together.

### 1. Open the gates (about 2 sessions)
- `roles.role_catalog` accepts any number of playbooks plus a general one; `resolve_family`
  returns the best match or `general`, never "none" for a title the candidate targets.
- A migration stores the candidate's target roles (title, ESCO code, playbook) in policy;
  the old `role_families` values map onto them, so the current candidate changes nothing.
- The job filter, `places.category_of` and `fit` use the candidate's targets plus their
  confirmed titles. Categories come from the targets ("Your roles") instead of four fixed ones.
- Writer: `bd`/`project` story tags become the candidate's own target keys; anything
  untagged works for every target. Sales-only rules run only for sales targets.
- Setup page and `ja setup`: "What roles do you want?" with a search box over the catalogue
  (phase 2 fills it; until then, free text plus the two existing choices).
- Done when: a synthetic nurse and a synthetic developer each get matched jobs, a fitting CV
  and a letter with no sales language; the two existing benchmarks are unchanged.

### 2. ESCO catalogue and skills (about 2 sessions)
- A script downloads the ESCO CSV export once (English plus the market languages: de, fr,
  nl, it, fi, sv) and writes `skill/standards/esco/` with occupations (code, preferred and
  alternative titles per language, ISCO code, essential skills) and skills (labels,
  alternative labels). Size target: under 15 MB, compressed if needed. The file lists ESCO's
  terms of use.
- `jd.requirements` reads an ad with the candidate's targets' ESCO skills plus
  `skills.yaml`. The existing dictionary stays first for the two current kinds of roles.
- The KB builder tags achievements with ESCO skills, so fit can count them for any
  profession.
- Title matching in every market language from ESCO's alternative titles.
- Done when: the ad reader finds at least 6 requirements in real ads for 10 sample
  occupations across 5 markets (a fixture set kept in `tests/fixtures/occupations/`).

### 3. Researched playbooks for the most-wanted occupations (about 1 session each)
- The same research method as `role-research.md` (sourced recruiter, government and
  professional-body pages, observed ads, tags S/J/D). Suggested order by visa demand in
  the 9 markets: software development, nursing and care, mechanical/electrical engineering,
  data and analytics, accounting and finance, hospitality and chefs, skilled trades
  (welding, electrical, construction), teaching.
- Each playbook: titles per language, keywords, certifications per country (e.g. NMC for UK
  nursing, BIG for Dutch health professions), metric types, letter angles, mistakes.
- Done when: each new playbook has a synthetic candidate in the offline benchmark and passes
  the same checks as the current two.

### 4. Visa eligibility by occupation (about 2 sessions, research included)
- Per market, a data file from official sources: UK Skilled Worker eligible SOC 2020 codes
  and going rates (and the closed care-worker route); Ireland's Critical Skills and
  Ineligible Occupations lists; Germany's EU Blue Card shortage occupations and salary
  thresholds; Netherlands highly skilled migrant salary criteria; Canada NOC/TEER; Finland,
  Switzerland, France, Italy work-permit rules. ISCO from ESCO links an occupation to these.
- `places.chance` and the shortlist drop jobs whose occupation or salary cannot be sponsored
  on the candidate's route, and say why in plain words ("Care worker roles can no longer
  sponsor new visas in the UK").
- Done when: a fixture set of job and route pairs from the official pages gives the right
  verdict; a dated note in each file says when it was last checked.

### 5. Regulated professions (about 1 session)
- ESCO and the EU regulated-professions database say which occupations need recognition in
  which country. Setup asks one question per regulated target: "Do you have, or have you
  applied for, [registration] in [country]?"
- The writer states the status exactly as given; screening answers questions about
  registration from the candidate's own answer, never by guess.

### 6. Job sources beyond tech and business (about 1 to 2 sessions)
- Public, official sources only, as today: NHS Jobs (UK health), Health Service Executive
  (Ireland), public-sector portals with open data, EURES where an open feed exists, more
  Adzuna categories. Check robots.txt and terms for each; no scraping of sites that refuse it.
- Blue-collar jobs are kept for candidates whose targets are trades instead of set aside.

### 7. Onboarding and screens (with phase 1, finished here)
- Setup: role search with suggestions from the candidate's documents (the profile build
  already reads them), the regulated-profession question, and the right sponsorship wording.
- Jobs page: filters by the candidate's own roles. Profile: their targets, editable.
- `ja setup` asks the same in the terminal.

## Decisions needed before starting

1. **First occupations** for phase 3: the order above, or the professions of the people you
   plan to give Visaly to first?
2. **Regulated professions in the first release** (phase 5), or after the others?
3. **ESCO** is free to use with attribution; please confirm bundling it is fine for you.

## Risks

- Quality: a general playbook writes plainer letters than a researched one. Phase 3 closes
  the gap for the most-wanted occupations; the benchmark measures it.
- Visa rules change often (UK rules changed several times in 2024-2025). Each data file
  carries its source and check date, and Visaly warns when one is older than 6 months.
- Size: ESCO in 7 languages is large; only the fields used are kept.
