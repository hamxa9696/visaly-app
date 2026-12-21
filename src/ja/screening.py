"""Screening questions: answer bank → profile rules → model → park.

Resolution order for every unanswered form field:
1. Sensitive questions (gender, ethnicity, disability, ...) never reach a model. They use the
   candidate's standing answer, else a "prefer not to say" option, else the field is parked.
2. The candidate's answer bank (questions answered before, keyed by normalised label).
3. Profile rules (identity, contact, location, work authorisation, notice, salary,
   total years of experience, languages, source, cover letter text, privacy notices).
4. One batched model call per application for what is left: small tier for short fields,
   standard tier when an open-ended textarea is included. Answers are validated in code.
5. Anything still unresolved and required parks the application.
"""

import json
import re
import sqlite3
import threading
from datetime import date
from pathlib import Path

from . import desktop, fieldkind, hosts, stage
from . import questions
from .db import transaction
from .portal import input_key

BANK_FILE = "answer_bank.json"
PREFER_NOT = re.compile(
    r"prefer not|decline|do not wish|don.t wish|rather not|not to (?:say|disclose|answer)|"
    r"je ne souhaite pas|keine angabe|zeg ik liever niet",
    re.IGNORECASE,
)
SENSITIVE = {
    "gender": r"\bgender\b|\bsex\b|genre|geschlecht|geslacht",
    "pronouns": r"pronoun",
    "ethnicity": r"ethnic|\brace\b|racial|origine|hispanic|latin[oax]",
    "disability": r"disab|handicap|behinderung|beperking",
    "veteran": r"veteran|armed forces|military service",
    "sexual_orientation": r"sexual orientation|\blgbt",
    "religion": r"religio|belief",
    "national_identity": r"national identity",
    "age": r"\bage\b|date of birth|birth date|geburtsdatum|date de naissance",
    "marital_status": r"marital|married|civil status",
    "caring": r"caring responsib|\bcarer\b|care for (a|an|any) ",
}
ASKING = r"^(?:what is |what s |please (?:enter |give |provide |type )?)?(?:your )?(?:legal |preferred )?"
RULES = [
    # a typed name or initials that sign a declaration: only with the candidate's leave
    ("declaration", r"\binitial(l)?ing\b|\b(your|with) initials\b|^initials$|e ?signature|electronic signature|"
                    r"type your (full )?(legal )?name (below|here|to)|\bsign(ing)? (below|here)\b"),
    ("first_name", ASKING + r"(first|given|fore) ?name$|" + ASKING + r"name$(?<=preferred name)|"
                   r"^pr[eé]nom$|^vorname$|^voornaam$"),
    (
        "last_name",
        ASKING + r"(last|family|sur) ?name$|^nom( de famille)?$|^nachname$|^achternaam$",
    ),
    ("full_name", ASKING + r"(full )?name$|^naam$"),
    ("website", ASKING + r"(personal )?(web ?site|portfolio|home ?page|blog)( url| link| address)?$"),
    ("email", r"e ?mail"),
    # the number itself, not its extension, kind or country code (Workday asks all four)
    # the country part of a phone number: a list of "+92" or "Pakistan (+92)" choices
    ("phone_country", r"\b(country|calling|dial(l?ing)?) (phone )?code\b|\bphone (country|prefix)\b|"
                      r"\bcountry phone code\b"),
    ("phone", r"^(?!.*\b(extension|ext|device|type|country|code)\b).*"
              r"(phone|mobile|t[eé]l[eé]phone|telefon|telefoon)"),
    ("linkedin", r"linkedin"),
    ("postcode", r"^(your |home )?(post ?code|postal ?code|zip( ?code)?|postleitzahl|code postal)\b"),
    ("location", r"^(current )?(city|location)|where are you (based|located)|^ville$|^wohnort$"),
    ("located_in", r"^(are|do) you (currently )?(located|based|live|living|reside|residing) in\b"),
    ("sponsorship", r"sponsor|spon\w*ship|visa"),
    (
        "work_authorisation",
        r"(authori[sz]ed|eligib|right|permit)\w* to work|work (authori[sz]ation|permit)",
    ),
    ("relocation", r"relocat"),
    ("nationality", r"^(what is )?(your )?(citizenship|nationality|country of citizenship)\b"),
    ("citizen", r"citi?zen|permanent residen"),
    ("clearance", r"security clearance|\bclearance\b"),
    (
        "previous",
        r"(ever|previously|before|in the past)\W.{0,60}(work|employ|interview)"
        r"|(worked|employed|interviewed)\W.{0,40}(before|previously|in the past)",
    ),
    ("office", r"in[- ]person|on[- ]?site|in (the|our|one of our) offices?|hybrid|days? (a|per) week"),
    ("acknowledge", r"ai policy|acknowledg|i have read|i confirm|i agree|i understand"),
    ("notice", r"notice period|k[uü]ndigungsfrist|opzegtermijn|pr[eé]avis"),
    ("start_date", r"start date|earliest start|when can you start|available to start|availability"),
    # what the candidate earns now: only they know it; never their expectation
    ("current_salary", r"\b(current|present|existing|last|previous|latest|most recent)\b.{0,25}"
                       r"\b(salary|compensation|pay|ctc|remuneration|base|package|earnings)\b|"
                       r"\b(salary|compensation|pay|ctc|package)\b.{0,20}\b(current(ly)?|now|today)\b|"
                       r"\bcurrently (earn|paid|making)\b|\bwhat do you (currently )?earn\b"),
    ("salary", r"salary|compensation|pay expectation|r[eé]mun[eé]ration|gehalt|salaris"),
    # criminal convictions: only from the candidate's own answer, never guessed
    ("convictions", r"\bconvict|criminal (record|offen[cs]e|history|background)|\bunspent\b"),
    (
        "total_years",
        r"^(how many )?(total )?years (of )?(professional |work |relevant )?experience",
    ),
    ("source", r"how did you (hear|find)|where did you (hear|find|see)|referr(al|ed) source"),
    # the letter box, also when it says it is optional or how long it may be: a letter that
    # was written is always given, never left empty
    ("cover_letter", r"^(your |a |add a |write a )?(cover(ing)? letter|motivation(al)?( letter)?|"
                     r"letter of motivation|lettre de motivation|motivatiebrief|sollicitatiebrief)"
                     r"( optional| \w+ optional)?( (max(imum)?|up to|limit)\b.*)?$|anschreiben|"
                     # a statement in support of the application (UK councils, the NHS):
                     # "SUPPORT INFORMATION (Please provide any other details you feel
                     # supports your application...)", "Supporting statement"
                     r"^support(ing)? (information|statement)\b(?!.*\bcontinu)|^personal statement\b|"
                     r"^(information|statement) in support of (your )?application|"
                     # a note to the employer (SmartRecruiters: "Message to the Hiring Team")
                     r"^(a )?(message|note) (to|for) (the )?(hiring (team|manager)|recruiter|employer)|"
                     r"^let (the company|us|them) know about your interest"),
    # "TRAINING Please let us know of any relevant Training/Development": confirmed courses
    ("training", r"^(?!.*\b(provider|date|dates|name|cost|hours)\b)(?:(relevant )?training\b|"
                 r".*training ?/ ?development|.*courses? (attended|completed))|"
                 r"^(relevant )?(courses|certifications?|certificates)$"),
    ("privacy", r"privacy|data protection|gdpr|personal data|terms|datenschutz|confidentialit"),
]


# A question that asks whether a person or a program is filling in the form. Visaly never
# answers it, either way: the candidate answers it themselves (it is about who is at the form).
AUTOMATION_QUESTION = re.compile(
    r"\bare you (an? )?(human|person|real person|bot|robot|ai)\b|\bhuman or (an? )?(bot|ai|machine|robot)\b|"
    r"\b(ai|ai agent|bot|automated|automation|chatbot)\b.{0,40}\b(fill|complet|submit|writ)\w*\b.{0,30}\b(application|form)\b",
    re.I)
AUTOMATION_ANSWER = re.compile(
    r"\bi am (an? )?(ai|bot|robot|automated|automation|language model|llm|ai agent|program)\b|"
    r"\bautomated (program|tool|agent|system|script|submission|applicant)\b|\bnot a (human|person)\b|"
    r"^\s*(yes,? )?i am (a )?(human( being)?|real person|person)\s*\.?\s*$", re.I)


