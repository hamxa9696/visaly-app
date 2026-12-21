"""What a form field asks for, from the hints browsers use to autofill it.

A field's visible label decides first (screening.RULES). When the label says nothing useful
("Field 3", a code, an empty label), the field's own markup often still does: the
`autocomplete` token the page gave it (an HTML standard: "given-name", "email", "tel") and
the name or id it was coded with ("fname", "vorname", "applicant_phone").

The token list follows the HTML standard's autofill field names. The name patterns follow
the approach of Chromium's autofill field-type heuristics and Firefox's form autofill
heuristics (matching a field's name and id against words in many languages); the patterns
here are Visaly's own, written for job application forms, and cover only the personal facts
Visaly fills from the candidate's own profile (docs/FORM-FILLING.md).
"""

import re

# autocomplete token -> Visaly's category (screening.rule_answer)
AUTOCOMPLETE = {
    "given-name": "first_name",
    "additional-name": None,  # a middle name: never guessed
    "family-name": "last_name",
    "name": "full_name",
    "email": "email",
    "tel": "phone",
    "tel-national": "phone",
    "url": "website",
    "address-level2": "location",
}
# a field coded with one of these names (its name or id); the words are matched whole, after
# splitting camelCase and separators ("applicantFirstName" -> "applicant first name")
CODES = [
    ("first_name", r"\b(first ?name|fname|f name|given ?name|forename|vorname|pr[eé]nom|"
                   r"voornaam|fornavn|f[oö]rnamn|etunimi|imi[eę])\b"),
    ("last_name", r"\b(last ?name|lname|l name|surname|family ?name|nachname|nom de famille|"
                  r"achternaam|apellidos?|cognome|efternavn|efternamn|sukunimi|nazwisko)\b"),
    ("email", r"\b(e ?mail|email ?address|courriel|correo|posta elettronica|s[aä]hk[oö]posti)\b"),
    ("phone", r"\b(phone|mobile|cell|tel|telephone|telefon|telefoon|t[eé]l[eé]phone|tel[eé]fono|"
              r"handy|puhelin|matkapuhelin|mobil)\b"),
    ("linkedin", r"\blinked ?in\b"),
    ("website", r"\b(website|web site|homepage|portfolio|personal url|personal site)\b"),
    ("location", r"\b(city|town|ville|stadt|wohnort|plaats|woonplaats|ciudad|citt[aà]|"
                 r"kaupunki|stad)\b"),
]
TOKEN = re.compile(r"[a-z]+(?:-[a-z0-9]+)*")


def words(code):
    """'applicantFirstName' / 'applicant_first-name' -> 'applicant first name'."""
    code = re.sub(r"([a-z])([A-Z])", r"\1 \2", str(code or ""))
    return " ".join(re.split(r"[^0-9A-Za-zÀ-ÿ]+", code)).lower().strip()


def from_autocomplete(value):
    """The category an autocomplete attribute names, or None. Section and contact-kind
    tokens ("section-x shipping", "work", "home") are skipped; "off" says nothing."""
    tokens = TOKEN.findall(str(value or "").lower())
    tokens = [t for t in tokens if not t.startswith("section-")
              and t not in ("shipping", "billing", "home", "work", "mobile", "fax", "pager")]
    return AUTOCOMPLETE.get(tokens[-1]) if tokens else None


def from_code(code):
    text = words(code)
    if not text:
        return None
    for category, pattern in CODES:
        if re.search(pattern, text):
            if category == "phone" and re.search(r"\b(ext|extension|code|type|country)\b", text):
                return None  # the number's extension, kind or country code, not the number
            return category
    return None


def weak(field, key):
    """A label that says nothing a rule can read: the field's code name, or one or two words
    ("Number", "Field 3"). Only then does the markup decide ("Emergency contact number" is
    never taken for the candidate's phone because its box is a phone box)."""
    return bool(field.get("named")) or len(str(key or "").split()) <= 2


def kind(field):
    """The category a field's markup says it asks for, or None. Only for one-line text boxes:
    a list or a choice is answered from what it offers, never from its code name."""
    if field.get("type") not in ("text", "email", "tel", "url", None):
        return None
    if field.get("type") == "email":
        return "email"
    if field.get("type") == "tel":
        return "phone"
    return from_autocomplete(field.get("auto")) or from_code(field.get("code"))
