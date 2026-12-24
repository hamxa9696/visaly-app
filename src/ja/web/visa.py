"""Visa search: work-visa programmes by country, their requirements, how the candidate stands
against each one, the three routes that fit them best, and what Visaly still needs to know.

The programmes are a hand-checked file (skill/standards/visas.json), each with its official
source, the date it was last checked and how it was checked (the official page itself, search
results of the official site, or unconfirmed). Official occupation lists sit beside it
(skill/standards/visa-lists/). The candidate's side is read from their confirmed profile
(education, roles, languages, date of birth), the same one the writer uses, plus answers they
give on the page: dates, yes/no, choices, figures, statuses and documents. Rules that can be
written down are worked out here with no model call: points tables, degree levels, years of
experience, language levels, age, pay against a threshold. Requirements that need judgement
(is this occupation on a list) are read by the AI against the candidate's numbered facts, on
request; every answer must cite those facts, and an occupation must come from the official
list when there is one. Guidance only, not legal advice.
"""

import hashlib
import json
import re
import time
from datetime import date

from .. import hosts
from ..market import skill_root
from . import state

KIND = "visa_check"
DISCLAIMER = ("Guidance only, not legal advice. Rules and amounts change: check the official "
              "page of each programme, or ask a registered immigration adviser, before you apply.")
STALE_DAYS = 183  # a programme checked longer ago than this is shown as due a re-check
CEFR = ("A1", "A2", "B1", "B2", "C1", "C2")
LEVELS = ("secondary", "vocational", "diploma", "bachelor", "master", "doctorate")
LEVEL_LABEL = {"secondary": "Secondary school", "vocational": "Vocational training",
               "diploma": "Diploma", "bachelor": "Bachelor's degree", "master": "Master's degree",
               "doctorate": "Doctorate"}
# most specific first: "Master of Business Administration" is a master's, not a bachelor's
LEVEL_WORDS = (
    ("doctorate", r"\b(ph\.?\s?d|doctorate|doctor of|d\.?\s?phil)\b"),
    ("master", r"\b(master'?s?|m\.\s?sc|msc|mba|m\.?\s?phil|meng|m\.\s?eng|mcs|m\.?\s?com|m\.\s?a\.|llm|postgraduate degree)\b"),
    ("bachelor", r"\b(bachelor'?s?|b\.\s?sc|bsc|bs|ba|bba|bcs|beng|b\.\s?eng|b\.?\s?tech|b\.?\s?com|llb|b\.\s?a\.|undergraduate degree|honours degree)\b"),
    ("diploma", r"\b(diploma|associate degree|associate of|hnd|higher national)\b"),
    ("vocational", r"\b(vocational|apprenticeship|trade certificate|nvq|journeyman)\b"),
    ("secondary", r"\b(secondary|high school|matric(ulation)?|o[- ]levels?|a[- ]levels?|intermediate|f\.?\s?sc|f\.?\s?a\.|hssc|ssc|baccalaur[eé]at)\b"),
)
STATUSES = ("met", "not_met", "unknown")
LANGUAGE_NAMES = {"en": "English", "de": "German", "fr": "French", "nl": "Dutch", "sv": "Swedish",
                  "it": "Italian", "pt": "Portuguese", "es": "Spanish", "da": "Danish",
                  "nb": "Norwegian", "no": "Norwegian", "fi": "Finnish", "pl": "Polish",
                  "ar": "Arabic", "ur": "Urdu", "hi": "Hindi"}
COUNTRY_CHOICES = {  # status questions: the candidate's step in a process, in order
    "recognition": ("Recognition of your degree in {country}",
                    [("not_started", "Not started"), ("applied", "Applied, waiting"),
                     ("partial", "Partly recognised"), ("full", "Fully recognised")],
                    "The decision letter, if you have one"),
    "skills_assessment": ("Skills assessment for your occupation in {country}",
                          [("none", "Not started"), ("applied", "Applied, waiting"),
                           ("positive", "Positive"), ("negative", "Negative")],
                          "The assessment outcome letter"),
    "eca": ("Educational Credential Assessment (ECA) for {country}",
            [("none", "Not started"), ("applied", "Applied, waiting"), ("done", "Done")],
            "The ECA report"),
}


class Refused(ValueError):
    """Said to the candidate as it is."""


# --------------------------------------------------------------------------- the programmes

_loaded = {}


def programmes():
    """The programmes file, read again only when it changes."""
    path = skill_root() / "standards" / "visas.json"
    stamp = (str(path), path.stat().st_mtime_ns)
    if _loaded.get("stamp") != stamp:
        _loaded.update(stamp=stamp, data=json.loads(path.read_text("utf-8")), questions=None)
    return _loaded["data"]


def _programme(program_id):
    for country in programmes()["countries"]:
        for program in country["programs"]:
            if program["id"] == program_id:
                return country, program
    raise Refused("Unknown visa programme.")


def occupation_list(name):
    """An official occupation list (skill/standards/visa-lists/<name>.json), or None."""
    if not re.fullmatch(r"[a-z0-9-]{2,60}", str(name or "")):
        return None
    path = skill_root() / "standards" / "visa-lists" / f"{name}.json"
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None


# --------------------------------------------------------------------------- the answers

def _visa_dir():
    path = state.folder() / "visa"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _read(name, default):
    path = state.folder() / "visa" / name
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return default


def _write(name, value):
    path = _visa_dir() / name
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1), "utf-8")
    try:
        path.chmod(0o600)
    except OSError:  # Windows keeps the user's own folder rights
        pass


def _standing():
    """The candidate's one store of their own answers (answers.json), which forms, the Profile
    page and this page all read and write; and the set-up answers it is laid over."""
    folder = state.folder()
    read = lambda p: json.loads(p.read_text("utf-8")) if p.is_file() else {}  # noqa: E731
    try:
        standing = read(folder / "answers.json")
    except ValueError:
        raise Refused("Your saved answers could not be read; open Profile to check them.") from None
    try:
        onboarding = read(folder / "onboarding" / "sources" / "onboarding-answers.json")
    except ValueError:
        onboarding = {}
    return standing, onboarding


def answers():
    """What the candidate told Visaly for visas: date of birth beside their other personal
    details (forms read it too), the rest in the same file's "visa" part."""
    standing, onboarding = _standing()
    mine = dict(standing.get("visa") or {})
    born = ((standing.get("personal") or {}).get("date_of_birth")
            or (onboarding.get("personal") or {}).get("date_of_birth"))
    return {"birth_date": born, "languages": mine.get("languages") or {},
            "partner": mine.get("partner"), "offers": mine.get("offers") or {},
            "marks": mine.get("marks") or {}, "values": mine.get("values") or {},
            "documents": mine.get("documents") or {}, "visa_docs": mine.get("visa_docs") or {}}


def _keep(mine):
    """Write the answers back into answers.json, leaving every other answer as it was."""
    from .. import desktop  # noqa: PLC0415

    standing, _ = _standing()
    personal = dict(standing.get("personal") or {})
    if mine.get("birth_date"):
        personal["date_of_birth"] = mine["birth_date"]
    else:
        personal.pop("date_of_birth", None)
    if personal:
        standing["personal"] = personal
    else:
        standing.pop("personal", None)
    standing["visa"] = {k: mine[k] for k in ("languages", "partner", "offers", "marks", "values", "documents",
                                                  "visa_docs") if mine.get(k)}
    if not standing["visa"]:
        standing.pop("visa")
    desktop.write_private(state.folder() / "answers.json", json.dumps(standing, ensure_ascii=False, indent=2))


HIGH_WAGE_LIST = ("https://www.canada.ca/en/immigration-refugees-citizenship/services/immigrate-canada/"
                  "express-entry/check-score/high-wage.html#list")
WAGE_OPTIONS = [{"value": "none", "label": "Not on the high-wage list"},
                {"value": "1.3", "label": "Listed at 1.3 times the median wage"},
                {"value": "1.5", "label": "Listed at 1.5 times"}, {"value": "2.0", "label": "Listed at 2 times or more"}]


def questions(data=None):
    """Every question the page can ask, by id: what it is, how it is answered."""
    if data is None:
        data = programmes()
        if _loaded.get("questions"):
            return _loaded["questions"]
        _loaded["questions"] = questions(data)
        return _loaded["questions"]
    out = {
        "birth_date": {"type": "date", "label": "Your date of birth",
                       "help": "Points systems score age, and some routes have an age limit."},
        "partner": {"type": "choice", "label": "Are you moving on your own or with a partner?",
                    "options": [{"value": "single", "label": "On my own"},
                                {"value": "partner", "label": "With a partner or spouse"}]},
        "language_test": {"type": "status", "label": "An official language test (IELTS, PTE, TOEFL, CELPIP, Goethe, DELF…)",
                          "help": "Visas accept only test results, not a level you state.",
                          "options": [{"value": "none", "label": "No test yet"},
                                      {"value": "booked", "label": "Booked"},
                                      {"value": "have", "label": "I have a result"}],
                          "document": "Your test result"},
        "home_country": {"type": "country", "label": "Your home country",
                         "help": "Fees are shown in its currency, beside the country's own and US dollars.",
                         "options": sorted(({"value": code, "label": item["name"]} for code, item in _countries().items()),
                                           key=lambda o: o["label"])},
        "police_record": {"type": "yes_no", "label": "Can you get a clean police (criminal record) certificate?"},
        "degree_years": {"type": "choice", "label": "How long was the programme of your highest degree or diploma?",
                         "help": "Canada and Austria score a degree of 3 or 4 years higher than a shorter one.",
                         "options": [{"value": str(n), "label": f"{n} year{'s' if n > 1 else ''}"} for n in (1, 2, 3)] +
                                    [{"value": "4", "label": "4 years or more"}]},
        "two_credentials": {"type": "yes_no", "label": "Do you have two or more degrees or diplomas, one of them at least 3 years long?"},
        "test:en": {"type": "scores", "label": "Your English test scores", "when": {"language_test": "have"},
                    "help": "Each of the four parts, as on your result.", "document": "Your test result",
                    "tests": [{"value": "ielts_general", "label": "IELTS General Training"},
                              {"value": "celpip_general", "label": "CELPIP-General"},
                              {"value": "pte_core", "label": "PTE Core"},
                              {"value": "ielts_academic", "label": "IELTS Academic"}]},
        "test:fr": {"type": "scores", "label": "Your French test scores", "when": {"language_test": "have"},
                    "help": "Each of the four parts, as on your result.", "document": "Your test result",
                    "tests": [{"value": "tef_canada", "label": "TEF Canada"}, {"value": "tcf_canada", "label": "TCF Canada"}]},
        "ca_work_years": {"type": "count", "label": "Years of skilled, paid work in Canada", "unit": "years", "max": 10},
        "ca_high_wage_work": {"type": "choice", "label": "Was 12 months or more of your Canadian work in a high-wage occupation?",
                              "help": "High-wage is set by the occupation (NOC) on Canada's list, not your own pay.",
                              "link": HIGH_WAGE_LIST,
                              "options": WAGE_OPTIONS},
        "ca_offer_wage": {"type": "choice", "label": "Is your Canadian job offer in a high-wage occupation?",
                          "help": "High-wage is set by the occupation (NOC) on Canada's list, not the pay offered.",
                          "when": {"offer:CA": True}, "link": HIGH_WAGE_LIST, "options": WAGE_OPTIONS},
        "ca_study": {"type": "status", "label": "A degree or diploma studied in Canada",
                     "options": [{"value": "none", "label": "None"}, {"value": "one_two", "label": "1 or 2 years"},
                                 {"value": "three_plus", "label": "3 years or more"}]},
        "sibling_ca": {"type": "yes_no", "label": "Do you (or your partner) have a brother or sister living in Canada as a citizen or permanent resident?"},
        "pnp": {"type": "status", "label": "A nomination from a Canadian province",
                "options": [{"value": "none", "label": "None"}, {"value": "applied", "label": "Applied"},
                            {"value": "nominated", "label": "Nominated"}], "document": "The nomination certificate"},
        "certificate_ca": {"type": "yes_no", "label": "Do you hold a Canadian certificate of qualification in a trade?"},
        "spouse_education": {"type": "choice", "label": "Your partner's highest education", "when": {"partner": "partner"},
                             "options": [{"value": level, "label": LEVEL_LABEL[level]} for level in LEVELS]},
        "spouse_clb": {"type": "choice", "label": "Your partner's English or French level (lowest of the four parts)",
                       "when": {"partner": "partner"},
                       "options": [{"value": "none", "label": "None or below CLB 5"}] +
                                  [{"value": str(n), "label": f"CLB {n}"} for n in range(5, 11)]},
        "spouse_ca_work_years": {"type": "count", "label": "Your partner's years of skilled work in Canada", "unit": "years",
                                 "max": 10, "when": {"partner": "partner"}},
    }
    codes = {"en", "de", "fr"}
    countries = {c["code"]: c for c in data["countries"]}
    asked = set()
    for country in data["countries"]:
        for program in country["programs"]:
            for req in program["requirements"]:
                kind = req.get("check")
                if kind in ("language",):
                    codes.add(req["code"])
                if kind == "language_any":
                    codes |= {code for code, _ in req["options"]}
                if kind == "offer":
                    asked.add(("offer", country["code"]))
                if kind == "salary":
                    asked.add(("salary", country["code"], req["currency"], req["per"]))
                if kind == "answer":
                    asked.add(("answer", req["question"]))
    for code in sorted(codes):
        out[f"lang:{code}"] = {"type": "choice", "label": f"Your {LANGUAGE_NAMES.get(code, code.upper())}",
                               "options": [{"value": "none", "label": "None"}] +
                                          [{"value": level, "label": level} for level in CEFR]}
    for item in sorted(asked):
        if item[0] == "offer":
            name = countries[item[1]]["name"]
            out[f"offer:{item[1]}"] = {"type": "yes_no", "label": f"Do you have a job offer in {name}?",
                                       "country": item[1], "document": "The offer letter or contract"}
        elif item[0] == "salary" and f"salary:{item[1]}" not in out:
            name = countries[item[1]]["name"]
            out[f"salary:{item[1]}"] = {"type": "number", "label": f"Gross pay in your offer in {name}",
                                        "currency": item[2], "per": item[3], "country": item[1]}
        elif item[0] == "answer" and ":" in item[1]:
            kind, code = item[1].split(":", 1)
            if kind in COUNTRY_CHOICES and code in countries:
                label, options, document = COUNTRY_CHOICES[kind]
                out[item[1]] = {"type": "status", "label": label.format(country=countries[code]["name"]),
                                "options": [{"value": v, "label": t} for v, t in options],
                                "document": document, "country": code}
    return out


