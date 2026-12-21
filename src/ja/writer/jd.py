"""Read a job ad with code: clean text, the skills it asks for, and one company fact."""

import html
import re
from functools import cache, lru_cache
from pathlib import Path

import yaml

from ..market import skill_root

SENTENCE = re.compile(r"(?<=[.!?])\s+")


@cache
def skills():
    return yaml.safe_load((Path(skill_root()) / "standards/writer/skills.yaml").read_text("utf-8"))


def clean(text):
    text = re.sub(r"<(br|/p|/li|/h\d)[^>]*>", "\n", text or "", flags=re.IGNORECASE)
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return re.sub(r"[ \t\xa0]+", " ", text).strip()


@lru_cache(maxsize=8192)
def _phrase(phrase):
    return re.compile(rf"(?<![\w-]){re.escape(phrase)}(?![\w-])", re.IGNORECASE)


def phrase_in(phrase, text):
    return _phrase(phrase).search(text)


# Single words that appear in almost every ad and say nothing about the job's real needs.
GENERIC = {
    "ai",
    "independence",
    "autonomy",
    "program",
    "programme",
    "leadership",
    "training",
    "communication",
    "communicate",
    "operations",
    "operational",
    "delivery",
    "coordinate",
    "schedule",
    "initiatives",
    "alignment",
    "efficiency",
    "contract",
    "relationships",
    "stakeholders",
    "stakeholder",
    "reports",
    "reporting",
    "planning",
    "roadmap",
    "scope",
    "workflow",
    "requirements",
    "presentation",
    "presenting",
    "closing",
    "expansion",
    "documentation",
    "campaigns",
}
TOOLS = {
    "crm",
    "ownership",
    "ai-tools",
    "marketing",
    "office-tools",
    "project-tools",
}  # topics/tools, not "the job's need"


def duties(text, company):
    """The ad without its 'about the company' sentences."""
    name = company.split()[0].casefold()
    kept = [
        sentence
        for line in text.splitlines()
        for sentence in SENTENCE.split(line)
        if not (
            name in sentence.casefold() and not re.search(r"\byou(r)?\b", sentence, re.IGNORECASE)
        )
    ]
    return "\n".join(kept)


def requirements(text, company="", *, needs_only=False):
    """Skills the ad asks for, strongest first: [(skill, phrase as written in the ad)]."""
    body = duties(text, company) if company else text
    lower = body.casefold()
    found = []
    for skill, phrases in skills().items():
        if needs_only and skill in TOOLS:
            continue
        hits = []
        for phrase in phrases:
            if phrase in GENERIC:
                continue
            match = phrase_in(phrase, lower)
            if match:
                count = len(re.findall(rf"(?<![\w-]){re.escape(phrase)}(?![\w-])", lower))
                weight = count * (2 if " " in phrase else 1)
                hits.append((weight, match.start(), body[match.start() : match.end()]))
        if hits:
            weight = sum(h[0] for h in hits)
            first = min(h[1] for h in hits)
            phrase = max(hits, key=lambda h: (len(h[2].split()), h[0]))[2]
            found.append((-weight, first, skill, phrase))
    return [(skill, phrase) for _, _, skill, phrase in sorted(found)]


def company_fact(text, company):
    """The first plain sentence about the company itself (not about 'you')."""
    name = company.split()[0].casefold()
    for sentence in SENTENCE.split(text.replace("\n", " ")):
        lower = sentence.casefold()
        if (
            name in lower
            and not re.search(r"\byou(r)?\b", lower)
            and 8 <= len(sentence.split()) <= 40
            and "click" not in lower
        ):
            return sentence.strip()
    return None
