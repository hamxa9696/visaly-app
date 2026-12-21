"""Internet job search beyond the employer boards Rolecraft already reads.

Every source goes to official, published data, never to scraped job sites:
- employer job boards (Greenhouse, Lever, Ashby...): the existing engine;
- government job services: Sweden's JobTech API (open, no key);
- job APIs: Arbeitnow (EU, no key), Adzuna (free key stored by the user in the Keychain);
- any careers page: the JobPosting data that careers sites publish for search engines, or the
  hosted job board the page links to (Greenhouse, Lever, Ashby, Workable, Recruitee,
  Teamtailor, Personio), read through that system's public feed;
- Workable's job site, country by country: the search pages its sitemap publishes;
- EURES, the European Union's job portal: postings whose employers flagged them as open to
  applicants from other countries, through the public search its own pages use;
- employers on official sponsor lists: their hosted boards, found by boards.build.

New sources keep only titles the candidate could do (places.collar_of) before a description
is kept, so nothing here costs a model call. Every host's robots.txt is honoured (allowed()).

Each posting is normalised into the same vacancy record as the boards, gets the same visa
signals (official programme and sponsor lists, the ad's own wording) and is de-duplicated by
its canonical URL when ranked.
"""

import html
import json
import re
import subprocess
import time
from contextlib import closing
from types import SimpleNamespace
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen

from .. import boards, discovery, keystore, places, sponsors
from . import places as tags

AGENT = "Visaly/0.1 (personal job search)"
MAX_BYTES = 8_000_000


def fetch(url, accept="application/json"):
    request = Request(url, headers={"User-Agent": AGENT, "Accept": accept})
    with urlopen(request, timeout=20) as response:  # noqa: S310 — https URLs we build
        body = response.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("Response too large.")
    return body.decode("utf-8", "replace")


# --- robots.txt ----------------------------------------------------------------------------

_robots = {}


def robots_rules(text, agent="visaly"):
    """(allow, pattern) rules of the group for `agent`, else of the `*` group."""
    groups, names, fresh_group = {}, [], True
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        field, value = (part.strip() for part in line.split(":", 1))
        field = field.lower()
        if field == "user-agent":
            if not fresh_group:
                names, fresh_group = [], True
            names.append(value.lower())
            groups.setdefault(value.lower(), [])
        elif field in ("allow", "disallow"):
            fresh_group = False
            if value:
                for name in names:
                    groups[name].append((field == "allow", value))
    own = [rules for name, rules in groups.items() if name != "*" and name in agent]
    return own[0] if own else groups.get("*", [])


def robots_match(rules, path):
    """Longest matching rule wins, Allow on a tie (`*` and a closing `$` as search engines read
    them). No matching rule means allowed."""
    best = (-1, True)
    for allow, pattern in rules:
        anchored = pattern.endswith("$")
        body = ".*".join(re.escape(part) for part in pattern.rstrip("$").split("*"))
        if re.match(body + ("$" if anchored else ""), path):
            best = max(best, (len(pattern), allow))
    return best[1]


def allowed(url, get=None):
    """Whether the host's robots.txt lets Visaly read this URL. A host without a robots.txt
    allows everything; one that cannot be read allows nothing."""
    parts = urlsplit(url)
    host = parts.hostname
    if host not in _robots:
        try:
            _robots[host] = robots_rules((get or fetch)(f"https://{host}/robots.txt", "text/plain"))
        except HTTPError as error:
            _robots[host] = [] if 400 <= error.code < 500 else None
        except (URLError, ValueError, TimeoutError, OSError):
            _robots[host] = None
    rules = _robots[host]
    if rules is None:
        return False
    return robots_match(rules, parts.path + (f"?{parts.query}" if parts.query else ""))


def keychain(service, account):
    """A key the user stored themselves (the Mac's Keychain or Windows Credential Manager);
    never typed here."""
    return keystore.get(service, account, timeout=5)


def vacancy(source, board, external, title, company, location, description, url, remote=None,
            posted=None, closes=None):
    """One posting in the engine's vacancy format, with the engine's visa signals."""
    if not (title and company and url and external):
        return None
    try:
        apply_url = discovery.safe_url(url)
    except ValueError:
        return None
    body = discovery.plain(description or "")[:45_000]
    structured = places.resolve(location or "", body)
    programme = register = None
    if structured:
        found = discovery.employer_signals(
            company, structured["country"].upper(), structured.get("region")
        )
        programme = found["programme"]
        if found["register"]:
            register = {k: found["register"][k] for k in ("employer", "source", "checked")}
    return {
        "source": source,
        "board": board,
        "external_id": str(external)[:200],
        "title": str(title)[:180],
        "company": str(company)[:180],
        "location": (location or "").strip()[:200],
        "structured_location": structured,
        "description": body,
        "apply_url": apply_url,
        "canonical_url": discovery.canonical_url(apply_url),
        "sponsorship": discovery.classify_sponsorship(
            body, register, programme, structured["country"] if structured else None
        ),
        "remote": places.is_remote(location or "", body) if remote is None else bool(remote),
        "posted_at": discovery.day(posted), "closes_at": discovery.day(closes),
    }


