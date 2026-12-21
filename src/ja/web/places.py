"""Where a job is, which visa route it rests on, and which of the candidate's categories it is.

Used by the dashboard to group jobs by country (in the candidate's order), to say plainly why a
job counts for a visa ("Atlantic Immigration Program (Nova Scotia)", "Positive LMIA employer"),
and to filter by category (sales, delivery, customer success).
"""

import re
from functools import lru_cache

from ..roles import resolve_family

COUNTRY_NAMES = {
    "CA": "Canada", "FR": "France", "IT": "Italy", "GB": "United Kingdom", "IE": "Ireland",
    "NL": "Netherlands", "DE": "Germany", "ES": "Spain", "PT": "Portugal", "BE": "Belgium",
    "CH": "Switzerland", "AT": "Austria", "SE": "Sweden", "DK": "Denmark", "NO": "Norway",
    "FI": "Finland", "PL": "Poland", "US": "United States", "AU": "Australia", "NZ": "New Zealand",
    "SG": "Singapore", "AE": "United Arab Emirates", "JP": "Japan", "IN": "India",
    "LU": "Luxembourg", "CZ": "Czechia", "RO": "Romania", "GR": "Greece",
    "SA": "Saudi Arabia", "QA": "Qatar", "KW": "Kuwait", "OM": "Oman", "BH": "Bahrain",
}
DEFAULT_ORDER = ["CA", "FR", "IT", "GB", "IE", "NL"]
# Parts of a country a batch can be made for (Scotland within the United Kingdom): a job is
# there when its location names the part or one of its towns.
REGIONS = {
    "GB-SCT": ("GB", "Scotland", ["scotland", "edinburgh", "glasgow", "aberdeen", "dundee",
                                  "inverness", "stirling", "perth", "livingston", "falkirk",
                                  "paisley", "east kilbride", "kilmarnock", "ayr", "dumfries",
                                  "fife", "lanarkshire", "renfrewshire", "lothian", "highlands"]),
    "GB-WLS": ("GB", "Wales", ["wales", "cardiff", "swansea", "newport", "wrexham", "bangor",
                               "aberystwyth"]),
    "GB-NIR": ("GB", "Northern Ireland", ["northern ireland", "belfast", "derry", "londonderry",
                                          "lisburn", "newry"]),
}


def region_of(country, location):
    """The part of the country a job's location names (GB-SCT), or None."""
    text = f" {str(location or '').casefold()} "
    for code, (parent, _, towns) in REGIONS.items():
        if parent == country and any(f" {town}" in text.replace(",", " ") for town in towns):
            return code
    return None


def place_name(code):
    return REGIONS[code][1] if code in REGIONS else COUNTRY_NAMES.get(code, code)
