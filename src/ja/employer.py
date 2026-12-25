"""Find where to apply when a job board lists a job but names no way to apply: the employer's
own website, this job on their careers page (or the hiring system it uses), and the email
address they take applications at.

1. Their website, guessed from the name they trade under (hatchedanalytics.com, hatched.ie, ...)
   and their careers board on the common hiring systems (Personio, Teamtailor, Recruitee, ...),
   each kept only when the page carries their name. No AI and no search engine.
2. When that finds nothing, the candidate's writer looks the employer up with its own web search,
   and every address it names is read here before it is used.
3. The site's careers and contact pages and their hiring board: this job there, by its title,
   and the email addresses shown.

Only public pages are read. Everything found says where it was found, so the candidate can
check it; an email address found this way is never sent to without the candidate reading it.
"""

import html
import ipaddress
import re
import socket
import ssl
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

AGENT = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 "
                       "(KHTML, like Gecko) Version/17.0 Safari/605.1.15",
         "Accept-Language": "en"}
LEGAL = re.compile(r"\b(limited|ltd|llc|llp|plc|inc|incorporated|gmbh|ag|bv|b\.v|nv|sa|sas|sarl|"
                   r"srl|spa|s\.p\.a|sl|oy|ab|as|aps|kft|sro|s\.r\.o|sp\.? ?z\.? ?o\.? ?o|pty|"
                   r"co|company|corp|corporation|group|holdings?|the|teo|dac|clg)\b\.?", re.I)
# sites that list or talk about employers but are not theirs
NOT_THEIRS = (
    "bing.", "microsoft.", "linkedin.", "indeed.", "glassdoor.", "facebook.", "instagram.",
    "twitter.", "x.com", "youtube.", "wikipedia.", "wikidata.", "crunchbase.", "europa.eu",
    "bloomberg.", "zoominfo.", "dnb.com", "companieshouse", "find-and-update", "opencorporates.",
    "solocheck.", "vision-net.", "cro.ie", "duedil.", "endole.", "rocketreach.", "apollo.io",
    "pitchbook.", "tiktok.", "reddit.", "monster.", "stepstone.", "jobs.ie", "irishjobs.",
    "totaljobs.", "reed.co", "cv-library", "jooble.", "adzuna.", "simplyhired.", "ziprecruiter.",
    "workable.com/search", "jobs.workable", "welcometothejungle.", "eures", "arbeitsagentur.",
    "francetravail.", "trustpilot.", "yelp.", "google.", "apple.com", "amazon.", "github.",
    "medium.com", "substack.", "wix.com", "squarespace.", "altdata.wiki", "integrity-research.",
    # domains for sale: a guessed address often lands on one, in the employer's name
    "hugedomains.", "sedo.", "dan.com", "afternic.", "bodis.", "parkingcrew.", "undeveloped.",
)
# matched by whole labels of the host ("x.com" is not fedex.com), or in the address when a path
LISTED = re.compile("|".join(
    re.escape(bad) if "/" in bad else r"(?:^|\.)" + re.escape(bad.rstrip(".")) + r"(?:\.|$)"
    for bad in NOT_THEIRS))
PARKED = re.compile(r"domain (?:name )?(?:is|may be) for sale|buy this domain|this domain (?:is|has "
                    r"been) (?:registered|parked)|parked (?:free|domain)|domain parking", re.I)
# hosted hiring systems: an employer's own careers board on one of these counts as theirs
HIRING = re.compile(r"\.(?:jobs\.personio\.(?:com|de)|recruitee\.com|teamtailor\.com|"
                    r"bamboohr\.com|breezy\.hr|jobs\.lever\.co)$|^(?:boards|job-boards)\."
                    r"greenhouse\.io$|^jobs\.(?:eu\.)?lever\.co$|^jobs\.ashbyhq\.com$|"
                    r"^apply\.workable\.com$")
