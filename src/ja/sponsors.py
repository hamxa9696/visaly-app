"""Official employer lists: download, store, and match employer names.

Two kinds of list (see docs/PATHWAYS.md):

- ``register``: employers that hold a sponsor licence or recently obtained permits
  (GB Home Office register, NL IND register, IE permits issued to companies,
  CA positive LMIA employers).
- ``programme``: employers designated in a government immigration programme
  (CA Atlantic Immigration Program lists for NL and NS, the NB Critical Worker Pilot,
  and lists the user imports from a file: FI certified employers, NB and PEI AIP).

Lists are shared by all candidates (data root / registers.db) and refreshed weekly.
A match never overrides an explicit "no sponsorship" in the ad.
"""

import csv
import html
import io
import json
import re
import sqlite3
import time
import urllib.request
import zipfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from unicodedata import combining, normalize
from urllib.parse import urlsplit
from xml.etree import ElementTree

from .db import data_root
from .market import skill_root

UK_PAGE = "https://www.gov.uk/government/publications/register-of-licensed-sponsors-workers"
NL_PAGE = (
    "https://ind.nl/en/public-register-recognised-sponsors/"
    "public-register-regular-labour-and-highly-skilled-migrants"
)
IE_FILE = (
    "https://enterprise.gov.ie/en/publications/publication-files/"
    "employment-permits-issued-to-companies-{year}.xlsx"
)
LMIA_PACKAGE = (
    "https://open.canada.ca/data/api/action/package_show?id=90fed587-1364-4f33-a9ee-208181dc0b97"
)
AIP_NL_PAGE = (
    "https://www.gov.nl.ca/immigration/immigrating-to-newfoundland-and-labrador/"
    "atlantic-immigration-program/designated-employers/"
)
AIP_NS_FILE = (
    "https://liveinnovascotia.com/sites/default/files/2024-07/Designated_AIP_employers.pdf"
)
DK_PAGE = "https://www.nyidanmark.dk/en-GB/Words-and-concepts/SIRI/Certified-companies"
ALLOWED_HOSTS = {
    "www.nyidanmark.dk",
    "www.gov.uk",
    "assets.publishing.service.gov.uk",
    "ind.nl",
    "enterprise.gov.ie",
    "open.canada.ca",
    "www.gov.nl.ca",
    "liveinnovascotia.com",
    "opencanada.blob.core.windows.net",  # open.canada.ca serves its files from here
}
# source id -> (kind, country, region, minimum plausible rows)
SOURCES = {
    "GB": ("register", "GB", None, 1000),
    "NL": ("register", "NL", None, 1000),
    "IE": ("register", "IE", None, 1000),
    "DK": ("register", "DK", None, 300),
    "CA-LMIA": ("register", "CA", None, 1000),
    "CA-AIP-NL": ("programme", "CA", "NL", 100),
    "CA-AIP-NS": ("programme", "CA", "NS", 100),
    "CA-NB-CWP": ("programme", "CA", "NB", 1),
}
# Lists whose sites block automated reads: the user downloads the file and imports it.
IMPORTABLE = {
    "FI-CERT": ("programme", "FI", None, "Migri certified employers"),
    "CA-AIP-NB": ("programme", "CA", "NB", "Atlantic Immigration Program (New Brunswick)"),
    "CA-AIP-PE": ("programme", "CA", "PE", "Atlantic Immigration Program (Prince Edward Island)"),
}
PROGRAMME_NAMES = {
    "CA-AIP-NL": "Atlantic Immigration Program (Newfoundland and Labrador)",
    "CA-AIP-NS": "Atlantic Immigration Program (Nova Scotia)",
    **{key: value[3] for key, value in IMPORTABLE.items()},
}
LMIA_STREAMS = ("high wage", "global talent", "permanent resident")
PROVINCES = {
    "newfoundland and labrador": "NL",
    "nova scotia": "NS",
    "new brunswick": "NB",
    "prince edward island": "PE",
    "quebec": "QC",
    "québec": "QC",
    "ontario": "ON",
    "manitoba": "MB",
    "saskatchewan": "SK",
    "alberta": "AB",
    "british columbia": "BC",
    "yukon": "YT",
    "northwest territories": "NT",
    "nunavut": "NU",
}
MAX_BYTES = 60_000_000
REFRESH_SECONDS = 7 * 24 * 3600
UK_ROUTES = ("skilled worker", "senior or specialist worker", "scale-up", "graduate trainee")
LEGAL = (
    r"limited|ltd|plc|llp|lp|llc|inc|incorporated|corp|corporation|co|company|"
    r"b ?v|n ?v|v ?o ?f|c ?v|holding|holdings|gmbh|ag|sa|sas|sarl|srl|spa|oy|oyj|ab|"
    r"the|uk|u k|europe|emea|nederland|netherlands"
)
LEGAL_WORDS = re.compile(rf"\b(?:{LEGAL})\b")
TRADING_AS = re.compile(r"\s(?:t/a|trading as|t a)\s", re.IGNORECASE)
USER_AGENT = "Rolecraft sponsor register sync"