def store(connection, board, rows, complete=False):
    """Save through the engine's own persistence (change tracking, expiry, de-duplication)."""
    rows = [r for r in rows if r]
    batch = {"etag": None, "vacancies": rows, "complete": complete}
    return discovery.persist(connection, [(SimpleNamespace(id=board), batch)])[0]


# --- sources -------------------------------------------------------------------------------


ARBEITNOW = "https://www.arbeitnow.com/api/job-board-api?"


def arbeitnow(query="", pages=2):
    """Arbeitnow's public job API (Europe, many English-speaking and visa-friendly roles): its
    newest postings, then those its own filter lists as offering visa sponsorship."""
    out, seen = [], set()
    for feed in ({}, {"visa_sponsorship": "true"}):
        for page in range(1, pages + 1):
            data = json.loads(fetch(ARBEITNOW + urlencode({**feed, "page": page})))
            out.extend(arbeitnow_rows(data, query, seen))
            if not data.get("links", {}).get("next"):
                break
    return out


def arbeitnow_rows(data, query, seen):
    out = []
    for row in data.get("data", []):
        if row.get("slug") in seen:
            continue
        seen.add(row.get("slug"))
        text = f"{row.get('title', '')} {' '.join(row.get('tags') or [])}".lower()
        if query and not all(w in text or w in (row.get("description") or "").lower()
                             for w in query.lower().split()):
            continue
        description = row.get("description") or ""
        if row.get("visa_sponsorship"):
            description += "\n\nVisa sponsorship is available for this role."
        out.append(vacancy("arbeitnow", "arbeitnow", row.get("slug"), row.get("title"),
                           row.get("company_name"), row.get("location"), description,
                           row.get("url"), row.get("remote"), posted=row.get("created_at")))
    return out


def jobtech(query, limit=100):
    """Sweden's official public employment service (Arbetsförmedlingen JobTech), open data."""
    if not query:
        return []
    url = "https://jobsearch.api.jobtechdev.se/search?" + urlencode({"q": query, "limit": limit})
    data = json.loads(fetch(url))
    out = []
    for hit in data.get("hits", []):
        address = hit.get("workplace_address") or {}
        location = ", ".join(filter(None, [address.get("city") or address.get("municipality"),
                                           address.get("country") or "Sweden"]))
        apply = (hit.get("application_details") or {}).get("url") or hit.get("webpage_url")
        out.append(vacancy("jobtech", "jobtech-se", hit.get("id"), hit.get("headline"),
                           (hit.get("employer") or {}).get("name"), location,
                           (hit.get("description") or {}).get("text"), apply,
                           posted=hit.get("publication_date"),
                           closes=hit.get("application_deadline")))
    return out


ADZUNA_COUNTRIES = ("gb", "ca", "nl", "de", "ie", "au", "nz", "fr", "at", "be", "ch", "pl", "sg")


def adzuna(query, countries=("gb", "ca", "nl", "ie", "de")):
    """Adzuna's job API. Needs the user's free key in the Keychain (services visaly-adzuna)."""
    app_id = keychain("visaly-adzuna", "app_id")
    app_key = keychain("visaly-adzuna", "app_key")
    if not (app_id and app_key and query):
        return []
    out = []
    for country in countries:
        if country not in ADZUNA_COUNTRIES:
            continue
        url = (f"https://api.adzuna.com/v1/api/jobs/{country}/search/1?"
               + urlencode({"app_id": app_id, "app_key": app_key, "what": query,
                            "results_per_page": 50, "content-type": "application/json"}))
        try:
            data = json.loads(fetch(url))
        except (HTTPError, URLError, ValueError):
            continue
        for row in data.get("results", []):
            out.append(vacancy("adzuna", f"adzuna-{country}", row.get("id"), row.get("title"),
                               (row.get("company") or {}).get("display_name"),
                               (row.get("location") or {}).get("display_name"),
                               row.get("description"), row.get("redirect_url"),
                               posted=row.get("created")))
    return out


