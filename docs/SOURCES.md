# Job sources added on 2026-12-12 (branch `poc/wider-pool`)

All of them are public, need no key, use no model, and keep only titles the candidate could do
(`web/places.collar_of`) before a description is stored. Each posting keeps its evidence in
the `sponsorship` field as before; the Jobs API now also returns it as `evidence`.

| Source | What is read | Pace and limits |
| --- | --- | --- |
| Workable, by country (`sources.workable_search`, task `workable`) | The search pages Workable's job site lists in its sitemap, `jobs.workable.com/search/<country>/<keyword>-jobs`: 28 keywords for each of CA, GB, NL, IE, FR, IT, twenty postings a page (the first page only; later pages carry a query string, which robots.txt disallows). Employers are then matched by name against the official lists. | One page every 5 seconds (about 15 minutes for all six countries). robots.txt is read first and obeyed. Stops at the first 403, 429 or 503 and keeps what it has. |
| Teamtailor (`discovery` adapter `teamtailor`) | A tenant's public RSS feed, `https://<slug>.teamtailor.com/jobs.rss`. A tenant that redirects to its own domain is not followed. | One request a second across all Teamtailor tenants. |
| Personio (`personio`, `personio-com`) | A tenant's public XML feed, `https://<slug>.jobs.personio.de/xml` (or `.com`). | One request a second across all Personio tenants. |
| Hosted board behind a careers page (`sources.careers_page`, task `careers`) | A careers page with no job data of its own is searched for a link to its hosted board (Greenhouse, Lever, Ashby, Workable, Recruitee, Teamtailor, Personio); that board is read through its feed. | One page, one feed. |
| Employers on official lists (`boards.build`, task `boards`) | Now also the Dutch register of recognised sponsors. Board addresses are tried from the employer's name on Greenhouse, Lever, Ashby, Recruitee, Teamtailor and Personio; a board counts only with a vacancy in the employer's country. Found boards are read smallest first. | One request a second per system. A system that answers 403, 429 or 503 is left alone for the rest of the run. |

Run from the dashboard API (`POST /api/sources/workable` or `/api/sources/boards`, body
`{"countries": ["GB"], "limit": 40}`) or from a shell:
`PYTHONPATH=src .venv/bin/python -m ja.web.sources workable GB NL` and
`... -m ja.web.sources boards NL --limit 40`. Both run on the slow worker, beside sending.

## Not used, and why

- **Workable account guessing.** Workable throttles callers that ask for accounts that do not
  exist ("Too many requests for resources that do not exist"). Its accounts are no longer tried
  from employer names; known accounts are still read, now with `details=true` for the
  description.
- **SmartRecruiters.** `api.smartrecruiters.com/robots.txt` disallows every crawler but one,
  so it is not tried from names and not read by the new tasks. The engine's daily run still
  reads the two SmartRecruiters boards found earlier; that is a decision for the owner.
- **The UK register by name.** 136,000 employers is too many to try one by one. UK employers
  come from Workable's search instead and are matched against the register afterwards.
- **France and Italy.** Neither publishes an official list of sponsoring employers, so a job
  there counts only when the ad itself offers sponsorship or the employer's form asked.

## Evidence: the form asks about sponsorship

When Visaly reads an application form and it asks whether the applicant needs sponsorship,
`screening.note_sponsorship_question` records the employer, country and question in
`registers.db` (`employer_forms`). Forms are never opened to find this out. Other jobs of that
employer with no other signal then count for the shortlist, with the route "The employer's
application form asks whether you need sponsorship" (`route_kind` `form`).

## Known limits

- Postings from Workable's search do not expire on their own (a posting that drops off the
  first page is not necessarily closed); the engine checks the link is live before it drafts.
- Employer size for these postings is counted from what is stored, so a large employer found
  through one keyword can look small. Boards read in full store their true size (`board_size`).

## First run, 2026-12-12

Workable search, six countries, 168 pages in 15 minutes: 2,461 postings seen, 954 kept by
title, from about 470 employers. Dutch sponsors by name: 120 checked, 2 boards found (one
Recruitee, one Teamtailor), so trying names is slow going; Workable's search is the better
source.

| Shortlist (`campaign.shortlist`) | Before | After Workable | From the new sources |
| --- | --- | --- | --- |
| Canada | 8 | 9 | 1 job, 1 employer |
| United Kingdom | 32 | 102 | 70 jobs, 45 employers |
| Netherlands | 24 | 41 | 17 jobs, 11 employers |
| Ireland | 0 | 10 | 10 jobs, 6 employers |
| France, Italy | 0 | 0 | 220 relevant postings stored, none with a sponsorship signal |

A daily engine run by another session re-read the engine's own boards during the run, so the
live totals moved again afterwards (Canada 34, UK 95, Netherlands 39); the last column counts
only postings from the new sources.