PAGE_WORDS = re.compile(r"career|jobs?\b|vacanc|join|work-with|recruit|opportunit|contact|"
                        r"about|hiring|stellen|karriere|emploi|lavora|empleo|vagas", re.I)
LINK = re.compile(r"""href=["']([^"'#]+)["']""", re.I)
EMAIL = re.compile(r"(?<![\w.+-])([a-z0-9][\w.+-]{0,40}@[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,24})",
                   re.I)
TITLE = re.compile(r"<title[^>]*>([^<]{1,300})", re.I)
FAKE = re.compile(r"^(?:your[\w.-]*|name|email|example|johndoe|john\.doe|jane|test|user|someone|"
                  r"me|you|us|first\.?(?:name)?\.?last(?:name)?|vorname\.nachname|max\.mustermann|"
                  r"prenom\.nom|no-?reply|do-?not-?reply|mailer-daemon|postmaster|abuse)@|"
                  r"@(?:domain|company|example|email|test|yourcompany|yourdomain|sample)\.", re.I)
# "logo@2x.png" is a picture, not an address
PICTURE = ("png", "jpg", "jpeg", "gif", "svg", "webp", "ico", "bmp", "avif", "css", "js")
VENDOR = ("personio.", "greenhouse.", "lever.co", "ashbyhq.", "recruitee.", "teamtailor.",
          "workable.", "sentry.", "wixpress.", "cloudflare.", "google.", "bing.", "w3.org",
          "schema.org", "hubspot.", "mailchimp.", "squarespace.", "wordpress.")
GOOD = ("career", "job", "recruit", "talent", "hr", "hiring", "apply", "people", "work", "cv",
        "vacanc", "stellen", "bewerb", "emploi", "lavoro", "empleo")
FAIR = ("info", "hello", "contact", "office", "admin", "enquir", "team", "mail")


# Proxy and VPN apps in "fake IP" mode answer every name from 198.18.0.0/15: that is the web
FAKE_IP = ipaddress.ip_network("198.18.0.0/15")


def _global(address):
    ip = ipaddress.ip_address(address)
    return ip.is_global or (ip.version == 4 and ip in FAKE_IP)


def _public(url):
    """A page on the public web, not on this computer or its local network: a page or the
    writer's search may name one (Visaly itself answers on this computer)."""
    try:
        parts = urllib.parse.urlsplit(str(url or "").strip())
        host = (parts.hostname or "").rstrip(".").lower()
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not host:
        return False
    try:
        return _global(host)
    except ValueError:
        pass
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".lan",
                                             ".home.arpa", ".intranet")):
        return False
    # a name with no dot, or one written in numbers ("127.1"), is not a public web address
    return "." in host and not re.fullmatch(r"[0-9.]+|0x[0-9a-fx.]*", host)


def _resolves_public(url):
    """Its name points to the public web too (not, say, to 127.0.0.1)."""
    if not _public(url):
        return False
    host = urllib.parse.urlsplit(str(url)).hostname
    try:
        found = socket.getaddrinfo(host, None)
    except (OSError, UnicodeError):
        return True  # not there: reading it fails as any missing page does
    return all(_global(item[4][0].split("%")[0]) for item in found)


class _Redirects(urllib.request.HTTPRedirectHandler):
    """A public page that sends the reader on to this computer is not followed."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _resolves_public(newurl):
            raise urllib.error.URLError("sent on to an address off the public web")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_Redirects)


def _open(request, timeout):
    return _OPENER.open(request, timeout=timeout)


def _text(raw, charset=None):
    """A page's text in the character set it says it uses (many small sites still use
    Windows-1252), else UTF-8; a character cut by the size limit is no reason to guess."""
    declared = re.search(rb"""<meta[^>]+charset=["']?([\w-]+)""", raw[:4096], re.I)
    for name in (charset, declared.group(1).decode("ascii") if declared else None):
        if name:
            try:
                return raw.decode(name)
            except (LookupError, UnicodeDecodeError):
                continue
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as error:
        if error.start >= len(raw) - 3:
            return raw.decode("utf-8", "replace")
    try:
        return raw.decode("cp1252")
    except UnicodeDecodeError:
        return raw.decode("utf-8", "replace")