LD_JSON = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S | re.I
)
JOB_LINK = re.compile(r'href=["\']([^"\'#]+)["\']', re.I)
JOB_PATH = re.compile(r"/(jobs?|careers?|positions?|vacanc|openings?|stellen|vacatures)", re.I)


def postings_in(page):
    """JobPosting objects in a page's structured data (single, list or @graph)."""
    found = []

    def walk(node):
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            kind = node.get("@type")
            kinds = kind if isinstance(kind, list) else [kind]
            if "JobPosting" in kinds:
                found.append(node)
            for key in ("@graph", "itemListElement", "item"):
                if key in node:
                    walk(node[key])

    for block in LD_JSON.findall(page):
        try:
            walk(json.loads(html.unescape(block.strip())))
        except ValueError:
            continue
    return found


def _location(posting):
    places_ = posting.get("jobLocation")
    places_ = places_ if isinstance(places_, list) else [places_]
    for place in places_:
        address = (place or {}).get("address") if isinstance(place, dict) else None
        if isinstance(address, dict):
            country = address.get("addressCountry")
            country = country.get("name") if isinstance(country, dict) else country
            return ", ".join(filter(None, [address.get("addressLocality"),
                                           address.get("addressRegion"), country]))
    if posting.get("jobLocationType") == "TELECOMMUTE":
        return "Remote"
    return ""


# Hosted job boards a careers page links to or embeds; the first group is the board's slug.
HOSTED = (
    ("greenhouse", re.compile(
        r"https://(?:boards|job-boards)\.greenhouse\.io/(?:embed/job_board(?:/js)?\?for=)?"
        r"([A-Za-z0-9_-]+)")),
    ("lever", re.compile(r"https://jobs\.lever\.co/([A-Za-z0-9_-]+)")),
    ("lever-eu", re.compile(r"https://jobs\.eu\.lever\.co/([A-Za-z0-9_-]+)")),
    ("ashby", re.compile(r"https://jobs\.ashbyhq\.com/([A-Za-z0-9_-]+)")),
    ("workable", re.compile(r"https://apply\.workable\.com/([a-z0-9-]+)")),
    ("recruitee", re.compile(r"https://([a-z0-9-]+)\.recruitee\.com")),
    ("teamtailor", re.compile(r"https://([a-z0-9-]+)\.teamtailor\.com")),
    ("personio", re.compile(r"https://([a-z0-9-]+)\.jobs\.personio\.de")),
    ("personio-com", re.compile(r"https://([a-z0-9-]+)\.jobs\.personio\.com")),
)
NOT_A_BOARD = {"www", "app", "api", "cdn", "assets", "support", "help", "embed", "j", "docs",
               "status", "blog", "career", "careers"}
SITE_NAME = re.compile(
    r'<meta[^>]+property=["\']og:site_name["\'][^>]+content=["\']([^"\']{2,80})["\']', re.I)


def hosted_board(url, page=""):
    """(adapter, slug) of the hosted job board this careers page is, links to or embeds."""
    for text in (url, page):
        for adapter, pattern in HOSTED:
            for slug in pattern.findall(text or ""):
                if slug.lower() not in NOT_A_BOARD:
                    return adapter, slug
    return None


def read_board(adapter, slug, company, read=None, state=None):
    """One hosted board through the engine: (postings the candidate could do, ids of every
    open posting, summary). Titles are filtered before anything is kept."""
    seed = {"adapter": adapter, "board": slug, "company": company, "auto": True}
    state = state or {"etags": {}, "limits": {}, "known": {}}
    [(found, batch)] = list(
        discovery.fetch_batches([seed], state, fetch=read or discovery.read_url))
    if "error" in batch or batch.get("unchanged"):
        return [], None, {"board": found.id, **batch}
    everything = batch["vacancies"]
    kept = [{**row, "board_size": len(everything)} for row in everything
            if tags.collar_of(row["title"])]
    live = {row["external_id"] for row in everything} if batch["complete"] else None
    return kept, live, {"board": found.id, "open": len(everything), "etag": batch.get("etag")}


def store_board(connection, board, rows, live, etag=None):
    """Save a board's kept postings; postings no longer on the board (among all of its open
    ones, not only the kept ones) count as missed, as in the engine."""
    batch = {"etag": etag, "vacancies": rows, "complete": False}
    result = discovery.persist(connection, [(SimpleNamespace(id=board), batch)])[0]
    if live is not None:
        gone = [row["id"] for row in connection.execute(
            "SELECT id, external_id FROM vacancies WHERE board=? AND missed_runs < 2", (board,))
            if row["external_id"] not in live]
        connection.executemany(
            "UPDATE vacancies SET missed_runs=missed_runs+1 WHERE id=?", [(i,) for i in gone])
        result["expired"] = len(gone)
    return result