def automation_check(label, options=None, value=None):
    """True for a question that checks whether a person or a program fills in the form, or an
    answer that speaks about that. Visaly leaves these to the candidate."""
    if AUTOMATION_QUESTION.search(str(label or "")):
        return True
    return any(AUTOMATION_ANSWER.search(str(o or "")) for o in [*(options or []), value])


# Questions about someone else (a referee, an emergency contact, a manager to contact): the
# candidate's own name, email, phone or address never goes there.
ANOTHER_PERSON_WHY = "about another person: only you can give their details"
CONTACT_WORDS = re.compile(
    r"\b(name|first name|last name|surname|full name|e ?mail|phone|mobile|telephone|tel|"
    r"address|street|city|town|post ?code|zip( code)?|linkedin)\b")
OTHER_IN_LABEL = re.compile(
    r"\breferee|\breference s?\b.{0,20}\b(name|e ?mail|phone|mobile|telephone|address|contact)|"
    r"\bemergency\b|\bnext of kin\b|\bguardian|\bspouse\b|\breferr(er|ing|ed you)\b|"
    r"\b(manager|supervisor)( s)?\b.{0,20}\b(name|e ?mail|phone|mobile|telephone|address|contact)")
OTHER_IN_SECTION = re.compile(
    r"\breferee|^references?\b|\b(professional|personal|character|employment|work) references?\b|"
    r"\breference (\d|one|two|three|details|contact|information)\b|\bemergency contact|"
    r"\bnext of kin\b|\b(manager|supervisor)( s)? (details|contact|information)\b|"
    r"\bcontact (details )?(of|for) (your )?(manager|supervisor|referee)")


def another_person(label, section=None):
    """True for a contact-details question about someone other than the candidate: by its own
    words ("Referee email") or the part of the form it sits in ("Email" under "References")."""
    key = input_key(label or "")
    if not CONTACT_WORDS.search(key):
        return False
    return bool(OTHER_IN_LABEL.search(key) or OTHER_IN_SECTION.search(input_key(section or "")))


# A yes/no question asked in the negative ("Are you NOT authorised", "Do you not require
# sponsorship", "Are you unable to"): the plain question's answer would say the opposite.
NEGATED = re.compile(
    r"\b(are|do|does|did|is|will|would|have|has|can|could|should)\s+you\s+not\b|"
    r"\b(aren t|don t|doesn t|didn t|won t|wouldn t|haven t|hasn t|can t|cannot|isn t)\b|"
    r"\bunable\b|\bineligible\b|"
    r"\bnot (able|authori[sz]ed|eligible|permitted|allowed|entitled|legally)\b")
UNSAY = [(r"\b(are|do|does|did|is|will|would|have|has|can|could|should)\s+you\s+not\b", r"\1 you"),
         (r"\baren t\b", "are"), (r"\bdon t\b", "do"), (r"\bdoesn t\b", "does"),
         (r"\bdidn t\b", "did"),
         (r"\bwon t\b", "will"), (r"\bwouldn t\b", "would"), (r"\bhaven t\b", "have"),
         (r"\bhasn t\b", "has"), (r"\bcan t\b|\bcannot\b", "can"), (r"\bisn t\b", "is"),
         (r"\bunable\b", "able"), (r"\bineligible\b", "eligible"), (r"\bnot (?=\w)", "")]
# two asks in one question: "... the UK and do you require sponsorship?"
COMPOUND = re.compile(
    r"\b(and|or|also)\s+(?=(do|does|are|is|will|would|have|has|can|could|did)\s+you\b)")
CLOSED = re.compile(r"^\W*(do|does|did|are|is|will|would|have|has|can|could|should)\b")
TWO_ASKS_WHY = "two questions in one: only you can answer both"
NEGATIVE_WHY = "asked in the negative (\"not\"): only you should answer it"


def _truth(value, options):
    """Whether a rule's answer says yes (True) or no (False); None when it says neither."""
    if value is None:
        return None
    if options:
        yes, no = yes_no(options, True), yes_no(options, False)
        if yes != no and value in (yes, no):
            return value == yes
        return None
    said = input_key(str(value))
    if re.match(r"(yes|true|checked)\b", said):
        return True
    if re.match(r"no\b", said):
        return False
    return None


def _yes_no_shaped(field):
    """A question answered yes or no: two such choices, or a closed question ("Are you...")."""
    options = field.get("options") or []
    if options:
        yes, no = yes_no(options, True), yes_no(options, False)
        return bool(yes and no and yes != no)
    return bool(CLOSED.search(input_key(field.get("label") or "")))


def guard(field, facts):
    """A negated or two-part yes/no question that a rule would answer: ("answer", value) with
    the rule's answer turned the right way round, or ("park", why). None when neither applies."""
    label = str(field.get("label") or "")
    key = input_key(label)
    if not _yes_no_shaped(field):
        return None
    options = field.get("options") or []
    two = COMPOUND.search(key)
    parts = [key[:two.start()], key[two.end():]] if two else \
        [part for part in label.split("?") if CLOSED.search(input_key(part))]
    if len(parts) >= 2:
        said = set()
        for part in parts:
            one = {**field, "label": input_key(part)}
            category = rule_category(one["label"])
            said.add(_truth_as_asked(one, category, facts) if category else None)
        if len(said) == 1 and None not in said:
            value = yes_no(options, said.pop()) if options else None
            return ("answer", value) if value else ("park", TWO_ASKS_WHY)
        return ("park", TWO_ASKS_WHY)
    if NEGATED.search(key):
        category = rule_category(key)
        truth = _truth_as_asked(field, category, facts) if category else None
        if truth is not None and options:
            return ("answer", yes_no(options, truth))
        return ("park", NEGATIVE_WHY)
    return None


def _truth_as_asked(field, category, facts):
    """The yes or no to the question as asked: a rule answers it asked plainly (its "not"
    taken out), and that answer is turned round."""
    key = input_key(field.get("label") or "")
    negated = bool(NEGATED.search(key))
    if negated:
        for pattern, plain in UNSAY:
            key = re.sub(pattern, plain, key)
        key = " ".join(key.split())
        category = rule_category(key) or category
    said = rule_answer(category, {**field, "label": key}, facts)
    truth = _truth(said, field.get("options") or [])
    return None if truth is None else (not truth if negated else truth)


def sensitive_category(key):
    for category, pattern in SENSITIVE.items():
        if re.search(pattern, key):
            return category
    return None


def misplaced(label, value, answers):
    """The phone number given for a question that is not the phone number (an extension, the
    kind of phone, a country code), or the salary the candidate is looking for given for what
    they earn now, or any answer about who fills in the form (a person or a program): written
    by an earlier, looser rule. Not used again."""
    if automation_check(label, value=value):
        return True
    if re.fullmatch(r"\+?\s*\d{1,4}", str(value).strip()) and \
            re.search(r"\bcountry\b|\bnationality\b|\bcitizenship\b", input_key(label)) and \
            not re.search(r"\b(code|dial|calling|prefix|phone)\b", input_key(label)):
        return True  # a dialling code ("+92") saved for the country: from a phone box's menu
    code = re.search(r"\+\s?(\d{1,4})\b", str(value))
    if code and re.search(r"\bcountry\b", input_key(label)):
        own = {m.group(1) for v in answers.values()
               for m in [re.match(r"\s*\+\s?(\d{1,4})[\s-]", str(v))] if m}
        if own and code.group(1) not in own:
            return True  # "Guyana +592" chosen for a candidate whose number starts +92
    if rule_category(input_key(label)) == "current_salary":
        return bool(re.search(r"\b(looking for|expect|open to discussing)", str(value), re.I))
    if rule_category(input_key(label)) == "phone":
        return False
    numbers = {re.sub(r"\D", "", str(v)) for k, v in answers.items()
               if rule_category(input_key(k)) == "phone"}
    digits = re.sub(r"\D", "", str(value))
    about_phone = re.search(r"phone|mobile", input_key(label))  # its extension, kind or code
    return len(digits) >= 7 and (digits in numbers or bool(about_phone))


