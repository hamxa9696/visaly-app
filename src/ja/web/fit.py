"""Does a job fit the candidate's CV? Answered from the ad's own words, with no model call.

The CV builder later refuses a job unless three approved achievements match what the ad asks
for and an approved title overlaps the job title. This asks the same two questions up front,
with the skills the shared dictionary finds in the ad, so a batch holds only jobs the CV can
actually be written for."""

import json
import re

from .. import models, roles, workflow
from ..writer import jd
from . import state

NEEDED = 3  # achievements the standard CV needs (models.build_models, target_count)
_cache = {}
_profile = {}
_NOT_PROVIDED = object()


def profile():
    """The confirmed profile's parts the check needs, reread when the profile changes."""
    with state.db() as connection:
        row = workflow.confirmed_profile(connection)
    if not row:
        return None
    if _profile.get("digest") != row["digest"]:
        data = json.loads(row["profile_json"])
        _profile.clear()
        _cache.clear()
        _profile.update(
            digest=row["digest"], synonyms=data.get("synonyms", {}),
            languages=data.get("languages", {}),
            achievements=[item for item in data.get("evidence", {}).values()
                          if item.get("type") == "achievement" and item.get("bullet")],
            titles=[set(models.words(title)) for positioning in data.get("positionings", [])
                    for title in positioning.get("titles", [])])
    return _profile


def asked(description, company):
    """What the ad asks for, as the ad reader would label it (dictionary skills only)."""
    out = []
    for skill, phrase in jd.requirements(description or "", company or "", needs_only=True):
        out.append(phrase if 2 <= len(phrase.split()) <= 5 else skill.replace("-", " "))
    return out[:12]


LOCAL_LANGUAGE = {"NL": ("nl", "Dutch"), "FR": ("fr", "French"), "IT": ("it", "Italian"),
                  "DE": ("de", "German"), "SE": ("sv", "Swedish"), "NO": ("nb", "Norwegian"),
                  "DK": ("da", "Danish"), "PT": ("pt", "Portuguese")}
LANGUAGE_NAMES = "dutch|french|italian|german|swedish|norwegian|danish|portuguese"
ENGLISH_ONLY = re.compile(
    r"english[- ]speaking|working language is english|english is (the|our) (working|company|"
    r"office|main|primary|business) language|"
    rf"no ({LANGUAGE_NAMES}) (is )?(required|needed|necessary)|"
    rf"({LANGUAGE_NAMES}) is not (required|needed|necessary|a must)|"
    rf"({LANGUAGE_NAMES})( language)? is (a|an) (plus|bonus|advantage|nice)", re.IGNORECASE)


def language_gap(title, description, country, languages):
    """The local language a client-facing sales job will need and the candidate lacks, or
    None. The same rule the CV builder applies later (roles.sales_language_gate), asked
    before the job enters a batch; an ad that says English is enough passes."""
    code, name = LOCAL_LANGUAGE.get((country or "").upper(), (None, None))
    if not code or roles.CEFR.get((languages or {}).get(code), 0) >= roles.CEFR["B2"]:
        return None
    if models.resolve_family(title or "")[0] != "business_development_sales":
        return None
    return None if ENGLISH_ONLY.search(description or "") else name


def of(vacancy_id, title, company, description, own=_NOT_PROVIDED, country=None, collar=None):
    """{'fits': bool, 'matched': achievements that support the ad, 'asked': skills read,
    'title': an approved title overlaps, 'why': plain reason when it does not fit}."""
    if own is _NOT_PROVIDED:
        own = profile()
    if not own:
        return {"fits": True, "matched": 0, "asked": 0, "title": True, "close": 1, "why": None}
    key = (vacancy_id, own["digest"])
    if key not in _cache:
        wanted = asked(description, company)
        matched = sum(bool(models.evidence_score(item, wanted, own["synonyms"]))
                      for item in own["achievements"])
        words = set(models.words(title or ""))
        title_ok = any(words & approved for approved in own["titles"])
        # 2: the title is one of the CV's roles (two words shared, e.g. 'account executive');
        # 1: only a general word is shared ('coordinator', 'manager')
        close = max((len(words & approved) for approved in own["titles"]), default=0)
        why = None
        missing = language_gap(title, description, country, own.get("languages"))
        if missing:
            why = f"sales there needs {missing}, which your profile does not have"
        elif collar == "blue":
            pass  # hands-on work anyone can be trained for: no CV role or skills to match
        elif not title_ok:
            why = "the job title is unlike any role on your CV"
        elif len(wanted) < 3:
            why = "the ad names too few skills to match against your CV"
        elif matched < NEEDED:
            why = "your CV has too little of what the ad asks for"
        _cache[key] = {"fits": why is None, "matched": matched, "asked": len(wanted),
                       "title": title_ok, "close": min(close, 2), "why": why}
    return _cache[key]