# Places that name a country without saying it (cities, provinces, common short forms).
PLACES = {
    "CA": ["canada", "toronto", "vancouver", "montreal", "montréal", "ottawa", "calgary",
           "edmonton", "winnipeg", "halifax", "waterloo", "kitchener", "mississauga", "victoria bc",
           "quebec", "québec", "ontario", "british columbia", "alberta", "nova scotia",
           "new brunswick", "newfoundland", "prince edward island", "saskatchewan", "manitoba",
           "moncton", "fredericton", "st. john's", "saint john", "charlottetown", "regina",
           "saskatoon", "markham", "burnaby"],
    "FR": ["france", "paris", "lyon", "marseille", "toulouse", "lille", "bordeaux", "nantes",
           "sophia antipolis", "grenoble", "île-de-france", "ile-de-france"],
    "IT": ["italy", "italia", "milan", "milano", "rome", "roma", "turin", "torino", "bologna",
           "florence", "firenze", "naples", "napoli"],
    "GB": ["united kingdom", "england", "scotland", "wales", "london", "manchester",
           "edinburgh", "glasgow", "birmingham", "bristol", "leeds", "cambridge", "oxford",
           "belfast", "reading", "uk&i", "uki"],
    "IE": ["ireland", "dublin", "cork", "galway", "limerick"],
    "NL": ["netherlands", "the netherlands", "amsterdam", "rotterdam", "utrecht", "eindhoven",
           "the hague", "den haag", "holland"],
    "DE": ["germany", "deutschland", "berlin", "munich", "münchen", "hamburg", "frankfurt",
           "cologne", "köln", "stuttgart", "düsseldorf"],
    "ES": ["spain", "españa", "madrid", "barcelona", "valencia"],
    "PT": ["portugal", "lisbon", "lisboa", "porto"],
    "BE": ["belgium", "brussels", "bruxelles", "antwerp"],
    "CH": ["switzerland", "zurich", "zürich", "geneva", "genève", "basel", "lausanne"],
    "AT": ["austria", "vienna", "wien"],
    "SE": ["sweden", "sverige", "stockholm", "gothenburg", "göteborg", "malmö"],
    "DK": ["denmark", "copenhagen", "aarhus", "odense"],
    "NO": ["norway", "oslo", "bergen", "trondheim", "stavanger"],
    "FI": ["finland", "helsinki", "espoo", "tampere"],
    "PL": ["poland", "warsaw", "krakow", "kraków", "wroclaw", "wrocław"],
    "US": ["united states", "usa", "new york", "san francisco", "seattle", "boston", "austin",
           "chicago", "los angeles", "denver", "atlanta", "miami", "washington, dc",
           "new england"],  # before "england": the earliest place named wins
    # states first: "New South Wales" was read as Wales, so Australian jobs reached UK batches
    "AU": ["australia", "sydney", "melbourne", "brisbane", "new south wales", "nsw", "queensland",
           "western australia", "south australia", "tasmania", "adelaide", "canberra"],
    "SG": ["singapore"],
    "AE": ["united arab emirates", "uae", "dubai", "abu dhabi", "sharjah"],
    "SA": ["saudi arabia", "ksa", "riyadh", "jeddah", "dammam", "khobar", "dhahran", "neom"],
    "QA": ["qatar", "doha", "lusail"],
    "KW": ["kuwait"],
    "OM": ["oman", "muscat", "salalah"],
    "BH": ["bahrain", "manama"],
    "LU": ["luxembourg", "kirchberg", "esch-sur-alzette"],
    "JP": ["japan", "tokyo"],
    "IN": ["india", "bangalore", "bengaluru", "mumbai", "hyderabad", "pune", "delhi"],
}
_PATTERNS = [(code, re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(p) for p in places)
                               + r")(?![\w-])", re.IGNORECASE))
             for code, places in PLACES.items()]
# Aggregator boards that carry the country in their name (adzuna-ca, jobtech-se).
BOARD_COUNTRY = re.compile(r"-(?P<code>[a-z]{2})$")


def country_of(structured, location, board=""):
    """ISO country code: the stored one, else the first place named in the location text, else
    the board's country. None when nothing says."""
    if structured:
        return structured.upper()
    text = location or ""
    found = [(m.start(), code) for code, pattern in _PATTERNS for m in [pattern.search(text)] if m]
    if found:
        return min(found)[1]
    hint = BOARD_COUNTRY.search(board or "")
    if hint and hint["code"].upper() in COUNTRY_NAMES:
        return hint["code"].upper()
    return None


REGISTERS = {
    "CA": "Positive LMIA employer (Canada)",
    "GB": "UK licensed sponsor (Skilled Worker)",
    "IE": "Employer with recent Irish employment permits",
    "NL": "IND recognised sponsor (Netherlands)",
    "DK": "Certified for Denmark's Fast-Track Scheme",
}


FORM_ROUTE = "The employer's application form asks whether you need sponsorship"