def answer_of(mine, qid):
    """The candidate's answer to one question, or None."""
    if qid == "birth_date":
        return mine.get("birth_date")
    if qid == "partner":
        return mine.get("partner")
    if qid.startswith("lang:"):
        return mine["languages"].get(qid[5:])
    if qid.startswith("offer:"):
        return mine["offers"].get(qid[6:])
    return mine["values"].get(qid)


# --------------------------------------------------------------------------- the candidate

def _profile():
    from ..workflow import confirmed_profile  # noqa: PLC0415

    with state.db() as connection:
        row = confirmed_profile(connection)
    return json.loads(row["profile_json"]) if row else None


def _kb_education():
    """Education lines from the knowledge base (what Visaly knows), when it was built."""
    try:
        from . import vault  # noqa: PLC0415

        kb = vault._kb()  # noqa: SLF001
    except Exception:  # noqa: BLE001 - the profile alone is still read
        return []
    return [str(f.get("text") or f.get("description") or "") for f in kb.get("facts", [])
            if f.get("type") == "education"]


def education_level(texts):
    """(level, the line it came from) of the highest qualification named, or (None, None)."""
    best, line = None, None
    for text in texts:
        low = " " + str(text or "").casefold() + " "
        for level, pattern in LEVEL_WORDS:
            if re.search(pattern, low):
                if best is None or LEVELS.index(level) > LEVELS.index(best):
                    # the shortest part that names it: "BBA (Hons.) Marketing, Example University"
                    parts = [s for s in str(text).split("; ") if re.search(pattern, f" {s.casefold()} ")]
                    best, line = level, " ".join(min(parts or [str(text)], key=len).split())[:160]
                break
    return best, line


def _month(value):
    match = re.fullmatch(r"(\d{4})-(\d{2})(?:-\d{2})?", str(value or "").strip())
    return (int(match.group(1)), int(match.group(2))) if match else None


def experience_months(roles, today, within=None):
    """Months covered by the roles (overlaps counted once), within the last `within` years."""
    now = today.year * 12 + today.month - 1
    floor = now + 1 - within * 12 if within else None
    spans = []
    for role in roles:
        start = _month(role.get("start"))
        if not start:
            continue
        end = _month(role.get("end")) if role.get("end") else (today.year, today.month)
        if not end:
            continue
        a, b = start[0] * 12 + start[1] - 1, min(end[0] * 12 + end[1], now + 1)
        if floor is not None:
            a = max(a, floor)
        if b > a:
            spans.append((a, b))
    total, reach = 0, None
    for a, b in sorted(spans):
        if reach is None or a > reach:
            total += b - a
            reach = b
        elif b > reach:
            total += b - reach
            reach = b
    return total


def _distinct(parts):
    """The parts joined once each: a title repeated in its description is said once."""
    out = ""
    for part in parts:
        part = " ".join(str(part or "").split())
        if not part or part.casefold() in out.casefold():
            continue
        out = part if out.casefold() in part.casefold() else f"{out}; {part}"
    return out


def _age(born, today):
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def candidate(profile=None, mine=None, today=None, kb_education=None):
    """What Visaly knows about the candidate that visa rules ask about."""
    profile = profile or {}
    mine = answers() if mine is None else {
        "languages": {}, "offers": {}, "marks": {}, "values": {}, "documents": {}, **mine}
    today = today or date.today()
    evidence = [e for e in (profile.get("evidence") or {}).values() if isinstance(e, dict)] \
        if isinstance(profile.get("evidence"), dict) else list(profile.get("evidence") or [])
    roles = [e for e in evidence if e.get("type") == "role"]
    schooling = [_distinct(e.get(k) for k in ("title", "display", "description"))
                 for e in evidence if e.get("type") == "education"]
    schooling += [str(x) if not isinstance(x, dict) else " ".join(map(str, x.values()))
                  for x in (profile.get("education") or [])]
    schooling += kb_education if kb_education is not None else []
    level, line = education_level(schooling)
    languages = {str(k).lower()[:2]: str(v).upper() for k, v in (profile.get("languages") or {}).items()}
    languages = {k: ("C2" if v.startswith("NATIVE") else v) for k, v in languages.items()}
    for code, value in (mine.get("languages") or {}).items():  # the candidate's own answer wins
        if value == "none":
            languages.pop(code, None)
        elif value in CEFR:
            languages[code] = value
    born_text = mine.get("birth_date") or (profile.get("personal") or {}).get("date_of_birth")
    try:
        born = date.fromisoformat(str(born_text)) if born_text else None
    except ValueError:
        born = None
    return {
        "today": today,
        "age": _age(born, today) if born else None,
        "age_from": None if not born else "your details",
        "education": level, "education_line": line,
        "roles": len(roles),
        "months": experience_months(roles, today),
        "months_in": {n: experience_months(roles, today, n) for n in (5, 7, 10)},
        "languages": languages, "said_none": {c for c, v in (mine.get("languages") or {}).items() if v == "none"},
        "partner": mine.get("partner"),
        "offers": mine.get("offers") or {}, "marks": mine.get("marks") or {},
        "values": mine.get("values") or {}, "documents": mine.get("documents") or {},
    }


# --------------------------------------------------------------------------- the rules

def _years(months):
    return round(months / 12, 1)


def _cefr(level):
    return CEFR.index(level) if level in CEFR else -1


def _language(who, code, need):
    name = LANGUAGE_NAMES.get(code, code.upper())
    have = who["languages"].get(code)
    if have:
        ok = _cefr(have) >= _cefr(need)
        return ("met" if ok else "not_met"), f"{name} {have}; {need} needed."
    if code in who["said_none"] or who["languages"]:
        return "not_met", f"No {name} in your profile; {need} needed."
    return "unknown", "Your profile has no languages yet."


def _status(status, why, by, needs=None):
    return {"status": status, "why": why, "by": by, "needs": needs or []}


def _per_year(amount, per):
    return amount * 12 if per == "month" else amount


def requirement(req, country, program_id, who, checked):
    """{"status", "why", "by", "needs"} for one requirement; `needs` names what would settle
    an unknown: a question id, "mark:<programme>/<requirement>" or "ai:<programme>"."""
    key = f"{program_id}/{req['id']}"
    if who["marks"].get(key) is not None:
        said = who["marks"][key]
        return _status("met" if said else "not_met",
                       "You said you " + ("meet this." if said else "don't meet this yet."), "you")
    kind = req.get("check")
    if kind == "degree":
        need = req["level"]
        if not who["education"]:
            return _status("unknown", "Visaly found no education in your documents.", "documents",
                           [f"mark:{key}"])
        ok = LEVELS.index(who["education"]) >= LEVELS.index(need)
        return _status("met" if ok else "not_met", f"{LEVEL_LABEL[who['education']]}: {who['education_line']}",
                       "documents")
    if kind in ("english", "german", "language"):
        code = {"english": "en", "german": "de"}.get(kind) or req["code"]
        status, why = _language(who, code, req["level"])
        return _status(status, why, "documents", [f"lang:{code}"] if status == "unknown" else [])
    if kind == "language_any":
        found = [(code, *_language(who, code, level)) for code, level in req["options"]]
        if any(s == "met" for _, s, _ in found):
            return _status("met", next(w for _, s, w in found if s == "met"), "documents")
        status = "not_met" if all(s == "not_met" for _, s, _ in found) else "unknown"
        return _status(status, " ".join(w for _, _, w in found), "documents",
                       [f"lang:{c}" for c, s, _ in found if s == "unknown"])
    if kind == "experience":
        if not who["roles"]:
            return _status("unknown", "Visaly found no dated roles in your documents.", "documents", [f"mark:{key}"])
        within = req.get("within")
        months = who["months_in"].get(within, who["months"]) if within else who["months"]
        ok = months >= req["years"] * 12
        span = f" in the last {within} years" if within else ""
        return _status("met" if ok else "not_met", f"About {_years(months)} years of work{span} from your roles.",
                       "documents")
    if kind == "age_max":
        if who["age"] is None:
            return _status("unknown", "Add your date of birth to check this.", "documents", ["birth_date"])
        ok = who["age"] <= req["years"]
        return _status("met" if ok else "not_met", f"You are {who['age']} ({who['age_from']}).", "documents")
    if kind == "age_min":
        if who["age"] is None:
            return _status("unknown", "Add your date of birth to check this.", "documents", ["birth_date"])
        ok = who["age"] >= req["years"]
        return _status("met" if ok else "not_met", f"You are {who['age']} ({who['age_from']}).", "documents")
    if kind == "offer":
        has = who["offers"].get(country)
        if has is None:
            return _status("unknown", "Say whether you have a job offer here.", "you", [f"offer:{country}"])
        return _status("met" if has else "not_met",
                       "You said you have a job offer here." if has else "You said you have no job offer here yet.",
                       "you")
    if kind == "salary":
        need = f"{req['amount']:,} {req['currency']} a {req['per']}"
        if who["offers"].get(country) is False:
            return _status("unknown", f"Set by the job offer: at least {need}.", "rule")
        pay = who["values"].get(f"salary:{country}")
        if not isinstance(pay, dict) or pay.get("currency") != req["currency"]:
            return _status("unknown", f"Set by the job offer: at least {need}.", "rule", [f"salary:{country}"])
        floor = req["amount"]
        shortage = (checked or {}).get(req.get("reduced_when") or "")
        if req.get("reduced") and shortage and shortage.get("status") == "met":
            floor = req["reduced"]  # the lower rate for a shortage occupation
            need = f"{floor:,} {req['currency']} a {req['per']} (shortage occupation)"
        ok = _per_year(pay["amount"], pay["per"]) >= _per_year(floor, req["per"])
        return _status("met" if ok else "not_met",
                       f"Your offer pays {pay['amount']:,} {pay['currency']} a {pay['per']}; at least {need} needed.", "you")
    if kind == "answer":
        qid = req["question"]
        value = answer_of({"languages": {}, "offers": who["offers"], "values": who["values"],
                           "birth_date": None, "partner": who["partner"]}, qid)
        if value is None:
            return _status("unknown", "Not answered yet.", "you", [qid])
        label = next((o["label"] for o in (questions().get(qid) or {}).get("options", [])
                      if o["value"] == value), str(value))
        status = "met" if value in req.get("met", []) else "not_met" if value in req.get("not_met", []) else "unknown"
        return _status(status, f"You said: {label}.", "you")
    if kind == "ai":
        found = (checked or {}).get(req["id"])
        if found:
            return _status(found["status"], found["why"], "ai",
                           [f"ai:{program_id}"] if found["status"] == "unknown" else [])
        return _status("unknown", "Needs judgement: Check with AI, or say yourself.", "ai",
                       [f"ai:{program_id}", f"mark:{key}"])
    return _status("unknown", "Only you can say.", "you", [f"mark:{key}"])


