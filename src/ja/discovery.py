import functools
import json
import re
import sqlite3
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree

from . import places, routes, sponsors, workday
from .inputs import digest, encode, read_job, text
from .market import resolve_market
from .roles import resolve_family, title_bridge_bonus

ENDPOINTS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/{board}?mode=json",
    "lever-eu": "https://api.eu.lever.co/v0/postings/{board}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{board}",
    "smartrecruiters": "https://api.smartrecruiters.com/v1/companies/{board}/postings?limit=100",
    "recruitee": "https://{board}.recruitee.com/api/offers/",
    "workable": "https://apply.workable.com/api/v1/widget/accounts/{board}?details=true",
    # Public feeds every tenant publishes for job sites (XML, no key):
    "teamtailor": "https://{board}.teamtailor.com/jobs.rss",
    "personio": "https://{board}.jobs.personio.de/xml?language=en",
    "personio-com": "https://{board}.jobs.personio.com/xml?language=en",
}
# Boards that live on their own subdomain: the slug is a host label (no underscore).
TENANT_HOSTS = {"recruitee", "teamtailor", "personio", "personio-com"}
XML_FEEDS = {"teamtailor", "personio", "personio-com"}
TT = "{https://teamtailor.com/locations}"
BOARD = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,119}")
SPONSOR_DENIAL = re.compile(
    r"\b(?:unable to (?:offer |provide )?(?:visa )?sponsor(?:ship)?|"
    r"(?:cannot|can not|will not|do not|don't) (?:offer |provide )?(?:visa )?sponsor(?:ship)?|"
    r"(?:visa |immigration )?sponsorship (?:is )?not (?:available|offered|provided)|"
    r"without (?:requiring )?(?:current or future )?(?:visa |immigration )?sponsorship|"
    r"no (?:visa |immigration )?sponsorship|"
    r"ne (?:fournissons|proposons) pas de parrainage|"
    r"geen visumsponsoring|kein visumsponsoring|"
    r"must (?:already )?(?:have|hold) (?:the |an? )?(?:full |unrestricted |existing )?"
    r"(?:right|authori[sz]ation|permission) to work|"
    r"(?:existing|current|valid) (?:\w+ )?work (?:authori[sz]ation|permit|rights?) (?:is )?required|"
    r"only (?:accept(?:ing)? )?(?:applications from )?candidates (?:who are )?(?:currently )?"
    r"(?:based|residing|located|living) in|"
    # Gulf roles kept for citizens (Emiratisation, Saudisation and the like)
    r"(?:emirati|uae|saudi|qatari|kuwaiti|omani|bahraini|gcc) nationals? only|"
    r"only (?:open to |for )?(?:emirati|uae|saudi|qatari|kuwaiti|omani|bahraini|gcc) nationals|"
    r"(?:emirati[sz]ation|saudi[sz]ation|qatari[sz]ation|omani[sz]ation|kuwaiti[sz]ation|"
    r"bahraini[sz]ation) (?:role|position|vacancy|programme|program|opportunity))\b",
    re.IGNORECASE,
)
SPONSOR_OFFER = re.compile(
    r"\b(?:(?:visa|work visa|immigration|skilled worker visa) sponsorship (?:is )?"
    r"(?:available|offered|provided)|"
    r"we (?:offer|provide) (?:work )?visa sponsorship|"
    r"we (?:can|will) sponsor (?:a |eligible |successful )?(?:work visas?|candidates?)|"
    r"(?:visa|work permit|immigration) support (?:is )?(?:available|offered|provided)|"
    r"(?:we )?(?:offer|provide) (?:visa|work permit|immigration) support|"
    r"international (?:applicants|candidates) (?:are )?welcome|"
    r"open to (?:overseas|international) (?:applicants|candidates))\b",
    re.IGNORECASE,
)
CONDITIONAL = re.compile(
    r"\b(?:may|might|case.by.case|exceptional|check whether|not guaranteed|subject to)\b",
    re.IGNORECASE,
)


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "template"}:
            self.hidden_depth += 1
        elif not self.hidden_depth and tag in {"br", "p", "li", "div", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "template"} and self.hidden_depth:
            self.hidden_depth -= 1
        elif not self.hidden_depth and tag in {"p", "li", "div"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden_depth:
            self.parts.append(data)


def plain(value):
    parser = PlainText()
    parser.feed(value or "")
    return "\n".join(
        line for raw in "".join(parser.parts).splitlines() if (line := " ".join(raw.split()))
    )


class RedirectBlocked(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HTTPError(req.full_url, code, "Feed redirect blocked", headers, fp)


def read_url(url, etag):
    request = Request(
        url,
        headers={
            "User-Agent": "Rolecraft/0.1 (candidate job search)",
            "Accept": "application/json, application/rss+xml;q=0.9, application/xml;q=0.9",
            **({"If-None-Match": etag} if etag else {}),
        },
    )
    try:
        with build_opener(RedirectBlocked).open(request, timeout=15) as response:
            content = response.read(16_000_001)
            if len(content) > 16_000_000:
                raise ValueError("Job board response exceeded 16 MB.")
            try:
                return response.status, response.headers, json.loads(content)
            except ValueError:  # an XML feed (Teamtailor, Personio): parsed by board_rows
                return response.status, response.headers, content.decode("utf-8", "replace")
    except HTTPError as error:
        with error:
            return error.code, error.headers, None


def safe_url(value):
    address = urlsplit(text(value, "Vacancy URL", 1500))
    if (
        address.scheme != "https"
        or not address.hostname
        or address.username is not None
        or address.password is not None
        or address.port not in (None, 443)
    ):
        raise ValueError("A vacancy requires an HTTPS application URL.")
    return address.geturl()


def canonical_url(value):
    parts = urlsplit(value)
    query = [
        (key, item)
        for key, item in parse_qsl(parts.query)
        if not key.lower().startswith("utm_") and key.lower() not in {"source", "ref", "gh_src"}
    ]
    return urlunsplit(
        ("https", parts.hostname, parts.path.rstrip("/"), urlencode(sorted(query)), "")
    )


@functools.lru_cache(maxsize=4096)
def employer_signals(company, country, region=None):
    """Programme and register evidence for this employer (see sponsors.signals)."""
    try:
        return sponsors.signals(company, country, region)
    except sqlite3.Error:
        return {"programme": None, "register": None}


def register_evidence(company, country):
    """Official register match for this employer, in the seed evidence shape, or None."""
    found = employer_signals(company, country)["register"]
    if not found:
        return None
    return {key: found[key] for key in ("employer", "source", "checked")}


register_evidence.cache_clear = employer_signals.cache_clear

# Ranking tiers (docs/PATHWAYS.md §1). Lower is better; D (explicit denial) is excluded.
TIERS = {
    1: "Programme employer and the ad offers sponsorship",
    2: "Employer designated in a government immigration programme",
    3: "The ad offers visa sponsorship",
    4: "Employer on an official sponsor or permit register",
    5: "No sponsorship signal",
}


# Gulf states: every foreign hire works on a visa the employer arranges, so a job there that is
# not kept for citizens counts like a job at a registered sponsor.
GULF_RULE = (
    "Gulf employers arrange the work visa of every foreign hire, and the ad does not keep the "
    "role for citizens."
)


def classify_sponsorship(description, register=None, programme=None, country=None):
    sentences = [
        part.strip() for part in re.split(r"[\n]+|(?<=[.!?])\s+", description) if part.strip()
    ]
    for part in sentences:
        if SPONSOR_DENIAL.search(part):
            return {"category": "D", "tier": None, "evidence": part, "kind": "posting"}
    offer = next(
        (part for part in sentences if SPONSOR_OFFER.search(part) and not CONDITIONAL.search(part)),
        None,
    )
    extra = {"programme": programme} if programme else {}
    if offer:
        return {
            "category": "A",
            "tier": 1 if programme else 3,
            "evidence": offer,
            "kind": "posting",
            **extra,
        }
    if programme:
        return {
            "category": "B",
            "tier": 2,
            "evidence": programme,
            "kind": "employer_programme",
            **extra,
        }
    if register:
        return {"category": "B", "tier": 4, "evidence": register, "kind": "employer_register"}
    if (country or "").upper() in places.GULF:
        return {"category": "B", "tier": 4, "evidence": GULF_RULE, "kind": "country_rule"}
    return {"category": "C", "tier": 5, "evidence": None, "kind": "unspecified"}


def tier_of(sponsorship):
    """Tier of a stored classification; vacancies stored before tiers map from the category."""
    return sponsorship.get("tier") or {"A": 3, "B": 4, "C": 5}.get(sponsorship["category"])


@dataclass(frozen=True)
class Seed:
    id: str
    url: str
    adapter: str
    company: str
    locations: dict
    register: dict | None
    auto: bool = False


def read_seed(raw):
    if not isinstance(raw, dict):
        raise TypeError("Each board seed must be an object.")
    adapter = raw.get("adapter")
    if adapter not in ENDPOINTS and adapter != "workday":
        raise ValueError("Select a supported public board adapter.")
    board = text(raw.get("board"), "Board slug", 160)
    if adapter == "workday":
        tenant, wd, site = workday.parse_board(board)
        url = f"{workday.host_of(tenant, wd)}/wday/cxs/{tenant}/{site}/jobs"
    elif not BOARD.fullmatch(board) or (adapter in TENANT_HOSTS and "_" in board):
        raise ValueError("Invalid public board slug.")
    else:
        url = ENDPOINTS[adapter].format(board=board)
    company = text(raw.get("company"), "Board employer", 120)
    locations = raw.get("locations", {})
    if not isinstance(locations, dict):
        raise TypeError("Seed locations must map raw board labels to structured locations.")
    for label, location in locations.items():
        text(label, "Board location label", 240)
        if not isinstance(location, dict) or set(location) - {
            "city",
            "country",
            "region",
            "language",
        }:
            raise ValueError("A seed location accepts city, country, region and language.")
        if not re.fullmatch(r"[A-Za-z]{2}", text(location.get("country"), "Country", 2)):
            raise ValueError("Supply a two-letter country code for each seed location.")
        text(location.get("city"), "City", 100)
        text(location.get("language"), "Language", 15)
    register = raw.get("register")
    if register is not None:
        if not isinstance(register, dict) or set(register) != {"employer", "source", "checked"}:
            raise ValueError(
                "Register evidence requires employer, official source and checked date."
            )
        source = safe_url(register["source"])
        if urlsplit(source).hostname not in {*sponsors.ALLOWED_HOSTS, "gov.uk", "www.ind.nl"}:
            raise ValueError("Register evidence must link to an official public register.")
        datetime.fromisoformat(register["checked"])
        if register["employer"].casefold().strip() != company.casefold():
            raise ValueError("Register evidence requires an exact employer match.")
    return Seed(
        f"{adapter}:{board}",
        url,
        adapter,
        company,
        locations,
        register,
        bool(raw.get("auto")),
    )


def day(value):
    """A posting's date as YYYY-MM-DD from what a board gives: ISO text, or seconds or
    milliseconds since 1970. None when it is missing or not a date."""
    if value in (None, "", 0):
        return None
    try:
        if isinstance(value, (int, float)) or str(value).isdigit():
            number = float(value)
            stamp = datetime.fromtimestamp(number / 1000 if number > 1e11 else number, UTC)
        else:
            stamp = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00")[:32])
        return stamp.date().isoformat() if 2000 <= stamp.year <= 2100 else None
    except (ValueError, OverflowError, OSError):
        return None


POSTED_KEYS = ("first_published", "publishedAt", "published_at", "releasedDate", "createdAt",
               "created_at", "datePosted", "updated_at")
CLOSES_KEYS = ("closes_at", "close_at", "applicationDeadline", "application_deadline",
               "validThrough", "expires_at")


def dates_of(row):
    """When the employer posted the job and when it closes, where the board says."""
    first = lambda keys: next((d for d in (day(row.get(k)) for k in keys) if d), None)  # noqa: E731
    return {"posted_at": first(POSTED_KEYS), "closes_at": first(CLOSES_KEYS)}


def feed_rows(adapter, payload):
    """Postings of an XML feed as plain rows (id, title, description, url, location)."""
    if not isinstance(payload, str) or "<!DOCTYPE" in payload[:300].upper():
        raise TypeError("Unexpected feed response.")  # DTDs are never read
    try:
        root = ElementTree.fromstring(payload)
    except ElementTree.ParseError as error:
        raise ValueError("The job feed is not valid XML.") from error
    text_of = lambda node, tag: (node.findtext(tag) or "").strip()  # noqa: E731
    rows = []
    if adapter == "teamtailor":
        if root.tag != "rss":
            raise TypeError("Unexpected Teamtailor feed.")
        for item in root.iter("item"):
            spots = [
                ", ".join(filter(None, (text_of(place, f"{TT}city"), text_of(place, f"{TT}country"))))
                for place in item.iter(f"{TT}location")
            ]
            rows.append(
                {
                    "id": text_of(item, "guid") or text_of(item, "link"),
                    "title": text_of(item, "title"),
                    "description": text_of(item, "description"),
                    "url": text_of(item, "link"),
                    "location": next(filter(None, spots), ""),
                    "workplace": text_of(item, "remoteStatus"),
                }
            )
        return rows
    if root.tag != "workzag-jobs":
        raise TypeError("Unexpected Personio feed.")
    for position in root.iter("position"):
        parts = [
            f"{text_of(block, 'name')}\n{text_of(block, 'value')}"
            for block in position.iter("jobDescription")
        ]
        rows.append(
            {
                "id": text_of(position, "id"),
                "title": text_of(position, "name"),
                "description": "\n".join(parts) or text_of(position, "jobDescriptionCombined"),
                "url": text_of(position, "applyUrl"),
                "location": text_of(position, "office"),
            }
        )
    return rows


def board_rows(adapter, payload):
    if adapter in XML_FEEDS:
        return feed_rows(adapter, payload)
    if adapter.startswith("lever"):
        if not isinstance(payload, list):
            raise ValueError("Unexpected Lever board response.")
        return payload
    if not isinstance(payload, dict):
        raise TypeError("Unexpected board response.")
    field = {"recruitee": "offers", "smartrecruiters": "content"}.get(adapter, "jobs")
    rows = payload.get(field)
    if not isinstance(rows, list):
        raise TypeError(f"Board response did not contain a {field} list.")
    return rows


def normalize(seed, row):
    adapter = seed.adapter
    location = row.get("location", "")
    description = (
        row.get("descriptionPlain") or row.get("descriptionHtml") or row.get("description", "")
    )
    title = row.get("title")
    url = row.get("applyUrl") or row.get("jobUrl") or row.get("url")
    external = row.get("id") or row.get("shortcode")
    if adapter == "greenhouse":
        if not row.get("internal_job_id"):
            return None
        location = location.get("name", "") if isinstance(location, dict) else location
        description = row.get("content", "")
        url = row.get("absolute_url")
    elif adapter.startswith("lever"):
        location = (row.get("categories") or {}).get("location", "")
        title = row.get("text")
        description = "\n".join(
            filter(
                None,
                (
                    row.get("descriptionPlain"),
                    row.get("additionalPlain"),
                    *(item.get("content") for item in row.get("lists", [])),
                ),
            )
        )
        url = row.get("applyUrl") or row.get("hostedUrl")
    elif adapter == "ashby":
        if row.get("isListed") is False:
            return None
        external = external or url
    elif adapter == "recruitee":
        url = row.get("careers_apply_url") or row.get("careers_url") or row.get("url")
        location = location or row.get("city", "")
        description = "\n".join(filter(None, (description, row.get("requirements"))))
    elif adapter == "smartrecruiters":
        title = row.get("name")
        loc = location if isinstance(location, dict) else {}
        location = ", ".join(filter(None, (loc.get("city"), loc.get("region"), loc.get("country"))))
        # The list endpoint omits requirements and sponsorship wording.
        url = f"https://careers.smartrecruiters.com/{seed.id.split(':', 1)[1]}/{external}"
    elif adapter == "workable":
        location = ", ".join(filter(None, (row.get("city"), row.get("state"), row.get("country"))))
        external = row.get("shortcode") or external
    elif adapter.startswith("personio") and not url:
        host = urlsplit(seed.url).hostname
        url = f"https://{host}/job/{external}"
    if isinstance(location, dict):
        location = ", ".join(filter(None, (location.get("city"), location.get("country"))))
    if not isinstance(location, str):
        raise TypeError("Vacancy location is not text.")
    if not external:
        raise ValueError("Vacancy lacks a stable posting ID.")
    body = plain(description)[:45_000]
    apply_url = safe_url(url)
    normalized_location = seed.locations.get(location.strip())
    if normalized_location is None and seed.auto:
        normalized_location = places.resolve(location, body)
    evidence_register, programme = seed.register, None
    if evidence_register and normalized_location:
        host = urlsplit(evidence_register["source"]).hostname
        country = normalized_location["country"].upper()
        expected = (
            "GB"
            if host.endswith("gov.uk")
            else "NL"
            if host.endswith("ind.nl")
            else "DK"
            if host.endswith("nyidanmark.dk")
            else country
        )
        if country != expected:
            evidence_register = None
    if normalized_location:
        found = employer_signals(
            seed.company, normalized_location["country"].upper(), normalized_location.get("region")
        )
        programme = found["programme"]
        if not evidence_register and found["register"]:
            evidence_register = {
                key: found["register"][key] for key in ("employer", "source", "checked")
            }
    else:
        evidence_register = None
    return {
        "source": adapter,
        "board": seed.id,
        "external_id": str(external),
        "title": text(title, "Vacancy title", 180),
        "company": seed.company,
        "location": location.strip(),
        "structured_location": normalized_location,
        "description": body,
        "apply_url": apply_url,
        "canonical_url": canonical_url(apply_url),
        "sponsorship": classify_sponsorship(
            body,
            evidence_register,
            programme,
            normalized_location["country"] if normalized_location else None,
        ),
        "remote": places.is_remote(location, body) or row.get("workplace") == "fully",
        **dates_of(row),
    }


def retry_at(headers, status):
    value = headers.get("Retry-After")
    if value:
        try:
            return max(time.time(), parsedate_to_datetime(value).timestamp())
        except (ValueError, TypeError):
            if value.isdecimal():
                return time.time() + int(value)
    return time.time() + (86_400 if status == 403 else 60)


def fetch_batches(raw_seeds, fetch_state, fetch=read_url, wait=time.sleep):
    if not isinstance(raw_seeds, list) or not raw_seeds:
        raise ValueError("Provide a nonempty boards list.")
    seeds = [read_seed(raw) for raw in raw_seeds]
    if len({seed.id for seed in seeds}) != len(seeds):
        raise ValueError("Board seeds must be unique.")
    last_request = {}
    restricted_hosts = dict(fetch_state["limits"])
    for seed in seeds:
        host = urlsplit(seed.url).hostname
        if time.time() < restricted_hosts.get(host, 0):
            yield seed, {"error": "board_backoff"}
            continue
        pause = 1 - (time.monotonic() - last_request.get(host, -10))
        if pause > 0:
            wait(pause)
        last_request[host] = time.monotonic()
        if seed.adapter == "workday":
            yield seed, workday_batch(seed, fetch_state, restricted_hosts, host)
            continue
        try:
            status, headers, payload = fetch(seed.url, fetch_state["etags"].get(seed.id))
            if status in {403, 429, 503}:
                until = retry_at(headers, status)
                restricted_hosts[host] = until
                yield seed, {"error": f"HTTP {status}", "host": host, "retry_at": until}
                continue
            if status == 304:
                yield seed, {"unchanged": True}
                continue
            if status != 200:
                yield seed, {"error": f"HTTP {status}"}
                continue
            rows = board_rows(seed.adapter, payload)
            verified = [vacancy for row in rows if (vacancy := normalize(seed, row)) is not None]
            complete = not (
                seed.adapter == "smartrecruiters"
                and payload.get("totalFound", len(rows)) > len(rows)
            )
            yield seed, {"vacancies": verified, "etag": headers.get("ETag"), "complete": complete}
        except (ValueError, TypeError, KeyError, AttributeError, URLError, TimeoutError) as error:
            yield seed, {"error": str(error)}


def workday_batch(seed, fetch_state, restricted_hosts, host, request=None):
    """Read a Workday site; see workday.collect. Bot-checked hosts back off for a week."""
    known = fetch_state.get("known", {}).get(seed.id, {})
    try:
        rows, complete = workday.collect(
            seed.id.split(":", 1)[1], known, **({"request": request} if request else {})
        )
    except workday.Blocked:
        until = time.time() + 7 * 24 * 3600
        restricted_hosts[host] = until
        return {"error": "Workday security check", "host": host, "retry_at": until}
    except (ValueError, TypeError, KeyError, URLError, TimeoutError, OSError) as error:
        return {"error": str(error)[:200]}
    verified = []
    for row in rows:
        try:
            vacancy = normalize(seed, row)
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
        if vacancy is not None:
            verified.append(vacancy)
    return {"vacancies": verified, "etag": None, "complete": complete}


def persist(connection, batches):
    checked = now()
    summaries = []
    for seed, batch in batches:
        result = {"board": seed.id, "new": 0, "changed": 0, "unchanged": 0, "expired": 0}
        if "error" in batch:
            result["error"] = batch["error"]
            if "retry_at" in batch:
                connection.execute(
                    "INSERT INTO board_limits(host, retry_at) VALUES (?, ?) "
                    "ON CONFLICT(host) DO UPDATE SET retry_at=MAX(retry_at, excluded.retry_at)",
                    (batch["host"], batch["retry_at"]),
                )
        elif batch.get("unchanged"):
            result["not_modified"] = True
        else:
            connection.execute(
                "INSERT INTO board_fetches(board, etag, checked_at) VALUES (?, ?, ?) "
                "ON CONFLICT(board) DO UPDATE SET etag=excluded.etag, checked_at=excluded.checked_at",
                (seed.id, batch["etag"], checked),
            )
            seen = set()
            for vacancy in batch["vacancies"]:
                external = vacancy["external_id"]
                key = "V-" + digest([seed.id, external])[:16]
                seen.add(key)
                existing = connection.execute(
                    "SELECT content_hash FROM vacancies WHERE id = ?",
                    (key,),
                ).fetchone()
                revision = digest(vacancy)
                change = (
                    "new"
                    if existing is None
                    else ("unchanged" if existing["content_hash"] == revision else "changed")
                )
                result[change] += 1
                connection.execute(
                    "INSERT INTO vacancies(id, board, external_id, content_hash, vacancy_json, first_seen, last_seen)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
                    "content_hash=excluded.content_hash, vacancy_json=excluded.vacancy_json, "
                    "last_seen=excluded.last_seen, missed_runs=0",
                    (key, seed.id, external, revision, encode(vacancy), checked, checked),
                )
            if batch["complete"]:
                prior = connection.execute(
                    "SELECT id, missed_runs FROM vacancies WHERE board=? AND missed_runs < 2",
                    (seed.id,),
                ).fetchall()
                missing = [row for row in prior if row["id"] not in seen]
                connection.executemany(
                    "UPDATE vacancies SET missed_runs=missed_runs+1 WHERE id=?",
                    [(row["id"],) for row in missing],
                )
                result["expired"] = sum(row["missed_runs"] == 1 for row in missing)
        summaries.append(result)
    return summaries


def states(connection):
    return {
        "etags": {
            row["board"]: row["etag"] for row in connection.execute("SELECT * FROM board_fetches")
        },
        "limits": {
            row["host"]: row["retry_at"] for row in connection.execute("SELECT * FROM board_limits")
        },
        "known": known_workday(connection),
    }


def known_workday(connection):
    """Stored Workday postings per board, so a run only fetches details for new ones."""
    known = {}
    for row in connection.execute(
        "SELECT board, external_id, vacancy_json FROM vacancies"
        " WHERE board LIKE 'workday:%' AND missed_runs < 2"
    ):
        data = json.loads(row["vacancy_json"])
        known.setdefault(row["board"], {})[row["external_id"]] = {
            "id": row["external_id"],
            "title": data["title"],
            "location": data["location"],
            "description": data["description"],
            "url": data["apply_url"],
        }
    return known


def shortlist(
    connection,
    allow_unspecified=False,
    limit=15,
    candidate=None,
    *,
    remote_only=False,
    roles_only=True,
    remote_market=None,
):
    """Rank open vacancies: sponsorship tier first, then route flags, then role fit.

    Only an explicit "no sponsorship" (D) is excluded. Unspecified ads (tier 5) need
    ``allow_unspecified``. In ``remote_only`` mode only remote vacancies count and no visa
    signal is needed; ``remote_market`` (a country code) sets the CV conventions for remote
    ads that name no country. ``roles_only`` keeps titles in the candidate's role families.
    """
    rows = connection.execute(
        "SELECT * FROM vacancies WHERE missed_runs < 2 ORDER BY id"
    ).fetchall()
    accepted = []
    rejected = []
    seen = set()
    for row in rows:
        data = json.loads(row["vacancy_json"])
        reason = None
        remote = data.get("remote", places.is_remote(data.get("location", ""), data["description"]))
        if remote_only and remote and remote_market and not data["structured_location"]:
            data["structured_location"] = {
                "country": remote_market.upper(),
                "city": "Remote",
                "language": "en",
            }
        if not data["structured_location"]:
            reason = "MARKET_UNRESOLVED"
        else:
            try:
                job = {**data["structured_location"], "title": data["title"]}
                resolve_market(job)
            except ValueError as error:
                reason = str(error).split(":", 1)[0]
        if not data["description"]:
            reason = reason or "DESCRIPTION_UNAVAILABLE"
        if roles_only and resolve_family(data["title"])[0] is None:
            reason = reason or "ROLE_OUT_OF_SCOPE"
        sponsorship = data["sponsorship"]
        tier = tier_of(sponsorship)
        if remote_only:
            reason = reason or (None if remote else "NOT_REMOTE")
        elif sponsorship["category"] == "D" or (tier == 5 and not allow_unspecified):
            reason = reason or f"SPONSOR_{sponsorship['category']}"
        if reason:
            rejected.append({"vacancy_id": row["id"], "reason": reason})
            continue
        country = (data["structured_location"] or {}).get("country", "")
        flags = [] if remote_only else routes.flags(country, data["title"], data["description"])
        accepted.append(
            {
                "vacancy_id": row["id"],
                "title": data["title"],
                "company": data["company"],
                "location": data["structured_location"],
                "sponsorship": sponsorship,
                "tier": tier,
                "tier_label": TIERS.get(tier),
                "route_flags": flags,
                "remote": remote,
                "url": data["apply_url"],
                "canonical_url": data["canonical_url"],
                "title_bridge_bonus": title_bridge_bonus(data["title"], candidate)
                if candidate
                else 0,
            }
        )
    accepted.sort(
        key=lambda item: (
            0 if remote_only else item["tier"],
            len(item["route_flags"]),
            -item["title_bridge_bonus"],
            item["company"],
            item["title"],
        )
    )
    picks = []
    for item in accepted:
        key = item.pop("canonical_url")
        if key in seen:
            rejected.append({"vacancy_id": item["vacancy_id"], "reason": "DUPLICATE"})
            continue
        seen.add(key)
        picks.append(item)
    return {"vacancies": picks[:limit], "eligible": len(picks), "rejected": rejected}


def vacancy(connection, vacancy_id):
    row = connection.execute("SELECT * FROM vacancies WHERE id = ?", (vacancy_id,)).fetchone()
    if row is None:
        raise ValueError("Unknown vacancy ID.")
    return row, json.loads(row["vacancy_json"])


def enrich(connection, vacancy_id, extraction):
    row, data = vacancy(connection, vacancy_id)
    if row["missed_runs"] >= 2 or not data["structured_location"] or not data["description"]:
        raise ValueError("The vacancy is expired or needs a verified location and description.")
    if data["sponsorship"]["category"] == "D":
        raise ValueError("The vacancy explicitly excludes sponsorship.")
    fields = {
        key: extraction[key]
        for key in (
            "requirements",
            "hiring_problem",
            "recipient",
            "reference",
            "letter_date",
            "company_fact",
            "accepts_english",
            "languages_required",
            "public_sector_form",
            "english_only",
            "client_facing",
        )
        if key in extraction
    }
    structured = read_job(
        {
            **data["structured_location"],
            **fields,
            "source": data["source"],
            "external_id": f"{vacancy_id}-{row['content_hash'][:12]}",
            "title": data["title"],
            "company": data["company"],
            "apply_url": data["apply_url"],
        }
    )
    return structured
