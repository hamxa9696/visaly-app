"""The candidate's standing answers to the questions application forms keep asking.

Saved in the candidate's answers.json (which wins over the onboarding answers), and read by the
form rules in screening.py. Answers the candidate gave to one form's question live in the answer
bank and are listed here too, so they can be corrected.
"""

import json

from .. import desktop, screening
from . import state

FIELDS = [
    {"key": "salary_floor.CAD", "label": "Expected salary in Canada (CAD a year)", "type": "number"},
    {"key": "salary_floor.GBP", "label": "Expected salary in the UK (GBP a year)", "type": "number"},
    {"key": "salary_floor.EUR", "label": "Expected salary in Europe (EUR a year)", "type": "number"},
    {"key": "salary_floor.USD", "label": "Expected salary in the United States (USD a year)", "type": "number"},
    {"key": "notice_period", "label": "Notice period", "type": "choice", "hint": "For example: 30 days",
     "options": ["Immediately", "1 week", "2 weeks", "30 days", "2 months", "3 months"]},
    {"key": "earliest_start", "label": "When you can start", "type": "text",
     "hint": "For example: 30 days after an offer"},
    {"key": "needs_sponsorship.default", "label": "You need visa sponsorship", "type": "yesno"},
    {"key": "willing_to_relocate", "label": "You are willing to relocate", "type": "yesno"},
    {"key": "office_ok", "label": "You are open to working in an office some days a week", "type": "yesno"},
    {"key": "worked_before", "label": "You have worked or interviewed at these employers before",
     "type": "yesno", "hint": "Answered for every employer; say so on a form yourself if one is an exception"},
    {"key": "nationality", "label": "Your citizenship", "type": "text",
     "hint": "Answers questions such as: are you a Canadian citizen?"},
    {"key": "needs_sponsorship.CA", "label": "You need sponsorship to work in Canada", "type": "yesno"},
    {"key": "needs_sponsorship.GB", "label": "You need sponsorship to work in the UK", "type": "yesno"},
    {"key": "needs_sponsorship.NL", "label": "You need sponsorship to work in the Netherlands", "type": "yesno"},
    {"key": "sponsorship_support", "label": "What you tell employers about sponsorship", "type": "longtext",
     "hint": "Added to cover letters, application emails and written sponsorship answers"},
    {"key": "canada_references", "label": "Your references in Canada", "type": "longtext",
     "hint": "Added for jobs in Canada"},
    {"key": "security_clearance", "label": "Security clearance you hold", "type": "text",
     "hint": "Left empty, forms are answered with: None"},
    {"key": "address", "label": "Your street address", "type": "text",
     "hint": "House or flat number and street, for example: 12 Park Road, Model Town. Left empty, "
             "a form's street box is left for you (a general address question gets your city)"},
    {"key": "country", "label": "The country you live in", "type": "text",
     "hint": "For forms that ask your country or country of residence"},
    {"key": "postcode", "label": "Your postcode", "type": "text",
     "hint": "Postal or ZIP code, for forms that ask for it"},
    {"key": "background_check_ok", "label": "You agree to background, reference and security checks", "type": "yesno"},
    {"key": "interview_adjustments", "label": "Adjustments you need at interviews", "type": "longtext",
     "hint": "Left empty, forms are answered with: none needed at this stage"},
    {"key": "willing_to_travel", "label": "You are willing to travel for work", "type": "yesno"},
    {"key": "driving_licence", "label": "You hold a valid driving licence", "type": "yesno"},
    {"key": "shifts_ok", "label": "You can work shifts, evenings or weekends", "type": "yesno"},
    {"key": "full_time_ok", "label": "You are available full-time", "type": "yesno"},
    {"key": "relatives_at_employers", "label": "You have relatives working at these employers", "type": "yesno",
     "hint": "Answered for every employer; say so on a form yourself if one is an exception"},
    {"key": "non_compete", "label": "You are bound by a non-compete agreement", "type": "yesno"},
    {"key": "sign_declarations", "type": "yesno",
     "label": "Type my name or initials where a form asks me to confirm my answers are true",
     "hint": "Visaly fills only answers from your own documents, and never presses Submit."},
    {"key": "accept_privacy_notices", "label": "Accept employers' privacy notices and AI-use policies",
     "type": "yesno"},
    {"key": "current_salary", "label": "What you earn now", "type": "text",
     "hint": "With its currency and period, for example: 1,000 USD a month"},
    # equal-opportunity questions: given only as the candidate answers them here (a listed choice
    # or their own words); left empty, a form gets "Prefer not to say" where it offers that
    {"key": "sensitive_answers.gender", "label": "Your gender", "type": "choice",
     "options": ["Man", "Woman", "Non-binary", "Prefer not to say"]},
    {"key": "sensitive_answers.ethnicity", "label": "Your ethnic background", "type": "text",
     "hint": "In your own words, for example: Asian or Asian British - Pakistani"},
    {"key": "sensitive_answers.religion", "label": "Your religion or belief", "type": "choice",
     "options": ["No religion", "Buddhist", "Christian", "Hindu", "Jewish", "Muslim", "Sikh",
                 "Prefer not to say"]},
    {"key": "sensitive_answers.sexual_orientation", "label": "Your sexual orientation", "type": "choice",
     "options": ["Heterosexual or straight", "Gay or lesbian", "Bisexual", "Prefer not to say"],
     "hint": "Leave empty to answer \"Prefer not to say\" where a form offers it"},
    {"key": "sensitive_answers.disability", "label": "A disability or long-term condition", "type": "choice",
     "options": ["No", "Yes", "Prefer not to say"]},
    {"key": "sensitive_answers.caring", "label": "Your caring responsibilities", "type": "choice",
     "options": ["None", "Yes", "Prefer not to say"]},
]


