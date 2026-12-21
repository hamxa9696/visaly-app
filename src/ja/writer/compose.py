"""Match facts to the job in code, then let a small model fill one checked slot at a time."""

import re
from pathlib import Path

import yaml

from ..inputs import NUMBER
from ..market import skill_root
from ..models import CLOSING
from ..roles import resolve_family
from . import jd, llm

SYSTEM = (
    "You write one paragraph of a cover letter. Use ONLY the facts given. "
    "Never add numbers, employers, tools or achievements that are not in the facts. "
    "Plain, specific British English. First person. No clichés. "
    'Reply as JSON: {"text": "<the paragraph>"}'
)
# Immigration only. 'Executive sponsor' and 'sponsored the rollout' are ordinary business words
# (a sales letter was refused twice for them) and are allowed.
FORBIDDEN = re.compile(
    r"\b(visas?|work permits?|relocat\w*|sponsorship|(visa|employer|immigration)[- ]sponsor\w*|"
    r"sponsor\w* (me|my|a visa|my visa|work permits?))\b", re.IGNORECASE)
COMMON_CAPS = {
    "I",
    "I'm",
    "I've",
    "I'd",
    "My",
    "The",
    "This",
    "That",
    "At",
    "For",
    "In",
    "Over",
    "When",
    "As",
    "With",
    "By",
    "From",
    "On",
    "To",
    "A",
    "An",
    "It",
    "Our",
    "Their",
    "Each",
    "Every",
    "Deals",
    "Customer",
    "Selling",
    "Working",
    "These",
    "Those",
    "Both",
    "Since",
    "After",
}


def template(name="letter-anglo"):
    return yaml.safe_load((Path(skill_root()) / f"standards/writer/{name}.yaml").read_text("utf-8"))


def load_bank(path, profile):
    """The candidate's story bank; every figure in it must exist in its cited evidence."""
    bank = yaml.safe_load(Path(path).read_text("utf-8"))
    if "version" in bank:  # a knowledge base: only what the candidate confirmed
        from .kb import confirmed_only

        bank = confirmed_only(bank)
    evidence = dict(profile["evidence"])
    for fact in bank.get("facts", []):  # a knowledge base also carries extra facts
        evidence.setdefault(fact["id"], {"description": fact.get("description") or fact["text"]})
    for story in bank["stories"]:
        source = " ".join(evidence[key]["description"] for key in story["evidence"])
        story_text = " ".join(story[k] for k in ("situation", "action", "result"))
        unsupported = set(NUMBER.findall(story_text)) - set(NUMBER.findall(source))
        if unsupported:
            raise ValueError(f"{story['id']} uses figures not in its evidence: {unsupported}")
    return bank


# --------------------------------------------------------------------------- matching (code)


