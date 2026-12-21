"""Turn official employer lists into job sources.

For employers on a programme list (AIP, NB pilot, FI certified), on Canada's positive LMIA
list for the candidate's occupations, with recent Irish permits, or on the Dutch register of
recognised sponsors, look for a public careers board on the supported applicant-tracking
systems. A board counts only if it answers with at
least one vacancy located in that employer's country, which guards against a slug that
belongs to another company. Results are cached in registers.db and re-checked monthly.

The boards found so far also ship with Visaly (known_boards.json, public employer job boards
only), so a new computer searches them from its first day instead of finding them again over
months: `python -m ja.boards export` adds this computer's boards to that file.
"""

import functools
import json
import re
import sys
import time
from contextlib import closing
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit

from . import places as placenames
from . import sponsors, workday
from .market import skill_root
from .discovery import ENDPOINTS, TENANT_HOSTS, Seed, board_rows, normalize, read_url

# Systems whose board address can be tried from an employer's name. Not Workable (it throttles
# callers that ask for accounts that do not exist; its employers are found through
# web/sources.workable_search instead) and not SmartRecruiters (its API host's robots.txt
# disallows crawlers). Both stay readable as known seeds.
ADAPTERS = (
    "greenhouse",
    "lever",
    "ashby",
    "recruitee",
    "teamtailor",
    "personio",
    "personio-com",
)  # then Workday
REFUSED = {403, 429, 503}  # the system asks us to stop: no more tries there in this run
# NOC 2021 codes for project delivery and business development roles (docs/PATHWAYS.md).
ROLE_OCCUPATIONS = {"13100", "70010", "20012", "60010", "41402", "62100", "64101", "11201"}
IE_MIN_PERMITS = 5
WORKDAY_SOURCES = {"CA-LMIA", "IE", "CA-NB-CWP", "FI-CERT"}
RECHECK_SECONDS = 30 * 24 * 3600
# UK licence holders that hire through the routes office roles use; the register is too large
# (over 100,000) to check all, so they come after the other lists unless in a preferred place
GB_ROUTES = ("skilled worker", "senior or specialist worker")


def preferred(places):
    """The towns of the candidate's preferred places, lower case: a region the standards know
    (Scotland) stands for its towns, anything else for itself."""
    resolver = json.loads((skill_root() / "standards" / "market-resolver.json").read_text("utf-8"))
    regions = {"scotland": resolver["scotland_cities"], "gb sct": resolver["scotland_cities"],
               "quebec": resolver["quebec_cities"], "québec": resolver["quebec_cities"]}
    out = set()
    for place in places or ():
        name = sponsors.fold(str(place)).strip()
        if name:
            out |= {sponsors.fold(city) for city in regions.get(name, [name])}
    return out
# Names that are plainly outside office roles (most AIP designations are hospitality/retail).
OUT_OF_SCOPE = re.compile(
    r"\b(restaurant|pizza|pizzeria|hotel|motel|inn|cafe|café|coffee|bakery|deli|sushi|diner|"
    r"pub|bar|grill|salon|spa|barber|farm|farms|fisheries|seafood|daycare|childcare|"
    r"tim hortons|subway|mcdonald|a&w|wendy|burger|kitchen|catering|dental|pharmacy|"
    r"groceries|grocery|convenience|restaurants|takeout|shawarma|donair|"
    r"care facility|home care|senior care|homecare|nursing|hospitals?|meats?|beef|coaches|"
    r"security services|care|carers|taxis?|minicabs?|chauffeurs?|spar|newsagents?|off licence|"
    r"takeaways?|kebabs?|tandoori|curry|fish and chips|car wash|hand car wash|cleaning|"
    r"hairdressing|hair|beauty|nails|tyres|barbers|tattoo|foods?|dine|dining|spices|aroma|"
    r"medical practice|surgery|stores?|superstore|mini market|supermarket|cuisine)\b",
    re.IGNORECASE,
)
GENERIC = {
    "canada",
    "ireland",
    "group",
    "services",
    "solutions",
    "international",
    "global",
    "consulting",
    "and",
    "of",
    "systems",
    "technologies",
    "technology",
    "management",
    "atlantic",
    "nova",
    "scotia",
    "newfoundland",
    "labrador",
    "new",
    "brunswick",
}


