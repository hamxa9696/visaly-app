"""Question types beyond the core rules: written answers drawn from the letter and CV already
made for the job, facts read from the profile, and the candidate's standing answers.

The catalogue is `skill/standards/question-types.yaml`. Nothing here calls a model: a question
with no answer returns None and goes on to the answer bank, the model, or the candidate.
"""

import functools
import re
from datetime import date

import yaml

from .market import skill_root

LANGUAGE_CODES = {"english": "en", "french": "fr", "dutch": "nl", "german": "de", "italian": "it",
                  "spanish": "es", "urdu": "ur", "japanese": "ja", "arabic": "ar", "hindi": "hi"}
LANGUAGE_NAMES = {code: name.capitalize() for name, code in LANGUAGE_CODES.items()}
# CEFR level -> the words forms offer, best match first
LEVEL_WORDS = {
    "C2": ("native", "bilingual", "mother tongue", "fluent", "proficient", "advanced"),
    "C1": ("fluent", "full professional", "advanced", "proficient", "professional"),
    "B2": ("upper intermediate", "professional working", "professional", "intermediate", "good"),
    "B1": ("intermediate", "limited working", "conversational", "good"),
    "A2": ("elementary", "basic", "beginner"),
    "A1": ("beginner", "basic", "elementary"),
}
LEVEL_SAY = {"C2": "Native or bilingual", "C1": "Fluent (C1)", "B2": "Upper intermediate (B2)",
             "B1": "Intermediate (B1)", "A2": "Elementary (A2)", "A1": "Beginner (A1)"}
DEGREE_WORDS = (("doctor", r"\bph\.?d|doctor"), ("master", r"\bm\.?(sc|a|ba|eng)\b|master|mba"),
                ("bachelor", r"\bb\.?(sc|a|ba|eng|com|s)\b|bachelor|bba|\(hons"),
                ("diploma", r"diploma|associate"))
NOT_LETTER = re.compile(r"^(dear |yours |kind regards|best regards|sincerely|willing to relocate|"
                        r"seeking work in|i would welcome|thank you for)", re.IGNORECASE)


@functools.cache
def catalogue():
    data = yaml.safe_load((skill_root() / "standards/question-types.yaml").read_text("utf-8"))
    barred = re.compile(data["not_essay"])
    return [{**item, "compiled": [re.compile(p) for p in item["patterns"]],
             "barred": barred if item["kind"] == "essay" else None}
            for item in data["types"]]


def category(key):
    """The catalogue type of a question (folded to lower-case words), or None."""
    for item in catalogue():
        if item["barred"] and item["barred"].search(key):
            continue
        if any(pattern.search(key) for pattern in item["compiled"]):
            return item["id"]
    return None


def is_type(name):
    return any(item["id"] == name for item in catalogue())


# --- helpers -------------------------------------------------------------------------------

def _options(field):
    return field.get("options") or []


def _yes_no(field, value):
    from .screening import yes_no  # noqa: PLC0415 - screening imports this module

    return yes_no(_options(field), bool(value))


def _pick(field, *wanted):
    """The option that contains one of the wanted words, in order of preference."""
    for want in wanted:
        for option in _options(field):
            if want and want.casefold() in option.casefold():
                return option
    return None


def _room(field):
    """How much the form lets you write."""
    limit = field.get("maxlength") or field.get("max_chars")
    usual = 1400 if field.get("type") == "textarea" else 240
    stated = re.search(r"(\d{2,4})\s*(words|characters|chars)", str(field.get("label", "")), re.I)
    if stated:  # "max 200 words", "up to 500 characters" in the question itself
        size = int(stated.group(1)) * (6 if stated.group(2).lower() == "words" else 1)
        usual = min(size, 4000)
    return min(int(limit), usual) if limit else usual


def _fit(paragraphs, room):
    """As many whole paragraphs as fit; a single long one is cut at a sentence end."""
    kept, used = [], 0
    for paragraph in paragraphs:
        if used + len(paragraph) + 2 > room:
            break
        kept.append(paragraph)
        used += len(paragraph) + 2
    if kept:
        return "\n\n".join(kept)
    first = paragraphs[0] if paragraphs else ""
    sentences, out = re.split(r"(?<=[.!?])\s+", first), ""
    for sentence in sentences:
        if len(out) + len(sentence) + 1 > room:
            break
        out = f"{out} {sentence}".strip()
    return out or None


def letter_paragraphs(facts):
    """The body of the cover letter written for this job: no greeting, sign-off or stock lines."""
    parts = [p.strip() for p in (facts.letter_text or "").split("\n\n") if p.strip()]
    name = (facts.profile.get("name") or "").casefold()
    return [p for p in parts if len(p) > 80 and not NOT_LETTER.match(p)
            and p.casefold() != name]


def _evidence(facts, kind):
    return [item for item in facts.profile.get("evidence", {}).values() if item.get("type") == kind]