def _dig(data, key):
    for part in key.split("."):
        if not isinstance(data, dict) or part not in data:
            return None
        data = data[part]
    return data


def _files():
    folder = state.folder()
    onboarding = folder / "onboarding" / "sources" / "onboarding-answers.json"
    standing = folder / "answers.json"
    read = lambda p: json.loads(p.read_text("utf-8")) if p.is_file() else {}  # noqa: E731
    return read(onboarding), read(standing), standing


def load():
    from . import autofill  # noqa: PLC0415

    try:  # empty answers the documents and goals settle are filled in, never changed ones
        autofill.apply_standing(state.folder())
    except Exception:  # noqa: BLE001, S110 - a half-set-up folder: show what there is
        pass
    filled = autofill.filled_keys(state.folder())
    onboarding, standing, _ = _files()
    values = []
    for field in FIELDS:
        value = _dig(standing, field["key"])
        if value is None:
            value = _dig(onboarding, field["key"])
        values.append({**field, "value": value, "filled": field["key"] in filled})
    bank = screening.load_bank(state.folder())
    saved = [{"question": k, "value": v["value"], "source": v.get("source"),
              "asked": v.get("asked") or readable(k), "evidence": v.get("evidence")}
             for k, v in sorted(bank.items())]
    return {"fields": values, "saved": saved}


def save(changes):
    _, standing, path = _files()
    known = {f["key"]: f for f in FIELDS}
    changed = []
    for key, value in changes.items():
        field = known.get(key)
        if not field:
            continue
        before = _dig(standing, key)
        if field["type"] == "number":
            value = int(value) if str(value).strip() else None
        elif field["type"] == "yesno":
            value = None if value in (None, "") else bool(value)
        elif field["type"] == "longtext":  # a few sentences: kept as written, line breaks too
            value = "\n".join(" ".join(line.split()) for line in str(value or "").strip()
                               .splitlines()).strip()[:1500] or None
        else:  # text, or a choice (a listed option or the candidate's own words)
            value = " ".join(str(value or "").split())[:300] or None
        target, *rest = key.split(".")
        if rest:
            standing.setdefault(target, {})
            if value is None:
                standing[target].pop(rest[0], None)
            else:
                standing[target][rest[0]] = value
        elif value is None:
            standing.pop(target, None)
        else:
            standing[target] = value
        if _dig(standing, key) != before:
            changed.append(key)
    desktop.write_private(path, json.dumps(standing, ensure_ascii=False, indent=2))
    from . import autofill  # noqa: PLC0415

    autofill.confirmed(state.folder(), changed)
    return load()


def save_bank_answer(question, value):
    if not str(value).strip():
        bank = screening.load_bank(state.folder())
        bank.pop(question, None)
        screening.save_bank(state.folder(), bank)
        return load()
    screening.remember(state.folder(), question, value)
    return load()


QUESTION_START = ("are", "is", "do", "does", "did", "have", "has", "can", "could", "will", "would",
                  "what", "which", "when", "where", "who", "why", "how", "should", "were", "was")


def readable(key):
    """A saved question's key ("are you legally authorized to work in canada") as a sentence:
    "Are you legally authorized to work in canada?". The form's own words are kept when known."""
    words = str(key or "").strip()
    if not words:
        return words
    sentence = words[0].upper() + words[1:]
    return sentence + "?" if words.split()[0] in QUESTION_START else sentence

