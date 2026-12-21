"""Workday public job sites (``https://TENANT.wdN.myworkdayjobs.com/SITE``).

Reading: the site's own JSON endpoints, the same ones its job pages call. One search page per
role term, then a detail request only for new postings whose title is in the BD / project
delivery families and whose place is in a supported market (or unstated). Finding: each Workday
host publishes its site names in robots.txt; only sites that robots.txt allows are used.
Hosts that answer with a "Security Check" page are skipped and never worked around.
"""

import json
import re
import time
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import Request

from . import places
from .roles import resolve_family

BOARD = re.compile(
    r"(?P<tenant>[a-z0-9][a-z0-9-]{0,62})/(?P<wd>wd\d{1,3})/(?P<site>[A-Za-z0-9_-]{1,80})"
)
DATA_CENTRES = ("wd1", "wd3", "wd5", "wd12", "wd10", "wd103", "wd101", "wd105")
SEARCH_TERMS = (
    "project manager",
    "project coordinator",
    "project development",
    "programme manager",
    "business development",
    "account manager",
    "sales executive",
    "partnerships",
)
DETAILS_PER_RUN = 30
PAUSE = 3  # seconds between requests to one Workday host; faster runs trip its bot check
AVOID_SITES = re.compile(
    r"intern|campus|graduate|newgrad|research|talent|community|internal|alumni", re.IGNORECASE
)
USER_AGENT = "Rolecraft/0.1 (candidate job search)"
COUNTRY_LABEL = {
    "CA": "Canada",
    "GB": "United Kingdom",
    "IE": "Ireland",
    "NL": "Netherlands",
    "FI": "Finland",
    "FR": "France",
    "IT": "Italy",
    "CH": "Switzerland",
    "DE": "Germany",
    "SE": "Sweden",
    "NO": "Norway",
    "DK": "Denmark",
    "LU": "Luxembourg",
    "PT": "Portugal",
    "AE": "United Arab Emirates",
    "SA": "Saudi Arabia",
    "QA": "Qatar",
    "KW": "Kuwait",
    "OM": "Oman",
    "BH": "Bahrain",
}


class Blocked(Exception):
    """The host answered with a bot check; leave it alone."""


def parse_board(board):
    found = BOARD.fullmatch(board or "")
    if not found:
        raise ValueError("A Workday board is tenant/wdN/site, e.g. acme/wd3/External.")
    return found["tenant"], found["wd"], found["site"]


def host_of(tenant, wd):
    return f"https://{tenant}.{wd}.myworkdayjobs.com"


def from_url(url):
    """tenant/wdN/site from a careers URL such as https://acme.wd3.myworkdayjobs.com/en-US/External."""
    parts = urlsplit(url)
    match = re.fullmatch(r"([a-z0-9-]+)\.(wd\d{1,3})\.myworkdayjobs\.com", parts.hostname or "")
    path = [p for p in parts.path.split("/") if p and not re.fullmatch(r"[a-z]{2}-[A-Z]{2}", p)]
    if parts.scheme != "https" or not match or not path:
        raise ValueError(
            "Give the https://TENANT.wdN.myworkdayjobs.com/SITE address of the job site."
        )
    return f"{match[1]}/{match[2]}/{path[0]}"


def http(url, payload=None, opener=None, accept="application/json"):
    """(status, parsed JSON or text). Raises Blocked on a bot check page."""
    from .discovery import RedirectBlocked, build_opener

    data = json.dumps(payload).encode() if payload is not None else None
    request = Request(
        url,
        data=data,
        method="POST" if data else "GET",
        headers={
            "User-Agent": USER_AGENT,
            "Accept": accept,
            **({"Content-Type": "application/json"} if data else {}),
        },
    )
    opener = opener or build_opener(RedirectBlocked)
    try:
        with opener.open(request, timeout=15) as response:
            body = response.read(8_000_001)
            status = response.status
    except HTTPError as error:
        with error:
            body, status = error.read(200_000), error.code
    if len(body) > 8_000_000:
        raise ValueError("Workday response exceeded 8 MB.")
    text = body.decode("utf-8", errors="replace")
    if status == 429 and "Security Check" in text:
        raise Blocked(urlsplit(url).hostname)
    try:
        return status, json.loads(text)
    except ValueError:
        return status, text