def plan(bank, job_title, company, ad_text):
    """Decide what each slot says, before any model is involved."""
    family_name, _ = resolve_family(job_title)
    family = "project" if family_name == "project_delivery" else "bd"
    wanted = jd.requirements(ad_text, company, needs_only=True)
    weights = {skill: len(wanted) - i for i, (skill, _) in enumerate(wanted)}

    def score(item):
        bonus = 2 if family in item.get("families", []) else 0
        return sum(weights.get(skill, 0) for skill in item["skills"]) + bonus

    stories = sorted(bank["stories"], key=lambda s: (-score(s), s["id"]))
    in_family = [s for s in stories if family in s["families"]] or stories
    top = score(in_family[0])
    # A figure helps, but not at the cost of relevance: only prefer it among close matches.
    main = next(
        (s for s in in_family if NUMBER.search(s["result"]) and score(s) >= 0.8 * top),
        in_family[0],
    )
    covered = set(main["skills"])
    # Relevant to this job first, then whatever it adds beyond the main story.
    second = max(
        [s for s in in_family if s is not main] or [s for s in stories if s is not main],
        key=lambda s: (
            score(s) + sum(weights.get(k, 0) for k in set(s["skills"]) - covered),
            s["id"],
        ),
    )
    value = max(
        (v for v in bank["values"] if family in v["families"]), key=score, default=bank["values"][0]
    )
    lower = ad_text.casefold()
    motivation = max(
        bank["motivation"],
        key=lambda m: sum(len(re.findall(rf"\b{re.escape(w)}\b", lower)) for w in m["when"]),
    )

    def phrases_for(story):
        return [p for skill, p in wanted if skill in story["skills"]][:2] or [
            p for _, p in wanted[:2]
        ]

    return {
        "family": family,
        "role": job_title,
        "company": company,
        "job_phrases": [p for _, p in wanted[:5]],
        "main": main,
        "main_phrases": phrases_for(main),
        "highlights": [  # quantified results from other stories in this family, for the CV profile
            st["situation"] if NUMBER.search(st["situation"]) else st["result"]
            for st in in_family
            if st is not main and NUMBER.search(st["situation"] + st["result"])
        ][:2],
        "main_need": next((ph for sk, ph in wanted if sk in main["skills"]), None),
        "second_need": next(
            (
                ph
                for sk, ph in wanted
                if sk in second["skills"]
                and ph != next((m for k, m in wanted if k in main["skills"]), None)
            ),
            None,
        ),
        "second": second,
        "second_phrases": phrases_for(second),
        "value": value,
        "motivation": motivation,
        "company_fact": jd.company_fact(ad_text, company),
        "current_title": bank["current_title"],
    }


# --------------------------------------------------------------------------- slot prompts


def facts_for(slot, p):
    if slot == "opening":
        return {
            "role": p["role"],
            "company": p["company"],
            "what the job needs (use 1-2 of these phrases)": p["job_phrases"][:3],
            "what the candidate brings": p["value"]["text"],
            "candidate's current work": f"{p['current_title']} in B2B technology",
        }
    if slot in ("evidence", "second"):
        story = p["main"] if slot == "evidence" else p["second"]
        return {
            "situation (from the candidate's past job)": story["situation"],
            "what the candidate did": story["action"],
            "result (keep the figures exactly)": story["result"],
        }
    return {
        "company": p["company"],
        "company fact (rephrase, keep it true)": p["company_fact"] or "not available",
        "motivation": p["motivation"]["text"],
    }


def prompt(slot, p):
    lines = [
        f"Paragraph: {slot['id']} ({slot['words'][0]}-{slot['words'][1]} words)",
        f"Goal: {slot['purpose']}",
        f"Shape: {slot['pattern']}",
        "Facts (use only these):",
    ]
    for key, value in facts_for(slot["id"], p).items():
        value = "; ".join(value) if isinstance(value, list) else value
        lines.append(f"- {key}: {value}")
    lines += ["Example of the style (different person, do not copy facts):", slot["example"]]
    return "\n".join(lines)


# --------------------------------------------------------------------------- checks (code)


def allowed_text(slot_id, p):
    facts = facts_for(slot_id, p)
    return " ".join(" ".join(v) if isinstance(v, list) else str(v) for v in facts.values())