def careers_page(url, follow=25, company=None):
    """Read one careers page: its own JobPosting data; else the hosted job board it links to,
    through that board's public feed; else up to `follow` job links on it."""
    start = discovery.safe_url(url)
    site = urlsplit(start).hostname
    page = fetch(start, "text/html")
    pages = [(start, page)]
    hosted = None if postings_in(page) else hosted_board(start, page)
    if hosted:
        named = SITE_NAME.search(page)
        name = company or (html.unescape(named.group(1)).strip() if named else hosted[1])
        rows, _live, _summary = read_board(hosted[0], hosted[1], name)
        if rows:
            return rows
    if not postings_in(page):
        links = []
        for href in JOB_LINK.findall(page):
            target = urljoin(start, html.unescape(href))
            parts = urlsplit(target)
            if parts.scheme == "https" and parts.hostname == site and JOB_PATH.search(parts.path):
                if target != start and target not in links:
                    links.append(target)
        for link in links[:follow]:
            try:
                pages.append((link, fetch(link, "text/html")))
            except (HTTPError, URLError, ValueError, TimeoutError):
                continue
    out = []
    for page_url, text in pages:
        for posting in postings_in(text):
            org = posting.get("hiringOrganization") or {}
            company = org.get("name") if isinstance(org, dict) else org
            ident = posting.get("identifier")
            ident = ident.get("value") if isinstance(ident, dict) else ident
            out.append(vacancy("careers", f"careers:{site}", ident or posting.get("url")
                               or page_url, posting.get("title"), company or site,
                               _location(posting), posting.get("description"),
                               posting.get("url") or page_url,
                               posting.get("jobLocationType") == "TELECOMMUTE",
                               posted=posting.get("datePosted"),
                               closes=posting.get("validThrough")))
    return [o for o in out if o]


# --- Workable's job site, by country -------------------------------------------------------

WORKABLE_SITE = "https://jobs.workable.com/search/{country}/{keyword}-jobs"
WORKABLE_COUNTRIES = {"CA": "canada", "GB": "united-kingdom", "NL": "netherlands",
                      "IE": "ireland", "FR": "france", "IT": "italy", "FI": "finland",
                      "DE": "germany", "SE": "sweden", "NO": "norway", "DK": "denmark",
                      "LU": "luxembourg", "PT": "portugal", "AE": "united-arab-emirates",
                      "SA": "saudi-arabia", "QA": "qatar", "KW": "kuwait", "OM": "oman",
                      "BH": "bahrain"}
# One page of twenty postings per keyword and country. Office roles the candidate does, hands-on
# jobs anyone can be trained for, and ads that mention sponsorship.
WORKABLE_KEYWORDS = (
    "account-manager", "account-executive", "sales", "business-development",
    "customer-success", "partnerships", "project-manager", "project-coordinator",
    "programme-manager", "delivery-manager", "implementation", "onboarding", "coordinator",
    "administrator", "office-manager", "operations", "customer-service",
    "executive-assistant", "receptionist", "warehouse", "cleaner", "housekeeping",
    "kitchen", "production", "packer", "labourer", "retail", "visa-sponsorship",
)
WORKABLE_DELAY = 5  # seconds between pages; the site names no crawl delay


def workable_page(page):
    """Postings in one search page: the page carries the search result it shows as JSON."""
    mark = page.find("initialState:")
    if mark < 0:
        return []
    try:
        data, _ = json.JSONDecoder().raw_decode(page[mark + len("initialState:"):].lstrip())
        return data["api/v1/jobs"]["data"]["jobs"]
    except (ValueError, KeyError, TypeError):
        return []


def workable_vacancy(job, code):
    """One Workable posting as a vacancy, or None when the title is not for the candidate or
    the job is in another country. The title is judged before the description is read."""
    if not isinstance(job, dict) or job.get("state") not in (None, "published"):
        return None
    title = job.get("title") or ""
    if not tags.collar_of(title):
        return None
    where = job.get("location") or {}
    company = job.get("company") or {}
    location = ", ".join(filter(None, (where.get("city"), where.get("subregion"),
                                       where.get("countryName"))))
    description = "\n".join(filter(None, (job.get("description"), job.get("requirementsSection"),
                                           job.get("benefitsSection"))))
    row = vacancy("workable", f"workable-{code.lower()}", job.get("id"), title,
                  company.get("title"), location, description, job.get("url"),
                  job.get("workplace") == "remote")
    if not row or (row["structured_location"] or {}).get("country", "").upper() != code:
        return None
    return row