def _latest_role(facts):
    roles = _evidence(facts, "role")
    current = [r for r in roles if not r.get("end")]
    return max(current or roles, key=lambda r: r.get("start") or "", default=None)


def _degree(facts):
    found = _evidence(facts, "education")
    text = " ".join(str(item.get("display") or item.get("title") or "") for item in found)
    for level, pattern in DEGREE_WORDS:
        for item in found:
            line = str(item.get("display") or item.get("title") or item.get("description") or "")
            if re.search(pattern, line, re.IGNORECASE):
                return level, line
    return (None, text) if text else (None, None)


# --- answers -------------------------------------------------------------------------------

def motivation(field, facts):
    paragraphs = letter_paragraphs(facts)
    if not paragraphs or field.get("type") not in ("text", "textarea"):
        return None
    company = (facts.job.get("company") or "").split()[0].casefold()
    about_them = [p for p in paragraphs[1:] if company and company in p.casefold()]
    chosen = [paragraphs[0], *about_them[-1:]]
    return _fit(chosen, _room(field)) or _fit(paragraphs[:1], _room(field))


def fit(field, facts):
    paragraphs = letter_paragraphs(facts)
    if not paragraphs or field.get("type") not in ("text", "textarea"):
        return None
    middle = paragraphs[1:-1] or paragraphs
    return _fit(middle, _room(field)) or _fit(paragraphs[:1], _room(field))


def about(field, facts):
    summary = getattr(facts, "cv_summary", "") or ""
    if not summary or field.get("type") not in ("text", "textarea"):
        return None
    return _fit([summary], _room(field))


def additional(field, facts):
    if field.get("type") not in ("text", "textarea"):
        return None
    from .workflow import support_line  # noqa: PLC0415

    needs = facts.get("needs_sponsorship", {})
    if isinstance(needs, dict):
        needs = needs.get((facts.job.get("country") or "").upper(), needs.get("default"))
    if not needs:
        return None
    lines = ["I will need employer visa sponsorship to take up this role and am ready to relocate.",
             support_line(facts.folder, facts.job)]
    return _fit([" ".join(filter(None, lines))], _room(field))


def current_company(field, facts):
    role = _latest_role(facts)
    return role and role.get("company")


HONORIFIC = re.compile(r"^(mr|mrs|ms|miss|mx|dr|prof)\.?$", re.IGNORECASE)


def current_title(field, facts):
    if any(HONORIFIC.match(str(o).strip()) for o in _options(field)):
        # "Title" as in Mr / Ms: the candidate's own form of address, never a job title
        gender = str((facts.get("sensitive_answers") or {}).get("gender") or "").casefold()
        word = "Mr" if gender in ("man", "male") else "Ms" if gender in ("woman", "female") else ""
        return next((o for o in _options(field) if word and str(o).strip().rstrip(".").casefold()
                     == word.casefold()), None)
    role = _latest_role(facts)
    return role and role.get("title")


def currently_employed(field, facts):
    role = _latest_role(facts)
    if not role:
        return None
    working = not role.get("end") or role["end"] >= date.today().isoformat()[:7]
    return _yes_no(field, working) if _options(field) else ("Yes" if working else "No")


def education_level(field, facts):
    level, line = _degree(facts)
    if not line:
        return None
    if _options(field):
        yes_no = _yes_no(field, level in ("bachelor", "master", "doctor"))
        return _pick(field, level or "", {"bachelor": "undergraduate", "master": "postgraduate",
                                          "doctor": "phd"}.get(level, "")) or yes_no
    return line


def school(field, facts):
    _, line = _degree(facts)
    kinds = "University|College|Institute|School|Academy|Polytechnic"
    found = re.search(rf"((?:{kinds}) of [A-Z][A-Za-z&' ]+|[A-Z][A-Za-z&' ]+ (?:{kinds}))", line or "")
    return found.group(1).strip() if found else None


def field_of_study(field, facts):
    _, line = _degree(facts)
    found = re.match(r"\s*[A-Za-z.]+(?: \(Hons\.?\))?\s+(?:in |of )?([A-Z][A-Za-z &]+?)\s*[–\-,(]",
                     line or "")
    return found.group(1).strip() if found else None


def graduation_year(field, facts):
    _, line = _degree(facts)
    years = re.findall(r"\b(?:19|20)\d{2}\b", line or "")
    return (_pick(field, years[-1]) if _options(field) else years[-1]) if years else None


def language_level(field, facts):
    label = str(field.get("label", "")).casefold()
    asked = next((code for name, code in LANGUAGE_CODES.items() if name in label), None)
    if not asked:
        return None
    level = (facts.profile.get("languages") or {}).get(asked)
    speaks = level in ("B1", "B2", "C1", "C2")
    options = _options(field)
    if options:
        return _pick(field, *LEVEL_WORDS.get(level, ())) or _yes_no(field, speaks) \
            or _pick(field, "none", "no ")
    if re.match(r"\s*(do|can|are) ", label):
        return "Yes" if speaks else "No"
    return LEVEL_SAY.get(level, "None")