def check(slot, text, p, used):
    """Return (score, problems). Any problem rejects the draft."""
    problems = []
    words = len(re.findall(r"[^\W_]+(?:['’-][^\W_]+)*", text))
    low, high = slot["words"]
    if not low <= words <= high:
        problems.append(f"{words} words, needs {low}-{high}")
    source = allowed_text(slot["id"], p)
    extra = set(NUMBER.findall(text)) - set(NUMBER.findall(source))
    if extra:
        problems.append(f"figures not in the facts: {sorted(extra)}")
    for phrase in template()["banned"]:
        if re.search(rf"\b{re.escape(phrase)}\b", text, re.IGNORECASE):
            problems.append(f"banned phrase '{phrase}'")
    if FORBIDDEN.search(text):
        problems.append("mentions visas or relocation (added by code)")
    if CLOSING.search(text):
        problems.append("closes the letter (added by code)")
    problems += common_problems(text, source, slot.get("example", ""))
    if re.search(
        r"\bthe candidate\b|\bthey (?:shaped|coordinated|led|ran|built|designed)\b",
        text,
        re.IGNORECASE,
    ):
        problems.append("write in the first person (I), not about 'the candidate'")
    if slot["id"] == "opening":
        value = " ".join(re.findall(r"[a-z']+", p["value"]["text"].casefold())[:4])
        if value not in " ".join(re.findall(r"[a-z']+", text.casefold())):
            problems.append(f"say what the candidate brings in these words: '{p['value']['text']}'")
    if slot.get("link"):
        story = p["main"] if slot["id"] == "evidence" else p["second"]
        wanted = content_words(" ".join(story[k] for k in ("situation", "action", "result")))
        kept = wanted & content_words(text)
        if len(kept) < 0.5 * len(wanted):
            problems.append("stay closer to the facts: keep the situation, action and result")
    company = p["company"].split()[0].casefold()
    if slot.get("link") and re.search(rf"\b{re.escape(company)}\b", text.casefold()):
        problems.append(f"do not name {p['company']} here: this is a story from past work")
    if slot["id"] == "opening" and company not in text.casefold():
        problems.append("opening must name the company")
    if slot["id"] == "evidence" and NUMBER.search(p["main"]["result"]) and not NUMBER.search(text):
        problems.append("evidence must keep the figure")
    known = source.casefold() + " " + p["role"].casefold()
    invented = [
        w
        for w in re.findall(r"(?<![.!?]\s)(?<!^)\b[A-Z][a-zA-Z]+\b", text)
        if w not in COMMON_CAPS and w.casefold() not in known
    ]
    if len(set(invented)) > 1:
        problems.append(f"names not in the facts: {sorted(set(invented))}")
    for earlier in used:
        overlap = set(text.casefold().split()) & set(earlier.casefold().split())
        if len(overlap) > 0.6 * len(set(text.split())):
            problems.append("repeats an earlier paragraph")
    phrase_hits = sum(1 for phrase in p["job_phrases"] if phrase.casefold() in text.casefold())
    middle = (low + high) / 2
    score = 3 * phrase_hits + 2 * len(NUMBER.findall(text)) - abs(words - middle) / 10
    score -= len(set(invented))
    return score, problems


NUMBER_WORDS = re.compile(
    r"\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|"
    r"thirty|forty|fifty|hundred|hundreds|thousand|thousands|million|millions|dozen|dozens|"
    r"several years|many years|decade)\b",
    re.IGNORECASE,
)


STOP = {
    "the",
    "a",
    "an",
    "and",
    "or",
    "of",
    "to",
    "in",
    "on",
    "for",
    "with",
    "from",
    "by",
    "at",
    "as",
    "is",
    "was",
    "were",
    "be",
    "been",
    "our",
    "my",
    "we",
    "i",
    "it",
    "that",
    "this",
    "their",
    "his",
    "her",
    "its",
    "into",
    "through",
    "than",
    "then",
    "so",
    "who",
    "which",
    "what",
}


def content_words(text):
    return {w for w in re.findall(r"[a-z]+", text.casefold()) if w not in STOP and len(w) > 2}


# words from the prompt itself; a model that echoes them has copied its instructions
PROMPT_ECHO = re.compile(
    r"\b(Shape|Goal|Facts|Evidence|Point|Situation|Result|Paragraph \d|Length)\s*(\([^)]*\))?:"
    r"|keep the figures|use only these|in your own words|do not quote|the candidate can\b",
    re.IGNORECASE,
)