def fold(value):
    folded = "".join(c for c in normalize("NFKD", value.casefold()) if not combining(c))
    folded = folded.replace("&", " and ")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", folded).split())


def initials(value):
    """Join runs of single letters, so "J.D. Irving" and "JD Irving" agree."""
    return re.sub(r"\b([a-z])\s(?=[a-z]\b)", r"\1", value)


def core(value):
    """Normalised name without legal forms and filler words; used for matching."""
    stripped = " ".join(LEGAL_WORDS.sub(" ", initials(fold(value))).split())
    return stripped or initials(fold(value))


def fetch(url, *, limit=MAX_BYTES, opener=None, binary=False):
    host = urlsplit(url).hostname
    if urlsplit(url).scheme != "https" or host not in ALLOWED_HOSTS:
        raise ValueError(f"Register source not allowed: {host}")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    opener = opener or urllib.request.urlopen
    with closing(opener(request, timeout=60)) as response:
        final = urlsplit(response.geturl()).hostname
        if final not in ALLOWED_HOSTS:
            raise ValueError(f"Register source redirected to {final}.")
        content = response.read(limit + 1)
    if len(content) > limit:
        raise ValueError("Register download exceeds the size limit.")
    return content if binary else content.decode("utf-8-sig", errors="replace")


def entry(name, *, city="", route="", rating="", reference=None, occupations="", permits=None):
    return {
        "name": " ".join(name.split()),
        "city": city,
        "route": route,
        "rating": rating,
        "reference": reference,
        "occupations": occupations,
        "permits": permits,
    }


def plausible(rows, minimum, label):
    rows = [row for row in rows if row["name"]]
    if len(rows) < minimum:
        raise ValueError(f"The {label} list looks incomplete; keeping the previous copy.")
    return rows


XL = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def xlsx_rows(content):
    """Rows of the first worksheet as {column letter: text}. No spreadsheet library needed."""
    book = zipfile.ZipFile(io.BytesIO(content))
    shared = []
    if "xl/sharedStrings.xml" in book.namelist():
        root = ElementTree.fromstring(book.read("xl/sharedStrings.xml"))
        shared = [
            "".join(t.text or "" for t in item.iter(f"{XL}t")) for item in root.iter(f"{XL}si")
        ]
    sheet = ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml"))
    for row in sheet.iter(f"{XL}row"):
        values = {}
        for cell in row.iter(f"{XL}c"):
            column = re.match(r"[A-Z]+", cell.get("r", "")).group()
            kind, value = cell.get("t"), cell.find(f"{XL}v")
            if kind == "s" and value is not None:
                values[column] = shared[int(value.text)]
            elif kind == "inlineStr":
                values[column] = "".join(t.text or "" for t in cell.iter(f"{XL}t"))
            else:
                values[column] = value.text if value is not None else ""
        yield {key: (text or "").strip() for key, text in values.items()}


def parse_ie(content):
    rows = []
    for record in xlsx_rows(content):
        name = record.get("A", "")
        if not name or name in {"Employer Name", "Total"}:
            continue
        total = record.get("M", "")
        rows.append(
            entry(name, route="employment permit", permits=int(float(total)) if total else None)
        )
    return plausible(rows, 1000, "Irish permits")


