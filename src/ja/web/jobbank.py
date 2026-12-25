"""Canada's Job Bank (jobbank.gc.ca): jobs whose employer has asked to hire a foreign worker.

Job Bank is the Government of Canada's job board. A posting marked "LMIA requested" or
"LMIA approved" is one for which the employer has applied for a Labour Market Impact
Assessment: the permission to hire someone from abroad for that job. Those postings cover every
kind of work (farm, food, trades, care, retail, office), which is the point for a candidate
whose aim is to relocate. Employers on an immigration programme list (Atlantic Immigration
Program, NB pilots) are recognised through the same official lists as everywhere else.

Job Bank's robots.txt asks for five seconds between requests; every read here waits that long.
Beside the LMIA postings, `collect_roles` searches the candidate's own kinds of role across
all of Job Bank, keeping postings whose employer accepts "other candidates, with or without a
valid Canadian work permit" (Job Bank's "Canadians and international candidates" filter). The ad
may say nothing about a visa; the employer has said it will consider someone abroad.

Applying is read later, per posting, at send time (`how_to_apply`): most postings take an email
with a CV and cover letter; "Direct Apply" needs the candidate's own Job Bank sign-in.
"""

import html
import re
import time
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from . import sources

BASE = "https://www.jobbank.gc.ca"
AGENT = "Mozilla/5.0 (Visaly personal job search)"
DELAY = 5.0  # seconds, from Job Bank's robots.txt
LMIA_FILTER = "32"  # Job Bank's search filter for postings with an LMIA requested or approved
ABROAD_FILTER = "fglo"  # Job Bank's "Canadians and international candidates" filter (=1)
# Job Bank search words for each kind of role a candidate can choose (places.CATEGORIES)
ROLE_TERMS = {
    "sales": ("account executive", "sales representative", "business development",
              "sales manager", "account manager"),
    "customer_success": ("customer success", "account manager", "client services"),
    "delivery": ("project manager", "project coordinator", "program manager", "implementation"),
    "coordination": ("coordinator", "office manager", "administrative assistant",
                     "customer service representative"),
}
# Atlantic provinces first: they run the Atlantic Immigration Program.
PROVINCES = ("NB", "NS", "NL", "PE", "ON", "BC", "AB", "MB", "SK", "QC")
PROVINCE_NAMES = {"NB": "New Brunswick", "NS": "Nova Scotia", "NL": "Newfoundland and Labrador",
                  "PE": "Prince Edward Island", "ON": "Ontario", "BC": "British Columbia",
                  "AB": "Alberta", "MB": "Manitoba", "SK": "Saskatchewan", "QC": "Quebec"}
SECTIONS = ("description", "responsibilities", "qualification", "experienceRequirements",
            "educationRequirements", "skills", "specialCommitments", "jobBenefits")
_last = [0.0]


def _get(url, data=None, headers=None):
    wait = DELAY - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    request = Request(url, data=data, headers={"User-Agent": AGENT, **(headers or {})})
    for attempt in (1, 2):  # Job Bank is slow at times: once more before giving up
        try:
            with urlopen(request, timeout=60) as response:  # noqa: S310 - fixed https host
                return response.read(sources.MAX_BYTES).decode("utf-8", "replace")
        except (TimeoutError, OSError) as error:
            if attempt == 2 or "timed out" not in str(error).lower():
                raise
            time.sleep(DELAY)
        finally:
            _last[0] = time.time()
    return ""