def common_problems(text, source, example):
    """Checks every model-written paragraph must pass, whatever the slot."""
    problems = []
    if PROMPT_ECHO.search(text):
        problems.append("copies words from the instructions; write only the paragraph itself")
    words_in = {w.casefold() for w in NUMBER_WORDS.findall(text)}
    allowed = {w.casefold() for w in NUMBER_WORDS.findall(source)}
    if words_in - allowed:
        problems.append(f"amounts not in the facts: {sorted(words_in - allowed)}")
    if re.search(r"[\[\]<>{}]|\bXX+\b|\bTBD\b", text):
        problems.append("contains a placeholder")
    tokens = re.findall(r"[a-z']+", text.casefold())
    example_tokens = re.findall(r"[a-z']+", example.casefold())
    n = 7  # long enough that shared template phrasing ("built through my work as") passes
    grams = {tuple(example_tokens[i : i + n]) for i in range(len(example_tokens) - n + 1)}
    if any(tuple(tokens[i : i + n]) in grams for i in range(len(tokens) - n + 1)):
        problems.append("copies the example; use only the candidate's facts")
    return problems


# --------------------------------------------------------------------------- fallback (no model)


def lower_first(text):
    return text[:1].lower() + text[1:]


def upper_first(text):
    return text[:1].upper() + text[1:]


def fallback(slot_id, p):
    phrases = p["job_phrases"] or ["the work"]
    if slot_id == "opening":
        need = " and ".join(phrases[:2])
        return (
            f"The {p['role']} role at {p['company']} centres on {need.lower()}. I bring "
            f"{p['value']['text']}, built through my work as {p['current_title']} in B2B technology."
        )
    if slot_id in ("evidence", "second"):
        story = p["main"] if slot_id == "evidence" else p["second"]
        return f"{story['situation']} I {story['action']}, and {story['result']}."
    fact = p["company_fact"]
    lead = f"{fact.rstrip('.')}." if fact else f"{p['company']}'s work matches where I want to go."
    return f"{lead} {p['motivation']['text'].rstrip('.')}."


def link_sentence(slot_id, p):
    """The sentence tying a story to this job: written by code, so no model invents the link."""
    need = p["main_need" if slot_id == "evidence" else "second_need"]
    if need:
        return f"I would bring the same approach to {need.lower()} at {p['company']}."
    return f"I would bring the same ownership to the role at {p['company']}."


# --------------------------------------------------------------------------- writing


def write_slot(slot, p, used, *, provider, model, drafts=3, log=None):
    """Best of N checked drafts; the deterministic sentence if none passes."""
    if slot.get("code_only"):
        return fallback(slot["id"], p), "code"
    link = f" {link_sentence(slot['id'], p)}" if slot.get("link") else ""
    best = None
    text_prompt = prompt(slot, p)
    feedback = ""
    for attempt in range(drafts):
        try:
            answer = llm.complete(
                provider,
                model,
                SYSTEM,
                text_prompt + feedback,
                temperature=0.4 + 0.2 * attempt,
                seed=attempt,
            )
            text = str(answer.get("text", "")).strip()
        except Exception as error:  # noqa: BLE001 — a broken draft is just a failed draft
            text, problems, score = "", [f"model error: {error}"], -99
        else:
            score, problems = check(slot, text, p, used)
        if log is not None:
            log.append(
                {
                    "slot": slot["id"],
                    "attempt": attempt,
                    "text": text,
                    "problems": problems,
                    "score": round(score, 2),
                }
            )
        if not problems and (best is None or score > best[0]):
            best = (score, text)
        if problems:
            feedback = "\nYour last draft was rejected: " + "; ".join(problems) + ". Fix that."
    if best:
        return best[1] + link, "model"
    return fallback(slot["id"], p) + link, "fallback"


def write_letter(bank, job_title, company, ad_text, *, provider, model, drafts=3):
    p = plan(bank, job_title, company, ad_text)
    log, used, paragraphs = [], [], []
    for slot in template()["slots"]:
        text, origin = write_slot(
            slot, p, used, provider=provider, model=model, drafts=drafts, log=log
        )
        used.append(text)
        paragraphs.append({"slot": slot["id"], "text": text, "origin": origin})
    return {"plan": p, "paragraphs": paragraphs, "close": template()["close"], "log": log}