def parse_lmia(content):
    merged = {}
    for record in xlsx_rows(content):
        stream = record.get("B", "").casefold()
        name, place, occupation = record.get("C", ""), record.get("D", ""), record.get("E", "")
        if not name or not any(word in stream for word in LMIA_STREAMS):
            continue
        province = PROVINCES.get(record.get("A", "").casefold(), "")
        city = place.split(",")[0].strip()
        code = occupation.split("-", 1)[0].strip()
        key = (core(name), province)
        item = merged.setdefault(
            key, entry(name, city=city, route=f"LMIA {province}".strip(), permits=0)
        )
        item["rating"] = province
        if code.isdigit() and code not in item["occupations"].split(","):
            item["occupations"] = ",".join(filter(None, [item["occupations"], code]))
        positions = record.get("H", "")
        item["permits"] += int(float(positions)) if positions.replace(".", "").isdigit() else 0
    return plausible(list(merged.values()), 1000, "Canadian LMIA")


def lmia_file(getter):
    """Newest English XLSX of the positive LMIA employers dataset (CKAN metadata)."""
    resources = json.loads(getter(LMIA_PACKAGE))["result"]["resources"]
    files = [
        item
        for item in resources
        if str(item.get("format", "")).upper() == "XLSX"
        and "en" in (item.get("language") or [])
        and "_pos_" in item.get("url", "")
    ]
    if not files:
        raise ValueError("No LMIA employer file in the open data record.")
    return max(files, key=lambda item: item.get("created", ""))["url"]


TAG = re.compile(r"<[^>]+>")


def cell_text(value):
    return " ".join(html.unescape(TAG.sub(" ", value)).split())


def parse_aip_nl(text):
    rows = []
    for row in re.findall(r"<tr>(.*?)</tr>", text, re.DOTALL):
        cells = [cell_text(cell) for cell in re.findall(r"<td[^>]*>(.*?)</td>", row, re.DOTALL)]
        if len(cells) >= 4:
            codes = ",".join(re.findall(r"\b\d{4,5}\b", cells[3]))
            rows.append(entry(cells[0], city=cells[1], route="AIP", occupations=codes))
    return plausible(rows, 100, "Newfoundland AIP")


def pdf_lines(content):
    try:
        from pypdf import PdfReader
    except ImportError as error:
        raise ValueError(
            "Reading this list needs the render extra: pip install rolecraft[render]"
        ) from error
    try:
        reader = PdfReader(io.BytesIO(content))
        return "\n".join(page.extract_text() or "" for page in reader.pages).splitlines()
    except Exception as error:
        raise ValueError(f"Could not read the PDF list: {error}"[:200]) from error


def parse_bullets(lines):
    return [
        entry(line.strip().lstrip("•●▪-* ").strip(), route="AIP")
        for line in lines
        if line.strip()[:1] in {"•", "●", "▪"}
    ]


def parse_aip_ns(content):
    return plausible(parse_bullets(pdf_lines(content)), 100, "Nova Scotia AIP")


def curated(source):
    """Small hand-checked lists shipped with the skill (skill/standards/programmes.json)."""
    data = json.loads((skill_root() / "standards" / "programmes.json").read_text(encoding="utf-8"))
    item = data["programmes"][source]
    return [entry(name, route=item["name"]) for name in item["employers"]], item["source"]