def rule_category(key):
    for category, pattern in RULES:
        if re.search(pattern, key):
            return category
    return questions.category(key)  # the wider catalogue: essays, profile facts, standing answers


def pick_option(options, wanted):
    """Return the option matching `wanted` (exact, then contains), else None."""
    if not options:
        return wanted
    folded = {input_key(option): option for option in options if option.strip()}
    target = input_key(wanted)
    if target in folded:
        return folded[target]
    for key, option in folded.items():
        if not target:
            break
        if len(target) <= 4 or target.isdigit():  # "92" is not inside "guyana 592"
            if re.search(rf"(^| ){re.escape(target)}( |$)", key):
                return option
            continue
        if target in key or key in target:
            return option
    return None


def yes_no(options, value):
    word = "yes" if value else "no"
    if not options:
        return word.capitalize()
    for option in options:
        key = input_key(option)
        if key.startswith(word) or key in (
            {"oui", "ja", "si"} if value else {"non", "nein", "nee"}
        ):
            return option
    if not value:  # options that say it in words: "I do not have a licence"
        for option in options:
            key = input_key(option)
            if re.search(r"\b(do not|don t|dont|does not|i have no|i hold no|none)\b", key) \
                    and "yes" not in key.split():
                return option
    return None


def total_years(profile, today=None):
    today = today or date.today()
    months = set()
    for item in profile.get("evidence", {}).values():
        if item.get("type") != "role":
            continue
        start_year, start_month = map(int, item["start"].split("-"))
        end = item.get("end") or f"{today.year:04d}-{today.month:02d}"
        end_year, end_month = map(int, end.split("-"))
        index, last = start_year * 12 + start_month, end_year * 12 + end_month
        months.update(range(index, last + 1))
    return len(months) // 12


class Facts:
    """Everything rules may draw on, loaded once per application."""

    def __init__(self, folder: Path, profile: dict, job: dict, letter_text: str = ""):
        self.folder = folder
        self.profile = profile
        self.job = job
        self.letter_text = letter_text
        answers_path = folder / "onboarding" / "sources" / "onboarding-answers.json"
        self.onboarding = (
            json.loads(answers_path.read_text("utf-8")) if answers_path.is_file() else {}
        )
        extra = folder / "answers.json"
        self.standing = json.loads(extra.read_text("utf-8")) if extra.is_file() else {}
        self.settings = {}
        policy_file = folder / "policy.json"
        if policy_file.is_file():
            self.settings = json.loads(policy_file.read_text("utf-8"))

    def get(self, key, default=None):
        """Later answers (answers.json, edited in the dashboard) win over onboarding."""
        first, later = self.onboarding.get(key, default), self.standing.get(key)
        if isinstance(first, dict) and isinstance(later, dict):
            return {**first, **later}  # one country's answer does not erase the default
        return first if later is None else later

    def contact(self, pattern):
        for value in self.profile.get("contact", []):
            if re.search(pattern, value, re.IGNORECASE):
                return value
        return None


def fold_words(value):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(value).casefold()).split())


# words a form uses for a country's citizens, to tell whose citizenship a question is about
CITIZEN_WORDS = {
    "CA": ("canadian", "canada"), "GB": ("british", "uk", "united kingdom", "britain"),
    "US": ("american", "us", "u s", "usa", "united states"), "IE": ("irish", "ireland"),
    "NL": ("dutch", "netherlands"), "FR": ("french", "france"), "IT": ("italian", "italy"),
    "DE": ("german", "germany"), "AU": ("australian", "australia"),
    "SE": ("swedish", "sweden"), "NO": ("norwegian", "norway"), "DK": ("danish", "denmark"),
    "PT": ("portuguese", "portugal"), "LU": ("luxembourgish", "luxembourg"),
    "AE": ("emirati", "uae", "united arab emirates"), "SA": ("saudi", "saudi arabia"),
    "QA": ("qatari", "qatar"), "KW": ("kuwaiti", "kuwait"), "OM": ("omani", "oman"),
    "BH": ("bahraini", "bahrain"),
    "EU": ("eu", "eea", "european"),
}


def citizen_answer(field, facts, country):
    """"Are you a Canadian citizen or permanent resident?" and "This role requires Canadian
    citizenship": answered from the candidate's nationality, never guessed in their favour."""
    nationality = facts.get("nationality")
    if not nationality:
        return None
    label = f" {fold_words(field.get('label', ''))} "
    asked = [code for code, words in CITIZEN_WORDS.items()
             if any(f" {word} " in label for word in words)] or [country]
    mine = fold_words(nationality)
    holds = any(mine in CITIZEN_WORDS.get(code, ()) for code in asked)
    if not holds and "permanent residen" in label:
        needs = facts.get("needs_sponsorship", {})
        if isinstance(needs, dict):
            needs = needs.get(country, needs.get("default"))
        holds = needs is False
    options = field.get("options") or []
    if options:
        return yes_no(options, holds)
    if field.get("type") == "checkbox":
        return "yes" if holds else None
    return "Yes." if holds else f"No. I hold {nationality} citizenship."


COUNTRY_NAMES = {"GB": "the UK", "IE": "Ireland", "CA": "Canada", "NL": "the Netherlands",
                 "FR": "France", "IT": "Italy", "DE": "Germany", "CH": "Switzerland",
                 "US": "the United States", "AU": "Australia", "FI": "Finland",
                 "SE": "Sweden", "NO": "Norway", "DK": "Denmark", "LU": "Luxembourg",
                 "PT": "Portugal", "AE": "the United Arab Emirates", "SA": "Saudi Arabia",
                 "QA": "Qatar", "KW": "Kuwait", "OM": "Oman", "BH": "Bahrain"}
# "Do you have the right to work in the UK without sponsorship?": Yes means no visa is needed
HOLDS_RIGHT = re.compile(
    r"\b(authori[sz]ed|eligib\w*|entitled|right|permi\w+|able|allowed|legally)\b.{0,40}\bwork|"
    r"work (authori[sz]ation|permit|status|eligibility)|right to work|\bwithout\b.{0,40}sponsor|"
    r"\b(do|does) not (need|require)\b.{0,30}sponsor", re.IGNORECASE)
ASKS_NEED = re.compile(
    r"\b(require|need|requiring|needing)\b.{0,60}(sponsor|visa|permit)|sponsor\w*.{0,30}"
    r"(required|needed|necessary)", re.IGNORECASE)
OPTION_NEEDS = re.compile(
    r"require|need|sponsor(ship)? (is )?(required|needed)|no right|not (authori[sz]ed|eligible|"
    r"permitted)|do not (have|hold)|don't (have|hold)|will need|visa required|no permit", re.I)
OPTION_FREE = re.compile(
    r"citizen|permanent residen|settled|indefinite|no sponsor|not (need|require)|without "
    r"sponsor|unrestricted|already (have|hold)|i (have|hold) (the|a) (right|permit|visa)", re.I)
NUMBER_ONLY = re.compile(r"\b(numbers? only|digits only|numeric|no (symbols|commas|currency))\b",
                         re.IGNORECASE)
SYMBOLS = {"GBP": "£", "EUR": "€", "CAD": "CA$", "CHF": "CHF ", "USD": "$"}


