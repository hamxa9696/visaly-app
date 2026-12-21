"""The candidate knowledge base: one checked, skill-tagged structure any model can write from.

Shared (repo): this format, its checks, the skills dictionary. Personal (private): the content.

    facts       code-built from the confirmed profile, plus extra facts the build step found
                in the documents (each with its source file and passage)
    stories     situation / action / result, citing fact IDs; inferred parts are flagged
    values      what the candidate brings, per role family, citing facts
    motivation  why-this-work lines, keyed by ad keywords; from the candidate's own letters or
                inferred
    inferences  patterns in the facts (e.g. many recent certificates), with how to show them
    answers     screening-question answers taken from the onboarding answers
    gaps        questions to ask the candidate where the documents say nothing

Nothing is used in documents until the candidate confirms it.
"""

import functools
import hashlib
import json
import re
import time
from pathlib import Path

import yaml

from ..inputs import NUMBER
from . import jd

FAMILIES = {"bd", "project"}
CONFIDENCE = {"high", "medium", "low"}
EXTRA_TYPES = {"award", "volunteer", "duty", "initiative", "education", "language"}
TARGETS = {  # completeness: minimum confirmed-or-proposed items per target role family
    "quantified_achievements": 3,
    "stories": 4,
    "values": 3,
    "motivation": 3,
}


def tag(text):
    """Canonical skills a piece of text shows, from the shared dictionary."""
    return list(_tag(text))


@functools.lru_cache(maxsize=50_000)
def _tag(text):
    # The same CV skills and ad requirements are tagged again for every job a page shows
    # (millions of phrase searches, 8 s for the Jobs page); the dictionary is loaded once.
    lower = f" {text.casefold()} "
    return tuple(sorted(
        skill
        for skill, phrases in jd.skills().items()
        if any(jd.phrase_in(phrase, lower) for phrase in [skill.replace("-", " "), *phrases])
    ))


def facts_from_profile(profile):
    """Every confirmed evidence item, with canonical skill tags added by code."""
    facts = []
    for key, item in profile["evidence"].items():
        words = " ".join(
            str(item.get(field, "")) for field in ("title", "description", "bullet", "display")
        )
        words += " " + " ".join(item.get("skills", []))
        facts.append(
            {
                "id": key,
                "type": item["type"],
                "text": item.get("bullet") or item.get("display") or item["description"],
                "description": item["description"],
                "skills": [] if item["type"] == "language" else tag(words),
                "source": item["source"],
                **{
                    k: item[k]
                    for k in ("title", "company", "start", "end", "parent_id")
                    if k in item
                },
            }
        )
    return facts


def build_payload(profile, sources, answers):
    """What the build step (a strong model, once) sees."""
    return {
        "facts": [
            {k: f[k] for k in ("id", "type", "description", "skills") if k in f}
            | ({"title": f["title"]} if "title" in f else {})
            for f in facts_from_profile(profile)
        ],
        "sources": sources,
        "answers": answers,
        "skills": sorted(jd.skills()),
        "families": sorted(FAMILIES),
    }