def workable_search(code, keywords=WORKABLE_KEYWORDS, get=None, wait=time.sleep,
                    progress=lambda m: None):
    """Relevant postings in one country from Workable's published search pages. Stops at the
    first refusal (403, 429, robots.txt) and returns what it has: (rows, report)."""
    get = get or fetch
    rows, report = {}, {"pages": 0, "seen": 0}
    for index, keyword in enumerate(keywords):
        url = WORKABLE_SITE.format(country=WORKABLE_COUNTRIES[code], keyword=keyword)
        if not allowed(url, get):
            report["stopped"] = "robots.txt does not allow this page"
            break
        if index:
            wait(WORKABLE_DELAY)
        progress(f"Workable, {tags.COUNTRY_NAMES.get(code, code)}: {keyword.replace('-', ' ')} "
                 f"({len(rows)} relevant so far)")
        try:
            jobs_ = workable_page(get(url, "text/html"))
        except HTTPError as error:
            if error.code in (403, 429, 503):
                report["stopped"] = f"Workable answered HTTP {error.code}"
                break
            continue
        except (URLError, ValueError, TimeoutError, OSError):
            continue
        report["pages"] += 1
        report["seen"] += len(jobs_)
        for job in jobs_:
            row = workable_vacancy(job, code)
            if row:
                rows[row["external_id"]] = row
    return list(rows.values()), report


def workable_run(connection_factory, countries, progress=lambda m: None, **options):
    """Search Workable in each country and store what is relevant, country by country."""
    summary = {}
    for code in countries:
        if code not in WORKABLE_COUNTRIES:
            continue
        rows, report = workable_search(code, progress=progress, **options)
        with connection_factory() as connection:
            stored = store(connection, f"workable-{code.lower()}", rows)
        summary[code] = {**report, **{k: stored[k] for k in ("new", "changed", "unchanged")},
                         "employers": len({row["company"] for row in rows})}
        if report.get("stopped"):
            break
    return summary


# --- s1jobs: Scotland's own job site ------------------------------------------------------
# Its robots.txt allows job and search pages (only /api is closed), and its terms let a job
# seeker copy material for their own job seeking. A search page carries its results as JSON;
# a job page carries the whole ad as a schema.org JobPosting.

S1_SITE = "https://www.s1jobs.com"
S1_SEARCH = S1_SITE + "/jobs/{keyword}/"
S1_KEYWORDS = tuple(k for k in WORKABLE_KEYWORDS if k != "visa-sponsorship")
S1_DELAY = 3  # seconds between pages
S1_DETAILS = 80  # job pages read per run (the search shows only the ad's first lines)


def s1_results(page):
    """The results a search page shows (its initial-data JSON), or []."""
    found = re.search(r'<script type="application/json" id="initial-data">(.*?)</script>',
                      page, re.S)
    try:
        return json.loads(found.group(1)).get("results") or [] if found else []
    except (ValueError, AttributeError):
        return []


def s1_posting(page):
    """The JobPosting a job page carries, or None."""
    for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            return data
    return None


def s1_vacancy(result, posting=None):
    """One s1jobs result as a vacancy (its job page's full ad when read), or None when the
    title is not for the candidate."""
    title = result.get("JobTitle") or ""
    if not result.get("url") or not tags.collar_of(title):
        return None
    where = result.get("_search_location_label") or result.get("seo_location_label") or ""
    country = result.get("JobLocationCountry") or "Scotland"
    company = (result.get("CompanyName")
               or ((posting or {}).get("hiringOrganization") or {}).get("name"))
    description = (posting or {}).get("description") or result.get("JobDescription") or ""
    if result.get("AgencyOrEmployer") == "Agency":
        description += "\n\n(Advertised by a recruitment agency.)"
    return vacancy("s1jobs", "s1jobs", result.get("_id") or result["url"], title,
                   str(company or "").title() if str(company or "").isupper() else company,
                   ", ".join(filter(None, (where, country))), description,
                   S1_SITE + result["url"], posted=result.get("first_live"),
                   closes=result.get("ExpiryDate"))


