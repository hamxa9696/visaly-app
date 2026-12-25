"""Turn an employer's careers-page link into the application form it wraps, when that is certain.

- `?gh_jid=` links (a careers page embedding Greenhouse): the board is read from the page or
  guessed from the company name, and kept only when Greenhouse's public API confirms that this
  exact job is on that board.
- Ashby job pages: the form lives at the job's `/application` page.
- EURES postings: EURES has no form of its own. Its "how to apply" names the real route: a
  link (the employer's site, France Travail, the German job agency), an email address, or a
  portal by name. The link is opened; otherwise `eures_how` says how to apply.
Anything else, or any doubt, returns the link unchanged.
"""

import json
import re
import urllib.request
from functools import lru_cache
from urllib.parse import parse_qs, urlsplit, urlunsplit

AGENT = {"User-Agent": "Mozilla/5.0 (Macintosh) Rolecraft"}
BOARD_IN_PAGE = re.compile(r"greenhouse\.io/(?:embed/job_board(?:/js)?\?for=|embed/job_app\?for=)?([a-z0-9_-]+)", re.I)
NOT_BOARDS = {"embed", "v1", "boards", "job_app", "job_board", "jobs", "js"}


def _get(url, limit=400_000, timeout=8):
    request = urllib.request.Request(url, headers=AGENT)
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - https only
        return response.read(limit).decode("utf-8", "replace")


def _confirmed(board, job_id):
    try:
        data = json.loads(_get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{job_id}"))
    except Exception:  # noqa: BLE001 - not this board
        return False
    return str(data.get("id")) == str(job_id)


def _boards(url, company):
    seen = []
    try:
        page = _get(url)
        for match in BOARD_IN_PAGE.finditer(page):
            board = match.group(1).lower()
            if board not in NOT_BOARDS and board not in seen:
                seen.append(board)
    except Exception:  # noqa: BLE001 - fall back to the company name
        pass
    name = re.sub(r"[^a-z0-9]", "", (company or "").lower())
    for guess in (name, name.removesuffix("inc"), name.removesuffix("ltd")):
        if guess and guess not in seen:
            seen.append(guess)
    return seen[:6]


@lru_cache(maxsize=2000)
def _employer_form(url):
    """Where a job board's own 'Apply' link leads: the employer's real form, or None."""
    try:
        request = urllib.request.Request(url.rstrip("/") + "/apply",  # noqa: S310 - https only
                                         headers={"User-Agent": "Mozilla/5.0 (Macintosh)"})
        with urllib.request.urlopen(request, timeout=12) as response:  # noqa: S310
            final = response.geturl()
    except (OSError, ValueError):
        return None
    parts = urlsplit(final)
    if parts.scheme != "https" or "arbeitnow." in (parts.hostname or ""):
        return None
    kept = [pair for pair in parts.query.split("&")
            if pair and not pair.lower().startswith(("utm_", "ref=", "source="))]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "&".join(kept), ""))


EURES_PAGE = re.compile(r"^/eures/portal/jv-se/jv-details/([^/?#]+)")
EURES_DETAILS = "https://europa.eu/eures/api/jv-searchengine/public/jv/id/{id}?requestLang=en"
LINK = re.compile(r"""https?://[^\s"'<>)]+""", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def eures_id(url):
    parts = urlsplit(url or "")
    found = EURES_PAGE.match(parts.path) if (parts.hostname or "").lower() == "europa.eu" else None
    return found.group(1) if found else None


@lru_cache(maxsize=512)
def _eures_details(job_id):
    try:
        return json.loads(_get(EURES_DETAILS.format(id=job_id), limit=2_000_000, timeout=15))
    except Exception:  # noqa: BLE001 - EURES unreachable: the posting page stays the route
        return {}


def eures_how(url, details=None):
    """How to apply for a EURES posting: {"link", "emails", "text"}; None for other links."""
    job_id = eures_id(url)
    if not job_id:
        return None
    data = _eures_details(job_id) if details is None else details
    links, emails, texts, employer = [], [], [], {}
    for profile in (data.get("jvProfiles") or {}).values():
        employer = employer or (profile.get("employer") or {})
        for note in profile.get("applicationInstructions") or []:
            note = str(note or "")
            links += [link.rstrip(".,;") for link in LINK.findall(note)]
            emails += EMAIL.findall(note)
            text = re.sub(r"<[^>]+>", " ", note)
            texts.append(re.sub(r"\s+", " ", text).strip())
        for contact in profile.get("personContacts") or []:
            emails += [e.get("uri", "") for e in ((contact.get("communications") or {})
                                                  .get("emails") or []) if e.get("uri")]
    https = [link.replace("http://", "https://", 1) for link in links
             if "europa.eu" not in link.lower()]
    # a link to the job itself before an employer's home page, which is no form; with an
    # email address to send to, a home page is not the route at all
    home = lambda link: urlsplit(link).path.strip("/") == ""  # noqa: E731
    https = [link for link in https if not home(link)] or ([] if emails else https)
    unique = lambda items: list(dict.fromkeys(i for i in items if i))  # noqa: E731
    return {"link": (https or [None])[0], "emails": unique(e.lower() for e in emails),
            "text": " ".join(unique(texts))[:600],
            "employer": {"name": employer.get("name"), "website": employer.get("website"),
                         "about": str(employer.get("description") or "")[:600]}}


RECRUITEE_JOB = re.compile(r"^/o/[^/]+/?$")


@lru_cache(maxsize=256)
def _recruitee_site(url):
    """An employer's own careers domain that Recruitee serves (careers.example.com/o/job)."""
    try:
        return "recruitee" in _get(url, limit=200_000).lower()
    except Exception:  # noqa: BLE001 - unknown: the link stays as it was
        return False


def _platform_form(url):
    from . import formtypes  # noqa: PLC0415

    direct = formtypes.form_page(url)
    if direct:
        return direct
    if RECRUITEE_JOB.match(urlsplit(url).path) and _recruitee_site(url):
        return formtypes.form_page(url, "recruitee")
    return None


def resolve(url, company=None, check=_confirmed, follow=_employer_form):
    if not url:
        return url
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https":
        return url
    if eures_id(url):  # EURES only lists the job: open the route its posting names
        how = eures_how(url) or {}
        return how.get("link") or url
    if "arbeitnow." in host and "/jobs/" in parts.path:  # a board listing, not the form
        target = follow(url)
        if target:
            return resolve(target, company, check, follow=lambda _url: None)
        return url
    if host == "jobs.ashbyhq.com":
        path = parts.path.rstrip("/")
        if len([p for p in path.split("/") if p]) == 2:  # /company/job-id
            return f"https://jobs.ashbyhq.com{path}/application"
        return url
    if host.endswith(".recruitee.com"):  # the posting's own form page, no Apply button to find
        path = [p for p in parts.path.split("/") if p]
        if len(path) == 2 and path[0] == "o":
            return f"https://{host}/o/{path[1]}/c/new"
        return url
    if "greenhouse.io" in host:
        return url
    direct = _platform_form(url)  # the platform database's own rule (Lever, Workable, ...)
    if direct:
        return direct
    job_id = (parse_qs(parts.query).get("gh_jid") or [None])[0]
    if not job_id or not job_id.isdigit():
        return url
    for board in _boards(url, company):
        if check(board, job_id):
            return f"https://job-boards.greenhouse.io/embed/job_app?for={board}&token={job_id}"
    return url