def check(result, profile, source_names):
    """Validate the build step's answer. Raises ValueError with every problem found."""
    problems = []
    facts = {f["id"]: f for f in facts_from_profile(profile)}
    known_skills = set(jd.skills())
    extra = {}
    for item in result.get("extra_facts", []):
        if item.get("type") not in EXTRA_TYPES:
            problems.append(f"{item.get('id')}: type must be one of {sorted(EXTRA_TYPES)}")
        if item.get("source") not in source_names:
            problems.append(f"{item.get('id')}: source must be one of the source filenames")
        if not item.get("source_span"):
            problems.append(f"{item.get('id')}: needs a source_span quote")
        extra[item.get("id")] = {"description": item.get("text", "")}
    citable = {**{k: {"description": v["description"]} for k, v in facts.items()}, **extra}

    def cited(item, where):
        ids = item.get("evidence") or []
        missing = [i for i in ids if i not in citable]
        if not ids or missing:
            problems.append(f"{where}: evidence must list known fact IDs (unknown: {missing})")
            return ""
        return " ".join(citable[i]["description"] for i in ids)

    def skills_ok(item, where):
        bad = set(item.get("skills", [])) - known_skills
        if bad:
            problems.append(f"{where}: unknown skills {sorted(bad)}; use the skills list")

    def families_ok(item, where):
        if not item.get("families") or set(item["families"]) - FAMILIES:
            problems.append(f"{where}: families must be from {sorted(FAMILIES)}")

    for story in result.get("stories", []):
        where = story.get("id", "story")
        source = cited(story, where)
        body = " ".join(str(story.get(k, "")) for k in ("situation", "action", "result"))
        if not all(story.get(k) for k in ("situation", "action", "result")):
            problems.append(f"{where}: needs situation, action and result")
        extra_numbers = set(NUMBER.findall(body)) - set(NUMBER.findall(source))
        if source and extra_numbers:
            problems.append(f"{where}: figures not in its evidence {sorted(extra_numbers)}")
        if story.get("action", "")[:1].isupper() or story.get("result", "")[:1].isupper():
            problems.append(f"{where}: action and result start lower-case (they follow 'I')")
        skills_ok(story, where)
        families_ok(story, where)
    for value in result.get("values", []):
        where = value.get("id", "value")
        source = cited(value, where)
        if source and set(NUMBER.findall(value.get("text", ""))) - set(NUMBER.findall(source)):
            problems.append(f"{where}: figures not in its evidence")
        skills_ok(value, where)
        families_ok(value, where)
    for line in result.get("motivation", []):
        where = line.get("id", "motivation")
        if line.get("origin") not in {"candidate_letter", "inferred"}:
            problems.append(f"{where}: origin must be candidate_letter or inferred")
        if line.get("origin") == "candidate_letter" and line.get("source") not in source_names:
            problems.append(f"{where}: a candidate_letter line needs its source filename")
        if NUMBER.search(line.get("text", "")):
            problems.append(f"{where}: motivation lines carry no figures")
    for inference in result.get("inferences", []):
        where = inference.get("id", "inference")
        cited(inference, where)
        if inference.get("confidence") not in CONFIDENCE:
            problems.append(f"{where}: confidence must be high, medium or low")
        if not inference.get("shown_as"):
            problems.append(f"{where}: needs shown_as (the evidence-based way to write it)")
    if problems:
        raise ValueError("; ".join(problems[:25]))
    return result


def assemble(result, profile, answers, current_title):
    """The knowledge base file: code-built facts plus the checked build-step content."""
    facts = facts_from_profile(profile)
    for item in result.get("extra_facts", []):
        cited_by = [
            skill
            for story in result.get("stories", [])
            if item["id"] in story["evidence"]
            for skill in story["skills"]
        ]
        facts.append(
            {
                **item,
                "description": item.get("text", ""),
                "skills": sorted(set(tag(item.get("text", ""))) | set(cited_by)),
                "extra": True,
            }
        )
    unconfirmed = lambda items: [{**i, "confirmed": False} for i in items]
    return {
        "version": 1,
        "current_title": current_title,
        "facts": facts,
        "stories": unconfirmed(result.get("stories", [])),
        "values": unconfirmed(result.get("values", [])),
        "motivation": unconfirmed(
            [{**m, "when": [w.casefold() for w in m.get("when", [])]} for m in result["motivation"]]
        ),
        "inferences": unconfirmed(result.get("inferences", [])),
        "answers": answers,
        "gaps": result.get("gaps", []),
    }


def completeness(kb):
    """Per role family: what's there against the targets, and what's missing."""
    report = {}
    for family in sorted(FAMILIES):
        stories = [s for s in kb["stories"] if family in s["families"]]
        quantified = {
            f["id"]
            for s in stories
            for f in kb["facts"]
            if f["id"] in s["evidence"] and NUMBER.search(f.get("description", ""))
        }
        have = {
            "quantified_achievements": len(quantified),
            "stories": len(stories),
            "values": sum(family in v["families"] for v in kb["values"]),
            "motivation": len(kb["motivation"]),
        }
        report[family] = {
            "have": have,
            "missing": [f"{k}: {have[k]}/{n}" for k, n in TARGETS.items() if have[k] < n],
        }
    untagged = [
        f["id"] for f in kb["facts"] if not f["skills"] and f["type"] not in {"role", "language"}
    ]
    report["untagged_facts"] = untagged
    return report