def languages(field, facts):
    known = facts.profile.get("languages") or {}
    if not known or _options(field):
        return None
    order = sorted(known.items(), key=lambda item: item[1], reverse=True)
    return ", ".join(f"{LANGUAGE_NAMES.get(code, code.upper())} ({level})" for code, level in order)


STREET_BOX = re.compile(r"\b(line ?1|line one|address 1|street|house|building|flat|apartment)\b|^(home |postal |"
                        r"mailing |residential )?address line$")
STREETLIKE = re.compile(r"\d|\b(street|st|road|rd|lane|avenue|ave|house|flat|apartment|apt|block|sector|"
                        r"phase|colony|town|plot|floor|building|drive|close|way|place|court|crescent)\b", re.I)


def street_address(facts):
    """The street address the candidate gave in Settings, or None. A city and country alone
    ("Lahore, Pakistan", as onboarding once saved) is not one."""
    own = " ".join(str(facts.get("address") or "").split())
    return own if own and STREETLIKE.search(own) else None


def address(field, facts):
    """The candidate's own street address when they gave one (Settings). A box for the street
    ("Address Line 1") is never given the city: it is left for the candidate. A general
    "Address" or "Where do you live?" gets the city they live in when there is no street."""
    own = street_address(facts)
    if own:
        return own
    if STREET_BOX.search(re.sub(r"[^a-z0-9]+", " ", str(field.get("label") or "").casefold()).strip()):
        return None
    return str(facts.profile.get("city") or facts.get("city") or facts.get("address") or "").strip() or None


def country_of_residence(field, facts):
    """The country the candidate lives in: their own answer (Form answers), else the country
    written with their city, else the country of a city Visaly knows. Set-up saves the city
    alone ("Manchester"), so this was left empty on every form."""
    from . import places  # noqa: PLC0415

    city = str(facts.profile.get("city") or facts.get("city") or "")
    country = " ".join(str(facts.get("country") or "").split()) or (
        city.split(",")[-1].strip() if "," in city else None)
    if not country and (found := places.resolve(city)):
        country = " ".join(w.capitalize() for w in places.COUNTRY_NAMES[found["country"]][0].split())
    if not country:
        return None
    if not _options(field):
        return country
    # a list you type into draws only its first choices (Greenhouse: 200 of ~245) until typed
    # in: the country itself, and the page types it and picks the match
    # (a fixed list, a select or radio buttons, shows every choice: never)
    return _pick(field, country) or (None if field.get("type") in ("select", "radio", "checkbox") else country)


def adult(field, facts):
    # a completed degree and years of work on the confirmed profile: an adult
    if not (_evidence(facts, "education") and _evidence(facts, "role")):
        return None
    return _yes_no(field, True)


# What the job itself asks of whoever takes it. The candidate chose to apply, so these are
# answered Yes unless they said otherwise in their standing answers. Never things a person
# holds or is (a licence, a right to work, a clearance): those come only from the facts.
WILLING = {"willing_to_travel", "shifts_ok", "full_time_ok", "background_check_ok"}
NO_ADJUSTMENTS = "I do not need any adjustments for the interview process at this stage."


def adjustments(field, facts):
    """'Tell us about any adjustments you need at interview.' The candidate's own standing
    answer when they gave one; otherwise that none are requested for now."""
    said = facts.get("interview_adjustments")
    options = _options(field)
    if options:
        if said:
            return _pick(field, said)
        return _yes_no(field, False) or next(
            (o for o in options if re.search(r"^(none|no\b|not required|n/?a)", o.strip(), re.I)), None)
    if field.get("type") == "checkbox":
        return None
    return said or NO_ADJUSTMENTS


def yes_no(field, facts, key):
    value = facts.get(key)
    if value is None and key in WILLING:
        value = True
    if value is None:
        return None
    return "yes" if field.get("type") == "checkbox" and value else _yes_no(field, value)


def referral(field, facts):
    if facts.get("referred_by"):
        return None  # a real referral is the candidate's to describe
    if _options(field):
        return _yes_no(field, False)
    return None if not field.get("required") else "No"


def consent(field, facts):
    if not (facts.settings.get("accept_privacy_notices") or facts.get("accept_privacy_notices")):
        return None
    return "yes" if field.get("type") == "checkbox" else _yes_no(field, True)


def answer(name, field, facts):
    """The answer for a catalogue type, or None when the facts do not give one."""
    item = next((i for i in catalogue() if i["id"] == name), None)
    if not item:
        return None
    handler = globals()[item["answer"]]
    value = handler(field, facts, item["key"]) if "key" in item else handler(field, facts)
    return value or None