def s1_search(keywords=S1_KEYWORDS, get=None, wait=time.sleep, progress=lambda m: None,
              details=S1_DETAILS, seen=()):
    """Relevant Scottish postings from s1jobs: one search page per keyword, then the job page
    of each new relevant result (up to `details`). Stops at the first refusal: (rows, report)."""
    get = get or fetch
    found, report = {}, {"pages": 0, "seen": 0, "read": 0}
    for index, keyword in enumerate(keywords):
        url = S1_SEARCH.format(keyword=keyword)
        if not allowed(url, get):
            report["stopped"] = "robots.txt does not allow this page"
            break
        if index:
            wait(S1_DELAY)
        progress(f"s1jobs (Scotland): {keyword.replace('-', ' ')} ({len(found)} relevant so far)")
        try:
            results = s1_results(get(url, "text/html"))
        except HTTPError as error:
            if error.code in (403, 429, 503):
                report["stopped"] = f"s1jobs answered HTTP {error.code}"
                break
            continue
        except (URLError, ValueError, TimeoutError, OSError):
            continue
        report["pages"] += 1
        report["seen"] += len(results)
        for result in results:
            if isinstance(result, dict) and s1_vacancy(result):
                found.setdefault(str(result.get("_id") or result.get("url")), result)
    rows = []
    for key, result in found.items():
        if key in seen:
            continue  # kept with its whole ad already: left as it is
        posting = None
        if report["read"] < details and not report.get("stopped"):
            url = S1_SITE + result["url"]
            if allowed(url, get):
                wait(S1_DELAY)
                progress(f"s1jobs (Scotland): reading {result.get('JobTitle')}")
                try:
                    posting = s1_posting(get(url, "text/html"))
                    report["read"] += 1
                except HTTPError as error:
                    if error.code in (403, 429, 503):
                        report["stopped"] = f"s1jobs answered HTTP {error.code}"
                except (URLError, ValueError, TimeoutError, OSError):
                    pass
        rows.append(s1_vacancy(result, posting))
    return [row for row in rows if row], report


def s1_run(connection_factory, progress=lambda m: None, **options):
    """Search s1jobs and store what is relevant. Jobs kept with their whole ad are not read
    again."""
    with connection_factory() as connection:
        seen = {row[0] for row in connection.execute(
            "SELECT external_id FROM vacancies WHERE board = 's1jobs' AND "
            "length(json_extract(vacancy_json, '$.description')) > 600")}
    rows, report = s1_search(progress=progress, seen=seen, **options)
    with connection_factory() as connection:
        stored = store(connection, "s1jobs", rows)
    return {**report, **{k: stored[k] for k in ("new", "changed", "unchanged")},
            "employers": len({row["company"] for row in rows})}


# --- EURES: the European Union's own job portal -------------------------------------------

EURES_API = "https://europa.eu/eures/api/jv-searchengine/public/jv-search/search"
EURES_JOB = "https://europa.eu/eures/portal/jv-se/jv-details/{id}?lang=en"
EURES_LABELS = "https://europa.eu/eures/api/shared-data-rest-api/public/esco/label/en"
# EU and EEA countries and Switzerland: the countries EURES covers
EURES_COUNTRIES = ("AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU",
                   "IS", "IE", "IT", "LV", "LI", "LT", "LU", "MT", "NL", "NO", "PL", "PT", "RO",
                   "SK", "SI", "ES", "SE", "CH")
EURES_DELAY = 10  # seconds between requests: the Crawl-delay in europa.eu's robots.txt
EURES_PAGE = 50
EURES_PAGES = 10  # at most 500 flagged postings a country each time
# Then the newest postings with these titles, flagged or not (one page each): the office roles
# the candidate does. EURES matches title words loosely; Visaly's own title check decides.
EURES_TITLES = ("project manager", "project coordinator", "account manager",
                "business development", "customer success", "operations coordinator",
                "sales manager")


def eures_post(body, get=None, url=EURES_API):
    """One request to EURES' public search (the one its own search pages make)."""
    if get:
        return get(url, body)
    request = Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                      headers={"User-Agent": AGENT, "Accept": "application/json",
                               "Content-Type": "application/json"})
    with urlopen(request, timeout=40) as response:  # noqa: S310 — the fixed https addresses above
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Response too large.")
    return json.loads(data.decode("utf-8", "replace"))


def eures_call(body, get=None, url=EURES_API, wait=time.sleep, tries=5):
    """A request, tried again (ten seconds apart) while EURES answers with a server error (500,
    502, 503, 504): seen on about half of all requests, each fine a moment later."""
    for attempt in range(tries):
        try:
            return eures_post(body, get, url)
        except HTTPError as error:
            if error.code not in (500, 502, 503, 504) or attempt == tries - 1:
                raise
            wait(EURES_DELAY)
    return None


