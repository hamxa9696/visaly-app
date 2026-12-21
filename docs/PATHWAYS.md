# Relocation pathways and employer signals (research 2026-12-09)

**Build status (2026-12-09):** built: §1 tiers, §2 lists (GB, NL, IE, CA-LMIA, CA-AIP-NL,
CA-AIP-NS, CA-NB-CWP; FI-CERT / CA-AIP-NB / CA-AIP-PE by `ja registers import`), §3 salary
floors and role flags (`skill/standards/routes.json`), employer → careers-board sources
(six ATSs plus Workday),
remote-only mode. Not built: government portal adapters (§4). Germany is not a Rolecraft market
yet, and France is a long-shot market for these roles.

This research covers project coordination, project management, project development and business development / sales roles, for a non-EU candidate abroad with English C1 who needs an employer-driven route.
Every rule below was checked against official pages on 2026-12-09, unless it is marked
*(unverified)*. Re-check thresholds each January; most of them change yearly.

## 1. Ranking rule (candidate decision)

Rolecraft never discards a job that offers sponsorship. It ranks jobs in this order:

| Tier | Signal |
|---|---|
| **T1** | Employer **participates in a government immigration programme** (designated / endorsed / certified) **and** the ad mentions sponsorship |
| **T2** | Programme employer, ad silent |
| **T3** | Ad explicitly offers visa sponsorship |
| **T4** | Employer is on an official sponsor / permit / LMIA register |
| T5 | Silent ad, no employer signal (only if the candidate allows it) |
| — | Excluded: the ad explicitly says no sponsorship |

Within a tier, rank by country route strength (§3), role fit and salary versus the visa floor. A job whose stated salary is below the legal floor for its route keeps its tier but is flagged and moved down. It is not deleted.

**Remote mode** (on request): search remote roles open to the candidate's country and skip the visa logic.

## 2. Where the employer signals come from