def _get(url, limit=600_000, timeout=12):
    """A public page, read only. An employer's site that answers only over plain http (many
    small ones do) is read that way when https fails; nothing is ever sent to it."""
    url = str(url).strip()
    if not url.startswith(("https://", "http://")):
        raise ValueError("Only web pages are read.")
    if not _resolves_public(url):
        raise ValueError("Only pages on the public web are read.")
    tries = [url] if url.startswith("http://") else [url, "http://" + url[len("https://"):]]
    for i, address in enumerate(tries):
        request = urllib.request.Request(address, headers=AGENT)
        try:
            with _open(request, timeout) as response:
                final = response.geturl()
                raw = response.read(limit)
                try:
                    charset = response.headers.get_content_charset()
                except AttributeError:
                    charset = None
                return final, _text(raw, charset)
        except Exception as error:  # noqa: BLE001 - https failed: plain http once
            if i == len(tries) - 1 or not _no_https(error):
                raise
    raise ValueError("unreachable")


def _no_https(error):
    """The https address failed in a way plain http may not (no certificate, refused). A
    name that does not exist or a site that does not answer in time fails over http too."""
    reason = getattr(error, "reason", error)
    if isinstance(reason, (socket.gaierror, TimeoutError)) or isinstance(error, TimeoutError):
        return False
    if isinstance(reason, (ssl.SSLError, ConnectionRefusedError)):
        return True
    text = str(error).lower()
    if any(w in text for w in ("timed out", "getaddrinfo", "name or service", "nodename",
                               "no address associated", "name resolution")):
        return False
    return any(w in text for w in ("ssl", "certificate", "refused", "handshake", "eof occurred",
                                   "wrong version"))


def _cfemail(code):
    """An address hidden by Cloudflare's email protection (data-cfemail="...")."""
    try:
        raw = bytes.fromhex(code)
    except ValueError:
        return ""
    return "".join(chr(b ^ raw[0]) for b in raw[1:]) if raw else ""


# "jobs [at] northwind [dot] com". A plain " at " needs a written-out dot as well: "visit us at
# northwind.com" names a website, not an address; a full stop never has a space beside it.
DOT = r"(?:\s*(?:\[dot\]|\(dot\)|\{dot\})\s*|\s+dot\s+|\.)"
HIDDEN = re.compile(r"(?<![\w.+-])([a-z0-9][\w.+-]{0,40})(\s*(?:\[at\]|\(at\)|\{at\}|\[@\]|\(@\))"
                    r"\s*|\s+at\s+)([a-z0-9-]+(?:" + DOT + r"[a-z0-9-]+)+)", re.I)


def addresses(page):
    """Every email address a page shows, also those written to keep spam robots away: Cloudflare's
    protection, "jobs [at] northwind [dot] com", and encoded mailto: links."""
    page = str(page or "")
    # addresses inside a page's scripts are often written \u0040 or \u003cjobs@...\u003e
    text = re.sub(r"\\u([0-9a-f]{4})", lambda m: chr(int(m.group(1), 16)), page, flags=re.I)
    text = html.unescape(urllib.parse.unquote(text))
    found = EMAIL.findall(text)
    found += [_cfemail(code) for code in re.findall(r'data-cfemail=["\']([0-9a-f]+)', page, re.I)]
    found += [_cfemail(code) for code in re.findall(r"/cdn-cgi/l/email-protection#([0-9a-f]+)",
                                                    page, re.I)]
    for user, at, domain in HIDDEN.findall(re.sub(r"<[^>]+>", " ", text)):
        host = re.sub(DOT, ".", domain, flags=re.I)
        if re.fullmatch(r"\s+at\s+", at, re.I) and not (
                re.search(r"dot", domain, re.I) and _ending(host)):
            continue  # "visit us at northwind.com", "look at that dot thing": not addresses
        if re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,24}", host, re.I):
            found.append(f"{user}@{host}")
    out = [_trim(e.strip().rstrip(".")).lower() for e in found
           if e and EMAIL.fullmatch(e.strip().rstrip("."))]
    return [e for e in out if e.rpartition(".")[2] not in PICTURE]