def save(path, kb):
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(kb, sort_keys=False, allow_unicode=True, width=100), "utf-8")
    path.chmod(0o600)


def review_markdown(kb, score):
    """A readable page for the candidate to check and confirm."""
    out = ["# Your knowledge base — please review", ""]
    out += [
        "Nothing here is used until you confirm it. *Inferred* parts are guesses from your documents.",
        "",
    ]
    groups = (
        ("Sales and business development stories", {"bd"}),
        ("Project management and delivery stories", {"project"}),
        ("Stories that work for both", {"bd", "project"}),
    )
    for heading, families in groups:
        out += [f"## {heading}", ""]
        for s in (s for s in kb["stories"] if set(s["families"]) == families):
            flag = f" *(inferred: {', '.join(s.get('inferred', []))})*" if s.get("inferred") else ""
            out += [
                f"**{s['id']}** ({', '.join(s['families'])}){flag}",
                f"- Situation: {s['situation']}",
                f"- I {s['action']}, and {s['result']}.",
                "",
            ]
    out.append("## What you bring")
    out += [f"- **{v['id']}** ({', '.join(v['families'])}): {v['text']}" for v in kb["values"]]
    out += ["", "## Motivation lines"]
    out += [
        f"- **{m['id']}** ({m['origin']}; when ad mentions {', '.join(m['when']) or 'anything'}): {m['text']}"
        for m in kb["motivation"]
    ]
    out += ["", "## Patterns spotted in your documents"]
    out += [
        f'- **{i["claim"]}** ({i["confidence"]}) → written as: "{i["shown_as"]}"'
        for i in kb["inferences"]
    ]
    extras = [f for f in kb["facts"] if f.get("extra")]
    if extras:
        out += ["", "## Extra facts found in your documents"]
        out += [f"- {f['text']} *(from {f['source']})*" for f in extras]
    out += ["", "## Screening answers"]
    out += [f"- {k}: {json.dumps(v, ensure_ascii=False)}" for k, v in kb["answers"].items()]
    out += ["", "## Questions only you can answer"]
    out += [f"{n}. {q}" for n, q in enumerate(kb["gaps"], 1)]
    out += ["", "## Completeness"]
    for family in sorted(FAMILIES):
        missing = score[family]["missing"]
        out.append(
            f"- **{family}**: {score[family]['have']}"
            + (f" — short on {', '.join(missing)}" if missing else " — complete")
        )
    return "\n".join(out) + "\n"


def word_count(text):
    return len(re.findall(r"[^\W_]+", text))


NARRATIVE = ("stories", "values", "motivation", "inferences")


def content_digest(kb):
    """Fingerprint of what the candidate confirms: facts and narrative, without the flags."""
    strip = lambda items: [{k: v for k, v in i.items() if k != "confirmed"} for i in items]
    body = {key: strip(kb[key]) for key in ("facts", *NARRATIVE)}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def confirm(path):
    """The candidate confirmed the review page: mark every item and record what was confirmed."""
    path = Path(path)
    base = yaml.safe_load(path.read_text("utf-8"))
    for key in NARRATIVE:
        for item in base[key]:
            item["confirmed"] = True
    base["confirmed"] = {
        "digest": content_digest(base),
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    save(path, base)
    return base["confirmed"]


def keep_confirmation(new, path):
    """A rebuild that changes nothing keeps the earlier confirmation; any change needs a new one."""
    path = Path(path)
    if not path.is_file():
        return new
    old = yaml.safe_load(path.read_text("utf-8")) or {}
    stamp = old.get("confirmed")
    if stamp and stamp["digest"] == content_digest(new):
        for key in NARRATIVE:
            for item in new[key]:
                item["confirmed"] = True
        new["confirmed"] = stamp
    return new


def confirmed_only(kb):
    """What a writer may use. Raises if the candidate has not confirmed the knowledge base."""
    if not kb.get("confirmed"):
        raise ValueError("KB_UNCONFIRMED: the candidate has not confirmed the knowledge base yet.")
    return {**kb, **{key: [i for i in kb[key] if i.get("confirmed")] for key in NARRATIVE}}