# --------------------------------------------------------------------------- points tables

def _factor(fid, label, points, top, why, state_="counted", needs=None):
    return {"id": fid, "label": label, "points": points, "max": top, "why": why,
            "state": state_, "needs": needs or []}


def _asked(who, program_id, fid, label, points, why):
    """A yes/no factor only the candidate can answer."""
    key = f"{program_id}/{fid}"
    said = who["marks"].get(key)
    if said is None:
        found = (who.get("ai") or {}).get(fid)  # a judgement the AI made from the candidate's facts
        if found and found.get("status") in ("met", "not_met"):
            return _factor(fid, label, points if found["status"] == "met" else 0, points, found["why"], "counted",
                           [f"mark:{key}"])
        if found:  # the AI could not tell: say why, and let the candidate answer
            return _factor(fid, label, 0, points, found["why"], "unknown", [f"mark:{key}"])
        needs = ([f"ai:{program_id}"] if fid in (who.get("ai_factors") or ()) else []) + [f"mark:{key}"]
        return _factor(fid, label, 0, points, why, "unknown", needs)
    return _factor(fid, label, points if said else 0, points,
                   "You said yes." if said else "You said no.", "counted", [f"mark:{key}"])


def _age_factor(who, table, top, label="Age"):
    if who["age"] is None:
        return _factor("age", label, 0, top, "Add your date of birth to count this.", "unknown", ["birth_date"])
    points = next((p for low, high, p in table if low <= who["age"] <= high), 0)
    return _factor("age", label, points, top, f"You are {who['age']}.")


def _level_factor(who, table, top, label="Education"):
    if not who["education"]:
        return _factor("education", label, 0, top, "Visaly found no education in your documents.", "unknown")
    return _factor("education", label, table.get(who["education"], 0), top,
                   f"{LEVEL_LABEL[who['education']]}: {who['education_line']}")


def _years_factor(fid, label, months, table, top, span, who):
    if not who["roles"]:
        return _factor(fid, label, 0, top, "Visaly found no dated roles in your documents.", "unknown")
    years = months / 12
    points = next((p for least, p in table if years >= least), 0)
    return _factor(fid, label, points, top, f"About {_years(months)} years of work {span} from your roles.")


CLB = {"C2": 10, "C1": 9, "B2": 7, "B1": 5, "A2": 4, "A1": 2}  # a guide: a test result decides


ABILITIES = ("listening", "reading", "writing", "speaking")


def crs_rules():
    """The Comprehensive Ranking System's tables, language test charts and recent draws
    (skill/standards/crs.json), read again only when the file changes."""
    path = skill_root() / "standards" / "crs.json"
    stamp = (str(path), path.stat().st_mtime_ns)
    if _loaded.get("crs_stamp") != stamp:
        _loaded.update(crs_stamp=stamp, crs=json.loads(path.read_text("utf-8")))
    return _loaded["crs"]


def _yes(value):
    return value is True or value == "yes"


def clb_of(who, code):
    """({ability: CLB}, how it was found) for English ("en") or French ("fr"): from the
    candidate's test scores on the official equivalency chart, else estimated from their CEFR
    level, else (None, None)."""
    test = who["values"].get(f"test:{code}")
    if isinstance(test, dict):
        name = test.get("test")
        if name == "ielts_academic":
            return None, "IELTS Academic is not accepted for Express Entry: IELTS General Training is."
        if name == "celpip_general":
            return {a: int(min(test[a], 10)) for a in ABILITIES}, "test"  # CELPIP level = CLB
        chart = (crs_rules().get("language_tests") or {}).get(name)
        if isinstance(chart, list):
            per = {}
            for ability in ABILITIES:
                per[ability] = max((row.get("clb", row.get("nclc", 0)) for row in chart
                                    if row.get(ability) is not None and test[ability] >= row[ability]), default=0)
            return per, "test"
    level = who["languages"].get(code)
    if level:
        return {a: CLB.get(level, 0) for a in ABILITIES}, "estimate"
    return None, None


def _test_needs(who, code="en"):
    """What would replace an estimated level with real test scores."""
    return [f"test:{code}"] if who["values"].get("language_test") == "have" else ["language_test"]


def _clb_words(per, how):
    if not per:
        return ""
    low, high = min(per.values()), max(per.values())
    span = f"CLB {low}" if low == high else f"CLB {low} to {high}"
    return f"{span} ({'from your test' if how == 'test' else 'estimated from your level: a test decides'})"


def ca_education(who):
    """(the Canadian education band, whether it was assumed): a bachelor's of unknown length is
    taken as 3 years or more until the candidate says."""
    level, years = who["education"], who["values"].get("degree_years")
    two = _yes(who["values"].get("two_credentials"))
    if level is None:
        return None, False
    if level in ("doctorate", "master", "secondary"):
        return level, False
    if two:
        return "two_or_more", False
    if years is None:
        return ("bachelor" if level == "bachelor" else "one_year"), True
    return {"1": "one_year", "2": "two_year"}.get(years, "bachelor"), False


BAND_LABEL = {"secondary": "Secondary school", "one_year": "1-year diploma", "two_year": "2-year diploma or degree",
              "bachelor": "Degree of 3 years or more", "two_or_more": "Two or more credentials, one of 3 years or more",
              "master": "Master's or professional degree", "doctorate": "Doctorate", "none": "None"}


def ca_fsw(who, program_id):
    out = []
    per, how = clb_of(who, "en")
    if per:
        points = sum(6 if c >= 9 else 5 if c == 8 else 4 if c == 7 else 0 for c in per.values())
        out.append(_factor("language", "English (4 abilities)", points, 24,
                           f"{_clb_words(per, how)}: 6 a part at CLB 9, 5 at 8, 4 at 7.",
                           "counted", [] if how == "test" else _test_needs(who)))
    else:
        out.append(_factor("language", "English (4 abilities)", 0, 24, how or "Add your English level.", "unknown",
                           ["lang:en", "language_test"]))
    french, how_fr = clb_of(who, "fr")
    out.append(_factor("french", "French as a second language", 4 if french and min(french.values()) >= 5 else 0, 4,
                       _clb_words(french, how_fr) if french else "No French in your profile."))
    band, assumed = ca_education(who)
    table = {"doctorate": 25, "master": 23, "two_or_more": 22, "bachelor": 21, "two_year": 19, "one_year": 15, "secondary": 5}
    if band is None:
        out.append(_factor("education", "Education", 0, 25, "Visaly found no education in your documents.", "unknown"))
    elif assumed:
        out.append(_factor("education", "Education", 19 if band == "bachelor" else 15, 25,
                           f"{BAND_LABEL[band]}? Say how long your programme was: a 3-year degree earns 21.",
                           "unknown", ["degree_years", "two_credentials"]))
    else:
        out.append(_factor("education", "Education", table[band], 25, f"{BAND_LABEL[band]}: {who['education_line']}"))
    out.append(_years_factor("experience", "Skilled work experience", who["months_in"][10],
                             ((6, 15), (4, 13), (2, 11), (1, 9)), 15, "in the last 10 years", who))
    ages = [(18, 35, 12)] + [(age, age, 47 - age) for age in range(36, 47)]
    out.append(_age_factor(who, ages, 12))
    offer = who["offers"].get("CA")
    if offer is None:
        out.append(_factor("arranged", "Arranged employment", 0, 10, "Say whether you have a job offer in Canada.",
                           "unknown", ["offer:CA"]))
    else:
        out.append(_factor("arranged", "Arranged employment", 10 if offer else 0, 10,
                           "Job offer in Canada." if offer else "No job offer in Canada yet."))
    out.append(_asked(who, program_id, "adaptability", "Adaptability", 10,
                      "Past study or work in Canada, a relative there, or a partner's language: up to 10."))
    return out, sum(f["points"] for f in out)


def _row(rows, key, value, column):
    """The points of the first row whose `key` is at most `value` (rows from high to low)."""
    for row in sorted(rows, key=lambda r: -r[key]):
        if value >= row[key]:
            return row[column]
    return 0