def ensure(connection):
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS employer_boards (
            core TEXT NOT NULL, country TEXT NOT NULL, name TEXT NOT NULL, adapter TEXT,
            board TEXT, jobs INTEGER, checked_ts REAL NOT NULL,
            PRIMARY KEY (core, country)
        )
        """
    )


DAYS = {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
        "january", "february", "march", "april", "june", "july", "august", "september",
        "october", "november", "december"}


@functools.cache
def place_words():
    """Names of places, days and months: a board named only for one ("london", "sunday")
    belongs to whoever took the name first, not to an employer that has it in its name."""
    resolver = json.loads((skill_root() / "standards" / "market-resolver.json").read_text("utf-8"))
    out = set(DAYS) | set(placenames.ELSEWHERE)
    for names in placenames.COUNTRY_NAMES.values():
        out |= set(names)
    for cities in placenames.CITIES.values():
        out |= set(cities)
    for key in ("scotland_cities", "quebec_cities"):
        out |= {sponsors.fold(city) for city in resolver[key]}
    return {word.replace(" ", "") for word in out} | out


def same_company(employer, board_name):
    """Does a board's own name ("Databricks") belong to this employer ("Databricks Canada
    ULC")? Every distinctive word of the board's name must be in the employer's."""
    mine = {w for part in re.split(r"\s+(?:o/a|t/a|trading as)\s+", employer, flags=re.IGNORECASE)
            for w in sponsors.core(part).split()}
    # every word counts ("Wasabi Technologies" is not "Wasabi Asian Cuisine"), only a country
    # or region the board adds to its name does not ("Nasdaq Canada")
    theirs = {w for w in sponsors.core(board_name or "").split() if w not in place_words() and len(w) > 1}
    joined = "".join(sorted(mine))
    return bool(theirs) and all(w in mine or w in joined for w in theirs)


def slugs(name):
    """Likely board slugs: the trading name if any, joined and hyphenated, then a distinctive word."""
    parts = re.split(r"\s+(?:o/a|t/a|trading as)\s+", name, flags=re.IGNORECASE)
    words = [w for w in sponsors.core(parts[-1]).split() if not w.isdigit()]
    if not words:
        return []
    found = ["".join(words), "-".join(words)]
    if len(words) > 2:
        found.append("".join(words[:2]))  # "Analog Devices International" -> analogdevices
    distinctive = [w for w in words if w not in GENERIC and len(w) >= 5 and w not in place_words()]
    if len(words) > 1 and distinctive:
        found.append(distinctive[0])
    return [slug for slug in dict.fromkeys(found)
            if 2 < len(slug) <= 60 and slug not in place_words()]