def eures_query(code, page, period, title=None):
    """Postings in one country, newest first: those whose employers flagged them for EURES
    (open to applicants from other countries), or, given a title, every posting with it."""
    keywords = [{"keyword": title, "specificSearchCode": "TITLE"}] if title else []
    return {"resultsPerPage": EURES_PAGE, "page": page, "sortSearch": "MOST_RECENT",
            "keywords": keywords, "publicationPeriod": period, "occupationUris": [], "skillUris": [],
            "requiredExperienceCodes": [], "positionScheduleCodes": [], "sectorCodes": [],
            "educationAndQualificationLevelCodes": [], "positionOfferingCodes": [],
            "locationCodes": [code.lower()], "euresFlagCodes": [] if title else ["WITH"],
            "otherBenefitsCodes": [],
            "requiredLanguages": [], "minNumberPost": None, "sessionId": "visaly",
            "userPreferredLanguage": None, "requestLanguage": "en"}


def eures_vacancy(job, code, occupations=None):
    """One EURES posting as a vacancy, or None when it is not for the candidate or the job is
    in another country. Its title is read in English: the employer's English version, else the
    English name of the occupation EURES files it under (most ads are in the country's own
    language), shown with the original title."""
    if not isinstance(job, dict) or not job.get("id"):
        return None
    if code not in (job.get("locationMap") or {}):
        return None
    english = (job.get("translations") or {}).get("en") or {}
    original = job.get("title") or ""
    title = english.get("title")
    if not title:
        named = [(occupations or {}).get(uri) for uri in job.get("jobCategoriesCodes") or []]
        named = next((name for name in named if name), None)
        title = f"{named[:1].upper()}{named[1:]} ({original})" if named else original
    if not tags.collar_of(title):
        return None
    description = english.get("description") or job.get("description") or ""
    description += ("\n\nPublished on EURES, the European Union's job portal, with the EURES "
                    "flag: the employer welcomes applicants from other European countries."
                    if job.get("euresFlag") else
                    "\n\nPublished on EURES, the European Union's job portal.")
    company = (job.get("employer") or {}).get("name")
    return vacancy("eures", f"eures-{code.lower()}", job["id"], title, company,
                   tags.COUNTRY_NAMES.get(code, code), description,
                   EURES_JOB.format(id=quote(str(job["id"]), safe="")),
                   posted=job.get("creationDate"))


def eures_search(code, *, period="LAST_WEEK", pages=EURES_PAGES, titles=EURES_TITLES, get=None,
                 wait=time.sleep, progress=lambda m: None, occupations=None):
    """Relevant flagged postings in one country, ten seconds between requests as robots.txt
    asks. A request still failing after five tries is skipped; a refusal (403, 429) or
    robots.txt stops, keeping what it has: (rows, report)."""
    rows, report = {}, {"pages": 0, "seen": 0}
    occupations = {} if occupations is None else occupations  # ESCO address -> English name
    if not get and not allowed(EURES_API):
        return [], {**report, "stopped": "robots.txt does not allow this page"}
    plan = [(None, page) for page in range(1, pages + 1)] + [(title, 1) for title in titles]
    flagged_done = False
    for index, (title, page) in enumerate(plan):
        if title is None and flagged_done:
            continue
        if index:
            wait(EURES_DELAY)
        progress(f"EURES, {tags.COUNTRY_NAMES.get(code, code)}: "
                 f"{title or f'open to applicants from abroad, page {page}'} "
                 f"({len(rows)} relevant so far)")
        try:
            data = eures_call(eures_query(code, page, period, title), get, wait=wait)
            jobs_ = data.get("jvs") or []
            unnamed = sorted({uri for job in jobs_ for uri in job.get("jobCategoriesCodes") or []
                              if uri not in occupations})
            if unnamed:  # one request names every new occupation on the page
                wait(EURES_DELAY)
                named = eures_call(unnamed, get, url=EURES_LABELS, wait=wait) or {}
                occupations.update({uri: named.get(uri) or "" for uri in unnamed})
        except HTTPError as error:
            if error.code in (403, 429):  # a refusal: nothing more from EURES today
                report["stopped"] = f"EURES answered HTTP {error.code}"
                break
            report.setdefault("skipped", []).append(title or f"page {page}")
            flagged_done = flagged_done or title is None
            continue
        except (URLError, ValueError, TimeoutError, OSError, AttributeError):
            report.setdefault("skipped", []).append(title or f"page {page}")
            flagged_done = flagged_done or title is None
            continue
        report["pages"] += 1
        report["seen"] += len(jobs_)
        if title is None:
            report["flagged"] = data.get("numberRecords")
        for job in jobs_:
            row = eures_vacancy(job, code, occupations)
            if row:
                rows[row["external_id"]] = row
        if title is None and len(jobs_) < EURES_PAGE:
            flagged_done = True
    return list(rows.values()), report