ENDINGS = ("com", "net", "org", "ca", "co", "uk", "ie", "de", "nl", "fr", "eu", "io", "info", "biz")
# real endings that begin like one of those: northwind.community is not northwind.com
LONG_ENDINGS = {
    "community", "company", "computer", "compare", "coach", "codes", "coffee", "college",
    "cologne", "condos", "construction", "consulting", "contact", "contractors", "cooking",
    "coupons", "courses", "country", "camera", "capital", "capetown", "career", "careers",
    "cards", "casino", "catering", "catholic", "deals", "degree", "delivery", "dental",
    "dentist", "design", "democrat", "network", "organic", "frogans", "frontier", "frontdoor",
    "eurovision"}


def _ending(host):
    """The host ends the way web addresses do: a country's two letters or a common ending."""
    last = host.rpartition(".")[2].lower()
    return len(last) == 2 or last in ENDINGS or last in LONG_ENDINGS or last in (
        "org", "info", "biz", "jobs", "online", "agency", "studio", "solutions", "services",
        "digital", "group", "global", "tech", "app", "dev", "health", "care", "law", "travel")


def _trim(address):
    """An address run into the next word on the page ("info@northwind.comWorking hours"
    reads as northwind.comWorking): its ending is cut back to a real one."""
    user, _, domain = address.partition("@")
    head, _, last = domain.rpartition(".")
    if not head:
        return address
    run = re.match(r"([a-z]{2,})[A-Z]", last)
    if run:  # the next word starts with a capital letter: the ending stops before it
        return f"{user}@{head}.{run.group(1)}"
    low = last.lower()
    if low not in ENDINGS and low not in LONG_ENDINGS and len(low) > 4:
        for end in sorted(ENDINGS, key=len, reverse=True):
            if low.startswith(end):
                return f"{user}@{head}.{end}"
    return address


def _accentless(text):
    """"Café Müller" as "Cafe Muller": web addresses and most page titles drop the accents."""
    text = unicodedata.normalize("NFKD", html.unescape(str(text or "")))
    return "".join(c for c in text if not unicodedata.combining(c))


def _plain(text):
    return _accentless(text).casefold()


def _german(text):
    """"Müller" as "Mueller", the way German addresses write it."""
    return str(text or "").translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae",
                                                    "Ö": "Oe", "Ü": "Ue", "ß": "ss"}))


def words(text):
    """The words of a name that tell it apart: no legal form, no short words."""
    plain = LEGAL.sub(" ", _plain(text))
    return [w for w in re.findall(r"[a-z0-9]+", plain) if len(w) > 2]


def tokens(text):
    """Every part of a name, short ones and numbers too ("Mo & Charles" -> mo, charles;
    "Unit 11" -> unit, 11): what its web address is made of."""
    plain = LEGAL.sub(" ", _plain(text))
    return re.findall(r"[a-z0-9]+", plain)


def brand(company, about=""):
    """The name the employer trades under, from its own description ("We are Hatched
    Analytics.") when it starts with the registered name's first word, followed by more
    words written with a capital."""
    first = (tokens(company) or [""])[0]
    if first:
        for match in re.finditer(r"\b((?i:" + re.escape(first) + r")\b(?:[ -][A-Z][\w&-]+){0,3})",
                                 _accentless(about)):
            return match.group(1).strip()
    return " ".join(w.capitalize() for w in tokens(company)) or str(company or "")


def _host(url):
    return (urllib.parse.urlsplit(url).hostname or "").lower().removeprefix("www.")