SUMMARY_SLOT = {
    "id": "summary",
    "words": [35, 65],
    "purpose": "CV profile in third-person-free style (no 'I'): who the candidate is, the two strongest results with figures, what they bring to this kind of role.",
    "pattern": "[Professional identity] in [area]. [What they did, with the strongest figure available]; [a second result]. Brings [value].",
    "example": "Sales development professional in B2B software. Booked more than 300 qualified meetings and opened 40 new accounts across two regions. Brings structured qualification and fast, consistent follow-up to early-stage pipeline.",
}


def identity_ok(text, title):
    """The CV profile opens with the candidate's own title (and area), never the job's."""
    first = re.split(r"[.;]", text, maxsplit=1)[0]
    allowed = content_words(f"{title} in B2B technology brings")
    return first.startswith(title) and content_words(first) <= allowed


def summary_problems(text, source, p):
    problems = []
    words = len(text.split())
    if not 35 <= words <= 70:
        problems.append(f"{words} words, needs 35-70")
    extra = set(NUMBER.findall(text)) - set(NUMBER.findall(source))
    if extra:
        problems.append(f"figures not in the facts: {sorted(extra)}")
    for phrase in template()["banned"]:
        if re.search(rf"\b{re.escape(phrase)}\b", text, re.IGNORECASE):
            problems.append(f"banned phrase '{phrase}'")
    if NUMBER.search(source) and not NUMBER.search(text):
        problems.append(
            "include at least one figure from the facts (e.g. from 'other strong results')"
        )
    if not identity_ok(text, p["current_title"]):
        problems.append(f"start with exactly: '{p['current_title']} in B2B technology.'")
    problems += common_problems(text, source, SUMMARY_SLOT["example"])
    if re.search(r"\bI\b|\bmy\b", text):
        problems.append("no 'I' or 'my' in a CV profile")
    if FORBIDDEN.search(text):
        problems.append("mentions visas or relocation (added by code)")
    return problems


def write_summary(p, *, provider, model, drafts=3, log=None):
    """The CV profile paragraph, written by the small model from the same plan."""
    facts = {
        "professional identity (start with this exact title)": p["current_title"],
        "what the candidate did": p["main"]["action"],
        "result 1": p["main"]["result"],
        "result 2": p["second"]["result"],
        "other strong results": p["highlights"],
        "value": p["value"]["text"],
        "area": "B2B technology",
    }
    source = " ".join(" ".join(v) if isinstance(v, list) else v for v in facts.values())
    user = "\n".join(
        [
            f"Paragraph: CV profile ({SUMMARY_SLOT['words'][0]}-{SUMMARY_SLOT['words'][1]} words, no 'I')",
            f"Shape: {SUMMARY_SLOT['pattern']}",
            "Facts (use only these):",
            *[f"- {k}: {'; '.join(v) if isinstance(v, list) else v}" for k, v in facts.items()],
            "Example of the style (different person):",
            SUMMARY_SLOT["example"],
        ]
    )
    for attempt in range(drafts):
        try:
            text = str(
                llm.complete(
                    provider,
                    model,
                    SYSTEM.replace("First person", "No pronouns"),
                    user,
                    temperature=0.4 + 0.2 * attempt,
                    seed=attempt,
                )["text"]
            ).strip()
        except Exception:  # noqa: BLE001 — a broken draft is just a failed draft
            text = ""
        problems = summary_problems(text, source, p)
        if log is not None:
            log.append(
                {"slot": "cv_summary", "attempt": attempt, "text": text, "problems": problems}
            )
        if not problems:
            return text, "model"
        user += "\nYour last draft was rejected: " + "; ".join(problems) + ". Fix that."
    return (
        f"{p['current_title']} in B2B technology. {upper_first(p['main']['result'])}; "
        f"{p['second']['result']}. Brings {p['value']['text']}."
    ), "fallback"
