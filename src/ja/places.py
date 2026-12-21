"""Read a board's free-text location label ("Halifax, NS", "Dublin, Ireland", "Remote - UK").

Used for job sources Rolecraft generated itself from employer lists, which have no
hand-written location map. Returns None when the country is not clear; such vacancies are
skipped (MARKET_UNRESOLVED) rather than guessed.
"""

import re

COUNTRY_NAMES = {
    "CA": ("canada",),
    "GB": (
        "united kingdom",
        "uk",
        "england",
        "scotland",
        "wales",
        "northern ireland",
        "great britain",
        "gb",
    ),
    "IE": ("ireland", "republic of ireland"),
    "NL": ("netherlands", "the netherlands", "nederland", "holland"),
    "FI": ("finland", "suomi"),
    "FR": ("france",),
    "IT": ("italy", "italia"),
    "CH": ("switzerland", "schweiz", "suisse", "svizzera"),
    "DE": ("germany", "deutschland"),
    "SE": ("sweden", "sverige"),
    "NO": ("norway", "norge"),
    "DK": ("denmark", "danmark"),
    "LU": ("luxembourg", "luxemburg"),
    "PT": ("portugal",),
    "AE": ("united arab emirates", "uae", "u.a.e."),
    "SA": ("saudi arabia", "kingdom of saudi arabia", "ksa"),
    "QA": ("qatar",),
    "KW": ("kuwait",),
    "OM": ("oman", "sultanate of oman"),
    "BH": ("bahrain", "kingdom of bahrain"),
}
GULF = {"AE", "SA", "QA", "KW", "OM", "BH"}
# Countries outside the markets above, named in a posting's location: such a job is in none of
# the markets, even when a city of the same name is in one ("Sydney, Australia" is not
# Sydney, Nova Scotia, seen 2026-12-13 on a Databricks posting).
ELSEWHERE = {
    "australia", "new zealand", "united states", "united states of america", "usa", "us",
    "india", "pakistan", "singapore", "japan", "china", "hong kong", "south korea", "korea",
    "brazil", "mexico", "argentina", "south africa", "spain", "belgium", "poland", "austria",
    "israel", "turkey", "philippines", "malaysia",
    "indonesia", "vietnam", "thailand", "egypt", "nigeria", "kenya", "colombia", "chile",
}
PROVINCES = {
    "NL": ("newfoundland", "newfoundland and labrador", "nl"),
    "NS": ("nova scotia", "ns"),
    "NB": ("new brunswick", "nb"),
    "PE": ("prince edward island", "pei", "pe"),
    "QC": ("quebec", "québec", "qc"),
    "ON": ("ontario", "on"),
    "MB": ("manitoba", "mb"),
    "SK": ("saskatchewan", "sk"),
    "AB": ("alberta", "ab"),
    "BC": ("british columbia", "bc"),
}
CITIES = {
    "CA": {
        "halifax": "NS",
        "dartmouth": "NS",
        "sydney": "NS",
        "truro": "NS",
        "st. john's": "NL",
        "st johns": "NL",
        "corner brook": "NL",
        "moncton": "NB",
        "fredericton": "NB",
        "saint john": "NB",
        "charlottetown": "PE",
        "summerside": "PE",
        "toronto": "ON",
        "ottawa": "ON",
        "mississauga": "ON",
        "waterloo": "ON",
        "vancouver": "BC",
        "victoria": "BC",
        "calgary": "AB",
        "edmonton": "AB",
        "winnipeg": "MB",
        "regina": "SK",
        "saskatoon": "SK",
        "montreal": "QC",
        "montréal": "QC",
    },
    "GB": dict.fromkeys(
        (
            "london",
            "manchester",
            "birmingham",
            "leeds",
            "bristol",
            "edinburgh",
            "glasgow",
            "cambridge",
            "oxford",
            "reading",
            "belfast",
            "cardiff",
            "liverpool",
            "newcastle",
        ),
        "",
    ),
    "IE": dict.fromkeys(("dublin", "cork", "galway", "limerick", "waterford", "athlone"), ""),
    "NL": dict.fromkeys(
        (
            "amsterdam",
            "rotterdam",
            "utrecht",
            "eindhoven",
            "the hague",
            "den haag",
            "delft",
            "leiden",
            "groningen",
        ),
        "",
    ),
    "FI": dict.fromkeys(("helsinki", "espoo", "tampere", "oulu", "turku", "vantaa"), ""),
    "FR": dict.fromkeys(("paris", "lyon", "marseille", "toulouse", "lille", "nantes"), ""),
    "IT": dict.fromkeys(("milan", "milano", "rome", "roma", "turin", "torino", "bologna"), ""),
    "CH": dict.fromkeys(("zurich", "zürich", "geneva", "genève", "basel", "bern", "lausanne"), ""),
    "DE": dict.fromkeys(
        ("berlin", "munich", "münchen", "hamburg", "frankfurt", "frankfurt am main", "cologne",
         "köln", "stuttgart", "düsseldorf", "leipzig", "dresden", "hanover", "hannover",
         "nuremberg", "nürnberg", "bonn", "karlsruhe", "mannheim", "essen", "dortmund"),
        "",
    ),
    "SE": dict.fromkeys(("stockholm", "gothenburg", "göteborg", "malmö", "malmo", "uppsala",
                         "linköping", "lund", "västerås", "örebro"), ""),
    "NO": dict.fromkeys(("oslo", "bergen", "trondheim", "stavanger", "kristiansand",
                         "drammen", "tromsø"), ""),
    "DK": dict.fromkeys(("copenhagen", "københavn", "aarhus", "odense", "aalborg",
                         "kongens lyngby", "lyngby"), ""),
    "LU": dict.fromkeys(("luxembourg city", "esch-sur-alzette", "kirchberg", "strassen",
                         "bertrange", "leudelange"), ""),
    "PT": dict.fromkeys(("lisbon", "lisboa", "porto", "braga", "coimbra", "aveiro", "faro",
                         "oeiras", "funchal"), ""),
    "AE": dict.fromkeys(("dubai", "abu dhabi", "sharjah", "ajman", "ras al khaimah",
                         "fujairah", "al ain"), ""),
    "SA": dict.fromkeys(("riyadh", "jeddah", "dammam", "khobar", "al khobar", "dhahran",
                         "mecca", "makkah", "medina", "neom", "jubail"), ""),
    "QA": dict.fromkeys(("doha", "lusail", "al wakrah", "ras laffan"), ""),
    "KW": dict.fromkeys(("kuwait city", "ahmadi", "hawalli", "salmiya"), ""),
    "OM": dict.fromkeys(("muscat", "salalah", "sohar", "duqm"), ""),
    "BH": dict.fromkeys(("manama", "muharraq", "riffa"), ""),
}
# Words that mark an ad written in the country's own language (eight or more in its opening).
LOCAL_WORDS = {
    "DE": ("de", r"\b(und|wir|sie|für|mit|ihre|unser|erfahrung|kenntnisse|aufgaben)\b"),
    "SE": ("sv", r"\b(och|vi|du|för|med|att|erfarenhet|söker|tjänsten)\b"),
    "NO": ("nb", r"\b(og|vi|du|for|med|å|erfaring|søker|stillingen)\b"),
    "DK": ("da", r"\b(og|vi|du|for|med|at|erfaring|søger|stillingen)\b"),
    "PT": ("pt", r"\b(e|para|com|uma|experiência|empresa|funções|conhecimentos)\b"),
    "LU": ("fr", r"\b(nous|vous|poste|entreprise|expérience|vos|avec)\b"),
}
REMOTE = re.compile(
    r"\b(remote|anywhere|work from home|home[- ]based|fully distributed)\b", re.IGNORECASE
)
FRENCH = re.compile(r"\b(nous|vous|poste|entreprise|expérience|vos|avec)\b", re.IGNORECASE)