def parse_import(path, source):
    """Employer names from a file the user downloaded: PDF bullets, an HTML table, CSV or text."""
    path = Path(path)
    content = path.read_bytes()
    if len(content) > MAX_BYTES:
        raise ValueError("The file is too large.")
    suffix = path.suffix.casefold()
    if suffix == ".pdf":
        rows = parse_bullets(pdf_lines(content))
    elif suffix in {".html", ".htm"}:
        text = content.decode("utf-8", errors="replace")
        rows = []
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", text, re.DOTALL):
            cells = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.DOTALL)
            if cells:
                rows.append(entry(cell_text(cells[0])))
        if rows and rows[0]["name"].casefold() in {"employer", "name", "company", "yritys", "nimi"}:
            rows = rows[1:]
    elif suffix == ".csv":
        reader = csv.reader(io.StringIO(content.decode("utf-8-sig", errors="replace")))
        rows = [entry(record[0]) for record in reader if record and record[0].strip()]
        if rows and rows[0]["name"].casefold() in {"employer", "name", "company", "employer name"}:
            rows = rows[1:]
    else:
        lines = content.decode("utf-8-sig", errors="replace").splitlines()
        rows = parse_bullets(lines) or [entry(line) for line in lines if line.strip()]
    return plausible(rows, 5, IMPORTABLE[source][3])


def parse_uk(text):
    rows = []
    for record in csv.DictReader(io.StringIO(text)):
        name = (record.get("Organisation Name") or "").strip()
        route = (record.get("Route") or "").strip()
        if not name or not any(word in route.casefold() for word in UK_ROUTES):
            continue
        rating = (record.get("Type & Rating") or "").strip()
        rows.append(
            {
                "name": name,
                "city": (record.get("Town/City") or "").strip(),
                "route": route,
                "rating": "A" if "A rating" in rating else ("B" if "B rating" in rating else ""),
                "reference": None,
                "occupations": "",
                "permits": None,
            }
        )
    if len(rows) < 1000:
        raise ValueError("The UK register looks incomplete; keeping the previous copy.")
    return rows


ROW = re.compile(
    r'<th[^>]*scope="row"[^>]*>(.*?)</th>\s*<td[^>]*>\s*([0-9]{8})?\s*</td>', re.DOTALL
)


def parse_nl(text):
    rows = [
        {
            "name": " ".join(html.unescape(re.sub(r"<[^>]+>", "", name)).split()),
            "city": "",
            "route": "regular labour and highly skilled migrants",
            "rating": "",
            "reference": kvk or None,
            "occupations": "",
            "permits": None,
        }
        for name, kvk in ROW.findall(text)
    ]
    rows = [row for row in rows if row["name"]]
    if len(rows) < 1000:
        raise ValueError("The Dutch register looks incomplete; keeping the previous copy.")
    return rows


DK_ROW = re.compile(r"<tr[^>]*>\s*<td[^>]*>(.*?)</td>\s*<td[^>]*>(.*?)</td>", re.DOTALL)


def parse_dk(text):
    """Denmark's Fast-Track certified companies: a table of company name and CVR number."""
    rows = []
    for name, cvr in DK_ROW.findall(text):
        name = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", name)).split())
        cvr = re.sub(r"\D", "", html.unescape(re.sub(r"<[^>]+>", "", cvr)))
        if name and name.casefold() != "name of company":
            rows.append({"name": name, "city": "", "route": "Fast-Track Scheme", "rating": "",
                         "reference": cvr[:8] or None, "occupations": "", "permits": None})
    if len(rows) < 300:
        raise ValueError("The Danish list looks incomplete; keeping the previous copy.")
    return rows


def connect():
    path = data_root() / "registers.db"
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.touch(mode=0o600, exist_ok=True)
    path.chmod(0o600)
    connection = sqlite3.connect(path, timeout=30)
    connection.row_factory = sqlite3.Row
    # Version 1 kept only GB/NL in "sponsors"; the lists are re-downloadable, so start over.
    connection.executescript(
        """
        DROP TABLE IF EXISTS sponsors;
        DROP TABLE IF EXISTS register_meta;
        CREATE TABLE IF NOT EXISTS employers (
            source TEXT NOT NULL, kind TEXT NOT NULL, country TEXT NOT NULL, region TEXT,
            name TEXT NOT NULL, core TEXT NOT NULL, city TEXT, route TEXT, rating TEXT,
            reference TEXT, occupations TEXT, permits INTEGER
        );
        CREATE INDEX IF NOT EXISTS employers_core ON employers(country, core);
        CREATE TABLE IF NOT EXISTS employer_sources (
            source TEXT PRIMARY KEY, kind TEXT NOT NULL, country TEXT NOT NULL, region TEXT,
            url TEXT NOT NULL, fetched_at TEXT NOT NULL, fetched_ts REAL NOT NULL,
            rows INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS employer_forms (
            core TEXT NOT NULL, country TEXT NOT NULL, name TEXT NOT NULL,
            question TEXT NOT NULL, url TEXT, seen_at TEXT NOT NULL,
            PRIMARY KEY (core, country)
        );
        """
    )
    return connection