def route_of(sponsorship, country):
    """The visa route a job rests on, in plain words, and its kind: 'programme', 'register',
    'ad' or 'none'."""
    kind = sponsorship.get("kind") or ""
    evidence = sponsorship.get("evidence") if isinstance(sponsorship.get("evidence"), dict) else {}
    programme = (sponsorship.get("programme") or {}) if isinstance(
        sponsorship.get("programme"), dict) else {}
    name = programme.get("programme") or evidence.get("programme")
    tier = sponsorship.get("tier") or {"A": 3, "B": 4, "C": 5}.get(sponsorship.get("category"))
    if name:
        if kind == "jobbank_lmia":
            return f"{name} · LMIA requested on Job Bank", "programme"
        return (f"{name} · the ad offers sponsorship" if tier == 1 else name), "programme"
    if kind == "jobbank_lmia":
        return "Job Bank: the employer asked to hire a foreign worker (LMIA)", "ad"
    if kind == "jobbank_abroad":
        return "Job Bank: the employer accepts applicants from abroad", "ad"
    if kind == "country_rule":
        return "Gulf: the employer arranges the work visa", "register"
    if kind == "employer_register" or tier == 4:
        source = str(evidence.get("source") or "")
        code = ("CA" if "canada.ca" in source else "GB" if "gov.uk" in source
                else "NL" if "ind.nl" in source else "DK" if "nyidanmark.dk" in source
                else "IE" if "enterprise.gov.ie" in source else (country or ""))
        return REGISTERS.get(code, "Employer on an official sponsor register"), "register"
    if tier == 3 or sponsorship.get("category") == "A":
        return "The ad offers visa sponsorship", "ad"
    return "No sponsorship signal", "none"


CATEGORIES = {
    "sales": "Sales, account executive and business development",
    "delivery": "Project and delivery management",
    "customer_success": "Customer success",
    "coordination": "Coordination, operations and office support",
}
# Other professions: never the candidate's role, whatever else the title says.
OTHER_PROFESSION = re.compile(  # profession nouns, not the field sold to ('Sales, Security')
    r"\b(engineers?|engineering manager|developers?|architects?|scientists?|researchers?|"
    r"counsel|lawyer|attorney|paralegal|designers?|illustrator|animator|recruiters?|sourcer|"
    r"analysts?|physician|doctor|nurse|pharmacist|dentist|therapist|accountant|auditor|"
    r"actuary|economist|teacher|professor|lecturer|chef|cook|electrician|plumber|welder|"
    r"mechanic|technician|driver|pilot|translator|writer|writing|editor|product (manager|owner|"
    r"lead)|intern|internship)\b", re.IGNORECASE)
HARD_PROFESSION = re.compile(  # never the candidate's role, whatever else the title says
    r"\b(engineers?|developers?|architects?|scientists?|stage|stagiaire?|werkstudent|"
    r"praktik\w*|accounts? (payable|receivable)|payroll|bookkeep\w*|tax|legal)\b", re.IGNORECASE)
TOO_SENIOR = re.compile(r"^\s*(vp|svp|evp|vice[- ]president|chief|c[eotf]o|head of|director|"
                        r"principal|staff|distinguished|general manager)\b|\b(vp|vice president|"
                        r"director|head of)\b", re.IGNORECASE)
KEYWORD_CATEGORY = (  # customer success is read first, in category_of
    ("sales", re.compile(
        r"\b(sales|account executive|business develop(ment|er)|bdr|sdr|ae|partner(ship)?s? "
        r"manager|channel (sales|manager|partner)|alliances? manager|inside sales|"
        r"territory manager|key account)\b", re.IGNORECASE)),
    ("delivery", re.compile(
        r"\b(project (manager|lead|coordinator|officer|administrator)|program(me)? manager|"
        r"delivery (manager|lead|partner)|engagement manager|implementation (manager|lead|"
        r"specialist|consultant)|pmo|scrum master|service delivery|onboarding specialist)\b",
        re.IGNORECASE)),
    ("coordination", re.compile(
        r"\b(coordinator|co-ordinator|administrative (assistant|coordinator|officer)|"
        r"office (manager|administrator|coordinator|assistant)|operations (coordinator|"
        r"associate|specialist|assistant)|customer service (representative|agent|associate|"
        r"specialist)|client service(s)? (representative|associate|specialist|coordinator)|"
        r"executive assistant|admin assistant|receptionist|dispatcher|logistics coordinator)\b",
        re.IGNORECASE)),
)
# Hands-on jobs anyone can be trained for: no degree, licence or trade ticket needed.
BLUE_COLLAR = re.compile(
    r"\b(labou?rers?|general (labou?r|help|helper|worker)|farm (worker|hand|labou?rer|"
    r"supervisor|helper)|agricultural (worker|labou?rer)|harvest(er|ers|ing)?|pickers?|"
    r"packers?|packager|mushroom|greenhouse (worker|labou?rer|helper)|nursery (worker|"
    r"labou?rer)|livestock|dairy (farm )?worker|fish (plant|processing|cutter)|"
    r"seafood (plant|processing|worker)|poultry|meat (processing|packing|plant)|"
    r"(food|fish|plant) (processing|production) (worker|labou?rer|helper)|"
    r"production (worker|labou?rer|associate|helper)|assembl(er|y worker)|warehouse|"
    r"store ?keeper|stock (clerk|keeper|associate|handler)|shelf stocker|store clerk|"
    r"shipper|receiver|material handler|order picker|cleaners?|janitor|custodian|"
    r"housekeep(er|ing)|room attendant|dishwasher|kitchen (helper|hand|porter|assistant)|"
    r"food (counter|service) (attendant|worker|helper)|cashier|retail (associate|clerk|"
    r"worker)|car wash|landscap(e|ing) (labou?rer|worker|helper)|construction (labou?rer|"
    r"helper)|baker(y)? helper|sandwich artist|crew member|hotel front desk|"
    r"front desk (agent|clerk))\b", re.IGNORECASE)