def ca_crs(who, program_id):
    """The Comprehensive Ranking System score, factor by factor, from the official tables."""
    rules = crs_rules()
    core = rules["core"]
    spouse = who["partner"] == "partner"
    col = 1 if spouse else 0
    name = "spouse" if spouse else "single"
    out = []
    # age
    if who["age"] is None:
        out.append(_factor("age", "Age", 0, 110 if not spouse else 100, "Add your date of birth to count this.",
                           "unknown", ["birth_date"]))
    else:
        rows = {r["age"]: r[name] for r in core["age"]}
        age = min(max(who["age"], min(rows)), max(rows))
        out.append(_factor("age", "Age", rows.get(age, 0), max(rows.values()), f"You are {who['age']}."))
    # education
    band, assumed = ca_education(who)
    edu = core["education"]
    top = max(v[col] for v in edu.values())
    if band is None:
        out.append(_factor("education", "Education", 0, top, "Visaly found no education in your documents.", "unknown"))
    else:
        low = edu["two_year"][col] if assumed and band == "bachelor" else edu[band][col]
        out.append(_factor("education", "Education", low, top,
                           f"{BAND_LABEL[band]}" + ("? Say how long your programme was." if assumed else f": {who['education_line']}"),
                           "unknown" if assumed else "counted", ["degree_years", "two_credentials"] if assumed else []))
    # first official language (the stronger of English and French counts first)
    en, how_en = clb_of(who, "en")
    fr, how_fr = clb_of(who, "fr")
    first, second, first_how, second_how, first_name = en, fr, how_en, how_fr, "English"
    if fr and (not en or sum(fr.values()) > sum(en.values())):
        first, second, first_how, second_how, first_name = fr, en, how_fr, how_en, "French"
    rows = core["first_language_per_ability"]
    top = 4 * max(r[name] for r in rows)
    if first:
        points = sum(_row(rows, "clb_min", c, name) for c in first.values())
        out.append(_factor("language", f"{first_name} (first language)", points, top, _clb_words(first, first_how),
                           "counted", [] if first_how == "test" else _test_needs(who, "fr" if first_name == "French" else "en")))
    else:
        out.append(_factor("language", "First official language", 0, top, how_en or "Add your English level.", "unknown",
                           ["lang:en", "language_test"]))
    rows2 = core["second_language_per_ability"]
    cap = core["second_language_max"][name]
    points2 = min(sum(_row(rows2, "clb_min", c, name) for c in second.values()), cap) if second else 0
    out.append(_factor("second_language", "Second official language", points2, cap,
                       f"{'French' if first_name == 'English' else 'English'}: {_clb_words(second, second_how)}"
                       if second else "None in your profile."))
    # labour market integration (from 3 November 2026): Canadian work, or a high-wage job offer
    years = who["values"].get("ca_work_years")
    lmi = core["labour_market_integration"]
    rows = core["canadian_experience"]
    top = lmi["max"][name]
    wage = who["values"].get("ca_high_wage_work")
    offer_wage = who["values"].get("ca_offer_wage")
    listed = ai_listed(who, "high_wage", "ca-high-wage")
    found_wage = None  # the wage level of the candidate's occupation, from the AI check on the official list
    if listed is not None:
        found_wage = listed.get("detail") if listed else "none"
        wage = wage if wage is not None else found_wage
        offer_wage = offer_wage if offer_wage is not None else found_wage
    work = _row(rows, "years", years or 0, name)
    if (years or 0) >= 1 and wage not in (None, "none"):
        work += _row(lmi["high_wage_experience"], "wage_multiple_min", float(wage), "points")
    offer = 0
    if who["offers"].get("CA") and offer_wage not in (None, "none"):
        offer = _row(lmi["high_wage_job_offer"], "wage_multiple_min", float(offer_wage), "points")
    points = min(max(work, offer), top)
    parts = []
    if years is None:
        parts.append("Say how many years you have worked in Canada.")
    else:
        parts.append(f"{years} year{'s' if years != 1 else ''} of skilled work in Canada" +
                     (f" ({work} points)." if work else "."))
    if offer:
        parts.append(f"A job offer in a high-wage occupation: {offer} points.")
    if listed:
        parts.append(f"Your occupation ({listed['code']}: {listed['title']}) is on the high-wage list at "
                     f"{listed.get('detail')} times the median wage.")
    elif found_wage == "none":
        parts.append("Your occupation is not on the high-wage list.")
    parts.append("The higher of Canadian work and a high-wage job offer counts.")
    needs = ["ca_work_years"] if years is None else (["ca_high_wage_work"] if years >= 1 and wage is None else [])
    if who["offers"].get("CA") and offer_wage is None:
        needs.append("ca_offer_wage")
    out.append(_factor("canada_work", "Canadian work or a high-wage job offer", points, top, " ".join(parts),
                       "unknown" if needs else "counted", needs))
    # the partner's factors
    if spouse:
        sp = rules["spouse"]
        level = who["values"].get("spouse_education")
        band_sp = {"bachelor": "bachelor", "master": "master", "doctorate": "doctorate", "secondary": "secondary",
                   "vocational": "one_year", "diploma": "two_year"}.get(level)
        top = max(sp["education"].values())
        out.append(_factor("spouse_education", "Partner's education", sp["education"].get(band_sp, 0) if level else 0, top,
                           LEVEL_LABEL.get(level, "Say your partner's education."), "counted" if level else "unknown",
                           ["spouse_education"]))
        clb = who["values"].get("spouse_clb")
        top = 4 * max(r["points"] for r in sp["language_per_ability"])
        sp_points = 0 if clb in (None, "none") else 4 * _row(sp["language_per_ability"], "clb_min", int(clb), "points")
        out.append(_factor("spouse_language", "Partner's language", sp_points, top,
                           f"CLB {clb}" if clb not in (None, "none") else ("Below CLB 5." if clb else "Say your partner's level."),
                           "counted" if clb else "unknown", ["spouse_clb"]))
        y = who["values"].get("spouse_ca_work_years")
        top = max(r["points"] for r in sp["canadian_experience"])
        out.append(_factor("spouse_work", "Partner's work in Canada", _row(sp["canadian_experience"], "years", y or 0, "points"),
                           top, f"{y} years." if y is not None else "Say your partner's years in Canada.",
                           "counted" if y is not None else "unknown", ["spouse_ca_work_years"]))
    # skill transferability (official rules, at most 50 a pair and 100 in all)
    out.append(_transferability(who, band, assumed, first, years))
    # additional points
    extra = rules["additional"]
    pnp = who["values"].get("pnp")
    out.append(_factor("nomination", "Provincial nomination", extra["provincial_nomination"] if pnp == "nominated" else 0,
                       extra["provincial_nomination"],
                       "Nominated: 600 points." if pnp == "nominated" else
                       "Not counted until a province nominates you: 600 points, which nearly guarantees an invitation.",
                       "counted" if pnp == "nominated" else "not_counted", ["pnp"]))
    sibling = who["values"].get("sibling_ca")
    out.append(_factor("sibling", "Brother or sister in Canada", extra["sibling"] if _yes(sibling) else 0, extra["sibling"],
                       "You said yes." if _yes(sibling) else "You said no." if sibling is not None else "Say whether you have one.",
                       "counted" if sibling is not None else "unknown", ["sibling_ca"]))
    french_points = 0
    if fr and min(fr.values()) >= 7:
        english_strong = en and min(en.values()) >= 5
        french_points = extra["french_strong_english_strong"] if english_strong else extra["french_strong_english_weak"]
    out.append(_factor("french_bonus", "Strong French", french_points, extra["french_strong_english_strong"],
                       "French at CLB 7 or better in all four parts." if french_points else "Needs French at CLB 7 in all four parts."))
    study = who["values"].get("ca_study")
    study_points = {"one_two": extra["canadian_study_1_2_years"], "three_plus": extra["canadian_study_3_plus"]}.get(study, 0)
    out.append(_factor("study", "Studies in Canada", study_points, extra["canadian_study_3_plus"],
                       "From your answer." if study else "Say whether you studied in Canada.",
                       "counted" if study else "unknown", ["ca_study"]))
    return out, sum(f["points"] for f in out)


def _transferability(who, band, assumed, first, ca_years):
    """Education, foreign work and a trade certificate combined with language or Canadian work."""
    low = min(first.values()) if first else 0
    lang = 2 if low >= 9 else 1 if low >= 7 else 0  # CLB 9+ in all, CLB 7+ in all
    cdn = 2 if (ca_years or 0) >= 2 else 1 if (ca_years or 0) >= 1 else 0
    edu = 0 if band in (None, "secondary", "none") else 2 if band in ("two_or_more", "master", "doctorate") else 1
    foreign_years = who["months_in"][10] / 12
    foreign = 2 if foreign_years >= 3 else 1 if foreign_years >= 1 else 0
    grid = {(1, 1): 13, (1, 2): 25, (2, 1): 25, (2, 2): 50}
    education = min(grid.get((edu, lang), 0) + grid.get((edu, cdn), 0), 50)
    work = min(grid.get((foreign, lang), 0) + grid.get((foreign, cdn), 0), 50)
    certificate = 0
    if _yes(who["values"].get("certificate_ca")):
        certificate = 50 if low >= 7 else 25 if low >= 5 else 0
    total = min(education + work + certificate, 100)
    why = (f"Education with language and Canadian work: {education}; foreign work ({foreign_years:.0f} years) with "
           f"language and Canadian work: {work}" + (f"; trade certificate: {certificate}" if certificate else "") + ".")
    unknown = assumed or not first  # no answer on work in Canada counts as none, the usual case
    return _factor("transferability", "Skill transferability", total, 100, why, "unknown" if unknown else "counted",
                   (["degree_years"] if assumed else []) + ([] if first else ["lang:en"]) + (["ca_work_years"] if ca_years is None else []))


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", str(text).casefold()).strip("-")[:40]


CATEGORY_WORDS = (("french", "french"), ("health", "healthcare"), ("stem", "stem"), ("science", "stem"),
                  ("trade", "trades"), ("education", "education"), ("transport", "transport"),
                  ("physician", "physicians"), ("senior manager", "senior-managers"), ("researcher", "researchers"),
                  ("military", "military"))
NEEDS_CANADA_WORK = {"physicians", "senior-managers", "researchers"}  # these categories ask for work in Canada


def ai_listed(who, fid, list_name):
    """The listed occupation the AI matched for a judgement (`fid`), {} when it found none on the
    list, or None when there is no answer yet."""
    found = (who.get("ai") or {}).get(fid)
    if not found or found.get("status") == "unknown":
        return None
    if found.get("status") == "not_met" or not found.get("code"):
        return {}
    entries = {str(o["code"]): o for o in (occupation_list(list_name) or {}).get("occupations", [])}
    return entries.get(str(found["code"])) or {}


def draw_kind(kind):
    """What a round of invitations is open to: "all", "cec", "pnp", "fsw", "fst", or a category."""
    low = str(kind).casefold()
    if "canadian experience class" in low:
        return "cec"
    if "provincial" in low:
        return "pnp"
    if "federal skilled worker" in low:
        return "fsw"
    if "federal skilled trades" in low:
        return "fst"
    for word, key in CATEGORY_WORDS:
        if word in low:
            return key
    if "general" in low or "no program specified" in low:
        return "all"
    return _slug(re.sub(r",?\s*\d{4}-version.*$", "", low))


def crs_ranking(who, program_id, score, today):
    """How the score compares with recent rounds the candidate could be invited in."""
    rules = crs_rules()
    french, _ = clb_of(who, "fr")
    ca_years = who["values"].get("ca_work_years")
    recent, kinds = [], {}
    matched = ai_listed(who, "category", "ca-categories")  # the AI's match on the category occupations
    in_category = None if matched is None else {k.strip() for k in str(matched.get("detail") or "").split(";") if k.strip()}
    for draw in rules.get("draws", []):
        try:
            age_days = (today - date.fromisoformat(draw["date"])).days
        except (KeyError, ValueError):
            continue
        if age_days > 183 or draw.get("cutoff") is None:
            continue
        kind = draw_kind(draw["type"])
        if kind in ("all", "fsw"):
            open_ = True
        elif kind == "cec":
            open_ = None if ca_years is None else ca_years >= 1
        elif kind == "pnp":
            open_ = who["values"].get("pnp") == "nominated"
        elif kind == "french":
            open_ = bool(french) and min(french.values()) >= 7
        elif kind in NEEDS_CANADA_WORK and not ca_years:
            open_ = False
        else:
            open_ = who["marks"].get(f"{program_id}/cat-{kind}")
            if open_ is None and in_category is not None:
                open_ = kind in in_category
        if kind not in ("all", "fsw", "cec", "pnp", "french") and not (kind in NEEDS_CANADA_WORK and not ca_years):
            kinds.setdefault(kind, re.sub(r",?\s*\d{4}-Version.*$", "", draw["type"]))
        name = re.sub(r",?\s*\d{4}-Version.*$", "", draw["type"], flags=re.I)
        recent.append({**draw, "type": name, "kind": kind, "open": open_, "above": score >= draw["cutoff"]})
    reachable = [d for d in recent if d["open"] and d["kind"] != "pnp"]
    maybe = [d for d in recent if d["open"] is None and d["kind"] != "military"]  # military rounds are for recruits
    best = min(reachable, key=lambda d: d["cutoff"]) if reachable else None
    could = min(maybe, key=lambda d: d["cutoff"]) if maybe else None
    if best and score >= best["cutoff"]:
        chance, say = "good", f"Your score {score} is at or above the {best['cutoff']} cut-off of a recent {best['type']} round."
    elif best and best["cutoff"] - score <= 30:
        chance, say = "close", f"Your score {score} is {best['cutoff'] - score} under the lowest recent cut-off open to you ({best['cutoff']}, {best['type']})."
    elif best:
        chance, say = "low", f"Your score {score} is {best['cutoff'] - score} under the lowest recent cut-off open to you ({best['cutoff']}, {best['type']})."
    else:
        chance, say = "low", "No recent round was open to your profile: most went to Canadian experience, French or listed occupations."
    say += " Rounds since 3 November 2026 use the new scoring; earlier cut-offs compare only roughly."
    if could and (not best or could["cutoff"] < best["cutoff"]):
        say += f" A {could['type']} round went down to {could['cutoff']}: say below whether you qualify for it."
    categories = [{"key": f"{program_id}/cat-{k}", "label": v,
                   "who": next((c.get("who") for c in rules.get("categories_2026", [])
                                if draw_kind(c.get("name")) == k), None),
                   "value": who["marks"].get(f"{program_id}/cat-{k}"),
                   "ai": None if in_category is None else (k in in_category)} for k, v in sorted(kinds.items())]
    if matched:
        say += f" The AI matched your work to {matched['code']}: {matched['title']}."
    return {"score": score, "chance": chance, "say": say, "draws": recent[:12], "categories": categories,
            "source": rules.get("draws_source"), "as_of": rules.get("as_of"),
            "lowest_open": best["cutoff"] if best else None}


def au_points(who, program_id):
    out = [_age_factor(who, [(18, 24, 25), (25, 32, 30), (33, 39, 25), (40, 44, 15)], 30)]
    english = who["languages"].get("en")
    if english:
        points = 20 if english == "C2" else 10 if english == "C1" else 0
        out.append(_factor("english", "English", points, 20,
                           f"English {english}: about {'Superior' if points == 20 else 'Proficient' if points else 'Competent or below'}."))
    else:
        out.append(_factor("english", "English", 0, 20, "Add your English level.", "unknown", ["lang:en"]))
    out.append(_years_factor("experience", "Skilled work outside Australia", who["months_in"][10],
                             ((8, 15), (5, 10), (3, 5)), 15, "in the last 10 years", who))
    out.append(_level_factor(who, {"doctorate": 20, "master": 15, "bachelor": 15, "diploma": 10, "vocational": 10}, 20))
    partner = who["partner"]
    if partner == "single":
        out.append(_factor("partner", "Partner", 10, 10, "You said you apply without a partner."))
    elif partner == "partner":
        out.append(_asked(who, program_id, "partner_skills", "Partner's skills", 10,
                          "10 if your partner has a skills assessment and Competent English (5 for English alone)."))
    else:
        out.append(_factor("partner", "Partner", 0, 10, "Say whether you apply with a partner.", "unknown", ["partner"]))
    out.append(_factor("other", "Australian study or work, state nomination and others", 0, 0,
                       "Not counted: up to 20 for work in Australia, 15 for a regional nomination, 5 to 10 for "
                       "Australian study, a professional year or a community language.", "not_counted"))
    return out, sum(f["points"] for f in out)