def describe(source):
    if source in SOURCES:
        kind, country, region, _ = SOURCES[source]
    else:
        kind, country, region, _ = IMPORTABLE[source]
    return kind, country, region


def store(source, url, rows):
    kind, country, region = describe(source)
    with closing(connect()) as connection, connection:
        connection.execute("DELETE FROM employers WHERE source = ?", (source,))
        connection.executemany(
            "INSERT INTO employers(source, kind, country, region, name, core, city, route, rating,"
            " reference, occupations, permits) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    source,
                    kind,
                    country,
                    region or (r["rating"] if source == "CA-LMIA" else None),
                    r["name"],
                    key,
                    r["city"],
                    r["route"],
                    r["rating"],
                    r["reference"],
                    r["occupations"],
                    r["permits"],
                )
                for r in rows
                for key in candidates_for(r["name"])  # "A Ltd o/a B" is found as A and as B
                if len(key) >= 3
            ],
        )
        connection.execute(
            "INSERT OR REPLACE INTO employer_sources"
            "(source, kind, country, region, url, fetched_at, fetched_ts, rows)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                source,
                kind,
                country,
                region,
                url,
                datetime.now(UTC).date().isoformat(),
                time.time(),
                len(rows),
            ),
        )
    return {"source": source, "country": country, "rows": len(rows), "url": url}


def download(source, getter):
    if source == "GB":
        page = getter(UK_PAGE)
        links = re.findall(
            r"https://assets\.publishing\.service\.gov\.uk/[^\"']+Worker[^\"']*\.csv", page
        )
        if not links:
            raise ValueError("No register CSV link on the GOV.UK page.")
        return parse_uk(getter(links[0])), links[0]
    if source == "NL":
        return parse_nl(getter(NL_PAGE)), NL_PAGE
    if source == "DK":
        return parse_dk(getter(DK_PAGE)), DK_PAGE
    if source == "IE":
        year = datetime.now(UTC).year
        for candidate in (year, year - 1):
            url = IE_FILE.format(year=candidate)
            try:
                return parse_ie(getter(url, binary=True)), url
            except (ValueError, OSError, zipfile.BadZipFile, KeyError):
                if candidate == year - 1:
                    raise
        raise ValueError("No Irish permits file.")
    if source == "CA-LMIA":
        url = lmia_file(getter)
        return parse_lmia(getter(url, binary=True)), url
    if source == "CA-AIP-NL":
        return parse_aip_nl(getter(AIP_NL_PAGE)), AIP_NL_PAGE
    if source == "CA-AIP-NS":
        return parse_aip_ns(getter(AIP_NS_FILE, binary=True)), AIP_NS_FILE
    if source == "CA-NB-CWP":
        return curated(source)
    raise ValueError(f"Unknown list: {source}")


def refresh(*, force=False, getter=fetch, countries=None):
    """Download lists older than a week. Failures keep the previous copy.

    ``countries`` limits the run to these source ids (GB, NL, IE, CA-LMIA, CA-AIP-NL, ...).
    """
    results = []
    with closing(connect()) as connection:
        meta = {row["source"]: row for row in connection.execute("SELECT * FROM employer_sources")}
    for source in countries or SOURCES:
        if (
            not force
            and source in meta
            and time.time() - meta[source]["fetched_ts"] < REFRESH_SECONDS
        ):
            results.append({"source": source, "status": "fresh", "rows": meta[source]["rows"]})
            continue
        try:
            rows, url = download(source, getter)
            results.append({**store(source, url, rows), "status": "updated"})
        except (ValueError, OSError, KeyError, zipfile.BadZipFile, ElementTree.ParseError) as error:
            results.append({"source": source, "status": "error", "error": str(error)[:200]})
    return results