COLLAR_LABEL = {"white": "White collar", "blue": "Blue collar"}
CUSTOMER_SUCCESS = re.compile(
    r"\b(customer|client)\s+(success|experience|onboarding|outcomes?)\b|\bcsm\b|"
    r"\b(customer|client)\s+(account\s+)?manager\b|\bonboarding\s+manager\b|"
    r"\baccount\s+manager\b|\bcustomer\s+engagement\b", re.IGNORECASE)
FAMILY_CATEGORY = {"business_development_sales": "sales", "project_delivery": "delivery"}


@lru_cache(maxsize=50_000)
def family_of(title):
    """The role family of a title; remembered, because lists ask for every job on every load."""
    return resolve_family(title or "")[0]


@lru_cache(maxsize=20_000)
def category_of(title):
    """'sales', 'delivery', 'customer_success' or None. Customer success is read from the title
    (the role catalog has no such family); 'account manager' counts as customer success."""
    title = title or ""
    if HARD_PROFESSION.search(title) or (
            OTHER_PROFESSION.search(title) and not CUSTOMER_SUCCESS.search(title)):
        return None  # 'Sales Engineer', 'Data Project Manager': another profession first
    if TOO_SENIOR.search(title):
        return None  # VP, director, head of: beyond the candidate's level
    if CUSTOMER_SUCCESS.search(title):
        return "customer_success"
    found = FAMILY_CATEGORY.get(resolve_family(title)[0])
    if found:
        return found
    for category, pattern in KEYWORD_CATEGORY:
        if pattern.search(title):
            return category
    return None


# a posting only the company's own staff may apply to ("Account Executive (Internal)"); not
# "Internal Communications Manager", which is a job like any other
INTERNAL_ONLY = re.compile(r"\(\s*internal[^)]*\)|\[\s*internal\s*\]|[-–|:]\s*internal\s*$|"
                           r"\binternal (?:candidates?|applicants?|staff|employees?) only\b|"
                           r"\binternal only\b|\binternal (?:posting|vacancy|transfer)\b", re.I)


@lru_cache(maxsize=20_000)
def collar_of(title):
    """'white' for the candidate's own kind of role, 'blue' for hands-on jobs anyone can be
    trained for, None for everything else (other professions are never picked, nor a job
    only the company's own staff may apply to)."""
    if INTERNAL_ONLY.search(title or ""):
        return None
    if category_of(title):
        return "white"
    if BLUE_COLLAR.search(title or "") and not TOO_SENIOR.search(title or ""):
        return "blue"
    return None