def _listed(url):
    """A site that lists or talks about employers (a job board, a register, a search engine,
    a domain for sale), not one of theirs."""
    host = _host(url)
    return bool(LISTED.search(host)) or any("/" in bad and bad in str(url).lower()
                                            for bad in NOT_THEIRS)


def _theirs(url, names):
    """A page on the employer's own domain or their own board on a hiring system."""
    host = _host(url)
    if not host or _listed(url):
        return False
    squashed = re.sub(r"[^a-z0-9]", "", host)
    return any(name and name in squashed for name in names)


TLDS = {"GB": ["co.uk", "uk"], "IE": ["ie"], "DE": ["de"], "NL": ["nl"], "FR": ["fr"],
        "IT": ["it"], "ES": ["es"], "PT": ["pt"], "FI": ["fi"], "SE": ["se"], "DK": ["dk"],
        "NO": ["no"], "BE": ["be"], "AT": ["at"], "CH": ["ch"], "PL": ["pl"], "LU": ["lu"],
        "CA": ["ca"], "AU": ["com.au"], "NZ": ["co.nz"], "AE": ["ae"], "SA": ["sa"], "QA": ["qa"]}
BOARDS = ("https://{slug}.jobs.personio.com/", "https://{slug}.jobs.personio.de/",
          "https://{slug}.teamtailor.com/jobs", "https://{slug}.recruitee.com/",
          "https://jobs.lever.co/{slug}", "https://apply.workable.com/{slug}/",
          "https://job-boards.greenhouse.io/{slug}", "https://jobs.ashbyhq.com/{slug}")
SITE_NAME = re.compile(r'<meta[^>]+(?:property|name)=["\'](?:og:site_name|og:title|'
                       r'application-name)["\'][^>]+content=["\']([^"\']{2,120})', re.I)


def _named(page, name_words):
    """The page carries the employer's whole name, short parts too ("Mo & Charles", not only
    "Charles"): every part in the title or site name, or all of it run together."""
    head = " ".join([*TITLE.findall(page)[:1], *SITE_NAME.findall(page)[:2]])
    squashed = re.sub(r"[^a-z0-9]", "", _plain(head))
    return bool(name_words) and (set(name_words) <= set(tokens(head))
                                 or "".join(name_words) in squashed)


def guesses(name, country=None, also=()):
    """Addresses the employer's site and hiring board are likely at, from the whole name.
    One word of a longer name is never tried alone: "charles.eu" is not Mo & Charles's."""
    parts = tokens(name)
    joined = "".join(parts)
    # Café Müller: cafemueller.de as well as cafemuller.de (`also`: the name written that way)
    german = [v for v in ("".join(tokens(_german(name))), *("".join(tokens(a)) for a in also))
              if v and v != joined]
    short = "".join(parts[:2]) if len(parts) > 2 else ""  # Green Grass Productions: greengrass
    # many small firms keep their legal form or line of work in the address: greengrassinc.com,
    # sunriseltd.ca, jscontracting.com
    slugs = list(dict.fromkeys(filter(None, [joined, *german, "-".join(parts),
                                             *(joined + end if joined else "" for end in
                                               ("inc", "ltd", "group", "co")),
                                             *(short + end if short else "" for end in
                                               ("", "inc", "ltd"))])))
    slugs = [slug for slug in slugs if len(slug) <= 63]  # no part of a web address is longer
    tlds = ["com", *TLDS.get((country or "").upper(), []), "eu", "io", "co", "net"]
    # the likeliest first: every name at .com and the country's own ending, then the rest
    sites = [f"https://{www}{slug}.{tld}/" for tld in tlds for slug in slugs
             for www in ("www.", "")]
    boards = [board.format(slug=slug) for slug in slugs[:2] for board in BOARDS if slug]
    return sites, boards


def _fits(page, name_words, hints):
    """A one-word name ("Signal") is shared by many companies: its site must also name the
    job's place (city, region or country) somewhere. Longer names need no more."""
    if len(name_words) > 1 or not hints:
        return True
    text = _plain(re.sub(r"<[^>]+>", " ", page))  # Montréal is also written Montreal
    return any(h and re.search(rf"\b{re.escape(_plain(h))}\b", text) for h in hints)