def nz_smc(who, program_id):
    level = who["education"]
    table = {"doctorate": 6, "master": 5, "bachelor": 4}
    if level:
        qual = _factor("qualification", "Qualification", table.get(level, 0), 6,
                       f"{LEVEL_LABEL[level]}: {who['education_line']}")
    else:
        qual = _factor("qualification", "Qualification", 0, 6, "Visaly found no education in your documents.", "unknown")
    income = _factor("income", "Income from the job offer", 0, 6,
                     "3 points at 1.5 times the median wage (NZD 52.50 an hour), 4 at twice, 6 at three times: set by the offer.",
                     "unknown", ["offer:NZ"])
    work = _factor("nz_work", "Skilled work in New Zealand", 0, 3,
                   "1, 2 or 3 points after 1, 1.5 or 2 years of skilled work in New Zealand.", "not_counted")
    out = [qual, income, work]
    # only the highest of qualification, income and registration counts
    return out, max(qual["points"], income["points"]) + work["points"]


def de_opportunity(who, program_id):
    recognition = who["values"].get("recognition:DE")
    if recognition == "full":
        out = [_factor("recognition", "Full recognition of your qualification", 6, 6,
                       "Fully recognised: you qualify without points, and can also apply as a skilled worker.")]
    elif recognition == "partial":
        out = [_factor("recognition", "Partial recognition of your qualification", 4, 4, "You said: partly recognised.")]
    else:
        out = [_factor("recognition", "Partial recognition of your qualification", 0, 4,
                       "4 points when a German authority has partly recognised your degree or training.",
                       "counted" if recognition in ("not_started", "applied") else "unknown", ["recognition:DE"])]
    out.append(_asked(who, program_id, "shortage", "Shortage occupation", 1,
                      "1 point when your qualification is for an occupation short of workers in Germany."))
    if who["roles"]:
        last7, last5 = who["months_in"][7], who["months_in"][5]
        points = 3 if last7 >= 60 else 2 if last5 >= 24 else 0
        out.append(_factor("experience", "Work experience", points, 3,
                           f"About {_years(last7)} years in the last 7 and {_years(last5)} in the last 5."))
    else:
        out.append(_factor("experience", "Work experience", 0, 3, "Visaly found no dated roles in your documents.", "unknown"))
    german = who["languages"].get("de")
    points = {"A2": 1, "B1": 2}.get(german, 3 if german in ("B2", "C1", "C2") else 0)
    out.append(_factor("german", "German", points, 3, f"German {german}." if german else "No German in your profile.",
                       "counted" if german or who["languages"] else "unknown", ["lang:de"]))
    english = who["languages"].get("en")
    out.append(_factor("english", "English C1 or better", 1 if english in ("C1", "C2") else 0, 1,
                       f"English {english}." if english else "No English in your profile.",
                       "counted" if english or who["languages"] else "unknown", ["lang:en"]))
    out.append(_age_factor(who, [(0, 34, 2), (35, 39, 1)], 2))
    out.append(_asked(who, program_id, "stay", "Earlier stay in Germany", 1,
                      "1 point for 6 months or more in Germany in the last 5 years (not as a tourist)."))
    out.append(_asked(who, program_id, "partner", "Partner also eligible", 1,
                      "1 point when your partner also qualifies for the Opportunity Card and comes with you."))
    return out, sum(f["points"] for f in out)


def from_requirements(who, program_id, program, statuses):
    out = []
    for req in program["requirements"]:
        if not req.get("points"):
            continue
        status = statuses[req["id"]]
        out.append(_factor(req["id"], req["text"], req["points"] if status["status"] == "met" else 0,
                           req["points"], status["why"],
                           "unknown" if status["status"] == "unknown" else "counted", status["needs"]))
    return out, sum(f["points"] for f in out)


def _austria_languages(who, table, top):
    """Language points add up (German and English and others), up to the factor's maximum."""
    points, said = 0, []
    for code, levels in table.items():
        have = who["languages"].get(code)
        got = max((p for level, p in levels if _cefr(have) >= _cefr(level)), default=0) if have else 0
        if got:
            points += got
            said.append(f"{LANGUAGE_NAMES.get(code, code)} {have}: {got}")
    if not who["languages"]:
        return _factor("language", "Languages", 0, top, "Add your languages.", "unknown", ["lang:en", "lang:de"])
    return _factor("language", "Languages", min(points, top), top, "; ".join(said) or "No German or English at the levels counted.")