| Signal | Country | Tier | Source (format, cadence) | Notes |
|---|---|---|---|---|
| AIP designated employers | CA-NS | T1/T2 | liveinnovascotia.com, `Designated_AIP_employers.pdf` (names only, "current as of" 1 Dec 2026, monthly) | Mostly hospitality and retail; some tech (MobSquad, SystemCare) |
| AIP designated employers | CA-NL | T1/T2 | gov.nl.ca, designated-employers page (HTML table: name, location, date, **NOC**, NAICS) | Best list: has occupation codes (e.g. Nasdaq Canada 62100, EcoBloc 41402) |
| AIP designated employers | CA-NB | T1/T2 | gnb.ca bilingual PDF (*blocked by the site's bot protection; content unverified*) | Needs a manual download or a browser fetch |
| AIP designated employers | CA-PEI | T1/T2 | princeedwardisland.ca (*behind a bot check*) | Same |
| NB Critical Worker Pilot | CA-NB | T2 | gnb.ca (named employers: J.D. Irving, Cooke Aquaculture, Groupe Savoie, Groupe Westco, Imperial Manufacturing; McCain *disputed*) | **Closed to new employers**; candidates apply only via these employers. Small curated list |
| RCIP / Rural Community Immigration Program | CA (14 communities) | T2 | Each community's own site | The pilot ends 2026-12-31 and the permanent programme starts 2027-01-01 with the same communities. Curated list |
| FCIP Acadian Peninsula | CA-NB | T2 | Community site (French) | Needs NCLC 5 French; off by default |
| Certified employers (fast track) | FI | T2 | migri.fi/en/certified-employers (HTML: name, business ID, dates; weekly) | Certification gives faster permits; treated as programme participation |
| Positive LMIA employers | CA | T4 (T3 when the NOC matches) | open.canada.ca dataset 90fed587…, quarterly XLSX, OGL-Canada. Columns: province, **program stream**, employer, address, **occupation (NOC 2021)**, approved LMIAs/positions | Use the High Wage and Global Talent rows; boost when the NOC matches the role |
| Employment permits issued to companies | IE | T4 | enterprise.gov.ie, `employment-permits-issued-to-companies-2026.xlsx` (~9,100 employers, monthly counts) | The strongest Irish signal. Names only, so match with folding |
| Licensed sponsors (Workers) | UK | T4 | GOV.UK CSV, daily | **Already built** |
| Recognised sponsors | NL | T4 | IND HTML register, monthly | **Already built** |
| — | DE, FR, IT, CH | — | No public sponsor list exists | Rank on ad wording and route rules only |

## 3. Country routes for these roles (best first)

| # | Route | Why | Gates Rolecraft applies |
|---|---|---|---|
| 1 | **Canada, Atlantic Immigration Program** (NS, NL, PEI; NB via its candidate pool) | Hires from abroad, CLB 5, accepts TEER 0–3 offers; published employer lists | Employer on the AIP list; NOC TEER 0–3 (13100 non-technical PM/coordinator, 60010, 41402, 62100); full-time, non-seasonal, ≥1 year |
| 2 | **Ireland, General Employment Permit / Critical Skills** | BD (SOC 3545) and general PM (2424) are eligible; low salary floor | GEP ≥ €36,605 (28-day ad, ≥50% EEA staff); CSEP ≥ €40,904 if on the list (international/IT B2B sales with a non-EEA language, IT/construction PM) or ≥ €68,911 for any role not on the Ineligible List. Exclude sales admin, telesales and customer service |
| 3 | **Canada, Saskatchewan Employment Offer / Manitoba Employer Direct Initiative** | Open to applicants abroad, TEER 0–3, CLB 4 | Employer in SK/MB; no commission-only pay (MB) |
| 4 | **Canada, LMIA high-wage work permit** | Employer-driven; LMIA register shows past sponsors by NOC | Wage ≥ provincial median (from 2026-07-17): ON $36.92, BC $38.40, AB $37.50, SK $34.62, MB $31.33 per hour. Low-wage LMIAs are refused in most large CMAs until 2027-01-07 (not Winnipeg) |
| 5 | **Finland, specialist permit / EU Blue Card** (14-day fast track) | Lowest EU floor | ≥ €3,937/month; Blue Card job ≥ 6 months; employer-tested permit not viable for these roles |
| 6 | **Germany, EU Blue Card** | No labour-market test at the standard level | ≥ €50,700/year; degree comparable (anabin/ZAB). PM and sales are not shortage occupations. German often expected in sales |
| 7 | **UK, Skilled Worker** | Still open, but senior only | SOC 2440 (going rate £56,500) and 3556 (£55,200) eligible; the general floor is £41,700. **Coordinator / project support (3543) no longer eligible**, so UK coordinator ads are skipped |
| 8 | **Netherlands, highly skilled migrant** | Register already built; high salary bar | ≥ €5,942/month (30+), €4,357 (under 30), via a recognised sponsor |
| 9 | **France, EU Blue Card** | No quota or labour-market test, but a high floor | ≥ €59,373/year; standard permit only for IT project leads in 6 regions |
| 10 | **Italy, EU Blue Card** | Outside the quota | ~€36,300/year *(unverified)*. Decreto Flussi: Pakistan has a reserved quota, but it is click-day based and used for lower-skilled jobs |
| 11 | Switzerland; Quebec; FCIP | Long shots | CH: employer must prove no Swiss/EU candidate; quota 8,500. Quebec PSTQ needs French oral 7 / written 5; neither role family is on the facilitated-LMIA list |

| 12 | **Gulf: UAE, Saudi Arabia, Qatar, Kuwait, Oman, Bahrain** | The employer arranges the work visa of every foreign hire; no salary floor; English is the business language | A Gulf job counts as tier 4 (`country_rule`) unless the ad keeps it for citizens ("UAE nationals only", Emiratisation/Saudisation roles), which excludes it |
| 13 | **Sweden, work permit** | No degree needed; employer-driven | ≥ 90% of the median salary, SEK 34,470/month for new applications from 2026-06-01 |
| 14 | **Denmark, Pay Limit Scheme / Fast-Track** | Official list of certified companies (Fast-Track), read into the register as `DK` | ≥ DKK 552,000/year (2026); DKK 446,000 on the supplementary scheme |
| 15 | **Luxembourg, EU Blue Card** | Multilingual market, many English-speaking employers | ≥ €65,652/year (applications from 2026-03-03) |
| 16 | **Norway, skilled worker; Portugal, highly qualified visa** | Norway: pay at Norwegian level; Portugal: low cost, Tech Visa companies | No floor applied yet: Norway's May 2026 amounts and Portugal's 2026 figure are not confirmed |

Germany, Sweden, Norway, Denmark, Luxembourg and Portugal get English documents for English ads; an ad in the local language needs the candidate's B2 level in that language or an ad that accepts English (the same rule as the Netherlands).

Not viable for these roles: Express Entry job-offer points (removed 2025-03-25; no 2026 category fits), Global Talent Stream, UK Global Talent / HPI, Ontario/Alberta streams (need existing in-province work), BC PNP for 13100.

## 4. Government job portals: what Rolecraft may use

| Portal | Use | Reason |
|---|---|---|
| Germany, BA Jobsuche (`rest.arbeitsagentur.de/jobboerse/jobsuche-service`, public key header) | **Discovery adapter** | Public endpoint behind the official Jobbörse; no official spec, so keep traffic gentle. Filters include home office |
| France, France Travail Offres d'emploi v2 | **Discovery adapter, with the candidate's own free API credentials** | Official API; client-credentials auth; 10 calls/s |
| Finland, Työmarkkinatori search API v2 | Later | Needs an activation notice with KEHA; old interfaces end May 2027 |
| Canada, Job Bank | **Do not automate** | The seeker terms (2026-12-01) ban scripts and AI access. The open-data CSV has no employer or URL, so it is useful for market statistics only |
| Switzerland, job-room.ch | **Do not automate** | SECO copyright on ads; reuse needs written consent |
| Norway, NAV job feed (`pam-stilling-feed.nav.no`) | Later | Free, but the public token is for experiments; production use needs a written registration with NAV |
| EURES (EU job mobility portal) | Not now | No published API for third parties; its terms allow personal use only |
| Sweden, JobTech (Arbetsförmedlingen open data) | **Discovery source** | Open data, no key |
| UK Find a job, NHS Jobs, Civil Service, myjobscotland; IE JobsIreland, publicjobs.ie; IT SIISL; NL werk.nl | Not now | No sponsorship filter or no API; Civil Service and publicjobs.ie need existing residence status |

**Main discovery mechanism:** employer lists → careers boards. For every T1/T2/T4 employer, Rolecraft finds the employer's ATS board (Greenhouse, Lever, Ashby, SmartRecruiters, Workday, ...) and adds it to the discovery seeds, so it searches the employers most likely to sponsor directly.

## 5. Open items to verify before relying on them

- Norway's skilled-worker pay minimums from 2026-05-01 and Portugal's 2026 highly-qualified figure.
- Sweden's Migrationsverket certified employers (no public list found) and Portugal's IAPMEI Tech Visa company list (not yet read).
- The NB and PEI AIP lists (site blocks automated reads).
- Italy Blue Card 2026 threshold.
- Germany §18b floor under 45.
- Whether sales counts as specialist work in Finland.
- France Travail API field list.
- UK going-rate changes after spring 2026 (Budget 2026 proposes 25th-percentile rates from spring 2027).
- Ireland 2027 thresholds.
- NL kennismigrant tightening (proposal, no date).
- Montréal/Laval low-wage freeze after 2026-12-31.
- RCIP permanent-programme rules.