def _reachable(urls, name_words, get, hints=(), check=True):
    """The addresses that answer and carry the employer's name, in the order given."""
    from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415

    def look(url):
        try:
            final, page = get(url, 300_000, 6)
        except Exception:  # noqa: BLE001 - not there
            return None
        # sent on to a job board, a social page or a domain for sale: not their site
        if not isinstance(page, str) or _listed(final) or not _public(final):
            return None
        if PARKED.search(page[:20_000]):
            return None
        if not check:
            return final
        # a longer name may go by its first two words ("Green Grass Productions": GREEN GRASS
        # INC.), only on a site whose address is made of them
        host = re.sub(r"[^a-z0-9]", "", _host(final))
        named = _named(page, name_words) or (
            len(name_words) > 2 and "".join(name_words[:2]) in host
            and _named(page, name_words[:2]))
        return final if named and _fits(page, name_words, hints) else None

    with ThreadPoolExecutor(8) as pool:
        return [found for found in pool.map(look, urls) if found]


def _same_job(title, page_title, company=()):
    """This job, by its title: most of the job's words in the page's title. A one-word title
    ("Cook", "Welder") must stand there beside the company's own name, not as part of it."""
    wanted = set(words(title))
    seen = set(words(page_title))
    if wanted and len(re.findall(r"[a-z0-9]+", _plain(title))) == 1:
        return bool(wanted & (seen - set(company)))
    return bool(wanted) and len(wanted & seen) >= max(2, round(len(wanted) * 0.6))


def _rank(email, names):
    user, _, domain = email.lower().partition("@")
    own = any(name in re.sub(r"[^a-z0-9]", "", domain) for name in names)
    kind = 0 if any(w in user for w in GOOD) else 1 if any(w in user for w in FAIR) else 2
    return (0 if own else 1, kind)


def find(company, title, about="", country=None, get=None, ask=None, pause=0.3, website=None,
         place=()):
    """Where to apply for `title` at `company`: {"site", "careers", "job", "emails", "pages"}.
    "job" is this job's own page (with its form) on the employer's site or hiring system;
    "emails" are addresses the employer shows, the one for applications first. `ask(payload)`
    is the writer's web search, used when the likely addresses find nothing, or find the site
    but neither this job nor an address. `place` is the job's city and region: a one-word name
    must also fit it."""
    from .screening import COUNTRY_NAMES  # noqa: PLC0415

    get = get or _get
    about = str(about or "")
    name = brand(company, about)
    names = list(dict.fromkeys([re.sub(r"[^a-z0-9]", "", _plain(name)), *words(name)[:1],
                                re.sub(r"[^a-z0-9]", "", " ".join(words(company)))]))
    names = [n for n in names if len(n) > 3] or [n for n in names if n]
    name_words = tokens(name)
    # a province code such as "AB" says too little to tell two companies apart
    hints = [str(h) for h in (*(place or ()), COUNTRY_NAMES.get(str(country or "").upper()))
             if h and len(str(h)) > 2]
    sites, boards = guesses(name, country, also=[brand(_german(company), _german(about))])
    website = str(website or "").strip()
    given = [website] if website.startswith(("https://", "http://")) and _public(website) else []
    # the address the job board itself gives is theirs: read it even when its title differs
    theirs = _reachable(given, [], get, check=False)
    theirs += _reachable(sites[:48], name_words, get, hints) + _reachable(boards, name_words, get, hints)
    theirs = list(dict.fromkeys(theirs))
    found = {"site": None, "careers": None, "job": None, "emails": [], "pages": [],
             "found_by": "posting" if given and theirs else "guess" if theirs else None}
    if theirs:
        _crawl(found, theirs, title, names, get, pause, name_words)
    if ask and not found["job"] and not found["emails"]:
        # nothing there, or a site without this job or an address: the writer searches the web
        try:
            told = ask({"company": company, "trading_as": name, "about": about[:600],
                        "job_title": title, "country": country,
                        "website": found["site"]}) or {}
        except Exception:  # noqa: BLE001 - no writer or no answer: what was found stands
            told = {}
        told = told if isinstance(told, dict) else {}
        emails = told.get("emails") if isinstance(told.get("emails"), list) else []
        named = [told.get("job"), told.get("careers"), told.get("website"),
                 *[e.get("found_on") for e in emails if isinstance(e, dict)]]
        named = [u.strip() for u in named if isinstance(u, str)]
        # only pages on the public web, never one on this computer or its network
        named = [u for u in dict.fromkeys(u for u in named if u.startswith(("https://", "http://"))
                                          and _public(u))
                 if not _listed(u) and u not in found["pages"]]
        # read here: pages in their name; a confident writer may know a trading name
        more = _reachable(named[:6], name_words, get, hints) or (
            _reachable(named[:6], [], get, check=False) if told.get("confidence") == "high" else [])
        if more:
            _crawl(found, more, title, names, get, pause, name_words)
            found["found_by"] = found["found_by"] or "writer"
            if found["emails"] or found["job"]:
                found["found_by"] = "writer" if found["found_by"] == "guess" else found["found_by"]
    return found