def _text(fragment):
    fragment = re.sub(r"(?s)<(script|style)\b.*?</\1>", " ", fragment)
    fragment = re.sub(r"(?i)<(br|/p|/li|/h\d|/div)\b[^>]*>", "\n", fragment)
    return re.sub(r"[ \t]+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def search(province, page=1, term=None):
    """One page (25) of LMIA postings in a province, newest first: [{id, title, company, ...}].
    With `term`: postings for those words open to international candidates, LMIA or not, in
    the province or (province None) all of Canada."""
    if term:
        query = urlencode({"searchstring": term, ABROAD_FILTER: "1", "sort": "D", "page": page,
                           **({"fprov": province} if province else {})})
    else:
        query = urlencode({"fprov": province, "fsrc": LMIA_FILTER, "sort": "D", "page": page})
    body = _get(f"{BASE}/jobsearch/jobsearch?{query}")
    out = []
    for article in re.findall(r"(?s)<article[^>]*>(.*?)</article>", body):
        found = re.search(r"(jobposting(?:tfw)?)/(\d+)", article)
        title = re.search(r'class="noctitle"[^>]*>\s*([^<]+)', article)
        company = re.search(r'class="business"[^>]*>\s*([^<]+)', article)
        if not (found and title and company):
            continue
        location = re.search(r'(?s)class="location".*?</span>\s*([^<]+)', article)
        lmia = re.search(r"LMIA (requested|approved)", article, re.I)
        method = re.search(r'class="appmethod"[^>]*>\s*([^<]+)', article)
        out.append({"id": found.group(2), "path": found.group(1),
                    "method": method.group(1).strip() if method else "", "title": html.unescape(title.group(1)).strip(),
                    "company": html.unescape(company.group(1)).strip(),
                    "location": html.unescape(location.group(1)).strip() if location else "",
                    "lmia": lmia.group(1).lower() if lmia else None if term else "requested"})
    return out


def posting(job_id, path="jobpostingtfw"):
    """The posting's own text: what the job is and who may apply."""
    body = _get(f"{BASE}/jobsearch/{path}/{job_id}")
    parts = []
    for name in SECTIONS:
        for match in re.finditer(rf'(?s)property="{name}"[^>]*>(.*?)</(?:div|ul|span|p)>', body):
            text = _text(match.group(1))
            if text and text not in parts:
                parts.append(text)
    page = _text(body)
    region = re.search(r'property="addressRegion"[^>]*>\s*([^<]+)', body)
    city = re.search(r'property="addressLocality"[^>]*>\s*([^<]+)', body)
    who = re.search(r"Who can apply for this job\?(.{0,400}?)(Show how to apply|Advertised until)",
                    page, re.S)
    until = re.search(r"Advertised until\s+(\d{4}-\d{2}-\d{2})", page)
    salary = re.search(r"(\$[\d,.]+(?: to \$[\d,.]+)? (?:hourly|annually|weekly|monthly)[^.\n]{0,40})",
                       page)
    return {
        "description": "\n\n".join(parts) or page[:6000],
        "who": " ".join(who.group(1).split()) if who else "",
        "abroad": bool(who and "without a valid Canadian work permit" in who.group(1)),
        "city": city.group(1).strip() if city else "",
        "region": region.group(1).strip() if region else "",
        "until": until.group(1) if until else None,
        "salary": salary.group(1).strip() if salary else "",
    }


OTHER_WAYS = ("By mail", "In person", "By fax", "By phone")


def _on_job_bank(url):
    """A link to Job Bank itself (any of its pages), by the link's own host."""
    try:
        host = (urlsplit(str(url or "")).hostname or "").lower().rstrip(".")
    except ValueError:  # not a web address: not Job Bank
        return False
    return host == "jobbank.gc.ca" or host.endswith(".jobbank.gc.ca")


def how_to_apply(job_id, path="jobpostingtfw"):
    """What Job Bank shows behind "Show how to apply": email address, website, Direct Apply,
    and what the employer asks applicants to include."""
    url = f"{BASE}/jobsearch/{path}/{job_id}"
    page = _get(url)  # Job Bank answers the request below only within a visit to the posting
    # the employer's own website, linked from its name at the top of the posting
    site = re.search(r'property="hiringOrganization".{0,400}?<a href="(https?://[^"]+)"', page, re.S)
    fields = {
        "seekeractivity:jobid": job_id, "seekeractivity_SUBMIT": "1",
        "jakarta.faces.ViewState": "stateless", "jakarta.faces.source": "seekeractivity",
        "jakarta.faces.partial.event": "click", "jakarta.faces.partial.execute": "jobid",
        "jakarta.faces.partial.render": "applynow markappliedgroup",
        "jakarta.faces.behavior.event": "action", "action": "applynowbutton",
        "jakarta.faces.partial.ajax": "true",
    }
    body = _get(url, urlencode(fields).encode(),
                {"Faces-Request": "partial/ajax", "X-Requested-With": "XMLHttpRequest",
                 "Content-Type": "application/x-www-form-urlencoded"})
    text = " ".join(_text(body).split())
    email = re.search(r"By email\s+([\w.+-]+@[\w-]+(?:\.[\w-]+)+)", text)
    # the employer's own page: a link that leaves Job Bank, the first after "By website"
    links = re.findall(r'href="(https?://[^"]+)"[^>]*>', body[max(body.find("By website"), 0):])
    links += re.findall(r'href="(https?://[^"]+)"[^>]*>', body)
    website = next((link for link in links if not _on_job_bank(html.unescape(link))), None)
    include = re.search(r"What you must include in your application:(.*?)(?:What might be required|"
                        r"Advertised until|$)", text)
    questions = re.search(r"screening questions:(.*?)(?:What might be required|Advertised until|$)",
                          text)
    return {
        "email": email.group(1) if email else None,
        "website": html.unescape(website) if website and "By website" in text else None,
        "direct_apply": "Direct Apply" in text,
        # the ways that are not online ("By mail", "In person"): said on the card, never sent
        "other": [way for way in OTHER_WAYS if re.search(rf"\b{way}\b", text, re.I)],
        "number": (re.search(r"Job Bank\s*#\s*(\d+)", " ".join(_text(page).split())) or [None, None])[1],
        "employer_site": site.group(1) if site and not _on_job_bank(site.group(1)) else None,
        "include": " ".join(include.group(1).split())[:600] if include else "",
        "questions": [q.strip() + "?" for q in (questions.group(1) if questions else "").split("?")
                      if q.strip()][:12],
    }


def vacancy(row, detail):
    """A Job Bank posting as an engine vacancy, with its LMIA as the visa route (or, with no
    LMIA, the employer's acceptance of applicants without a Canadian work permit)."""
    region = detail["region"] or ""
    location = ", ".join(filter(None, [detail["city"] or row["location"].split("(")[0].strip(),
                                       region, "Canada"]))
    record = sources.vacancy(
        "jobbank", f"jobbank:{region or 'CA'}", row["id"], row["title"], row["company"],
        location, detail["description"], f"{BASE}/jobsearch/{row.get('path', 'jobpostingtfw')}/{row['id']}",
        False, posted=row.get("date"), closes=detail.get("until"))
    if not record:
        return None
    if not record.get("structured_location"):
        record["structured_location"] = {"country": "ca", "region": region.lower() or None,
                                         "city": detail["city"] or None}
    current = record["sponsorship"]
    if current.get("category") == "D":
        return record
    programme = current.get("programme")
    if row.get("lmia"):
        evidence = (f"Job Bank: LMIA {row['lmia']}. The employer has applied to hire a foreign "
                    "worker for this job.")
        if detail["abroad"]:
            evidence += " It accepts applicants without a Canadian work permit."
        record["sponsorship"] = {
            "category": "A", "tier": 1 if programme else 3, "kind": "jobbank_lmia",
            "evidence": evidence, **({"programme": programme} if programme else {}),
        }
    elif detail["abroad"] and current.get("category") != "A" and not programme:
        # the ad may say nothing of a visa; the employer said it takes applicants from abroad
        record["sponsorship"] = {
            "category": "B", "tier": 4, "kind": "jobbank_abroad",
            "evidence": "Job Bank: the employer accepts applicants without a Canadian work "
                        "permit, so it is open to hiring from abroad.",
        }
    record["jobbank"] = {"id": row["id"], "path": row.get("path", "jobpostingtfw"),
                         "method": row.get("method", ""), "lmia": row["lmia"], "abroad": detail["abroad"], "until": detail["until"],
                         "salary": detail["salary"], "who": detail["who"]}
    return record


def _page(province, page, progress, wait=None, term=None):
    """One results page, tried twice: a dropped connection (WinError 10054, seen on a Windows
    PC) ended the whole search and lost every posting read before it. None when both failed."""
    for attempt in (1, 2):
        try:
            return search(province, page, term) if term else search(province, page)
        except (OSError, ValueError) as error:
            if attempt == 2:
                where = f'"{term}"' if term else PROVINCE_NAMES.get(province, province)
                progress(f"Job Bank: skipped {where} ({str(error)[:60]})")
                return None
            (wait or time.sleep)(30)
    return None


def collect(provinces=PROVINCES, pages=2, progress=lambda message: None, known=frozenset(),
            abroad_only=True, seen=None, keep=None):
    """LMIA postings across provinces. Postings already stored (`known` ids) are not re-read.
    `abroad_only` keeps those that accept applicants without a Canadian work permit: many LMIA
    postings are the local advertising the LMIA requires and turn away applicants abroad."""
    out = []
    for province in provinces:
        for page in range(1, pages + 1):
            progress(f"Job Bank: {PROVINCE_NAMES.get(province, province)}, page {page}...")
            rows = _page(province, page, progress)
            if rows is None:  # the site dropped the connection twice: the next province
                break
            for row in rows:
                if row["id"] in known or (seen is not None and row["id"] in seen):
                    continue
                progress(f"Job Bank: reading {row['title']} at {row['company']}...")
                try:
                    detail = posting(row["id"], row["path"])
                except (OSError, ValueError) as error:
                    progress(f"Job Bank: skipped {row['id']} ({str(error)[:60]})")
                    continue
                if seen is not None:
                    seen.add(row["id"])
                if abroad_only and not detail["abroad"]:
                    continue
                record = vacancy(row, detail)
                if record:
                    out.append(record)
                    if keep:  # saved at once: `seen` already counts it as read
                        keep(record)
            if len(rows) < 25:
                break
    return out


def collect_roles(categories, pages=1, progress=lambda message: None, known=frozenset(),
                  seen=None, keep=None):
    """Postings for the candidate's kinds of role (`categories`, as in places.CATEGORIES)
    across Canada, from employers that accept applicants without a Canadian work permit.
    Only titles of those kinds are read; postings from partner sites (no "Who can apply") and
    those open only to people already in Canada are left."""
    from .places import category_of  # noqa: PLC0415

    wanted = [c for c in categories if c in ROLE_TERMS]
    terms = list(dict.fromkeys(t for c in wanted for t in ROLE_TERMS[c]))
    out = []
    for term in terms:
        for page in range(1, pages + 1):
            progress(f'Job Bank: "{term}", open to international candidates, page {page}...')
            rows = _page(None, page, progress, term=term)
            if rows is None:
                break
            for row in rows:
                if row["id"] in known or (seen is not None and row["id"] in seen):
                    continue
                if category_of(row["title"]) not in wanted:
                    continue  # another kind of role: not read at all
                progress(f"Job Bank: reading {row['title']} at {row['company']}...")
                try:
                    detail = posting(row["id"], row["path"])
                except (OSError, ValueError) as error:
                    progress(f"Job Bank: skipped {row['id']} ({str(error)[:60]})")
                    continue
                if seen is not None:
                    seen.add(row["id"])
                if not detail["abroad"]:
                    continue
                record = vacancy(row, detail)
                if record:
                    out.append(record)
                    if keep:
                        keep(record)
            if len(rows) < 25:
                break
    return out
