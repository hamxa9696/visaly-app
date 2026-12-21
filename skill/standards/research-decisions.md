# Research decisions — CV and cover letter standards v1.0

Locked 2026-12-09. Inputs: Gemini, Perplexity (4 passes), ChatGPT, and four Claude research passes. Machine-readable rules are in `market-standards.yaml`.

**Status tags**
- **SOURCED**: the rule comes from an official, vendor or university source.
- **DEFAULT**: no official source was found, so this is a conservative choice.
- **BLOCKED**: unresolved, so the default applies and the item is flagged for later.

Where sources conflicted, this order decided: employer instructions, then government, then ATS vendor docs, then university careers services, then recruiters, then blogs. Résumé-builder blogs (most of Gemini's sources) were never used as the only evidence.

## 1. Global ATS rules

| Rule | Status | Evidence |
|---|---|---|
| Single column. No tables, text boxes, columns, header/footer content or graphics | SOURCED | Greenhouse "Unsuccessful resume parse"; Recruitee "Why was my CV not parsed" |
| Photo omitted by default | SOURCED | Greenhouse: photos "can prevent parsing"; Recruitee: graphics are hard to parse |
| Text-based PDF uploaded by default, DOCX also rendered | SOURCED | No vendor prefers either format. Greenhouse, Lever, Teamtailor, Personio, Taleo and Workday all accept text PDF. Image or scanned files fail everywhere. |
| File ≤ 1 MB (target 500 KB) | SOURCED | Taleo default attachment limit is 1 MB; SmartRecruiters API 2 MB; Greenhouse parse cap 2.5 MB; SAP 5 MB |
| No password protection | SOURCED | SAP, Workday, Recruitee |
| CV and cover letter in separate files | SOURCED | Recruitee: a combined file pulls in other people's contact data |
| Arial | SOURCED | Recruitee names Arial, Times and Courier as standard fonts; National Careers Service suggests Arial/Calibri/Times at 11 pt or more |
| Full company names, job titles not abbreviated | SOURCED | Greenhouse partial-parse causes |
| Real city names, never regions | SOURCED | Lever: regional names get mismatched |
| Date format MM/YYYY | DEFAULT | No vendor documents a date format. Consistency is the only supported rule. |
| Non-English parsing | SOURCED | Textkernel (the SAP parser) and RChilli list French, German, Italian, Dutch, Finnish and Swedish. Oracle warns that other languages may not parse, so prefer English on Oracle portals when the ad allows. |
| Experience before education | SOURCED | National Careers Service: put work history first when you have a lot of experience |

## 2. How experience is written (Harvard format)

Harvard's own guidance prescribes: reverse-chronological order, an action verb, what you did, and a quantified result. It does **not** prescribe putting the skill first in a bullet; that part of the request isn't Harvard. (Harvard FAS career services, "Create a strong resume".)

| Market | Verdict | Style locked | Evidence |
|---|---|---|---|
| UK, Scotland | Compatible | harvard, 3–5 bullets | Newcastle University (action verb, achievements, figures); National Careers Service (STAR, 2–3 lines per role); myworldofwork (bullets) |
| Ireland | Compatible | harvard, 3–6 bullets | UCD (verb, how, outcome); DCU (5–7 bullets); UCC (numbers) [snippets] |
| English Canada | Compatible | harvard, 4–6 bullets, no I/me/my, last 15 years | Job Bank [opened]: accomplishments, action verbs, numbers, "Avoid I, my, me" |
| Quebec | Modified | max 5 lines per role, infinitive or noun first, mixed CV, last 10 years | quebec.ca [opened]: "ne dépassez pas cinq tâches", mixed CV most common; OQLF |
| Netherlands | Modified | understated, 2–3 bullets, no hype, no third person | Leiden (active voice, not third person); Radboud (max 3 lines per experience) |
| Finland | Modified | understated, 3–4 bullets | Metropolia [opened]: verb first, results, "confident but grounded", don't overstate |
| Switzerland | Modified | swiss_task, 2–4 bullets, figures embedded, no marketing language | ZHAW [opened]: clearly described tasks; "outstanding results" reads as exaggerated |
| Italy | Probably compatible | understated, 3–4 bullets | No official source; EU Youth Portal suggests concise noun-style lines. DEFAULT. |
| France | **Harvard discarded** | One paragraph per role: responsibilities, tasks, results, skills | EURES France [opened]: "one paragraph per job" |

Markets marked "understated" or "swiss_task" have a banned-word list (outstanding, exceptional, world-class, passionate and similar). The validator rejects any document that uses them.

## 3. Market decisions

**UK / Scotland**
- A4, 2 pages (Prospects citing Chester; Newcastle; myworldofwork). SOURCED.
- No photo, date of birth, nationality or marital status (National Careers Service). SOURCED.
- "References available on request" (National Careers Service). SOURCED.
- Cover-letter salutation and closing pairs:
  - Named recipient: "Yours sincerely".
  - Generic greeting: "Yours faithfully". Reading University accepts "Dear Hiring Manager" with "Yours faithfully"; Sussex, St Andrews and the Open University confirm the pairing rule. SOURCED (snippets).
- Letter length: one A4 side, about 250–400 words (St Andrews). SOURCED.
- Scotland public sector uses application forms or supporting statements (myjobscotland, jobs.gov.scot). SOURCED. These go through the form workflow.

**Ireland**
- 1–2 A4 pages (Jobs Ireland, EURES). SOURCED.
- Photo only if requested (EURES). SOURCED.
- Letter addressed to a named person, one page (Jobs Ireland). SOURCED.
- EURES Ireland reportedly mentions a data-processing consent line. This could not be confirmed and no Irish careers service mentions it, so it is not included. BLOCKED.

**English Canada**
- 2 pages, no photo; leave out age, marital status and religion (Job Bank). SOURCED.
- No references and no hobbies unless relevant (Job Bank, Alberta alis). SOURCED.
- Letter is one page, named hiring manager where possible (Job Bank, snippet). SOURCED.
- US Letter paper. DEFAULT (convention only; no official statement found).

**Quebec**
- French CV, 1–2 pages, mixed format (quebec.ca). SOURCED.
- Photo, date of birth and marital status omitted. SOURCED:
  - quebec.ca lists age, date of birth and marital status as protected personal information.
  - Charter s.18.1 bars employers from requesting them on forms or in interviews.
  - The CDPDJ study concludes that requiring a photo breaches s.18.1 (snippet).
- Letter is one page, single-spaced, with a set three-part structure and an enclosure note (quebec.ca). SOURCED.
- English closing "Sincerely" or "Best regards" (quebec.ca English page). SOURCED.

**Netherlands**
- 2 A4 pages; Dutch CV preferred over Europass (EURES). SOURCED.
- Photo optional, so omitted for ATS. SOURCED + DEFAULT.
- Profile at most five lines (VDAB, snippet). SOURCED.
- Letter is one A4 page, in Dutch unless the ad says otherwise, with structure: why, suitability, interview (EURES). SOURCED.
- Salutation and closing are standard Dutch business forms. DEFAULT.

**Finland**
- 2 pages, A4 (Aalto, EURES, Job Market Finland). SOURCED.
- Photo optional, so omitted for ATS. SOURCED + DEFAULT.
- Letter is one A4 page with no bullet lists; it looks forward, while the CV covers history (Job Market Finland, Aalto). SOURCED.
- Swedish headings from Aalto's Swedish guide. SOURCED.
- Use Swedish only when the ad is in Swedish. DEFAULT.

**Switzerland (all regions)**
- 2 A4 pages (EURES; ZHAW allows 3 only for senior or academic profiles). SOURCED.
- Date of birth, nationality and permit included (orientation.ch, berufsberatung.ch, SECO brochure, ZHAW, EURES). SOURCED.
- **Photo: on request.** The federal SECO brochure says "sur demande", while cantonal guidance and EURES call it usual. Combined with the ATS evidence, the photo is left out of portal uploads and switched on for email dossiers or when the ad asks. SOURCED (conflict resolved).
- CV not signed; "ss" instead of "ß" (ZHAW). SOURCED.
- Gap-free history; diplomas and work certificates attached as one separate PDF (EURES, ch.ch). SOURCED.
- EURES recommends a table layout. This is overridden by the ATS rule against tables; dates sit inline instead. DEFAULT.
- French closing uses the modern "Veuillez agréer…" form. The SECO sample's "sentiments distingués" dates from 2007. DEFAULT.

**Italy**
- CV at most 2 pages (cliclavoro.gov.it [opened]). SOURCED.
- Photo only if requested (EURES Italy, cliclavoro). SOURCED.
- **Privacy clause enabled by default.** Art. 111-bis of the Privacy Code (Normattiva, in force) says consent for CVs "non è dovuto", so it is not legally required. EURES Italy and the University of Genoa still expect it, and including it costs one line. SOURCED.
- Letter header (date, sender, "Spettabile {company}", address, "c.a. {name}") and advice to address a named HR person (cliclavoro). SOURCED.
- Letter closing "Distinti saluti". DEFAULT.

**France**
- CV 1–2 pages (EURES, France Travail). SOURCED.
- Photo optional (APEC, France Travail), so omitted for ATS. SOURCED + DEFAULT.
- Target job title as the headline (EURES). SOURCED.
- Paragraph per role (EURES). SOURCED.
- Recruiters may only ask for information directly linked to the job (CNIL). SOURCED.
- Letter is one page, Arial or Times 12, sender left, recipient right, subject line, "Madame, Monsieur," and "Veuillez agréer…" (France Travail [opened]). SOURCED.
- Full closing formula used, never "Cordialement". DEFAULT (no official source either way).
- Handwritten letters only when the ad asks, routed to manual. DEFAULT.

## 4. Language rule (applies to every non-English market)

- The document language equals the vacancy language.
- If the candidate is below B2 in that language, skip the vacancy, or apply in English only when the ad explicitly accepts English.
- A French, Dutch, German or Italian CV implies working proficiency, so this rule prevents misrepresentation.

## 5. Blocked items (defaults applied, revisit later)

| Item | Default applied |
|---|---|
| Official paper size for Canada / Quebec | US Letter |
| Official paper size for France | A4 |
| Ticino-specific conventions | Inherit national Swiss rules plus Italian localisation (a Graubünden Italian sheet is consistent) |
| Åland / Swedish-coast language rules | Follow the vacancy language |
| Europass official localised section labels | Headings above; Dutch, Finnish, Swedish, Italian and French partly confirmed |
| Italian letter length and closing (official) | 1 page, "Distinti saluti" |
| "Cordialement" acceptability (official) | Not used |
| Irish consent line | Not used |
| Parsing docs for iCIMS, Workday, Ashby and Teamtailor | Global rules apply |
| Bullet style for Italy (official) | understated |