def salary_sentence(amount, currency):
    """The candidate's floor as a range in a sentence, never a bare figure: the floor up to
    about 15% above it, rounded to whole thousands. Longest wording first, for short boxes."""
    low = int(-(-float(amount) // 1000) * 1000)  # up to the next thousand
    high = int(round(low * 1.15 / 1000) * 1000)
    sign = SYMBOLS.get(currency, f"{currency} ")
    span = f"{sign}{low:,} to {sign}{high:,} a year"
    return (f"I am looking for {span} gross, and I am open to discussing this in light of "
            "the full package.", f"I am looking for {span}.", span)


def permit_answer(field, needs, facts, country):
    """Work-permit and sponsorship questions, answered from whether the candidate needs
    sponsorship there. Read by what the question asks, not by one word in it: 'Do you have the
    right to work without sponsorship?' is No for someone who needs a visa; 'Will you need
    sponsorship?' is Yes. A written question gets a sentence, never a bare Yes or No."""
    label = str(field.get("label", ""))
    options = field.get("options") or []
    holds = bool(HOLDS_RIGHT.search(label))
    asks_need = bool(ASKS_NEED.search(label)) and not re.search(
        r"\bwithout\b.{0,40}(sponsor|visa)|not (need|require)", label, re.IGNORECASE)
    yes = needs if asks_need and not holds else (not needs if holds else needs)
    if asks_need and holds:  # "eligible to work ... or will you require sponsorship?"
        yes = None
    place = COUNTRY_NAMES.get(country, "this country")
    support = facts.get("sponsorship_support")
    if needs:
        sentence = (f"I do not currently hold a work permit or visa for {place}, so I will need "
                    "visa sponsorship to take up this role.")
        if support:
            sentence += " " + support
    else:
        sentence = f"I am authorised to work in {place} and do not need visa sponsorship."
    if options:
        plain = [o for o in options if input_key(o) in (
            "yes", "no", "oui", "non", "ja", "nein", "nee", "si")]
        if len(plain) >= 2 and yes is not None:
            return yes_no(options, yes)
        wanted, other = (OPTION_NEEDS, OPTION_FREE) if needs else (OPTION_FREE, OPTION_NEEDS)
        found = [o for o in options if wanted.search(o) and not (needs and re.search(
            r"(do|does|will) not (need|require)|no sponsor|without sponsor", o, re.I))]
        if len(found) == 1:
            return found[0]
        if not found:
            rest = [o for o in options if not other.search(o) and re.search(r"other|none", o, re.I)]
            return rest[0] if len(rest) == 1 else None
        return None  # several could be right: the candidate picks
    if field.get("type") in ("text", "textarea", None, ""):
        closed = re.match(r"\W*(do|does|did|are|is|will|would|have|has|can|could)\b", label, re.I)
        return f"{'Yes' if yes else 'No'}. {sentence}" if closed and yes is not None else sentence
    return None if yes is None else yes_no(options, yes)


def _own(facts, category):
    """The candidate's own saved answer to a question of this category, if any."""
    folder = getattr(facts, "folder", None)
    if not folder:
        return None
    for key, entry in load_bank(folder).items():
        if entry.get("source") == "candidate" and entry.get("value") and rule_category(key) == category:
            return entry["value"]
    return None


def convictions_answer(field, facts):
    """'No' only when the candidate said they have no convictions; never guessed."""
    own = _own(facts, "convictions")
    if not own or not re.match(r"\s*(no\b|none|i (do not|don t|dont) have|i have no|not)", input_key(own)):
        return None
    options = field.get("options") or []
    label = input_key(field.get("label") or "")
    if field.get("type") == "checkbox" or re.search(r"\b(i confirm|i declare)\b", label):
        return "yes" if re.search(r"\b(no|not|none|do not|don t|without)\b", label) else None
    if not options and re.search(r"details|please (give|provide|explain|describe)|if (yes|applicable|so)", label):
        return "Not applicable"
    return yes_no(options, False)


def rule_answer(category, field, facts):
    options = field.get("options") or []
    if category == "convictions":
        return convictions_answer(field, facts)
    name = facts.profile.get("name", "")
    country = facts.job.get("country", "").upper()
    if category == "declaration":
        if not facts.get("sign_declarations") or not name or options:
            return None  # their own signature: typed only when they allowed it in Profile
        label = input_key(field.get("label", ""))
        return "".join(part[0].upper() for part in name.split()) if "initial" in label else name
    if category == "website":
        site = facts.get("website") or next((v for v in facts.profile.get("contact", [])
                                              if re.search(r"https?://|www\.|\.\w{2,}/", v)
                                              and not re.search(r"linkedin|@", v, re.I)), None)
        return site or None
    if category == "first_name":
        if not name:
            return None
        # "First Initial": the first letter only, never the whole name
        initial = re.search(r"\binitials?\b", input_key(field.get("label", "")))
        return name.split()[0][0].upper() if initial else name.split()[0]
    if category == "last_name":
        return " ".join(name.split()[1:]) or None
    if category == "full_name":
        return name or None
    if category == "email":
        return facts.get("email") or facts.contact(r"@")
    if category == "phone":
        # "Phone (Home)", "Phone (Work)" beside "Phone (Mobile)": the candidate's one number goes
        # in the box that asks for it, the others stay empty unless the form requires them
        if re.search(r"\b(home|work|office|landline|business|evening|fax)\b",
                     input_key(field.get("label", ""))) and not field.get("required"):
            return None
        return facts.get("phone") or facts.contact(r"^\+?[\d ()-]{7,}$")
    if category == "phone_country":  # from the candidate's own number: "+92 303..." -> "+92"
        number = str(facts.get("phone") or facts.contact(r"^\+?[\d ()-]{7,}$") or "")
        code = re.match(r"\s*\+\s*(\d{1,3})", number)
        if not code:
            return None
        if not options:
            return "+" + code.group(1)
        for digits in (code.group(1)[:n] for n in (3, 2, 1)):
            hit = [o for o in options if re.search(rf"\+\s*{digits}(?!\d)|\(0*{digits}\)|^0*{digits}$", o)]
            if len(hit) == 1 or (hit and len({re.sub(r"\W", "", h) for h in hit}) == 1):
                return hit[0]
            if hit:  # several countries share the code (+1): the one the candidate lives in
                place = str(facts.get("city") or facts.get("country") or "").casefold()
                return next((h for h in hit if any(w and w in h.casefold() for w in
                                                   re.split(r"[ ,]+", place) if len(w) > 3)), None)
        return None
    if category == "postcode":
        return " ".join(str(facts.get("postcode") or "").split()) or None
    if category == "linkedin":
        value = facts.get("linkedin") or facts.contact(r"linkedin")
        return f"https://{value}" if value and not value.startswith("http") else value
    if category == "location":
        return pick_option(options, facts.profile.get("city") or facts.get("city", ""))
    if category == "nationality":
        value = facts.get("nationality")
        return (pick_option(options, value) if options else value) if value else None
    if category == "located_in":
        # "Are you located in Ottawa and able to work on site?": answered from the city on the
        # CV. Someone elsewhere who will relocate says so when the form allows text.
        city = str(facts.profile.get("city") or facts.get("city") or "")
        label = str(field.get("label", ""))
        here = bool(city) and fold_words(city.split(",")[0]) in fold_words(label)
        if here:
            return yes_no(options, True) if options else f"Yes, I am based in {city}."
        if not city:
            return None
        if options:
            moving = [o for o in options if re.search(r"relocat|willing to move", o, re.I)]
            return moving[0] if len(moving) == 1 and facts.get("willing_to_relocate") else yes_no(options, False)
        if facts.get("willing_to_relocate"):
            return f"Not yet: I am based in {city} and willing to relocate for this role."
        return f"No, I am based in {city}."
    if category in ("sponsorship", "work_authorisation") and re.search(
            r"(country|where) (that )?you (currently )?(reside|live|are based)|your (current )?"
            r"country of residence|where you (currently )?live", str(field.get("label", "")).casefold()):
        # about the candidate's own country, not the job's: a citizen there needs no visa
        return yes_no(options, category == "work_authorisation")
    if category in ("sponsorship", "work_authorisation"):
        needs = facts.get("needs_sponsorship", {})
        if isinstance(needs, dict):
            needs = needs.get(country, needs.get("default"))
        if needs is None:
            return None
        return permit_answer(field, bool(needs), facts, country)
    if category == "relocation":
        # applying abroad is itself the wish to relocate: Yes unless the candidate said No
        willing = facts.get("willing_to_relocate")
        return yes_no(options, True if willing is None else bool(willing))
    if category in ("office", "previous"):
        value = facts.get({"office": "office_ok", "previous": "worked_before"}[category])
        if value is None and category == "office":
            value = True  # the job's own working pattern, accepted by applying
        return None if value is None else yes_no(options, bool(value))
    if category == "citizen":
        return citizen_answer(field, facts, country)
    if category == "clearance":
        # a clearance is something its holder knows about and lists; none on file means none
        value = facts.get("security_clearance") or "None"
        none = input_key(str(value)) in ("none", "no", "n a", "na")
        return yes_no(options, not none) if options else str(value)
    if category == "acknowledge":
        if not (facts.settings.get("accept_privacy_notices") or facts.get("accept_privacy_notices")):
            return None
        if field.get("type") == "checkbox":
            return "yes"
        agree = [o for o in options if re.search(r"\b(yes|agree|acknowledge|read|confirm|understand)", o, re.I)]
        return agree[0] if len(agree) == 1 else (yes_no(options, True) if options else None)
    if category == "notice":
        said = facts.get("notice_period")
        if not said:
            return None
        if not options:
            # "Notice period (in weeks)": a number in the unit the question names
            unit = re.search(r"\b(?:in )?(weeks?|days?|months?)\b", input_key(field.get("label", "")))
            amount = re.search(r"(\d+(?:\.\d+)?)\s*(day|week|month)", str(said), re.I)
            if unit and re.match(r"\s*(immediate|none|now|no notice)", str(said), re.I):
                return "0"
            if unit and amount:
                days = float(amount.group(1)) * {"day": 1, "week": 7, "month": 30}[amount.group(2).lower()]
                per = {"day": 1, "week": 7, "month": 30}[unit.group(1).rstrip("s")]
                return str(max(1, round(days / per))) if days else "0"
        return pick_option(options, said)
    if category == "start_date":
        return facts.get("earliest_start")
    if category == "current_salary":
        current = facts.get("current_salary")
        return str(current) if current not in (None, "", {}) and not isinstance(current, dict) else None
    if category == "salary":
        floor = facts.get("salary_floor") or {}
        currency = {"GB": "GBP", "IE": "EUR", "CA": "CAD", "CH": "CHF", "US": "USD"}.get(country, "EUR")
        amount = floor.get(currency) if isinstance(floor, dict) else None
        if amount is None or field.get("type") in ("select", "combobox", "radio"):
            return None
        if field.get("type") == "number" or NUMBER_ONLY.search(str(field.get("label", ""))):
            return str(amount)
        for text in salary_sentence(amount, currency):
            if len(text) <= (field.get("maxlength") or 10_000):
                return text
        return str(amount)
    if category == "total_years":
        years = total_years(facts.profile)
        return pick_option(options, str(years)) if options else str(years)
    if category == "source":
        if not options:
            return "Company careers page"
        # the job was found on the employer's own careers board
        for pattern in (r"company|careers?|website|job ?board|job ?site", r"^other\b|other$"):
            found = [o for o in options if re.search(pattern, o, re.I)
                     and not re.search(r"referr|employee|recruiter|event|meetup|agency", o, re.I)]
            if found:
                return found[0]
        return None
    if category == "cover_letter":
        return facts.letter_text or None
    if category == "training":
        # only courses and certificates on the confirmed profile, never invented ones
        done = [str(item.get("display") or item.get("title") or item.get("name") or item.get("bullet")
                    or item.get("description") or "").strip()
                for item in (facts.profile.get("evidence") or {}).values()
                if item.get("type") == "certification"]
        done = [d for d in dict.fromkeys(done) if d]
        if not done or options:
            return None
        return ("; ".join(done) if field.get("type") != "textarea"
                else "\n".join(f"- {d}" for d in done))
    if category == "privacy":
        if field.get("type") == "checkbox" and facts.settings.get("accept_privacy_notices"):
            return "yes"
        return None
    return questions.answer(category, field, facts)


# The same gender in a form's other words: "Male" on one form, "Man", "A man", "Cisgender man"
# or "I identify as a man" on another. Words in other languages forms use, too.
GENDER_WORDS = {
    "man": {"man", "male", "men", "m", "homme", "masculin", "mann", "mannlich", "maennlich",
            "hombre", "masculino", "uomo", "maschio"},
    "woman": {"woman", "female", "women", "f", "femme", "feminin", "frau", "weiblich", "vrouw",
              "mujer", "femenino", "donna", "femmina"},
}
# words that make an option a different answer from a plain "man" or "woman"
GENDER_OTHER = {"trans", "transgender", "non", "nonbinary", "binary", "intersex", "genderqueer",
                "fluid", "agender", "two", "spirit", "other", "self", "describe"}


def gender_group(value):
    words = set(input_key(value).split())
    groups = [g for g, names in GENDER_WORDS.items() if words & names]
    return groups[0] if len(groups) == 1 else None


def gender_option(options, standing):
    """The option that says the candidate's gender, whatever words the form uses; the plainest
    one when several do ("Man" before "Man (including trans man)")."""
    group = gender_group(standing)
    if not group:
        return None
    own = set(input_key(standing).split())
    fits = []
    for option in options:
        if PREFER_NOT.search(option):
            continue
        words = set(input_key(option).split())
        if gender_group(option) != group:
            continue
        if words & GENDER_OTHER - own and not own & GENDER_OTHER:
            continue  # "Transgender man" is not the answer for a candidate who said "Man"
        fits.append((len(words), option))
    return min(fits)[1] if fits else None


def speaks_gender(options):
    """The choices are genders (not Yes/No about something else): an answer the candidate gave
    must be found among them, never swapped for "prefer not to say"."""
    return any(gender_group(o) for o in options if not PREFER_NOT.search(o))


def sensitive_answer(category, field, facts, bank=None):
    options = field.get("options") or []
    standing = (facts.get("sensitive_answers") or {}).get(category)
    if category == "national_identity" and not standing and facts.get("nationality"):
        # "What is your national identity?" (Scottish, English, British, Other...): the
        # candidate's own nationality, or "Other" when the list does not name it
        nationality = str(facts.get("nationality"))
        own = pick_option(options, nationality) if options else nationality
        if own:
            return own
        other = [o for o in options if re.match(r"\s*(any )?other\b", o, re.I)]
        if other:
            return other[0]
    if standing:
        chosen = None
        if category == "gender" and options:
            chosen = gender_option(options, standing)
        chosen = chosen or pick_option(options, standing)
        if chosen and category == "gender" and options and gender_group(standing) \
                and gender_group(chosen) not in (None, gender_group(standing)):
            chosen = None  # never "Female" for "Male" because one word sits inside the other
        if chosen:
            return chosen
    own = own_bank_answer(bank, field, options)
    if own:
        return own  # the candidate answered this very question before, in their own words
    if standing and not PREFER_NOT.search(str(standing)) and category == "gender" \
            and speaks_gender(options):
        return None  # the candidate said who they are: ask them, never "prefer not to say"
    for option in options:
        if PREFER_NOT.search(option):
            return option
    return None


def own_bank_answer(bank, field, options):
    """An answer the candidate (not the AI) saved for this exact question."""
    entry = (bank or {}).get(input_key(field.get("label") or ""))
    if not entry or not entry.get("value") or str(entry.get("source", "")).startswith("model"):
        return None
    return pick_option(options, entry["value"]) if options else entry["value"]


# Words that do not change what a question asks ("Are you fluent in Dutch?" and "Do you speak
# Dutch fluently?"); every other word must be the same for a saved answer to be reused.
FILLER = {"a", "an", "the", "do", "does", "you", "your", "are", "is", "be", "in", "at", "of",
          "to", "for", "please", "currently", "speak", "spoken", "language", "can", "would",
          "will", "have", "has", "with", "and", "or", "this", "role", "position", "job", "we",
          "us", "any", "there", "i", "me", "my", "if", "so", "indicate", "state", "tell",
          "select", "choose", "provide", "enter", "level", "what", "which"}


def _stem(word):
    for end in ("ly", "ing", "ed", "es", "s"):
        if len(word) > len(end) + 3 and word.endswith(end):
            return word[: -len(end)]
    return word


def meaning(key):
    """The words of a question that carry its meaning, lightly stemmed."""
    return frozenset(_stem(word) for word in key.split() if word not in FILLER)


def same_meaning(bank, key, options=None):
    """A saved answer to the same question asked in other words, or None. Only when the
    meaningful words are the same (so Dutch never answers German, and "not" is kept), and
    the saved answer is one of this form's choices."""
    return same_meaning_entry(bank, key, options)[0]


def same_meaning_entry(bank, key, options=None):
    """same_meaning's answer and the bank entry it came from: (None, {}) when there is none."""
    wanted = meaning(key)
    if len(wanted) < 2:
        return None, {}
    for saved, entry in bank.items():
        if saved != key and meaning(saved) == wanted and entry.get("value"):
            value = pick_option(options, entry["value"]) if options else entry["value"]
            if value:
                return value, entry
    return None, {}


# one save of the answer bank at a time: a form's answers and the candidate's own are saved
# from different threads, and each save reads, changes and writes the whole file
BANK_LOCK = threading.RLock()


def load_bank(folder):
    with BANK_LOCK:
        return _load_bank(folder)


def _load_bank(folder):
    path = folder / BANK_FILE
    text = path.read_text("utf-8") if path.is_file() else "{}"
    try:
        bank = json.loads(text)
    except json.JSONDecodeError as error:
        # a file an earlier save left a few characters behind (Extra data): the answers in it
        # are whole and come first; read them and write the file clean. Anything else wrong
        # with it is said, never passed over.
        if not error.msg.startswith("Extra data"):
            raise
        bank, _ = json.JSONDecoder().raw_decode(text)
        save_bank(folder, bank)
    wrong = [key for key, entry in bank.items()
             if automation_check(key, entry.get("options"), entry.get("value"))
             or misplaced(key, entry.get("value") or "", {})]
    if wrong:  # an answer about who fills in the form is never kept or used again
        for key in wrong:
            bank.pop(key)
        save_bank(folder, bank)
    return bank


KINDS = {"text": "text", "textarea": "long text", "email": "text", "tel": "text", "url": "text",
         "number": "number", "date": "date", "select": "dropdown", "listbox": "dropdown",
         "combobox": "dropdown", "radio": "choice", "checkbox": "tick box", "ticks": "tick boxes"}


def shape(kind=None, options=None, label=None):
    """How a question is asked, kept beside its answer: the kind (dropdown, choice, tick
    boxes, text) and the choices the form offered, and the question's own words."""
    out = {}
    if kind:
        out["kind"] = KINDS.get(str(kind), str(kind))[:30]
    choices = [" ".join(str(o).split())[:200] for o in (options or []) if str(o).strip()][:40]
    if choices:
        out["options"] = choices
    if label:
        out["asked"] = " ".join(str(label).split())[:300]
    return out


def remember(folder, label, value, kind=None, options=None):
    """Save the candidate's own answer to a form question; it is reused on every portal.
    The question's kind and choices are kept with it when known."""
    key = input_key(label)
    value = " ".join(str(value).split())
    if automation_check(label, options, value) or misplaced(label, value, {}):
        return {"question": key, "saved": False}
    if not key or not value or len(value) > 1500:
        raise ValueError("Give the question as shown on the form and a non-empty answer.")
    with BANK_LOCK:
        bank = load_bank(folder)
        earlier = bank.get(key) or {}
        bank[key] = {"value": value, "source": "candidate",
                     **{k: earlier[k] for k in ("kind", "options", "asked") if k in earlier},
                     **shape(kind, options, label)}
        save_bank(folder, bank)
    return {"question": key, "saved": True}


def add_to_bank(folder, entries):
    """Add answers to the bank as it is now: never the whole copy read before a slow AI
    reply, which would undo what was saved meanwhile."""
    if not entries:
        return
    with BANK_LOCK:
        bank = load_bank(folder)
        bank.update(entries)
        save_bank(folder, bank)


def save_bank(folder, bank):
    with BANK_LOCK:
        desktop.write_private(folder / BANK_FILE,
                              json.dumps(bank, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def candidate_brief(facts, limit=30, letter=True):
    """Evidence for the model: positioning summary, achievements and projects with IDs, roles,
    tools, certifications, education, and the cover letter already written for this job (only
    for open-ended questions: short ones do not need its 2,500 characters)."""
    evidence = facts.profile.get("evidence", {})

    def text(item):
        return item.get("bullet") or item.get("description") or item.get("name") or ""

    bullets = [
        {"id": key, "text": text(item)}
        for key, item in evidence.items()
        if item.get("type") in ("achievement", "project", "promotion") and text(item)
    ][:limit]
    roles = [
        f"{item['title']}, {item['company']} ({item['start']}–{item.get('end') or 'present'})"
        for item in evidence.values()
        if item.get("type") == "role"
    ]
    named = lambda kind: [text(item) for item in evidence.values()  # noqa: E731
                          if item.get("type") == kind and text(item)][:20]
    positioning = (facts.profile.get("positionings") or [{}])[0]
    summary = (positioning.get("summaries") or [{}])[0].get("text", "")
    return {
        "personal": personal(facts),
        "summary": summary,
        "roles": roles,
        "evidence": bullets,
        "tools": named("tool"),
        "certifications": named("certification"),
        "education": named("education"),
        "languages": facts.profile.get("languages", {}),
        "total_years": total_years(facts.profile),
        **({"cover_letter": (facts.letter_text or "")[:2500]} if letter else {}),
    }


def personal(facts):
    """Who the candidate is, for the questions forms ask about them (name, contact, where they
    live): from their confirmed profile and own answers. Their signature only with their leave."""
    name = " ".join(str(facts.profile.get("name") or "").split())
    contact = [str(v) for v in facts.profile.get("contact", [])]

    def pick(pattern):
        return next((v for v in contact if re.search(pattern, v, re.I)), None)
    out = {
        "full_name": name, "first_name": name.split()[0] if name else None,
        "last_name": " ".join(name.split()[1:]) or None,
        "email": facts.get("email") or pick(r"@"), "phone": facts.get("phone") or pick(r"^\+?[\d ()-]{7,}$"),
        "city": facts.get("city") or facts.get("address"),
        "linkedin": facts.get("linkedin") or pick(r"linkedin"),
        "website": facts.get("website") or pick(r"https?://(?!.*linkedin)|www\."),
        "nationality": facts.get("nationality"),
        "may_sign_declarations": bool(facts.get("sign_declarations")),
    }
    return {k: v for k, v in out.items() if v not in (None, "")}


def brief_mark(facts):
    """A short fingerprint of what the model is told about the candidate: a question it could not
    answer is asked again once this changes (new details, a new setting), never otherwise."""
    import hashlib  # noqa: PLC0415

    try:
        text = json.dumps(candidate_brief(facts, letter=False), sort_keys=True, default=str)
    except Exception:  # noqa: BLE001 - a partial profile: no fingerprint, nothing asked again
        return None
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def validator(questions, facts):
    allowed_ids = set(facts.profile.get("evidence", {}))
    numbers = set(re.findall(r"\d+(?:[.,]\d+)?", json.dumps(candidate_brief(facts))))
    numbers |= set(re.findall(r"\d+(?:[.,]\d+)?", json.dumps(facts.job)))

    def validate(result):
        answers = result.get("answers")
        if not isinstance(answers, list):
            raise TypeError('Return {"answers": [...]}.')
        by_key = {item.get("key"): item for item in answers if isinstance(item, dict)}
        if set(by_key) != {question["key"] for question in questions}:
            raise ValueError("Return exactly one answer per question key.")
        checked = {}
        for question in questions:
            item = by_key[question["key"]]
            value = item.get("value")
            if value in (None, "", "UNKNOWN"):
                checked[question["key"]] = None
                continue
            if not isinstance(value, str):
                raise TypeError(f"{question['key']}: value must be a string.")
            value = " ".join(value.split()) if question["type"] != "textarea" else value.strip()
            if question.get("options"):
                chosen = pick_option(question["options"], value)
                if chosen is None:
                    raise ValueError(
                        f"{question['key']}: choose one of the listed options exactly."
                    )
                value = chosen
            if len(value) > question["max_chars"]:
                raise ValueError(
                    f"{question['key']}: keep it under {question['max_chars']} characters."
                )
            if set(item.get("evidence_ids") or []) - allowed_ids:
                raise ValueError(f"{question['key']}: cite only evidence IDs from the payload.")
            unsupported = set(re.findall(r"\d+(?:[.,]\d+)?", value)) - numbers
            if unsupported and not question.get("options"):
                raise ValueError(
                    f"{question['key']}: numbers {sorted(unsupported)} are not in the evidence."
                )
            if re.search(r"https?://|www\.|@", value):
                raise ValueError(f"{question['key']}: no links or email addresses.")
            checked[question["key"]] = {
                "value": value,
                "confidence": item.get("confidence", "low"),
            }
        return checked

    return validate


SANCTIONED = {
    "cuba": "CU", "iran": "IR", "north korea": "KP", "syria": "SY", "russia": "RU",
    "belarus": "BY", "crimea": "UA-43", "donetsk": "UA-14", "luhansk": "UA-09",
}
COUNTRY_CODES = {"pakistan": "PK", "pakistani": "PK", "united states": "US", "u s": "US",
                 "american": "US", "india": "IN", "indian": "IN", "canada": "CA",
                 "canadian": "CA", "united kingdom": "GB", "british": "GB"}


def _code(value):
    value = fold_words(value)
    return COUNTRY_CODES.get(value) or (value.upper() if len(value) == 2 else value)


def export_tick(label, facts):
    """Export-control checkboxes ("Citizen or permanent resident of Cuba, Iran…", "U.S.
    citizen", "Granted citizenship in a country other than…") answered from the candidate's
    nationality and home country. True: tick, False: leave, None: not this kind of box."""
    text = fold_words(label)
    nationality = _code(facts.get("nationality") or "")
    home = _code(str(facts.get("city") or facts.profile.get("city") or "").split(",")[-1]) or nationality
    if not nationality:
        return None
    listed = {code for name, code in SANCTIONED.items() if name in text}
    if re.search(r"(citizen|national|permanent resident|resident) of", text) and listed:
        if "ordinarily a resident" in text:
            return home in listed
        return nationality in listed
    if re.search(r"\bu s (citizen|non citizen national|permanent resident)|in the u s\b", text):
        return nationality == "US"
    if "granted citizenship in a country other than" in text:
        return nationality not in listed
    if "granted permanent residency in a country other than" in text:
        return False  # a citizen of their own country holds no other permanent residency
    if re.fullmatch(r"none of (the above|these( apply( to me)?)?)", text):
        return "NONE"
    if text.startswith("not applicable") and "none of the above" in text:
        return "NA"  # follow-up box: ticked when "None of the above" was chosen before
    return None


def note_sponsorship_question(field, facts):
    """Keep the fact that this employer's form asks about sponsorship (evidence that it
    considers applicants who need it). Never stops an application."""
    try:
        from . import sponsors  # noqa: PLC0415
        from .db import data_root  # noqa: PLC0415

        if not Path(facts.folder).resolve().is_relative_to(data_root().resolve()):
            return  # a folder outside the data root (a test, a dry run) leaves no evidence
        sponsors.note_form(facts.job.get("company"), facts.job.get("country"),
                           str(field.get("label", "")), facts.job.get("apply_url"))
    except (sqlite3.Error, OSError, AttributeError, TypeError, ValueError):
        pass


def resolve(fields, facts, *, host=None, invoker=hosts.invoke, log=None, earlier=None,
            unknown=None, best=False):
    """Return ({label: value}, report). The report lists the source of each answer and parks."""
    bank = load_bank(facts.folder)
    learned = {}  # answers the AI gives now, added to the bank as it is then
    answers, report, questions = {}, {"bank": 0, "rules": 0, "model": 0, "parked": [],
                                      "brief": brief_mark(facts)}, []
    seen = set()
    sources = {}  # label -> "bank" (the candidate's own), "rules", "model" (the AI) or "earlier"
    # checkbox groups of export-control statements: tick what is true, "None" only if nothing is
    groups, done_groups = {}, set()
    for field in fields:
        if field["type"] == "checkbox":
            verdict = export_tick(field["label"], facts)
            if verdict is not None:
                groups.setdefault(field.get("group") or "", []).append((field, verdict))
    chose_none = False
    for field in fields:
        if field["type"] == "radio" and field.get("options"):
            verdicts = [(option, export_tick(option, facts)) for option in field["options"]]
            if not any(v is not None for _, v in verdicts):
                continue
            na = [o for o, v in verdicts if v == "NA"]
            ticked = [o for o, v in verdicts if v is True]
            none = [o for o, v in verdicts if v == "NONE"]
            chosen = na[0] if chose_none and na else ticked[0] if ticked else none[0] if none else None
            chose_none = chose_none or (chosen is not None and chosen in none)
            if chosen:
                answers[field["label"]] = chosen
                report["rules"] += 1
                seen.add(input_key(field["label"]))
    for members in groups.values():
        not_applicable = [f for f, v in members if v == "NA"][:1]
        if chose_none and not_applicable:  # a follow-up to "None of the above": not applicable
            ticked = not_applicable
        else:
            ticked = [f for f, v in members if v is True]
            if not ticked:
                ticked = [f for f, v in members if v == "NONE"][:1]
                chose_none = chose_none or bool(ticked)
        for field in ticked:
            answers[field["label"]] = "yes"
            report["rules"] += 1
        for field, _ in members:
            seen.add(input_key(field["label"]))
        done_groups |= {f.get("group") for f, _ in members}
    for field in fields:
        if field["type"] == "file":
            continue
        key = input_key(field["label"])
        if key and another_person(field["label"], field.get("section")):
            # a referee's or emergency contact's details: never the candidate's own, never the AI's
            if ("other", key, field.get("section")) not in seen:
                seen.add(("other", key, field.get("section")))
                report["parked"].append({"label": field["label"], "reason": "NEEDS_ANOTHER_PERSON",
                                         "why": ANOTHER_PERSON_WHY})
            continue
        if key and key not in seen and automation_check(field["label"], field.get("options")):
            seen.add(key)  # who is at the form: only the candidate answers this
            report["parked"].append({"label": field["label"], "reason": "AUTOMATION_QUESTION"})
            continue
        if not key or key in seen:
            continue
        seen.add(key)
        if "sponsor" in key:
            note_sponsorship_question(field, facts)
        sensitive = sensitive_category(key)
        if sensitive:
            value = sensitive_answer(sensitive, field, facts, bank)
            if value:
                answers[field["label"]] = value
                report["rules"] += 1
            elif field.get("required"):
                report["parked"].append({"label": field["label"], "reason": "SENSITIVE_QUESTION"})
            continue
        tried = input_key(field.get("tried") or "")
        saved, entry = None, {}
        if key in bank and bank[key].get("value"):
            saved, entry = pick_option(field.get("options"), bank[key]["value"]), bank[key]
        if not saved:
            saved, entry = same_meaning_entry(bank, key, field.get("options"))
        refused = bool(field.get("error"))  # the form showed an error for its answer: the AI corrects it
        if saved and not refused and (not tried or input_key(saved) != tried):
            answers[field["label"]] = saved
            report["bank"] += 1
            # an answer the AI wrote earlier and kept in the bank is still the AI's
            by_ai = str(entry.get("source", "")).startswith("model")
            sources[field["label"]] = "model" if by_ai else "bank"
            continue
        category = None if refused else rule_category(key)
        if not category and not refused and fieldkind.weak(field, key):
            category = fieldkind.kind(field)  # what the page coded the box as (autocomplete)
        if category:
            verdict = guard(field, facts)  # asked in the negative, or two questions in one
            if verdict and verdict[0] == "answer" and (not tried or input_key(verdict[1]) != tried):
                answers[field["label"]] = verdict[1]
                report["rules"] += 1
                continue
            if verdict:
                if field.get("required"):
                    why = verdict[1] if verdict[0] == "park" else NEGATIVE_WHY
                    report["parked"].append({"label": field["label"], "reason": "NEEDS_YOUR_ANSWER",
                                             "why": why})
                continue
            value = rule_answer(category, field, facts)
            if value and (not tried or input_key(value) != tried):
                answers[field["label"]] = value
                report["rules"] += 1
                continue
            if category in ("address", "postcode"):
                # the street and postcode are the candidate's own: never guessed, never the city
                if field.get("required"):
                    report["parked"].append({"label": field["label"], "reason": "NEEDS_YOUR_ANSWER",
                                             "why": "add your street address and postcode in Settings, "
                                                    "Form answers: Visaly fills them from there"})
                continue
            if category in ("privacy", "salary", "current_salary", "sponsorship", "work_authorisation",
                            "convictions"):
                if field.get("required"):
                    report["parked"].append(
                        {"label": field["label"], "reason": f"NEEDS_{category.upper()}"}
                    )
                continue
        if field["type"] not in ("text", "textarea", "select", "combobox", "radio", "number"):
            if field.get("required"):
                report["parked"].append({"label": field["label"], "reason": "UNSUPPORTED_FIELD"})
            continue
        questions.append(
            {
                "key": key,
                "label": field["label"],
                "type": field["type"],
                "options": field.get("options") or [],
                "required": bool(field.get("required")),
                "max_chars": min(int(field.get("max_chars") or 0) or 10**6, limit_in(field.get("error")),
                                 max(1500 if field["type"] == "textarea" else 200,
                                     # an answer the form refused is corrected, not shortened
                                     len(str(field.get("tried") or "")) if field.get("error") else 0)),
                # what the form says around the question, an answer it could not take, and
                # the error it showed for that answer
                **{name: " ".join(str(field[name]).split())[:300]
                   for name in ("hint", "section", "error") if field.get(name)},
                **({"tried": str(field["tried"])[:8000]} if field.get("tried") else {}),
            }
        )
    if questions and earlier:  # written for this application before: no new model call
        kept, known = [], {input_key(label): value for label, value in earlier.items()}
        for question in questions:
            value = earlier.get(question["label"]) or known.get(question["key"])
            if value and question.get("tried") and input_key(value) == input_key(question["tried"]):
                value = None  # the form could not take it: asked again with its real choices
            if question.get("error"):
                value = None  # the form showed an error for it: the AI corrects it
            if value and misplaced(question["label"], value, {**earlier, "phone": facts.get("phone") or ""}):
                value = None
            value = value and pick_option(question.get("options"), value)
            if value:
                answers[question["label"]] = value
                report["bank"] += 1
                sources[question["label"]] = "earlier"
            else:
                kept.append(question)
        questions = kept
    if questions and unknown:  # the model could not answer these last time: not asked again
        asked = {input_key(label) for label in unknown}
        for question in [q for q in questions if q["key"] in asked]:
            if question["required"]:
                report["parked"].append({"label": question["label"], "reason": "UNANSWERED"})
        questions = [q for q in questions if q["key"] not in asked]
    if host and questions and not best and not any(q["required"] or q.get("error") for q in questions):
        questions = []  # only optional questions are left: not worth a model call
        # (an answer the form refused is always corrected: it is in the form already)
    if questions and host:
        open_ended = any(question["type"] == "textarea" for question in questions)
        kind = "answer_question_long" if open_ended else "answer_question"
        payload = {
            "job": {
                "title": facts.job.get("title"),
                "company": facts.job.get("company"),
                "requirements": facts.job.get("requirements", [])[:8],
            },
            "candidate": candidate_brief(facts, letter=open_ended),
            "questions": questions,
            # the candidate asked the AI to fill what is left: its most reasonable answers
            **({"best_guess": True} if best else {}),
        }
        try:
            stage.say(f"Asking the AI to answer {len(questions)} "
                      f"question{'s' if len(questions) != 1 else ''}")
            result, tier = hosts.ask(
                kind,
                payload,
                validator(questions, facts),
                host=host,
                ref=facts.job.get("title"),
                log=log,
                invoker=invoker,
            )
        except hosts.TaskFailed:
            result, tier = {}, None
            report["ai_failed"] = True  # said on the open form at once, with what to do
        for question in questions:
            item = result.get(question["key"])
            if item and automation_check(question["label"], question.get("options"), item.get("value")):
                item = None
            if item:
                answers[question["label"]] = item["value"]
                report["model"] += 1
                sources[question["label"]] = "model"
                if item["confidence"] == "high" and question["type"] != "textarea":
                    learned[question["key"]] = {"value": item["value"], "source": f"model:{tier}",
                                             **shape(question.get("type"), question.get("options"),
                                                     question.get("label"))}
            else:
                report.setdefault("unknown", []).append(question["label"])
                if question["required"]:
                    report["parked"].append({"label": question["label"], "reason": "UNANSWERED"})
        add_to_bank(facts.folder, learned)
    else:
        report["parked"] += [
            {"label": question["label"], "reason": "UNANSWERED"}
            for question in questions
            if question["required"]
        ]
    report["sources"] = {label: sources.get(label, "rules") for label in answers}
    return answers, report


def cv_summary(folder, app_id):
    """The profile summary of the CV written for this job (for "tell us about yourself")."""
    path = folder / "applications" / app_id / "doc-model.json"
    try:
        blocks = json.loads(path.read_text("utf-8"))["cv"]["blocks"]
    except (OSError, ValueError, KeyError):
        return ""
    for index, block in enumerate(blocks[:-1]):
        if block["type"] == "heading" and "summary" in block["text"].casefold():
            return blocks[index + 1]["text"] if blocks[index + 1]["type"] == "paragraph" else ""
    return ""


def letter_text(folder, app_id):
    path = folder / "applications" / app_id / "doc-model.json"
    if not path.is_file():
        return ""
    blocks = json.loads(path.read_text("utf-8"))["letter"]["blocks"]
    start = next((i for i, b in enumerate(blocks) if b["type"] == "title_line"), -1) + 1
    return "\n\n".join(
        b["text"] for b in blocks[start:] if b["type"] in ("paragraph", "signoff", "signature")
    )


LIMIT = re.compile(r"(?:longer than|more than|exceed|maximum(?: of)?|max\.?|up to|at most|limit(?:ed)? to)"
                   r"\s*(\d[\d,.]*)\s*(?:characters|chars|letters)|(\d[\d,.]*)\s*(?:characters|chars)"
                   r"\s*(?:max(?:imum)?|or (?:less|fewer))", re.I)


def limit_in(error):
    """The most characters a form's error message allows ("The value cannot be longer than
    4000 characters" -> 4000), a little under it so the answer fits; no limit without one."""
    found = LIMIT.search(str(error or ""))
    if not found:
        return 10**6
    figure = int(re.sub(r"[,.]", "", found.group(1) or found.group(2)) or 0)
    return max(figure - max(20, figure // 50), 1) if figure else 10**6


def facts_for(folder, app_id):
    """What Visaly knows for one application: the candidate's profile as applied with, the
    job, the letter and the CV's summary."""
    with transaction(folder) as connection:
        row = connection.execute(
            "SELECT j.job_json, p.profile_json FROM applications a JOIN jobs j ON j.id = a.job_id "
            "JOIN profile_revisions p ON p.digest = a.profile_digest WHERE a.id = ?",
            (app_id,),
        ).fetchone()
    if row is None:
        raise ValueError("Unknown application.")
    facts = Facts(folder, json.loads(row["profile_json"]), json.loads(row["job_json"]),
                  letter_text(folder, app_id))
    facts.cv_summary = cv_summary(folder, app_id)
    return facts


def resolver_for(folder, app_id, *, host, invoker=hosts.invoke):
    """Build the callable the portal uses to answer a live form for one application."""
    with transaction(folder) as connection:
        row = connection.execute(
            "SELECT j.job_json, p.profile_json FROM applications a JOIN jobs j ON j.id = a.job_id "
            "JOIN profile_revisions p ON p.digest = a.profile_digest WHERE a.id = ?",
            (app_id,),
        ).fetchone()
    facts = Facts(
        folder,
        json.loads(row["profile_json"]),
        json.loads(row["job_json"]),
        letter_text(folder, app_id),
    )

    def log(kind, ref, host_name, tier, est_in, est_out, outcome):
        with transaction(folder) as connection:
            hosts.record(connection, kind, ref, host_name, tier, est_in, est_out, outcome)

    facts.cv_summary = cv_summary(folder, app_id)
    saved = folder / "applications" / app_id / "answers.json"
    try:  # answers given on an earlier attempt at this same application
        before = json.loads(saved.read_text("utf-8"))
    except (OSError, ValueError):
        before = {}
    earlier, unknown = before.get("answers") or {}, before.get("unknown") or []
    if unknown and before.get("brief") != brief_mark(facts):
        unknown = []  # the model now knows more about the candidate: those questions are asked again

    def answer(fields, best=False):
        # asked by the candidate ("Fill the rest with the AI"): questions it could not answer
        # before are asked again
        values, report = resolve(fields, facts, host=host, invoker=invoker, log=log,
                                 earlier=earlier, unknown=None if best else unknown, best=best)
        answer.report = report
        return values

    answer.report = None
    return answer