def _half_years(who, top, label="Work experience"):
    if not who["roles"]:
        return _factor("experience", label, 0, top, "Visaly found no dated roles in your documents.", "unknown")
    points = min(who["months"] // 6, top)
    return _factor("experience", label, points, top,
                   f"1 point per half-year: about {_years(who['months'])} years from your roles. "
                   "Work in Austria counts double and is not counted here.")


AT_OTHER = {"fr": [("B1", 5)], "es": [("B1", 5)]}


def at_very_high(who, program_id):
    level = who["education"]
    if level == "doctorate":
        special = _factor("qualification", "Special qualifications", 40, 40, "Doctorate: 40.")
    elif level in ("bachelor", "master"):
        mint = who["marks"].get(f"{program_id}/mint")
        special = _factor("qualification", "Special qualifications", 30 if mint else 20, 40,
                          f"{LEVEL_LABEL[level]}: 20 for a degree of at least 4 years, 30 in maths, IT, science or "
                          "technology (MINT). Senior pay, patents or awards can add more.",
                          "counted" if mint is not None else "unknown", [f"mark:{program_id}/mint"])
    else:
        special = _factor("qualification", "Special qualifications", 0, 40,
                          "Needs a degree, senior-management pay, research or awards.", "counted" if level else "unknown")
    out = [special, _half_years(who, 20),
           _austria_languages(who, {"de": [("A1", 5), ("A2", 10)], "en": [("A1", 5), ("A2", 10)], **AT_OTHER}, 10),
           _age_factor(who, [(0, 34, 20), (35, 39, 15), (40, 44, 10)], 20),
           _factor("austria", "Studies or work in Austria", 0, 0, "Not counted: up to 10 for studies in Austria.",
                   "not_counted")]
    return out, sum(f["points"] for f in out)


def _at_skilled(who, program_id, qualification, ages):
    langs = {"de": [("A1", 5), ("A2", 10), ("B1", 15)], "en": [("A2", 5), ("B1", 10)], **AT_OTHER}
    out = [qualification, _half_years(who, 20, "Work experience in the occupation"),
           _austria_languages(who, langs, 25), _age_factor(who, ages, 15),
           _asked(who, program_id, "company_english", "English is the company's main language", 5,
                  "5 bonus points when English is the main language at the employer.")]
    return out, sum(f["points"] for f in out)


def at_shortage(who, program_id):
    level = who["education"]
    ok = level is not None and LEVELS.index(level) >= LEVELS.index("vocational")
    qualification = _factor("qualification", "Training in the shortage occupation", 30 if ok else 0, 30,
                            (f"{LEVEL_LABEL[level]}, counted as training for the occupation." if ok else
                             "Needs completed vocational training in the occupation.") if level else
                            "Visaly found no education in your documents.", "counted" if level else "unknown")
    return _at_skilled(who, program_id, qualification, [(0, 29, 15), (30, 39, 10), (40, 49, 5)])


def at_key_worker(who, program_id):
    level = who["education"]
    points = {"bachelor": 30, "master": 30, "doctorate": 30, "diploma": 20, "vocational": 20, "secondary": 25}.get(level, 0)
    qualification = _factor("qualification", "Qualification", points, 30,
                            f"{LEVEL_LABEL[level]}: {who['education_line']}" if level else
                            "Visaly found no education in your documents.", "counted" if level else "unknown")
    return _at_skilled(who, program_id, qualification, [(0, 29, 15), (30, 39, 10)])


SCORERS = {"ca_fsw": ca_fsw, "ca_crs": ca_crs, "au_points": au_points, "nz_smc": nz_smc, "de_opportunity": de_opportunity,
           "at_very_high": at_very_high, "at_shortage": at_shortage, "at_key_worker": at_key_worker}


# --------------------------------------------------------------------------- one programme

VERDICTS = {"eligible": "Looks eligible", "likely": "Points pass: confirm the rest",
            "needs_offer": "Needs a job offer", "possible": "Possible", "not_yet": "Not yet"}
OBTAINABLE = ("offer", "salary")  # what a job search gets: not a reason the route is closed


def _stale(program, today):
    try:
        return (today - date.fromisoformat(program["last_checked"])).days > STALE_DAYS
    except (KeyError, ValueError):
        return True


def assess(program, country, who, checked=None):
    who = {**who, "ai": checked or {}, "ai_factors": {f["id"] for f in program.get("ai_factors", [])}}
    statuses = {req["id"]: requirement(req, country, program["id"], who, checked)
                for req in program["requirements"]}
    reqs = [{"id": req["id"], "text": req["text"], **statuses[req["id"]],
             "markable": req.get("check") in ("you", "ai", "degree", "experience"),
             "obtainable": req.get("check") in OBTAINABLE}
            for req in program["requirements"]]
    counts = {s: sum(1 for r in reqs if r["status"] == s) for s in STATUSES}
    out = {k: program.get(k) for k in ("id", "name", "kind", "summary", "source", "last_checked", "note",
                                         "verified", "thresholds", "overview")}
    out.update(requirements=reqs, counts=counts,
               has_ai=any(r.get("check") == "ai" for r in program["requirements"]) or bool(program.get("ai_factors")),
               needs_offer=any(r.get("check") == "offer" for r in program["requirements"]),
               stale=_stale(program, who["today"]))
    hard = [r for r in reqs if r["status"] == "not_met" and not r["obtainable"]]
    soft = [r for r in reqs if r["status"] == "not_met" and r["obtainable"]]
    if program.get("points"):
        rule = program["points"]
        if rule["scorer"] == "from_requirements":
            factors, total = from_requirements(who, program["id"], program, statuses)
        else:
            factors, total = SCORERS[rule["scorer"]](who, program["id"])
        could = total + sum(f["max"] - f["points"] for f in factors if f["state"] == "unknown")
        top = sum(f["max"] for f in factors if f["state"] != "not_counted")
        if rule["scorer"] == "nz_smc":  # one of qualification or income counts, plus NZ work
            group = [f for f in factors if f["id"] in ("qualification", "income")]
            could = max(f["max"] if f["state"] == "unknown" else f["points"] for f in group)
            top = 6
        out["points"] = {"total": total, "pass": rule["pass"], "max": top, "could": could, "factors": factors}
        if hard or could < rule["pass"]:
            verdict = "not_yet"
        elif soft:
            verdict = "needs_offer"
        elif total >= rule["pass"]:
            verdict = "eligible" if counts["unknown"] == 0 else "likely"
        else:
            verdict = "possible"
    else:
        verdict = ("not_yet" if hard else "needs_offer" if soft
                   else "eligible" if counts["unknown"] == 0 else "possible")
    out.update(verdict=verdict, verdict_label=VERDICTS[verdict])
    if program.get("ranking") == "crs":  # passing the 67 only enters the pool: the CRS decides invitations
        factors, total = ca_crs(who, program["id"])
        could = total + sum(f["max"] - f["points"] for f in factors if f["state"] == "unknown")
        out["ranking"] = {"factors": factors, "total": total, "could": could,
                          **crs_ranking(who, program["id"], total, who["today"])}
    out["fit"] = fit(out)
    return out


def fit(item):
    """0 to 100: how well the route fits now. Closed routes score low; among open ones, what is
    already met counts most, then how little is unknown, then whether a job offer is needed
    (the hardest thing to get), then points against the pass mark."""
    reqs = [r for r in item["requirements"] if not r["obtainable"]]
    if any(r["status"] == "not_met" for r in reqs) or (item.get("points") and item["points"]["could"] < item["points"]["pass"]):
        met = sum(1 for r in reqs if r["status"] == "met") / max(len(reqs), 1)
        return round(10 * met)
    met = sum(1 for r in reqs if r["status"] == "met") / max(len(reqs), 1)
    known = 1 - sum(1 for r in item["requirements"] if r["status"] == "unknown") / max(len(item["requirements"]), 1)
    score = 30 + 30 * met + 15 * known
    if item.get("points"):
        pts = item["points"]
        score += 15 * min(pts["total"] / max(pts["pass"], 1), 1)
    else:
        score += 15 * met
    if not item["needs_offer"]:
        score += 10
    elif item["verdict"] == "needs_offer":
        score -= 15  # the candidate said they have no offer there: a route they can use now ranks first
    ranking = item.get("ranking")
    if ranking:  # entering a pool is not an invitation: recent cut-offs decide
        score += {"good": 0, "close": -8, "low": -20}[ranking["chance"]]
    return max(0, min(100, round(score)))


# --------------------------------------------------------------------------- the whole page

def _checked():
    return _read("checks.json", {})


def _facts_digest(profile):
    from .editor import facts_text  # noqa: PLC0415

    try:
        text = facts_text(profile) if profile else ""
    except Exception:  # noqa: BLE001 - no facts: nothing to compare with
        text = ""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _why_top(item):
    met = [r["text"] for r in item["requirements"] if r["status"] == "met"]
    gaps = [r["text"] for r in item["requirements"] if r["status"] == "not_met"]
    unknown = [r["text"] for r in item["requirements"] if r["status"] == "unknown"]
    return {"met": met[:4], "gaps": gaps[:3], "unknown": unknown[:4]}


def top_routes(countries, limit=3):
    mine = {c["code"] for c in countries if c["target"]}
    # a country the candidate searches lifts a route a little: it is where they look for jobs
    ranked = sorted((p for c in countries for p in c["programs"] if not p.get("overview")),
                    key=lambda p: (-(p["fit"] + (5 if p["country"] in mine else 0)), p["id"]))
    out = []
    for item in ranked[:limit]:
        out.append({"id": item["id"], "name": item["name"], "country": item["country"],
                    "country_name": item["country_name"], "verdict": item["verdict"],
                    "verdict_label": item["verdict_label"], "fit": item["fit"],
                    "points": {k: item["points"][k] for k in ("total", "pass", "could")} if item.get("points") else None,
                    "needs_offer": item["needs_offer"], **_why_top(item)})
    return out


def _needs_of(item):
    found = []
    for r in item["requirements"]:
        if r["status"] == "unknown":
            found += r["needs"]
    for f in (item.get("points") or {}).get("factors", []) + (item.get("ranking") or {}).get("factors", []):
        if f["state"] == "unknown":
            found += f["needs"]
    return list(dict.fromkeys(found))


def asks(countries, all_questions, mine, ranked_ids):
    """What Visaly needs from the candidate, most useful first: what settles unknowns in the
    best-fitting routes, then the rest. Each item is one question to answer."""
    weight, where, marks = {}, {}, {}
    order = {pid: n for n, pid in enumerate(ranked_ids)}
    programs = {p["id"]: p for c in countries for p in c["programs"]}
    for pid, item in programs.items():
        if item.get("overview") or item["verdict"] == "not_yet":
            continue
        boost = 3 if order.get(pid, 99) < 3 else 1
        for need in _needs_of(item):
            weight[need] = weight.get(need, 0) + boost
            where.setdefault(need, [])
            if item["name"] not in where[need]:
                where[need].append(item["name"])
            if need.startswith("mark:"):
                key = need[5:]
                req_id = key.split("/", 1)[1]
                text = next((r["text"] for r in item["requirements"] if r["id"] == req_id), None)
                text = text or next((f["label"] for f in (item.get("points") or {}).get("factors", [])
                                     if f["id"] == req_id), req_id)
                marks[need] = {"type": "yes_no", "label": text, "program": item["name"]}
    offers = [n for n in weight if n.startswith("offer:")]
    if offers:  # one question for every country: where do you have a job offer?
        weight["offers"] = sum(weight.pop(n) for n in offers)
        where["offers"] = [p for n in offers for p in where.pop(n)]
    out = []
    for need in sorted(weight, key=lambda n: (-weight[n], n)):
        if need == "offers":
            names = {c["code"]: c["name"] for c in countries}
            out.append({"id": "offers", "type": "offers", "label": "Do you have a job offer in any of these countries?",
                        "help": "Most routes need one; say No offer yet if you have none.",
                        "countries": [{"code": n[6:], "name": names.get(n[6:], n[6:])} for n in sorted(offers)],
                        "affects": where["offers"][:4], "value": None, "document_name": None})
            continue
        if need.startswith("ai:"):
            item = programs[need[3:]]
            spec = {"type": "ai", "label": f"Let the AI read your facts for {item['name']}", "program_id": item["id"]}
        elif need.startswith("mark:"):
            spec = marks[need]
        elif need in all_questions:
            spec = dict(all_questions[need])
            if not shown(spec, mine):
                continue
            if need.startswith("salary:") and mine["offers"].get(need[7:]) is not True:
                continue  # pay is asked once there is an offer
        else:
            continue
        out.append({"id": need, **spec, "value": None, "affects": where[need][:4],
                    "document_name": mine["documents"].get(need)})
    return out


# --------------------------------------------------------------------------- fees in three currencies

FX_URL = "https://open.er-api.com/v6/latest/USD"  # free daily rates, no key
FX_MAX_AGE = 24 * 3600


def _countries():
    path = skill_root() / "standards" / "currencies.json"
    if "currencies" not in _loaded:
        _loaded["currencies"] = json.loads(path.read_text("utf-8"))["countries"]
    return _loaded["currencies"]


def country_code(text):
    """The ISO code of a country named in free text ("Lahore, Pakistan", "Pakistani", "UK"), or None."""
    words = " ".join(re.sub(r"[^\w' ]+", " ", str(text or "").casefold()).split())
    if not words:
        return None
    found = None
    for code, item in _countries().items():
        for name in (item["name"].casefold(), *item["aliases"], code.casefold()):
            if len(name) == 2 and name != words:
                continue  # a bare code only when it is the whole answer
            if re.search(rf"(^|\s){re.escape(name)}($|\s)", words) and (not found or len(name) > found[1]):
                found = (code, len(name))
    return found[0] if found else None


def home_country(profile=None, mine=None):
    """Where the candidate lives (their answer, else their address or city), else their
    nationality: (code, how it was found), or (None, None)."""
    mine = mine if mine is not None else answers()
    said = (mine.get("values") or {}).get("home_country")
    if said in _countries():
        return said, "your answer"
    try:
        standing, onboarding = _standing()
    except Refused:
        standing, onboarding = {}, {}
    for source in (standing, onboarding):
        for key in ("country", "country_of_residence", "address", "city", "location"):
            code = country_code(source.get(key))
            if code:
                return code, "your address"
    profile = profile or {}
    for key in ("country", "location", "city"):
        code = country_code(profile.get(key))
        if code:
            return code, "your profile"
    for source in (standing, onboarding, profile):
        code = country_code(source.get("nationality") or (source.get("personal") or {}).get("nationality"))
        if code:
            return code, "your nationality"
    return None, None


def _fetch_rates():
    from urllib.request import urlopen  # noqa: PLC0415

    with urlopen(FX_URL, timeout=4) as response:  # noqa: S310 - a fixed https address
        found = json.loads(response.read().decode("utf-8"))
    if found.get("result") != "success" or not isinstance(found.get("rates"), dict):
        raise ValueError("no rates")
    return {"base": "USD", "as_of": found.get("time_last_update_utc"), "rates": found["rates"],
            "source": "https://www.exchangerate-api.com (open.er-api.com, free daily rates)"}


def fx_rates():
    """Exchange rates against USD: today's, fetched at most once a day and kept with the
    candidate's visa answers, else the dated copy shipped with Visaly. Before set-up there is
    no candidate folder to keep them in: the shipped copy (a new computer crashed here)."""
    try:
        cached = _read("fx.json", {}) if state.folder().exists() else {}
    except ValueError:  # no candidate is set up yet
        return json.loads((skill_root() / "standards" / "fx.json").read_text("utf-8"))
    if cached.get("rates") and time.time() - cached.get("fetched", 0) < FX_MAX_AGE:
        return cached
    if time.time() - cached.get("tried", 0) > 3600:
        try:
            fresh = {**_fetch_rates(), "fetched": time.time()}
            _write("fx.json", fresh)
            return fresh
        except Exception:  # noqa: BLE001 - offline: fall back to the copy below
            _write("fx.json", {**cached, "tried": time.time()})
    if cached.get("rates"):
        return cached
    return json.loads((skill_root() / "standards" / "fx.json").read_text("utf-8"))


def convert(amount, src, dst, fx):
    """`amount` in `src` as `dst`, or None when a rate is missing."""
    rates = fx["rates"]
    if amount is None or src not in rates or dst not in rates:
        return None
    return amount / rates[src] * rates[dst]


def fees_of(program, country, home, fx):
    """The programme's fees, each in the country's currency, the candidate's home currency and USD."""
    items = program.get("fees") or []
    if not items:
        return None
    home_currency = _countries().get(home, {}).get("currency")
    out = []
    for fee in items:
        shown = []
        for code in dict.fromkeys(c for c in (fee.get("currency"), home_currency, "USD") if c):
            value = fee["amount"] if code == fee.get("currency") else convert(fee.get("amount"), fee.get("currency"), code, fx)
            shown.append({"currency": code, "amount": None if value is None else round(value, 2),
                          "exact": code == fee.get("currency")})
        out.append({**fee, "shown": shown})
    codes = {f.get("currency") for f in items} | {home_currency, "USD"}
    return {"items": out, "rates": {c: fx["rates"][c] for c in codes if c in fx["rates"]},
            "source": program.get("fees_source"), "checked": program.get("fees_checked"),
            "verified": program.get("fees_verified"), "note": program.get("fees_note"),
            "home": home, "home_currency": home_currency, "rates_as_of": fx.get("as_of"), "rates_source": fx.get("source")}


def overview(today=None):
    profile = _profile()
    mine = answers()
    who = candidate(profile, mine, today, kb_education=_kb_education())
    data = programmes()
    checks = _checked()
    digest = _facts_digest(profile)
    home, home_from = home_country(profile, mine)
    fx = fx_rates()
    nationality = _nationality(profile, mine, home)
    reviews, texts = _read("reviews.json", {}), {}
    try:
        targets = state.search_countries()
    except Exception:  # noqa: BLE001 - the order is a nicety
        targets = []
    countries = []
    for country in data["countries"]:
        programs = []
        for program in country["programs"]:
            found = checks.get(program["id"]) or {}
            fresh = found.get("facts") == digest
            item = assess(program, country["code"], who, found.get("answers") if fresh else None)
            item.update(fees=fees_of(program, country["code"], home, fx),
                        documents=documents_of(program, country["code"], home, mine, reviews, texts),
                        fee_help=fee_help_of(program, nationality))
            item.update(country=country["code"], country_name=country["name"],
                        ai_at=found.get("at"), ai_stale=bool(found) and not fresh)
            programs.append(item)
        countries.append({"code": country["code"], "name": country["name"],
                          "target": country["code"] in targets, "programs": programs})
    countries.sort(key=lambda c: (not c["target"], c["code"] == "EU"))
    top = top_routes(countries)
    ranked = [t["id"] for t in top_routes(countries, limit=99)]
    all_questions = questions(data)
    return {
        "disclaimer": DISCLAIMER, "checked": data.get("checked"), "has_profile": bool(profile),
        "you": {"age": who["age"], "age_from": who["age_from"],
                "education": LEVEL_LABEL.get(who["education"]), "education_line": who["education_line"],
                "years": _years(who["months"]), "roles": who["roles"], "languages": who["languages"],
                "partner": who["partner"], "home": home, "home_from": home_from,
                "home_name": _countries().get(home, {}).get("name"),
                "home_currency": _countries().get(home, {}).get("currency")},
        "answers": mine, "top": top, "asks": asks(countries, all_questions, mine, ranked)[:12],
        "questions": all_questions, "countries": countries,
    }


# ------------------------------------------------- documents, attestation and ways to pay less

DOC_REVIEW = "visa_doc_review"
DOC_KINDS = ("passport", "photo", "application_form", "degree", "transcript", "school_certificate",
             "professional_licence", "recognition", "skills_assessment", "experience_letter", "cv",
             "payslips", "job_offer", "contract", "sponsorship", "language_test", "police_certificate",
             "medical", "health_insurance", "funds", "accommodation", "marriage_certificate",
             "birth_certificate", "motivation_letter", "other")
ATTESTED = ("apostille_or_legalisation", "varies")
REVIEW_VERDICTS = ("ready", "fix", "wrong_document", "unreadable")
SEVERITIES = ("high", "medium", "low")


def attestation_rules():
    """skill/standards/attestation.json: how each home country attests its documents, and what
    each destination accepts (cached until the file changes)."""
    path = skill_root() / "standards" / "attestation.json"
    stamp = path.stat().st_mtime if path.is_file() else None
    if _loaded.get("attest_stamp") != stamp:
        data = json.loads(path.read_text("utf-8")) if stamp else {}
        _loaded.update(attest_stamp=stamp, attest={"origins": data.get("origins") or {},
                                                   "destinations": data.get("destinations") or {},
                                                   "members": data.get("apostille_members") or {},
                                                   "members_source": data.get("apostille_members_source")})
    return _loaded["attest"]


def attest_route(kind, origin, destination):
    """The steps, in the home country, that make a document of this kind usable in the
    destination: the home country's own checks, then an apostille, the destination embassy's
    legalisation, or what the destination asks instead."""
    rules = attestation_rules()
    home = rules["origins"].get(origin or "")
    if not home:
        return _general_route(kind, origin, destination, rules)
    there = rules["destinations"].get(destination) or {}
    steps = [dict(s) for s in (home.get("steps") or {}).get(kind) or []]
    instead = (there.get("instead") or {})
    instead = instead.get(origin) or instead.get("*")
    if instead:
        how, last = "destination", {"step": instead, "verified": there.get("instead_verified") or there.get("verified"),
                                    "url": next((u for u in there.get("instead_sources") or []
                                                 if origin and origin.lower() in u), there.get("source"))}
    elif home.get("apostille_member") and there.get("apostille_member") \
            and origin not in (there.get("objects_to") or []):
        how, last = "apostille", home.get("apostille_step")
    else:
        how, last = "legalisation", home.get("legalisation_step")
    if last:
        steps.append(dict(last))
    rank = ("official", "search", "secondary")
    marks = [s.get("verified") for s in steps if s.get("verified") in rank] + [home.get("verified")]
    weakest = max((m for m in marks if m in rank), key=rank.index, default=None)
    return {"known": True, "how": how, "steps": steps, "source": home.get("source"),
            "verified": weakest, "note": home.get("note")}


HCCH_AUTHORITIES = "https://www.hcch.net/en/instruments/conventions/authorities1/?cid=41"
EDUCATION = ("degree", "transcript", "school_certificate", "professional_licence")


def _general_route(kind, origin, destination, rules):
    """For a home country without its own researched steps: the general rule from the Hague
    Apostille table (an apostille where both countries are parties, else legalisation), marked
    as general so the candidate checks the exact office."""
    names = _countries()
    if not origin or origin not in names:
        return {"known": False}
    there = rules["destinations"].get(destination) or {}
    home_name = names[origin]["name"]
    there_name = names.get(destination, {}).get("name") or "the destination"
    steps = []
    if kind in EDUCATION:
        steps.append({"step": f"Have the university, board or authority that issued it verify it first, where "
                              f"{home_name} asks for that before the foreign ministry will attest it."})
    instead = (there.get("instead") or {}).get(origin) or (there.get("instead") or {}).get("*")
    member = (rules["members"].get(origin) or {})
    in_force = bool(member) and member.get("in_force", "9999") <= date.today().isoformat()
    note = None
    if instead:
        how = "destination"
        steps.append({"step": instead, "url": there.get("source")})
    elif in_force and there.get("apostille_member") and origin not in (there.get("objects_to") or []):
        how = "apostille"
        steps.append({"step": f"Apostille from {home_name}'s competent authority (often the foreign ministry or a "
                              f"court); the Hague Conference lists the authority for each country.",
                      "url": HCCH_AUTHORITIES})
        if member.get("objections"):
            note = (f"Some countries objected when {home_name} joined the Apostille Convention: check that "
                    f"{there_name} accepts its apostilles, or legalise instead.")
    else:
        how = "legalisation"
        steps += [{"step": f"Authentication by {home_name}'s foreign ministry."},
                  {"step": f"Legalisation by the {there_name} embassy or consulate that covers {home_name}."}]
    return {"known": True, "general": True, "how": how, "steps": steps,
            "source": rules.get("members_source"), "verified": "general", "note": note}


COVER_LETTER = {
    "id": "cover-letter", "kind": "motivation_letter", "group": "letter", "optional": True,
    "name": "Cover letter or statement of purpose",
    "must_show": "Who you are, the job or plan, why this country and programme, how you meet each requirement, "
                 "and the documents that prove it",
    "required": "Optional: your choice; the official checklist does not ask for one",
    "who": "you", "where": "Add it where the application takes extra documents (often 'other documents' or a "
                           "letter of explanation)",
    "stage": "apply", "attest": "none", "length": "One page",
    "note": "A short, factual letter helps the officer find your evidence. Never claim anything your documents "
            "do not show.",
}


def program_documents(program):
    """The programme's documents as researched, and a cover letter (optional) where none of its
    own letters is one."""
    docs = list(program.get("documents") or [])
    if program.get("overview") or not docs:
        return docs
    if not any(d.get("kind") == "motivation_letter" for d in docs):
        docs.append(dict(COVER_LETTER))
    return docs


def doc_group(doc):
    """Where a document sits on the page: a form to fill in, a letter you write, a document you
    gather, or one your employer or an office provides."""
    if doc.get("who", "you") != "you":
        return "employer"
    if doc.get("group") in ("form", "letter"):
        return doc["group"]
    if doc.get("kind") == "application_form":
        return "form"
    if doc.get("kind") == "motivation_letter":
        return "letter"
    return "document"


def doc_key(program_id, doc):
    """One file serves every programme for a kind of document (a passport, a degree); a form, a
    letter or anything else is written for one programme, so it is kept for that one."""
    if doc_group(doc) in ("form", "letter") or doc.get("kind") == "other":
        return f"{program_id}/{doc['id']}"
    return doc.get("kind")


def _doc_text(name):
    """The words Visaly read from one of the candidate's documents ('' when there are none)."""
    from .. import onboard  # noqa: PLC0415

    if not name:
        return ""
    path = onboard.workspace(state.folder()).parent / f"{name}.txt"
    return path.read_text("utf-8", errors="replace") if path.is_file() else ""


def _digest(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def documents_of(program, country, origin, mine, reviews, texts):
    """The programme's documents: what each must show, where it goes, how to attest it from the
    candidate's home country, the file they linked and the AI's review of it."""
    items = program_documents(program)
    if not items and not program.get("submit"):
        return None
    linked = mine.get("visa_docs") or {}
    out = []
    for doc in items:
        item = dict(doc)
        if doc.get("attest") in ATTESTED:
            item["route"] = attest_route(doc.get("kind"), origin, country)
        item["group"] = doc_group(doc)
        name = linked.get(doc_key(program["id"], doc))
        if name and name not in texts:
            texts[name] = _doc_text(name)
        item["file"] = name
        found = reviews.get(f"{program['id']}/{doc['id']}")
        if found and name and found.get("file") == name and found.get("digest") == _digest(texts.get(name, "")):
            item["review"] = {k: found.get(k) for k in ("at", "score", "verdict", "summary", "issues", "strengths")}
        elif found:
            item["review_stale"] = True
        out.append(item)
    yours = [d for d in out if d.get("required") is True and d.get("who", "you") == "you"]
    return {"items": out, "submit": program.get("submit"), "note": program.get("attestation_note"),
            "about": program.get("documents_note"),
            "source": program.get("documents_source"), "checked": program.get("documents_checked"),
            "verified": program.get("documents_verified"), "origin": origin,
            "origin_name": _countries().get(origin or "", {}).get("name"),
            "ready": sum(1 for d in yours if d.get("file")), "needed": len(yours)}


def fee_help_of(program, nationality):
    """Ways to pay less, each marked: `no` when it is only for other nationalities, `ask` for
    what an employer or sponsor may pay, `check` for the rest (the candidate's case decides)."""
    out = []
    for help_ in program.get("fee_help") or []:
        only = help_.get("nationalities") or []
        if only and nationality:
            applies = "yes" if nationality in only else "no"
        elif help_.get("kind") in ("employer", "sponsor"):
            applies = "ask"
        else:
            applies = "check"
        out.append({**help_, "applies": applies})
    return out


def _nationality(profile, mine, home):
    try:
        standing, onboarding = _standing()
    except Refused:
        standing, onboarding = {}, {}
    for source in (standing, onboarding, profile or {}):
        code = country_code(source.get("nationality") or (source.get("personal") or {}).get("nationality"))
        if code:
            return code
    return home


def _review_validator(value):
    score = value.get("score")
    if not isinstance(score, int) or not 0 <= score <= 10:
        raise ValueError("`score` must be a whole number from 0 to 10.")
    verdict = value.get("verdict")
    if verdict not in REVIEW_VERDICTS:
        raise ValueError(f"`verdict` must be one of {', '.join(REVIEW_VERDICTS)}.")
    summary = " ".join(str(value.get("summary") or "").split())
    if not summary:
        raise ValueError("Give a one or two sentence `summary`.")
    issues = []
    for item in value.get("issues") or []:
        if item.get("severity") not in SEVERITIES:
            raise ValueError(f"Each issue's `severity` must be one of {', '.join(SEVERITIES)}.")
        problem = " ".join(str(item.get("problem") or "").split())
        fix = " ".join(str(item.get("fix") or "").split())
        if not problem or not fix:
            raise ValueError("Each issue needs a `problem` and a `fix`.")
        if re.search(r"\bF\d+\b", problem + " " + fix):
            raise ValueError("Don't write fact numbers (F12) in `problem` or `fix`: the candidate can't see them; "
                             "name the fact itself.")
        issues.append({"severity": item["severity"], "problem": problem[:600], "fix": fix[:600]})
    if verdict != "ready" and not issues:
        raise ValueError("A verdict other than ready must list the issues to fix.")
    strengths = [re.sub(r"\s*\((?:F\d+(?:[–-]F?\d+)?(?:,\s*)?)+\)", "", " ".join(str(s).split()))[:240]
                 for s in value.get("strengths") or [] if str(s).strip()]
    order = {s: i for i, s in enumerate(SEVERITIES)}
    return {"score": score, "verdict": verdict, "summary": summary[:500],
            "issues": sorted(issues, key=lambda i: order[i["severity"]])[:8], "strengths": strengths[:5]}


def review_document(program_id, doc_id, invoker=None):
    """The strongest model reads one linked document against what the programme asks of it,
    the candidate's facts and their other documents, and says what to fix."""
    country, program = _programme(program_id)
    doc = next((d for d in program_documents(program) if d["id"] == doc_id), None)
    if not doc:
        raise Refused("This programme does not ask for that document.")
    mine = answers()
    linked = mine.get("visa_docs") or {}
    key = doc_key(program_id, doc)
    name = linked.get(key)
    if not name:
        raise Refused("Add the document first.")
    text = _doc_text(name)
    if len(text.strip()) < 80:
        raise Refused("Visaly could not read the words in that file (a scan or a photo?). "
                      "Save it as a text PDF and add it again.")
    profile = _profile()
    from .extract import cloud_host  # noqa: PLC0415

    host = cloud_host()
    if not host:
        raise Refused("Choose a writer (Claude or Codex) in Settings first.")
    if hosts.limited(host):
        host = hosts.fallback(host) or host
    home, _ = home_country(profile, mine)
    who = candidate(profile, mine, kb_education=_kb_education())
    route = attest_route(doc["kind"], home, country["code"]) if doc.get("attest") in ATTESTED else None
    others = [{"kind": kind, "excerpt": " ".join(_doc_text(other).split())[:1500]}
              for kind, other in linked.items() if kind != key and other and "/" not in kind][:4]
    payload = {
        "today": date.today().isoformat(),
        "programme": program["name"], "country": country["name"], "source": program["source"],
        "document": {**{k: doc.get(k) for k in ("name", "kind", "must_show", "required", "where", "stage",
                                                "attest", "translation", "note", "form", "language", "length")},
                     "group": doc_group(doc)},
        "attestation": {"destination_rule": program.get("attestation_note"),
                        "home_country": _countries().get(home or "", {}).get("name"),
                        "steps": [s.get("step") for s in (route or {}).get("steps") or []]} if route else None,
        "programme_requirements": [r["text"] for r in program.get("requirements") or []],
        "candidate": {"headline": (profile or {}).get("headline"), "age": who["age"],
                      "education": LEVEL_LABEL.get(who["education"]), "education_line": who["education_line"],
                      "years_of_work": _years(who["months"]), "languages": who["languages"]},
        "facts": _facts(profile) if profile else [],
        "other_documents": others,
        "document_text": text[:30000],
    }

    def log(kind_, ref, host_name, tier, est_in, est_out, outcome):
        with state.db() as connection:
            hosts.record(connection, kind_, ref, host_name, tier, est_in, est_out, outcome)

    try:
        found, _tier = hosts.ask(DOC_REVIEW, payload, _review_validator, host=host,
                                 ref=f"{program_id}/{doc_id}", log=log, invoker=invoker or hosts.invoke)
    except hosts.TaskFailed as error:
        raise Refused("The AI's review could not be read; try again in a minute.") from error
    reviews = _read("reviews.json", {})
    reviews[f"{program_id}/{doc_id}"] = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "file": name,
                                         "digest": _digest(text), **found}
    _write("reviews.json", reviews)
    return overview()


# --------------------------------------------------------------------------- saving answers

def _codes():
    return {c["code"] for c in programmes()["countries"]}


def _keys():
    keys = set()
    for country in programmes()["countries"]:
        for program in country["programs"]:
            keys |= {f"{program['id']}/{r['id']}" for r in program["requirements"]}
            keys |= {f"{program['id']}/{f}" for f in ("recognition", "shortage", "stay", "partner",
                                                       "adaptability", "partner_skills", "mint", "company_english")}
            if program.get("ranking") == "crs":
                rules = crs_rules()
                kinds = {draw_kind(d["type"]) for d in rules.get("draws", [])}
                kinds |= {draw_kind(c.get("name")) for c in rules.get("categories_2026", [])}
                keys |= {f"{program['id']}/cat-{k}" for k in kinds}
    return keys


def _value(spec, value):
    """The answer to one question, checked against its kind, or Refused."""
    kind = spec["type"]
    if kind == "yes_no":
        if isinstance(value, bool):
            return value
        if value in ("yes", "no"):
            return value
    elif kind in ("choice", "status"):
        if value in {o["value"] for o in spec["options"]}:
            return value
    elif kind == "number":
        try:
            amount = float(value.get("amount") if isinstance(value, dict) else value)
        except (TypeError, ValueError, AttributeError):
            amount = -1
        per = value.get("per", spec["per"]) if isinstance(value, dict) else spec["per"]
        if 0 < amount < 1e9 and per in ("year", "month"):
            return {"amount": round(amount, 2), "currency": spec["currency"], "per": per}
    elif kind == "country":
        if value in _countries():
            return value
    elif kind == "count":
        try:
            number = int(value)
        except (TypeError, ValueError):
            number = -1
        if 0 <= number <= spec.get("max", 50):
            return number
    elif kind == "scores":
        if isinstance(value, dict) and value.get("test") in {o["value"] for o in spec["tests"]}:
            try:
                parts = {k: float(value[k]) for k in ("listening", "reading", "writing", "speaking")}
            except (KeyError, TypeError, ValueError):
                parts = {}
            if parts and all(0 <= v <= 1000 for v in parts.values()):
                return {"test": value["test"], **parts}
    raise Refused(f"That answer does not fit the question: {spec['label']}")


def shown(spec, mine):
    """Whether a question applies yet: a follow-up waits for the answer it follows."""
    return all(answer_of(mine, qid) == value for qid, value in (spec.get("when") or {}).items())


def save_answers(change):
    """Merge the candidate's answers; a None value forgets one."""
    if not isinstance(change, dict):
        raise Refused("Nothing to save.")
    mine = answers()
    all_questions = questions()
    if "birth_date" in change:
        value = change["birth_date"]
        if value:
            try:
                born = date.fromisoformat(str(value))
            except ValueError as error:
                raise Refused("Give the date of birth as YYYY-MM-DD.") from error
            if not date(1900, 1, 1) < born < date.today():
                raise Refused("That date of birth is not possible.")
            value = born.isoformat()
        mine["birth_date"] = value or None
    if "partner" in change:
        if change["partner"] not in ("single", "partner", None):
            raise Refused("Partner must be single or partner.")
        mine["partner"] = change["partner"]
    for name, allowed, check in (
            ("languages", None, lambda k, v: re.fullmatch(r"[a-z]{2}", k) and (v in CEFR or v == "none")),
            ("offers", _codes(), lambda k, v: isinstance(v, bool)),
            ("marks", _keys(), lambda k, v: isinstance(v, bool))):
        for key, value in (change.get(name) or {}).items():
            if allowed is not None and key not in allowed:
                raise Refused(f"Unknown {name[:-1]}: {key}")
            if value is None:
                mine[name].pop(key, None)
            elif check(key, value):
                mine[name][key] = value
            else:
                raise Refused(f"That {name[:-1]} is not valid: {key}")
    for qid, value in (change.get("values") or {}).items():
        spec = all_questions.get(qid)
        if not spec or qid in ("birth_date", "partner") or qid.startswith(("lang:", "offer:")):
            raise Refused(f"Unknown question: {qid}")
        if value is None:
            mine["values"].pop(qid, None)
        else:
            mine["values"][qid] = _value(spec, value)
    for qid, name in (change.get("documents") or {}).items():
        if qid not in all_questions or not all_questions[qid].get("document"):
            raise Refused(f"No document is asked for: {qid}")
        if name is None:
            mine["documents"].pop(qid, None)
        else:
            mine["documents"][qid] = " ".join(str(name).split())[:200]
    for kind, name in (change.get("visa_docs") or {}).items():
        if "/" in kind:
            pid, _, did = kind.partition("/")
            _country, program = _programme(pid)
            doc = next((d for d in program_documents(program) if d["id"] == did), None)
            if not doc or doc_key(pid, doc) != kind:
                raise Refused(f"No such document to add: {kind}")
        elif kind not in DOC_KINDS:
            raise Refused(f"Not a kind of visa document: {kind}")
        if name is None:
            mine["visa_docs"].pop(kind, None)
            continue
        name = " ".join(str(name).split())[:200]
        if not _doc_text(name):
            raise Refused("That document is not among your documents, or Visaly could not read it.")
        mine["visa_docs"][kind] = name
    _keep(mine)
    return overview()


# --------------------------------------------------------------------------- the AI's judgement

def _facts(profile):
    """The candidate's facts as numbered lines, so every AI answer can cite them."""
    from .editor import facts_text  # noqa: PLC0415

    lines, size = [], 0
    for line in facts_text(profile).splitlines():
        line = " ".join(line.split())
        if not line or size + len(line) > 12000:
            continue
        lines.append({"id": f"F{len(lines) + 1}", "text": line[:600]})
        size += len(line)
    return lines


def _listed(occupation):
    """One list entry as a line: its code, title, and the specialisms or exceptions that limit it."""
    line = f"{occupation['code']} {occupation['title']}"
    if occupation.get("detail") and occupation["detail"] != occupation["title"]:
        line += f" — only: {occupation['detail']}"
    if occupation.get("exceptions"):
        line += f" — except: {'; '.join(map(str, occupation['exceptions']))}"
    if occupation.get("excluded_circumstances"):
        line += f" — not in situations {', '.join(map(str, occupation['excluded_circumstances']))}"
    return line[:400]


def _validator(asks_, fact_ids, lists, excluding=()):
    """`lists`: requirement id -> {code: title} of its official list. On an include list the
    candidate's occupation must be found to meet it; on an exclude list (`excluding`), being
    found on it fails it."""
    ids = {a["id"] for a in asks_}

    def validate(value):
        found = {}
        for item in value.get("answers") or []:
            rid = str(item.get("id"))
            if rid not in ids:
                continue
            status = item.get("status")
            if status not in STATUSES:
                raise ValueError(f"{rid}: status must be one of {', '.join(STATUSES)}.")
            why = " ".join(str(item.get("why") or "").split())
            if not why:
                raise ValueError(f"{rid}: say why, from the facts.")
            cited = [str(f) for f in (item.get("facts") or [])]
            wrong = [f for f in cited if f not in fact_ids]
            if wrong:
                raise ValueError(f"{rid}: these fact ids do not exist: {', '.join(wrong[:5])}. Cite only F-numbers from `facts`.")
            if status != "unknown" and not cited:
                raise ValueError(f"{rid}: a met or not_met answer must cite the facts it rests on (F-numbers).")
            code = str(item.get("code") or "").strip()
            listed = lists.get(rid)
            if listed and rid in excluding:
                if status == "not_met":
                    if code not in listed:
                        raise ValueError(f"{rid}: not_met needs the `code` of the listed (excluded) occupation "
                                         "the candidate's work matches.")
                    why = f"{why} ({code}: {listed[code]})"
                elif status == "met" and code in listed:
                    raise ValueError(f"{rid}: {code} is on the excluded list, so the answer cannot be met.")
            elif listed and status == "met":
                if code not in listed:
                    raise ValueError(f"{rid}: name the occupation `code` from the given list that matches; "
                                     "if none matches, answer not_met or unknown.")
                why = f"{why} ({code}: {listed[code]})"
            found[rid] = {"status": status, "why": why[:400], "facts": cited, "code": code or None}
        missing = ids - set(found)
        if missing:
            raise ValueError(f"Answer every question: {', '.join(sorted(missing))}.")
        return found
    return validate


def check(program_id, invoker=None):
    """Ask the AI the programme's judgement questions against the candidate's facts."""
    country, program = _programme(program_id)
    asked = [r for r in program["requirements"] if r.get("check") == "ai"] + program.get("ai_factors", [])
    if not asked:
        raise Refused("This programme has nothing for the AI to check.")
    profile = _profile()
    if not profile:
        raise Refused("Confirm what Visaly knows about you (Documents) first.")
    from .extract import cloud_host  # noqa: PLC0415

    host = cloud_host()
    if not host:
        raise Refused("Choose a writer (Claude or Codex) in Settings first.")
    if hosts.limited(host):
        host = hosts.fallback(host) or host
    who = candidate(profile, answers(), kb_education=_kb_education())
    facts = _facts(profile)
    lists, items = {}, []
    for req in asked:
        item = {"id": req["id"], "requirement": req["text"], "ask": req["ask"]}
        found = occupation_list(req.get("list"))
        if found:
            lists[req["id"]] = {str(o["code"]): o["title"] for o in found["occupations"]}
            item["list"] = {"name": found["name"], "codes": found.get("codes"),
                            "mode": req.get("list_mode", "include"),
                            "note": (found.get("note") or "")[:1500] or None,
                            "occupations": [_listed(o) for o in found["occupations"]]}
        elif req.get("list_url"):
            item["list_url"] = req["list_url"]
        items.append(item)
    payload = {
        "programme": program["name"], "country": country["name"], "source": program["source"],
        "questions": items,
        "candidate": {"headline": profile.get("headline"),
                      "education": LEVEL_LABEL.get(who["education"]),
                      "education_line": who["education_line"],
                      "years_of_work": _years(who["months"]), "languages": who["languages"]},
        "facts": facts,
    }

    def log(kind_, ref, host_name, tier, est_in, est_out, outcome):
        with state.db() as connection:
            hosts.record(connection, kind_, ref, host_name, tier, est_in, est_out, outcome)

    try:
        excluding = {r["id"] for r in asked if r.get("list_mode") == "exclude"}
        found, _tier = hosts.ask(KIND, payload, _validator(items, {f["id"] for f in facts}, lists, excluding),
                                 host=host, ref=program_id, log=log, invoker=invoker or hosts.invoke)
    except hosts.TaskFailed as error:
        raise Refused("The AI's answer could not be checked against your facts; try again in a minute.") from error
    checks = _checked()
    checks[program_id] = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "facts": _facts_digest(profile),
                          "answers": found}
    _write("checks.json", checks)
    return overview()