def sites(tenant, wd, request=http):
    """Job-site names this Workday host allows crawlers to read, best first."""
    status, text = request(f"{host_of(tenant, wd)}/robots.txt", accept="text/plain")
    if status != 200 or not isinstance(text, str):
        return []
    disallowed = set(re.findall(r"(?im)^disallow:\s*/([^/\s]+)/", text))
    names = re.findall(r"(?im)^sitemap:\s*https://[^/]+/([^/\s]+)/sitemap\.xml", text)
    names += re.findall(r"(?im)^allow:\s*/([^/\s]+)/", text)
    usable = [n for n in dict.fromkeys(names) if n not in disallowed and not AVOID_SITES.search(n)]
    return sorted(usable, key=lambda n: (not re.search(r"extern|career", n, re.IGNORECASE), len(n)))


def find(slugs, request=http, wait=None):
    """First readable Workday site for these tenant guesses: (board, total jobs) or None."""
    wait = wait or time.sleep
    for tenant in slugs:
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", tenant):
            continue
        for wd in DATA_CENTRES:
            wait(0.3)
            try:
                names = sites(tenant, wd, request)
            except (Blocked, OSError, ValueError):
                continue  # a bot-checked or missing data centre: try the next one, never push
            for site in names[:2]:
                try:
                    status, payload = request(
                        f"{host_of(tenant, wd)}/wday/cxs/{tenant}/{site}/jobs",
                        {"appliedFacets": {}, "limit": 1, "offset": 0, "searchText": ""},
                    )
                except (Blocked, OSError, ValueError):
                    continue
                if status == 200 and isinstance(payload, dict) and payload.get("total"):
                    return f"{tenant}/{wd}/{site}", payload["total"]
            if names:
                return None  # the tenant lives here; no readable site
    return None


def located_in(board, country, request=http, wait=None):
    """How many listed postings on this site resolve to ``country`` (searching its name)."""
    wait = wait or time.sleep
    tenant, wd, site = parse_board(board)
    wait(PAUSE)
    status, payload = request(
        f"{host_of(tenant, wd)}/wday/cxs/{tenant}/{site}/jobs",
        {
            "appliedFacets": {},
            "limit": 20,
            "offset": 0,
            "searchText": COUNTRY_LABEL.get(country, country),
        },
    )
    if status != 200 or not isinstance(payload, dict):
        return 0
    found = 0
    for posting in payload.get("jobPostings") or []:
        place = places.resolve(posting.get("locationsText") or "")
        found += bool(place and place["country"] == country)
    return found


def label(info):
    place = info.get("location") or ""
    country = ((info.get("jobRequisitionLocation") or {}).get("country") or {}).get("alpha2Code")
    country = country or ""
    name = COUNTRY_LABEL.get(country.upper())
    if name and name.casefold() not in place.casefold():
        return f"{place}, {name}" if place else name
    return place


def worth_reading(posting):
    """Skip a detail request for titles outside the role families or places outside the markets.

    Workday search is fuzzy ("project manager" also returns engineers), so the title check
    saves most requests.
    """
    if resolve_family(posting.get("title") or "")[0] is None:
        return False
    where = posting.get("locationsText") or ""
    if not where or re.search(r"\d+\s+locations", where, re.IGNORECASE) or places.is_remote(where):
        return True
    return places.resolve(where) is not None


def collect(board, known=None, request=http, wait=None, terms=SEARCH_TERMS):
    """Rows for discovery.normalize: one search page per role term, details for new postings.

    ``known`` maps external id -> stored vacancy row (reused without a detail request).
    Returns (rows, complete).
    """
    wait = wait or time.sleep
    tenant, wd, site = parse_board(board)
    base = f"{host_of(tenant, wd)}/wday/cxs/{tenant}/{site}"
    known = known or {}
    paths, complete = {}, True
    for term in terms:
        wait(PAUSE)
        status, payload = request(
            f"{base}/jobs", {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": term}
        )
        if status != 200 or not isinstance(payload, dict):
            complete = False
            continue
        for posting in payload.get("jobPostings") or []:
            path = posting.get("externalPath")
            if isinstance(path, str) and path.startswith("/job/") and worth_reading(posting):
                paths.setdefault(path, posting.get("title"))
    rows, details = [], 0
    for path, listed_title in paths.items():
        external = path.rsplit("/", 1)[-1]
        if external in known:
            rows.append(known[external])
            continue
        if details >= DETAILS_PER_RUN:
            complete = False
            continue
        details += 1
        wait(PAUSE)
        status, payload = request(f"{base}{quote(path)}")
        info = payload.get("jobPostingInfo") if isinstance(payload, dict) else None
        if status != 200 or not isinstance(info, dict) or not info.get("canApply", True):
            continue
        rows.append(
            {
                "id": external,
                "title": info.get("title") or listed_title,
                "location": label(info),
                "description": info.get("jobDescription") or "",
                "url": info.get("externalUrl") or f"{host_of(tenant, wd)}/{site}{path}",
            }
        )
    return rows, complete