def eures_run(connection_factory, countries, progress=lambda m: None, **options):
    """Search EURES in each of the candidate's European countries and store what is relevant."""
    summary = {}
    options.setdefault("occupations", {})  # names looked up once for every country
    for index, code in enumerate(c for c in countries if c in EURES_COUNTRIES):
        if index:
            (options.get("wait") or time.sleep)(EURES_DELAY)
        rows, report = eures_search(code, progress=progress, **options)
        with connection_factory() as connection:
            stored = store(connection, f"eures-{code.lower()}", rows)
        summary[code] = {**report, **{k: stored[k] for k in ("new", "changed", "unchanged")},
                         "employers": len({row["company"] for row in rows})}
        if report.get("stopped", "").startswith("EURES answered HTTP 4"):
            break
    return summary


# --- hosted boards of employers on official lists ------------------------------------------


def boards_run(connection_factory, countries, limit=40, progress=lambda m: None,
               read=None, wait=time.sleep, places=()):
    """Check up to `limit` listed employers for a hosted job board (boards.build: one request
    a second per system, stops where refused), then read every board found so far in these
    countries, smallest first, keeping only titles the candidate could do."""
    progress(f"Checking {limit} listed employers for a public job board...")
    read = read or discovery.read_url
    checked = boards.build(countries, limit=limit, fetch=read, wait=wait, places=places) if limit else {}
    seeds = sorted(boards.seeds(countries), key=lambda seed: seed["adapter"] == "workday")
    with connection_factory() as connection:
        state = discovery.states(connection)
    sizes = {}
    with closing(sponsors.connect()) as registers:
        for row in registers.execute("SELECT adapter, board, jobs FROM employer_boards"):
            sizes[(row["adapter"], row["board"])] = row["jobs"] or 0
    seeds.sort(key=lambda seed: sizes.get((seed["adapter"], seed["board"]), 0))
    summary = {"checked": checked.get("checked", 0), "found": checked.get("found", []),
               "boards": 0, "new": 0, "changed": 0, "unchanged": 0, "errors": 0}
    for seed in seeds:
        if seed["adapter"] in ("workday", "smartrecruiters"):
            continue  # the engine's daily run reads these; SmartRecruiters' robots.txt says no
        progress(f"Reading {seed['company']}'s job board...")
        rows, live, result = read_board(seed["adapter"], seed["board"], seed["company"],
                                        read=read, state=state)
        if "error" in result:
            summary["errors"] += 1
            continue
        if result.get("unchanged"):
            continue
        with connection_factory() as connection:
            stored = store_board(connection, result["board"], rows, live, result.get("etag"))
        summary["boards"] += 1
        for key in ("new", "changed", "unchanged"):
            summary[key] += stored[key]
    return summary


SOURCES = {
    "arbeitnow": {"label": "Arbeitnow (EU job API)", "key": False},
    "jobtech": {"label": "Sweden public employment service", "key": False},
    "adzuna": {"label": "Adzuna (job API, needs your free key)", "key": True},
    "boards": {"label": "Employer job boards (Greenhouse, Lever, Ashby...)", "key": False},
}


def search(connection_factory, query, sources, progress=lambda m: None):
    """Run the chosen sources and store what they find. Returns a per-source summary."""
    summary = {}
    runs = {
        "arbeitnow": lambda: arbeitnow(query),
        "jobtech": lambda: jobtech(query),
        "adzuna": lambda: adzuna(query),
    }
    for name in sources:
        if name not in runs:
            continue
        progress(f"Searching {SOURCES[name]['label']}...")
        try:
            rows = runs[name]()
        except (HTTPError, URLError, ValueError, TimeoutError, OSError) as error:
            summary[name] = {"error": str(error)[:160]}
            continue
        with connection_factory() as connection:
            summary[name] = store(connection, name if name != "jobtech" else "jobtech-se", rows)
        summary[name]["found"] = len([r for r in rows if r])
    return summary


def quote_query(text):
    return quote(text or "")


def main(argv=None):
    """Run a discovery source for the current candidate from the command line (the same code
    the dashboard's tasks run): `python -m ja.web.sources workable GB NL` or `... boards NL`."""
    import argparse  # noqa: PLC0415

    from . import fresh, state  # noqa: PLC0415

    parser = argparse.ArgumentParser()
    parser.add_argument("source", choices=("workable", "boards"))
    parser.add_argument("countries", nargs="*")
    parser.add_argument("--limit", type=int, default=40)
    args = parser.parse_args(argv)
    countries = [c.upper() for c in args.countries] or fresh.settings(state.folder())["countries"]
    say = lambda message: print(message, flush=True)  # noqa: E731
    if args.source == "workable":
        result = workable_run(state.db, countries, say)
    else:
        result = boards_run(state.db, countries, args.limit, say)
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