def targets(connection, countries, limit, places=()):
    """Employers to probe, best evidence first, skipping ones checked in the last month.
    Employers in the candidate's preferred places (`places`, see preferred) take half of
    every batch."""
    ensure(connection)
    marks = ",".join("?" * len(countries))
    towns = preferred(places)
    rows = connection.execute(
        f"""
        SELECT e.name, e.core, e.country, e.kind, e.source, e.occupations, e.permits, e.city,
               e.route, e.rating
        FROM employers e
        LEFT JOIN employer_boards b ON b.core = e.core AND b.country = e.country
        WHERE e.country IN ({marks}) AND (b.checked_ts IS NULL OR b.checked_ts < ?)
        """,
        (*countries, time.time() - RECHECK_SECONDS),
    ).fetchall()
    # an employer on the register more than once (several routes or sites) is a larger one,
    # and one licensed to move its own staff from abroad (Senior or Specialist Worker) larger still
    size, moves = {}, set()
    for row in rows:
        if row["source"] == "GB":
            size[row["name"]] = size.get(row["name"], 0) + 1
            if "senior or specialist" in (row["route"] or "").lower():
                moves.add(row["name"])
    picked = {}
    for row in rows:
        codes = set(filter(None, (row["occupations"] or "").split(",")))
        # Programme employers count whatever they do (relocation is the aim); register holders
        # outside office work are too many to probe and rarely use these job boards.
        if OUT_OF_SCOPE.search(row["name"]) and row["kind"] != "programme":
            continue
        if row["kind"] == "programme" and (
            codes & ROLE_OCCUPATIONS or row["source"] == "CA-NB-CWP"
        ):
            rank = 0
        elif row["source"] == "CA-LMIA" and codes & ROLE_OCCUPATIONS:
            rank = 1
        elif row["source"] == "IE" and (row["permits"] or 0) >= IE_MIN_PERMITS:
            rank = 2
        elif row["kind"] == "programme" and not codes:
            rank = 3  # list without occupations (NS, imported lists)
        elif row["source"] in ("NL", "DK"):
            rank = 4  # recognised sponsors: every one may hire a highly skilled migrant
        elif row["source"] == "GB" and (row["rating"] or "").startswith("A") and \
                any(route in (row["route"] or "").lower() for route in GB_ROUTES):
            rank = 5 if row["name"] in moves else 6  # licensed sponsors on office routes
        else:
            continue
        if towns and sponsors.fold(row["city"] or "") in towns:
            rank = -1  # in a place the candidate prefers
        if rank in (-1, 5, 6) and row["source"] == "GB":
            # within a place, the larger employers first
            size[row["name"]] = size.get(row["name"], 0) + (10 if row["name"] in moves else 0)
        key = (row["name"], row["country"])
        if key not in picked or rank < picked[key][0]:
            picked[key] = (rank, -(row["permits"] or size.get(row["name"], 0)),
                           {**dict(row), "large": row["name"] in moves})
    # Take from each kind of evidence in turn, so every daily batch mixes programme employers
    # (small, rarely on these ATSs) with large permit holders (often on them).
    queues = {}
    for item in sorted(picked.values(), key=lambda item: item[:2]):
        queues.setdefault(item[0], []).append(item[2])
    mixed = queues.pop(-1, [])[:max(1, limit // 2)] if limit else []
    while len(mixed) < limit and any(queues.values()):
        for rank in sorted(queues):
            if queues[rank] and len(mixed) < limit:
                mixed.append(queues[rank].pop(0))
    return mixed


def vendor_of(adapter, url):
    """What the one-request-a-second limit is counted against: the API host, or for boards on
    their own subdomain the system's domain (every slug is a different host there)."""
    host = urlsplit(url).hostname
    return host.split(".", 1)[1] if adapter in TENANT_HOSTS else host


def probe(employer, *, fetch=read_url, wait=time.sleep, last=None, request=workday.http,
          refused=None):
    """First supported board for this employer with a vacancy in its country, or None.
    `refused` collects systems that answered 403/429/503; they are left alone afterwards."""
    last = {} if last is None else last
    refused = set() if refused is None else refused
    for slug in slugs(employer["name"]):
        for adapter in ADAPTERS:
            if adapter in TENANT_HOSTS and "_" in slug:
                continue
            url = ENDPOINTS[adapter].format(board=slug)
            host = vendor_of(adapter, url)
            if host in refused:
                continue
            pause = 1 - (time.monotonic() - last.get(host, -10))
            if pause > 0:
                wait(pause)
            last[host] = time.monotonic()
            try:
                status, _headers, payload = fetch(url, None)
                if status in REFUSED:
                    refused.add(host)
                if status != 200:
                    continue
                rows = board_rows(adapter, payload)
            except (
                ValueError,
                TypeError,
                KeyError,
                AttributeError,
                URLError,
                TimeoutError,
                OSError,
            ):
                continue
            seed = Seed(f"{adapter}:{slug}", url, adapter, employer["name"], {}, None, True)
            located = 0
            for row in rows[:200]:
                try:
                    vacancy = normalize(seed, row)
                except (ValueError, TypeError, KeyError, AttributeError):
                    continue
                place = vacancy and vacancy["structured_location"]
                if place and place["country"].upper() == employer["country"]:
                    located += 1
            if located and adapter == "greenhouse" and not owned(slug, employer["name"], fetch):
                continue  # the board has the name, but it is another company's
            if located:
                return {"adapter": adapter, "board": slug, "jobs": located}
    # Workday checks are slow (robots.txt per data centre); small Atlantic programme employers
    # almost never use it, so only larger employers get one.
    if employer.get("source") in WORKDAY_SOURCES or employer.get("large"):
        return probe_workday(employer, request=request, wait=wait)
    return None


def owned(slug, employer, fetch=read_url):
    """Greenhouse says whose board a slug is: it must be this employer's."""
    try:
        status, _headers, payload = fetch(f"https://boards-api.greenhouse.io/v1/boards/{slug}", None)
        data = payload if isinstance(payload, dict) else json.loads(payload or "{}")
        name = data.get("name") if status == 200 else None
    except (ValueError, TypeError, AttributeError, URLError, TimeoutError, OSError):
        return False
    return same_company(employer, name)


def prune(fetch=read_url, wait=time.sleep):
    """Boards found under an older, looser rule that are not the employer's: a slug the name
    no longer gives, or a Greenhouse board that names another company. They are checked again."""
    dropped = []
    with closing(sponsors.connect()) as connection, connection:
        ensure(connection)
        rows = connection.execute("SELECT core, country, name, adapter, board FROM employer_boards "
                                  "WHERE adapter IS NOT NULL AND adapter != 'workday'").fetchall()
    for row in rows:
        wrong = row["board"] not in slugs(row["name"])
        if not wrong and row["adapter"] == "greenhouse":
            wait(1)
            wrong = not owned(row["board"], row["name"], fetch)
        if wrong:
            dropped.append({"employer": row["name"], "adapter": row["adapter"], "board": row["board"]})
            with closing(sponsors.connect()) as connection, connection:
                connection.execute("UPDATE employer_boards SET adapter=NULL, board=NULL, jobs=NULL "
                                   "WHERE core=? AND country=?", (row["core"], row["country"]))
    return dropped


def probe_workday(employer, *, request=workday.http, wait=time.sleep):
    """A Workday site for this employer with postings in its country, or None."""
    try:
        found = workday.find(slugs(employer["name"]), request=request, wait=wait)
        if not found:
            return None
        located = workday.located_in(found[0], employer["country"], request=request, wait=wait)
    except (workday.Blocked, OSError, ValueError):
        return None
    return {"adapter": "workday", "board": found[0], "jobs": located} if located else None


def build(countries, *, limit=20, fetch=read_url, wait=time.sleep, request=workday.http,
          places=()):
    """Probe up to ``limit`` unchecked employers; store what was found (or not)."""
    countries = [c.upper() for c in countries]
    marker = sponsors.data_root() / ".boards-checked-v2"
    if not marker.exists():  # once: boards an older, looser rule took for the wrong employer
        prune(fetch=fetch, wait=wait)
        marker.write_text(time.strftime("%Y-%m-%d"), "utf-8")
    with closing(sponsors.connect()) as connection, connection:
        chosen = targets(connection, countries, limit, places)
    found, last, refused = [], {}, set()
    for employer in chosen:
        board = probe(employer, fetch=fetch, wait=wait, last=last, request=request,
                      refused=refused)
        with closing(sponsors.connect()) as connection, connection:
            ensure(connection)
            connection.execute(
                "INSERT OR REPLACE INTO employer_boards"
                "(core, country, name, adapter, board, jobs, checked_ts) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    employer["core"],
                    employer["country"],
                    employer["name"],
                    board and board["adapter"],
                    board and board["board"],
                    board and board["jobs"],
                    time.time(),
                ),
            )
        if board:
            found.append({"employer": employer["name"], **board})
    return {"checked": len(chosen), "found": found, **({"refused": sorted(refused)} if refused else {})}


def add(url, company, country):
    """Record a Workday (or other) job site the user found for an employer on a list."""
    board = workday.from_url(url)
    with closing(sponsors.connect()) as connection, connection:
        ensure(connection)
        connection.execute(
            "INSERT OR REPLACE INTO employer_boards"
            "(core, country, name, adapter, board, jobs, checked_ts) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (sponsors.core(company), country.upper(), company, "workday", board, None, time.time()),
        )
    return {"employer": company, "adapter": "workday", "board": board, "country": country.upper()}


KNOWN = Path(__file__).with_name("known_boards.json")


def known(countries=None, path=None):
    """The boards shipped with Visaly, in these countries (all when None). A board with no
    country counts in every one."""
    try:
        rows = json.loads((path or KNOWN).read_text("utf-8"))
    except (OSError, ValueError):
        return []
    wanted = {c.upper() for c in countries} if countries else None
    return [row for row in rows if isinstance(row, dict) and row.get("adapter") and row.get("board")
            and (wanted is None or not row.get("country") or row["country"].upper() in wanted)]


def export(path=None, seeds_file=None):
    """Add every board this computer found (registers.db), and those in a seeds.json the
    candidate keeps, to the shipped list. Returns how many boards it holds."""
    path = path or KNOWN
    found = {(row["adapter"], row["board"]): row for row in known(path=path)}
    with closing(sponsors.connect()) as connection:
        ensure(connection)
        for row in connection.execute("SELECT name, adapter, board, country FROM employer_boards"
                                      " WHERE adapter IS NOT NULL"):
            found.setdefault((row["adapter"], row["board"]), {
                "adapter": row["adapter"], "board": row["board"], "company": row["name"],
                "country": (row["country"] or "").upper()})
    if seeds_file:
        listed = json.loads(Path(seeds_file).expanduser().read_text("utf-8"))
        for seed in listed.get("boards", []) if isinstance(listed, dict) else listed:
            if isinstance(seed, dict) and seed.get("adapter") and seed.get("board"):
                found.setdefault((seed["adapter"], seed["board"]), {
                    "adapter": seed["adapter"], "board": seed["board"],
                    "company": seed.get("company") or seed.get("name") or seed["board"],
                    "country": (seed.get("country") or "").upper()})
    rows = sorted(found.values(), key=lambda row: (row["country"], row["company"].lower()))
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", "utf-8")
    return len(rows)


def seeds(countries):
    """Discovery seeds for every board found so far in these countries, on this computer or
    shipped with Visaly."""
    countries = [c.upper() for c in countries]
    with closing(sponsors.connect()) as connection:
        ensure(connection)
        marks = ",".join("?" * len(countries))
        rows = connection.execute(
            f"SELECT DISTINCT name, adapter, board FROM employer_boards"
            f" WHERE adapter IS NOT NULL AND country IN ({marks}) ORDER BY name",
            countries,
        ).fetchall()
    unique = {}
    for row in rows:
        unique.setdefault((row["adapter"], row["board"]), row["name"])
    for row in known(countries):
        unique.setdefault((row["adapter"], row["board"]), row.get("company") or row["board"])
    return [
        {"adapter": adapter, "board": board, "company": name, "auto": True}
        for (adapter, board), name in unique.items()
    ]


def progress(country, active_seconds=300):
    """How far the careers-board check has got for one country: employers checked so far,
    employers still to check, boards found, and whether a check ran in the last few minutes."""
    with closing(sponsors.connect()) as connection:
        ensure(connection)
        row = connection.execute(
            "SELECT COUNT(*) AS checked, COUNT(adapter) AS found, MAX(checked_ts) AS last "
            "FROM employer_boards WHERE country=?", (country,)).fetchone()
        left = len(targets(connection, [country], 100_000))
    return {"country": country, "checked": row["checked"], "left": left, "found": row["found"],
            "active": bool(row["last"]) and time.time() - row["last"] < active_seconds}


def status():
    with closing(sponsors.connect()) as connection:
        ensure(connection)
        row = connection.execute(
            "SELECT COUNT(*) AS checked, COUNT(adapter) AS found FROM employer_boards"
        ).fetchone()
        return dict(row)


def main(argv=None):
    """python -m ja.boards export [--seeds ~/job-apply-data/seeds.json]"""
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] != "export":
        print(main.__doc__)
        return 1
    seeds_file = argv[argv.index("--seeds") + 1] if "--seeds" in argv else None
    print(f"{export(seeds_file=seeds_file)} boards in {KNOWN}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