ELSEWHERE = {  # regions a title may name; a job aimed at one is not for another country
    "apac": set(), "asia": set(), "anz": set(), "australia": set(), "new zealand": set(),
    "japan": set(), "india": set(), "singapore": set(), "latam": set(), "brazil": set(),
    "mexico": set(), "emea": {"GB", "IE", "NL", "FR", "IT", "DE"}, "europe": {"GB", "IE", "NL", "FR", "IT", "DE"},
    "benelux": {"NL"}, "dach": {"DE", "AT", "CH"}, "nordics": {"SE", "DK", "NO", "FI"},
    "uk&i": {"GB", "IE"}, "uki": {"GB", "IE"}, "north america": {"CA"}, "namer": {"CA"},
    "us": set(), "usa": set(), "united states": set(), "americas": {"CA"},
}


@lru_cache(maxsize=50_000)
def aimed_elsewhere(title, country):
    """True when the title names a region or country other than `country` (for example
    'Account Executive, Australia' in the Canada list)."""
    low = " " + re.sub(r"[^a-z&]+", " ", (title or "").casefold()) + " "
    for region, members in ELSEWHERE.items():
        if f" {region} " in low and country not in members:
            return True
    for code, names in PLACES.items():
        if code != country and any(f" {n} " in low for n in names if len(n) > 3):
            return True
    return False


def country_rank(code, order):
    return order.index(code) if code in order else len(order) + (code is None)


# --- jobs the candidate cannot get, and the order of the rest ------------------------------

CITIZENS_ONLY = re.compile(
    r"citi?zenship (is )?(a )?(required|requirement|mandatory)|citizens? only"
    r"|must (be|hold)\b[^.]{0,40}\bciti?zen|requires?\b[^.]{0,40}\bciti?zenship", re.I)
CLEARANCE = re.compile(
    r"\b(top secret|ts/sci|secret|security|government|enhanced reliability|sc|dv|nato)"
    r"[- ]clearance|clearance (is )?required|\b(active|current|existing) clearance", re.I)
NO_CLEARANCE = re.compile(r"\bno (security )?clearance|clearance (is )?not (required|needed)", re.I)
TAGS = re.compile(r"<[^>]+>")
_restricted = {}


def restriction(vacancy_id, title, description):
    """Why a foreign candidate cannot get this job, read from the ad itself (no model): it
    requires the country's citizenship or a security clearance. None when it is open."""
    key = (vacancy_id, len(description or ""))
    if key not in _restricted:
        text = f"{title}. {TAGS.sub(' ', description or '')[:20000]}"
        if CITIZENS_ONLY.search(text):
            reason = "Requires citizenship"
        elif CLEARANCE.search(text) and not NO_CLEARANCE.search(text):
            reason = "Requires security clearance"
        else:
            reason = None
        _restricted[key] = reason
    return _restricted[key]


JUNIOR = re.compile(r"\b(graduate|junior|jr|entry|associate|assistant|trainee|representative|"
                    r"coordinator|[sb]dr|administrator|clerk)\b", re.I)
SENIOR = re.compile(r"\b(senior|sr|lead|enterprise|strategic|major|global|named)\b", re.I)


def size_of(postings):
    """Employer size from how many jobs it has open: small firms post a handful, the largest
    hundreds. Small and mid-size employers read every application, so they answer more often."""
    return "small" if postings <= 5 else "medium" if postings <= 40 else "large"


SIZE_LABEL = {"small": "Small employer", "medium": "Mid-size employer", "large": "Large employer"}


def chance(card, postings, mine, today=None):
    """0–100: how likely this application is to get an interview call, from facts already
    stored. Everything on the shortlist is applied to; this only sets the order."""
    score = 30 if card["category"] in mine else 20 if card["collar"] == "white" else 12
    score += {"programme": 25, "register": 17, "ad": 12, "form": 8}.get(card["route_kind"], 0)
    score += {"small": 20, "medium": 13, "large": 4}[size_of(postings)]
    title = card["title"]
    score += 6 if JUNIOR.search(title) else -8 if SENIOR.search(title) else 0
    seen = (card.get("first_seen") or "")[:10]
    if seen:
        from datetime import date  # noqa: PLC0415
        age = ((today or date.today()) - date.fromisoformat(seen)).days
        score += 10 if age <= 3 else 6 if age <= 7 else 3 if age <= 14 else 0
    score += 5 if card.get("source") == "jobbank" else 0  # read by the employer, not a filter
    return max(0, min(100, score))