def _crawl(found, start, title, names, get, pause, name_words=()):
    """Read the employer's pages from `start`: this job by its title, and the addresses shown."""
    own = [url for url in start if not HIRING.search(_host(url))]
    if own and not found["site"]:
        parts = urllib.parse.urlsplit(own[0])
        found["site"] = f"{parts.scheme}://{parts.hostname}/"
    queue = list(dict.fromkeys([*(u for u in start if HIRING.search(_host(u))), *own[:3],
                                *([found["site"]] if found["site"] else [])]))
    seen, emails = set(found["pages"]), list(found["emails"])
    queued = set(queue)
    read = 0
    while queue and read < 16 and not found["job"]:
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        try:
            final, page = get(url)
        except Exception:  # noqa: BLE001 - one unreadable page does not stop the rest
            continue
        read += 1
        time.sleep(pause)
        if not isinstance(page, str) or final in seen and final != url or _listed(final):
            continue  # read already, or sent on to a job board or a social page: not theirs
        seen.add(final)
        found["pages"].append(final)
        page_title = html.unescape((TITLE.findall(page) or [""])[0])
        hosted = HIRING.search(_host(final))
        if hosted and not found["careers"]:
            parts = urllib.parse.urlsplit(final)
            found["careers"] = f"{parts.scheme}://{parts.netloc}/"
        if _same_job(title, page_title, name_words) and (
                hosted or re.search(r"job|career|vacanc|position", final, re.I)):
            found["job"] = final
            break
        emails += addresses(page)
        for href in LINK.findall(page):
            link = urllib.parse.urljoin(final, html.unescape(href)).split("#")[0]
            if href.lower().startswith("mailto:"):
                emails += addresses(href[7:].split("?")[0])
                continue
            if not link.startswith(("https://", "http://")) or link in seen or link in queued:
                continue
            queued.add(link)
            path = urllib.parse.urlsplit(link).path
            if re.search(r"\.(?:css|js|png|jpe?g|svg|ico|webp|pdf|woff2?)$", path, re.I):
                continue
            if HIRING.search(_host(link)) and _theirs(link, names):
                queue.insert(0, link)  # their own hiring board: this job may be on it
            elif _host(link) == _host(final) and (PAGE_WORDS.search(path) or hosted):
                # contact and careers pages first: that is where an address is
                (queue.insert(0, link) if re.search(r"contact|career|job|recruit|join", path, re.I)
                 else queue.append(link))
    clean = [e for e in dict.fromkeys(emails)
             if not FAKE.search(e) and not any(v in e.split("@")[1] for v in VENDOR)]
    found["emails"] = sorted(clean, key=lambda e: _rank(e, names))[:4]