def import_file(source, path, url):
    """Store a list the user downloaded in their own browser (sites that block automated reads)."""
    if source not in IMPORTABLE:
        raise ValueError(f"Choose one of: {', '.join(IMPORTABLE)}")
    if urlsplit(url).scheme != "https":
        raise ValueError("Give the https page the file came from, for the evidence trail.")
    return {**store(source, url, parse_import(path, source)), "status": "imported"}


def candidates_for(company):
    """Name forms to try: the full name, and each side of a 'trading as' name."""
    parts = [
        company,
        *TRADING_AS.split(company),
        *re.split(r"\s+o/a\s+", company, flags=re.IGNORECASE),
    ]
    return {core(part) for part in parts if part.strip()}


def matches(company, country, connection):
    found = []
    for key in candidates_for(company):
        if len(key) < 3:
            continue
        found += connection.execute(
            "SELECT e.*, s.url, s.fetched_at FROM employers e JOIN employer_sources s USING(source)"
            " WHERE e.country = ? AND e.core = ?",
            (country.upper(), key),
        ).fetchall()
    return found


def signals(company, country, region=None, connection=None):
    """Programme and register evidence for an exact (legal-form-insensitive) employer match.

    A provincial programme only counts for a vacancy in that province (or of unknown province).
    """
    own = connection is None
    connection = connection or connect()
    try:
        rows = matches(company, country, connection)
    finally:
        if own:
            connection.close()
    region = (region or "").upper() or None
    rows = list({(row["source"], row["name"], row["region"]): row for row in rows}.values())
    programme = [
        row
        for row in rows
        if row["kind"] == "programme"
        and (not row["region"] or not region or row["region"] == region)
    ]
    register = [row for row in rows if row["kind"] == "register"]
    result = {"programme": None, "register": None}
    if programme:
        best = programme[0]
        result["programme"] = {
            "employer": best["name"],
            "programme": PROGRAMME_NAMES.get(best["source"]) or best["route"],
            "list": best["source"],
            "region": best["region"],
            "source": best["url"],
            "checked": best["fetched_at"],
            "occupations": best["occupations"] or None,
        }
    if register:
        rated = [row for row in register if row["rating"] != "B"] or register
        best = rated[0]
        result["register"] = {
            "employer": best["name"],
            "list": best["source"],
            "source": best["url"],
            "checked": best["fetched_at"],
            "route": best["route"],
            "rating": best["rating"] if best["source"] == "GB" else None,
            "reference": best["reference"],
            "occupations": best["occupations"] or None,
            "permits": best["permits"],
            "matches": len(register),
        }
    return result


def note_form(company, country, question, url=None):
    """An application form of this employer asked whether the applicant needs sponsorship: a
    sign that it considers such applicants. Recorded when a form is read, never looked for."""
    country = (country or "").upper()
    if not (company and country and question):
        return
    with closing(connect()) as connection, connection:
        for key in candidates_for(company):
            if len(key) >= 3:
                connection.execute(
                    "INSERT OR REPLACE INTO employer_forms(core, country, name, question, url,"
                    " seen_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (key, country, company, " ".join(question.split())[:300], url,
                     datetime.now(UTC).date().isoformat()),
                )


def forms():
    """{(core, country): evidence} for every employer whose form asked about sponsorship."""
    with closing(connect()) as connection:
        return {
            (row["core"], row["country"]): {
                "employer": row["name"], "question": row["question"], "source": row["url"],
                "checked": row["seen_at"],
            }
            for row in connection.execute("SELECT * FROM employer_forms")
        }


def form_evidence(company, country, known=None):
    """The recorded form question for this employer in this country, or None."""
    known = forms() if known is None else known
    for key in candidates_for(company or ""):
        found = known.get((key, (country or "").upper()))
        if found:
            return found
    return None


def lookup(company, country, connection=None):
    """Register evidence (sponsor licence / permits), or None. See signals() for programmes."""
    return signals(company, country, connection=connection)["register"]


def status():
    with closing(connect()) as connection:
        return [dict(row) for row in connection.execute("SELECT * FROM employer_sources")]