def parts(label):
    return [
        " ".join(part.split()).casefold()
        for part in re.split(r"[,/|;()\-–]", label)
        if part.strip()
    ]


def resolve(label, description=""):
    pieces = parts(label or "")
    if not pieces:
        return None
    country = region = city = None
    named = {code for code, names in COUNTRY_NAMES.items() if any(p in names for p in pieces)}
    if not named and any(piece in ELSEWHERE for piece in pieces[1:] or pieces):
        return None  # a country outside the markets: no city of the same name stands in
    for piece in pieces:
        for code, names in COUNTRY_NAMES.items():
            if piece in names:
                country = code
        for code, names in PROVINCES.items():
            if piece in names and len(pieces) > 1:
                country, region = country or "CA", code
    for piece in pieces:
        for code, cities in CITIES.items():
            if piece in cities and (country in (None, code)):
                country, city = code, " ".join(w[:1].upper() + w[1:] for w in piece.split())
                region = region or cities[piece] or None
    if country is None:
        return None
    language = (
        "fr"
        if country in {"FR", "CA", "CH"} and len(FRENCH.findall(description[:3000])) >= 8
        else "en"
    )
    if (
        country == "IT"
        and len(
            re.findall(r"\b(della|degli|esperienza|lavoro)\b", description[:3000], re.IGNORECASE)
        )
        >= 5
    ):
        language = "it"
    if country in LOCAL_WORDS:
        code, words = LOCAL_WORDS[country]
        if len(re.findall(words, description[:3000], re.IGNORECASE)) >= 8:
            language = code
    found = {"country": country, "city": city or pieces[0].title(), "language": language}
    if region:
        found["region"] = region
    return found


def is_remote(label, description=""):
    if REMOTE.search(label or ""):
        return True
    return bool(
        re.search(
            r"\b(fully remote|100% remote|remote[- ]first)\b", description[:6000], re.IGNORECASE
        )
    )
