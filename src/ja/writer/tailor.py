"""Job-tailored writing: code maps the ad's requirements to the candidate's proof, a model writes.

1. requirement_map  (code)  the ad's requirement lines, each with the candidate's best evidence
2. write_letter     (model) the whole letter in one go from that map; checked for facts only
3. tailor_cv        (code + model) skills from the ad's language, bullets ordered by the ad,
                    bullets reworded toward the ad (same facts), profile naming the top needs

Checks are about truth (figures, names, employer claims, placeholders), not wording, so the model
is free to argue a case. Anything that fails falls back to the candidate's confirmed text.
"""

import functools
import re
from pathlib import Path
from datetime import date

import yaml

from ..inputs import NUMBER, matches
from ..market import skill_root
from . import compose, jd, kb, llm

LETTER_SCHEMA = {
    "type": "object",
    "properties": {"paragraphs": {"type": "array", "items": {"type": "string"}}},
    "required": ["paragraphs"],
    "additionalProperties": False,
}
BULLETS_SCHEMA = {
    "type": "object",
    "properties": {"bullets": {"type": "array", "items": {"type": "string"}}},
    "required": ["bullets"],
    "additionalProperties": False,
}
NOT_NEEDS = jd.TOOLS | {"ownership"}
ASK_NOT_CLAIM = re.compile(
    r"\b(\d+\+? years|LLM training|model training|training or optimi[sz]ation|PhD|degree in)\b",
    re.IGNORECASE,
)
WORDS = dict(
    enumerate(
        [
            "zero",
            "one",
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
            "ten",
            "eleven",
            "twelve",
        ]
    )
) | {15: "fifteen", 20: "twenty", 30: "thirty", 40: "forty", 50: "fifty"}
WORDS_BACK = {word: n for n, word in WORDS.items()}
EXTRA_BANNED = ["i am applying", "i am excited", "i am thrilled", "i am confident", "a strong fit"]


ACTIVE_FOLDER = None  # set by the writer: the candidate's own preferences override the standard
# the letter lengths a candidate can pick in Settings: body words and paragraphs
LENGTHS = {"short": ([250, 320], [3, 5]), "standard": ([340, 410], [4, 6]),
           "long": ([540, 640], [5, 8])}


def letter_length(folder):
    """'short', 'standard' or 'long': the candidate's choice, or the nearest to their own words."""
    own = Path(folder) / "writer" / "letter-style.yaml"
    data = (yaml.safe_load(own.read_text("utf-8")) or {}) if own.is_file() else {}
    words = data.get("words")
    if not words:
        return "standard"
    middle = sum(words) / 2
    return min(LENGTHS, key=lambda k: abs(sum(LENGTHS[k][0]) / 2 - middle))


def set_letter_length(folder, length):
    """Keep the candidate's choice in writer/letter-style.yaml; their other preferences stay."""
    from .. import desktop  # noqa: PLC0415

    if length not in LENGTHS:
        raise ValueError("Pick short, standard or long.")
    own = Path(folder) / "writer" / "letter-style.yaml"
    data = (yaml.safe_load(own.read_text("utf-8")) or {}) if own.is_file() else {}
    data["words"], data["paragraphs"] = LENGTHS[length]
    text = ("# The candidate's letter preferences (Settings: letter length). Other keys stay.\n"
            + yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=100))
    desktop.write_private(own, text)
    return length


def style():
    """The shared letter standard, with the candidate's writer/letter-style.yaml on top
    (for example their preferred length)."""
    base = yaml.safe_load((skill_root() / "standards/writer/letter-style.yaml").read_text("utf-8"))
    if ACTIVE_FOLDER:
        own = Path(ACTIVE_FOLDER) / "writer" / "letter-style.yaml"
        if own.is_file():
            base.update(yaml.safe_load(own.read_text("utf-8")) or {})
    return base


def relevant_projects(bank, ad_text, limit=3):
    """The candidate's own projects, most relevant to the ad first (shared content words)."""
    ad = compose.content_words(ad_text)
    projects = [f for f in bank["facts"] if f["type"] == "project"]
    scored = sorted(
        projects,
        key=lambda f: -len(compose.content_words(f.get("description") or f["text"]) & ad),
    )
    return [
        {"name": f.get("title") or f["text"].split(" –")[0],
         "what": f.get("description") or f["text"]}
        for f in scored[:limit]
    ]


# --------------------------------------------------------------------------- 1. requirement map


def requirement_lines(ad_text, company):
    """Lines of the ad that state a need: bullets and duty sentences, with the skills they name."""
    body = jd.duties(ad_text, company)
    lines = []
    for raw in body.splitlines():
        line = re.sub(r"^[A-Z][\w /-]{1,25}:\s+", "", raw.strip(" -•*\t"))  # "Plan: ..." -> "..."
        if not 25 <= len(line) <= 400:
            continue
        if ASK_NOT_CLAIM.search(line):
            lines.append({"text": line[:260], "skills": [], "bullet": False, "ask": True})
            continue
        skills = [s for s in kb.tag(line) if s not in NOT_NEEDS]
        if skills:
            lines.append(
                {"text": line[:260], "skills": skills, "bullet": raw.lstrip()[:1] in "-•*"}
            )
    return lines


def requirement_map(bank, ad_text, company, *, limit=5, avoid=()):
    """Top requirements with the stories that prove them; unproven ones are returned as gaps."""
    lines = requirement_lines(ad_text, company)
    asks = [line["text"] for line in lines if line.get("ask")][:3]
    lines = [line for line in lines if not line.get("ask")]
    ranked = sorted(
        enumerate(lines), key=lambda il: (-(len(il[1]["skills"]) + 2 * il[1]["bullet"]), il[0])
    )
    used, rows, gaps = {}, [], []
    for _, line in ranked:
        scored = sorted(
            (
                (
                    len(set(line["skills"]) & set(story["skills"]))
                    + 0.25
                    * len(
                        compose.content_words(line["text"])
                        & compose.content_words(story_line(story))
                    )
                    - 0.75 * used.get(story["id"], 0)
                    - 0.5 * (story["id"] in avoid),
                    story,
                )
                for story in bank["stories"]
            ),
            key=lambda pair: (-pair[0], pair[1]["id"]),
        )
        proofs = [story for score, story in scored[:2] if score > 0.5]
        if not proofs:
            # a gap only when nothing in the knowledge base even partly matches it
            words = compose.content_words(line["text"])
            touched = any(
                set(line["skills"]) & set(story["skills"])
                or len(words & compose.content_words(story_line(story))) >= 2
                for story in bank["stories"]
            )
            if not touched and len(gaps) < 2:
                gaps.append(line["text"])
            continue
        for story in proofs:
            used[story["id"]] = used.get(story["id"], 0) + 1
        rows.append({"requirement": line["text"], "skills": line["skills"], "proofs": proofs})
        if len(rows) == limit:
            break
    return {"rows": rows, "gaps": asks + gaps}


def experience_facts(profile):
    """Code-derived facts the writer may use, e.g. years at the current employer."""
    roles = [e for e in profile["evidence"].values() if e["type"] == "role"]
    facts = []
    by_company = {}
    for role in roles:
        by_company.setdefault(role.get("company"), []).append(role)
    today = date.today().isoformat()[:7]
    for company, items in by_company.items():
        start = min(r["start"] for r in items)
        end = max((r.get("end") or today) for r in items)
        (y1, m1), (y2, m2) = (map(int, d.split("-")[:2]) for d in (start, end))
        years = y2 - y1 - (m2 < m1)
        until = "present" if end == today else end[:4]
        if company and years >= 2:
            titles = ", ".join(
                f"{r['title']} {r['start'][:4]}–{(r.get('end') or 'present')[:7].split('-')[0]}"
                for r in sorted(items, key=lambda r: r["start"])
            )
            facts.append(f"{years}+ years at {company} ({start[:4]}–{until}): {titles}")
    return facts


# --------------------------------------------------------------------------- shared truth checks


def truth_source(bank, profile, extra=()):
    texts = [f.get("description") or f.get("text", "") for f in bank["facts"]]
    texts += [" ".join(s[k] for k in ("situation", "action", "result")) for s in bank["stories"]]
    texts += [v["text"] for v in bank["values"]] + [m["text"] for m in bank["motivation"]]
    texts += [
        e.get("title", "") + " " + str(e.get("company", "")) for e in profile["evidence"].values()
    ]
    return " ".join([*texts, *extra])


def expanded_figures(source):
    """Figures in the facts, plus their long forms: US$100K also allows 100,000 and 100000."""
    figures = set(NUMBER.findall(source))
    for n, unit in re.findall(r"(\d+(?:\.\d+)?)\s?([KkMm])\b", source):
        value = int(float(n) * (1_000 if unit in "Kk" else 1_000_000))
        figures |= {f"{value:,}", str(value)}
    return figures


OWN_PAST = re.compile(r"\b(I|we|my|our)\b(?!['’](?:d|ll)\b)", re.IGNORECASE)
LATER = re.compile(r"\b(would|will|could|can|want|hope|keen|plan|intend|learn|learning|"
                   r"look forward|interests? me|draws? me|appeal)\b|\bI['’](?:d|ll)\b",
                   re.IGNORECASE)


def borrowed_details(text, source, details, company):
    """Ad names (teams, products, methods) the candidate has no facts for may only be used as the
    employer's ('your Applied ML team'), never as the candidate's own experience."""
    problems = []
    own = source.casefold()
    for detail in details:
        if detail.casefold() in own:
            continue
        for sentence in jd.SENTENCE.split(text):
            if detail.casefold() not in sentence.casefold():
                continue
            theirs = re.search(
                rf"\b(your|you|their|{re.escape(company.split()[0])}(?:'s)?)\b", sentence,
                re.IGNORECASE)
            # only a sentence where the candidate speaks of their own past work claims it:
            # "the teams across Central Scotland" or "I'd compare PortsDirect fees" do not
            claims = OWN_PAST.search(sentence) and not LATER.search(sentence)
            if claims and not theirs:
                problems.append(
                    f"uses '{detail}' from the ad as if it were the candidate's experience; "
                    f"refer to it as theirs ('your {detail}') or leave it out"
                )
                break
    return problems


def truth_problems(text, source, ad_text, company, details=()):
    """Facts-only checks: figures, amounts, names, employer claims, placeholders, clichés."""
    problems = borrowed_details(text, source, details, company)
    if compose.PROMPT_ECHO.search(text):
        problems.append("copies words from the instructions; write only the letter itself")
    extra = set(NUMBER.findall(text)) - expanded_figures(source) - set(NUMBER.findall(str(company or "")))
    if extra:
        problems.append(f"figures not in the candidate's facts: {sorted(extra)}")
    amounts = {w.casefold() for w in compose.NUMBER_WORDS.findall(text)}
    allowed = {w.casefold() for w in compose.NUMBER_WORDS.findall(source)}
    allowed |= {WORDS[int(n)] for n in re.findall(r"\b(\d{1,2})\b", source) if int(n) in WORDS}
    if re.search(r"\d\s?[Mm]\b", source):
        allowed.add("million")
    if re.search(r"\d\s?[Kk]\b", source):
        allowed.add("thousand")
    if amounts - allowed:
        problems.append(f"amounts not in the facts: {sorted(amounts - allowed)}")
    claimed = {
        str(WORDS_BACK.get(n.casefold(), n))
        for n in re.findall(r"\b(\d+|[a-z]+)\+?\s+years?\b", text, re.IGNORECASE)
        if n.isdigit() or n.casefold() in WORDS_BACK
    }
    stated = set(re.findall(r"\b(\d+)\+?\s+years?\b", source))
    if claimed - stated:
        problems.append(f"years of experience not in the facts: {sorted(claimed - stated)}")
    if re.search(
        r"\bI (do not|don't|lack|have not|haven't)\b[^.]*\b(experience|years)\b",
        text,
        re.IGNORECASE,
    ):
        problems.append("do not apologise for a gap; lead with the related experience or learning")
    if re.search(r"[\[\]<>{}]|\bXX+\b|\bTBD\b", text):
        problems.append("contains a placeholder")
    lower = text.casefold()
    for phrase in [*compose.template()["banned"], *EXTRA_BANNED]:
        if re.search(rf"\b{re.escape(phrase.casefold())}\b", lower):
            problems.append(f"banned phrase '{phrase}'")
    if compose.FORBIDDEN.search(text):
        problems.append("mentions visas or relocation (code adds that)")
    if compose.CLOSING.search(text):
        problems.append("thanks or closes the letter (code adds that)")
    name = re.escape(company.split()[0])
    for sentence in jd.SENTENCE.split(text):
        at_company = re.search(
            rf"\b(at|for|within|joined|join)\s+{name}\b|\b{name}'s\s+(team|customers|clients)\b",
            sentence,
        )
        past = re.search(
            r"\b(I|we)\s+(\w+\s+)?(led|ran|managed|built|worked|was|were|delivered|closed|helped|"
            r"joined|coordinated|designed|shaped|owned)\b",
            sentence,
        )
        future = re.search(r"\b(would|will|could|can|want|hope|look forward|keen)\b", sentence)
        if at_company and past and not future:
            problems.append(f"sounds as if the candidate worked at {company}: '{sentence[:80]}'")
    known = (source + " " + ad_text + " " + company).casefold()
    names = {
        w
        for w in re.findall(r"(?<![.!?:]\s)(?<!^)(?<!\n)\b[A-Z][A-Za-z]+\b", text)
        if w not in compose.COMMON_CAPS and w.casefold() not in known
    }
    if names:
        problems.append(f"names not in the facts or the ad: {sorted(names)}")
    return problems


def copies(text, example, n=8, allow=""):
    """True if the text repeats n words in a row of the example. Words that are part of the
    candidate's own fact wording (``allow``, matched 5 words at a time) are masked first, so a
    voice example written from the same facts can share them."""
    tokens = re.findall(r"[a-z']+", text.casefold())
    ex = re.findall(r"[a-z']+", example.casefold())
    own = re.findall(r"[a-z']+", allow.casefold())
    k = 5
    fact_grams = {tuple(own[i : i + k]) for i in range(len(own) - k + 1)}
    masked = [False] * len(tokens)
    for i in range(len(tokens) - k + 1):
        if tuple(tokens[i : i + k]) in fact_grams:
            masked[i : i + k] = [True] * k
    grams = {tuple(ex[i : i + n]) for i in range(len(ex) - n + 1)}
    return any(
        not any(masked[i : i + n]) and tuple(tokens[i : i + n]) in grams
        for i in range(len(tokens) - n + 1)
    )


# --------------------------------------------------------------------------- 2. whole letter


def story_line(story):
    return f"{story['situation']} I {story['action']}, and {story['result']}."


GENERIC_CAPS = {
    "About",
    "All",
    "And",
    "As",
    "At",
    "Benefits",
    "But",
    "By",
    "For",
    "From",
    "If",
    "In",
    "Key",
    "Nice",
    "Our",
    "Requirements",
    "Responsibilities",
    "The",
    "This",
    "To",
    "We",
    "What",
    "When",
    "Who",
    "Why",
    "With",
    "You",
    "Your",
}


PLACES = {
    "america",
    "americas",
    "amsterdam",
    "apac",
    "benelux",
    "berlin",
    "canada",
    "city",
    "dach",
    "dublin",
    "emea",
    "europe",
    "european",
    "francisco",
    "germany",
    "global",
    "halifax",
    "ireland",
    "japan",
    "korea",
    "london",
    "madrid",
    "montreal",
    "munich",
    "netherlands",
    "nordics",
    "northern",
    "paris",
    "remote",
    "san",
    "seoul",
    "singapore",
    "southern",
    "sydney",
    "tokyo",
    "toronto",
    "uk",
    "uki",
    "us",
    "usa",
    "vancouver",
    "york",
    "hybrid",
}
BOILERPLATE = {
    "accommodations",
    "benefits",
    "candidate",
    "careers",
    "employees",
    "employer",
    "equal",
    "experience",
    "fluent",
    "form",
    "guidelines",
    "insurance",
    "leave",
    "legal",
    "notice",
    "notices",
    "opportunity",
    "page",
    "parental",
    "partner",
    "pension",
    "perks",
    "privacy",
    "request",
    "salary",
    "scheme",
    "talent",
    "visa",
    "english",
    "unit",
}
ROLE_WORDS = {
    "account",
    "business",
    "commercial",
    "development",
    "director",
    "engineer",
    "engineers",
    "engineering",
    "enterprise",
    "executive",
    "executives",
    "lead",
    "leader",
    "manager",
    "management",
    "program",
    "programme",
    "project",
    "representative",
    "representatives",
    "sales",
    "senior",
    "specialist",
    "technical",
}
GENERIC_SINGLE = {"ai", "ml", "cv", "data", "customers", "it", "saas", "b2b", "llm", "api"}


def ad_details(ad_text, company, limit=6, title=""):
    """Distinctive names in this ad (teams, products, frameworks), most mentioned first; a letter
    that uses two of them could not have gone to any other company. A name must appear at least
    once mid-sentence, which drops headings and capitalised sentence starts."""
    pattern = r"(?:[A-Z][A-Za-z]+|[A-Z]{2,})(?:[ -](?:[A-Z][A-Za-z]+|[A-Z]{2,}))*"
    company_words = {w.casefold() for w in company.split()}
    role = ROLE_WORDS | {w.casefold() for w in re.findall(r"[A-Za-z]+", title)}
    counts, mid = {}, set()
    for match in re.finditer(pattern, ad_text):
        words = re.split(r"[ -]", match.group())
        while words and words[0].casefold() in company_words | {"the", "our", "a"}:
            words = words[
                1:
            ]  # "Databricks Data Intelligence Platform" -> "Data Intelligence Platform"
        words = [w for w in words if w not in GENERIC_CAPS]
        if not words or len(words) > 4:
            continue
        if any(w.isupper() and len(w) > 3 for w in words) and len(words) > 2:
            continue  # SHOUTED HEADINGS
        folded = {w.casefold().rstrip("s") for w in words} | {w.casefold() for w in words}
        if folded & (PLACES | BOILERPLATE) or {w.casefold() for w in words} <= role:
            continue
        if len(words) == 1 and folded & GENERIC_SINGLE:
            continue
        name = " ".join(words)
        if len(name) < 2 or name in compose.COMMON_CAPS or name.casefold() in compose.STOP:
            continue
        counts[name] = counts.get(name, 0) + 1
        before = ad_text[max(0, match.start() - 2) : match.start()]
        if re.search(r"[a-z,;:(]\s$", before):
            mid.add(name)
    # all-caps acronyms (BANT, MEDDPICC, SDR) are mostly methods or roles, which a letter would
    # be tempted to claim; teams, products and customer types are safer to refer to
    names = [n for n in counts if n in mid and (" " in n or counts[n] >= 2) and not n.isupper()]
    return sorted(names, key=lambda n: (-(" " in n), -counts[n], n))[:limit]


def family_years(profile, family):
    """Years the candidate has spent in roles of this family (bd / project), from the profile."""
    years = set()
    this_year = date.today().year
    for role in profile["evidence"].values():
        if role.get("type") != "role" or jd_family(role.get("title", "")) != family:
            continue
        start = int(str(role.get("start") or this_year)[:4])
        end = int(str(role.get("end") or this_year)[:4])
        years |= set(range(start, max(end, start + 1)))
    return len(years)


def met_year_asks(gaps, years):
    """Drop 'N+ years' asks the candidate meets in this family; keep the real gaps."""
    kept = []
    for line in gaps:
        asked = [int(n) for n in re.findall(r"\b(\d+)\+?\s*years?\b", line, re.IGNORECASE)]
        if asked and max(asked) <= years and not re.search(r"LLM|model training|PhD|degree", line):
            continue
        kept.append(line)
    return kept


def gap_text(line):
    """The ad's requirement without its numbers ('at least 5 years of experience as X' -> 'X'):
    the model names the gap in its own words and never repeats the ad's figures."""
    text = re.sub(
        r"(?i)\b(?:you have |have |with )?(?:at least |minimum (?:of )?)?\d+\+?\s*years?(?: of)?(?: experience)?(?: as| in| with)?\s*",
        "",
        line,
    )
    text = re.sub(
        r"(?i)\b(?:"
        + "|".join(WORDS.values())
        + r")\+?\s*years?(?: of)?(?: experience)?(?: as| in| with)?\s*",
        "",
        text,
    )
    text = re.sub(r"(?i)\b\d+-figure\s*", "", text)  # '7-figure deals' -> 'deals'
    # standalone figures only: B2B and 24/7 keep their digits
    text = re.sub(r"(?<![\w/-])(?:US)?[$£€]?\d[\d,.]*\+?(?:[kKmM]\b)?(?![\w/-])", "", text)
    text = re.sub(r"(?:US)?[$£€](?=\W|$)", "", text)
    text = re.sub(r"\s{2,}", " ", text).strip(" ,.;")
    # 'an Engineering or Technical Program Manager, customer-facing delivery ...' -> the skill:
    # a gap named as a job title reads as 'I am not a <role>', which disqualifies the candidate
    skill = re.sub(
        r"(?i)^(?:as\s+)?an?\s+[^,;]*?\b(?:manager|engineer|director|lead|executive|specialist|"
        r"consultant|representative|analyst|officer|architect)s?\b[,;]?\s*(?:with\s+|in\s+)?",
        "",
        text,
    )
    return skill if len(skill.split()) >= 3 else text


def outline(context):
    """The plan of the letter, decided by code: which requirement, which story, which point.
    The model turns it into prose; it may merge paragraphs, but every point must be there."""
    bridges, family = context["bridges"], context["family"]

    def point(story):
        b = bridges.get(story["id"], {})
        return {
            "label": story["id"],
            "evidence": f"{story['situation']} I {story['action']}, and {story['result']}.",
            "proves": b.get("proves"),
            "means": b.get("means", {}).get(family),
        }

    proof = []
    for row in context["map"]["rows"][:2]:
        story = row["proofs"][0]
        if story["id"] not in {p["label"] for p, _ in proof}:
            proof.append((point(story), row["requirement"]))
    initiative = [point(s) for s in context["initiative"]]
    return {"proof": proof, "initiative": initiative}


def letter_prompt(context):
    """A tight brief: the code-built outline, an annotated skeleton, rules. No prose example,
    so there is nothing to copy."""
    s = style()
    plan = context["outline"]
    lines = [
        f"Write the body of a cover letter for the {context['role']} role at {context['company']}.",
        f"Length: {s['words'][0]}-{s['words'][1]} words in {s['paragraphs'][0]}-{s['paragraphs'][1]} paragraphs.",
        (
            "Follow the OUTLINE: it fixes what each paragraph says. You choose the wording, the order "
            "within a paragraph and whether two short parts share a paragraph. Every point must be there."
        ),
        "Rules:",
        *[f"- {rule}" for rule in s["rules"]],
        "",
        f"CANDIDATE: {context['name']}, currently {context['title']}.",
        *[f"- {fact}" for fact in context["experience"]],
        "",
        "OUTLINE",
        (
            "1. HOOK. In your own words (do not restate the ad), who depends on this person and "
            "for what. Then: this is the candidate's job now: current title, employer and the year "
            "they started it (not the full history). "
            f"Mention one detail from this ad here and another later: {', '.join(context['details']) or 'the role title'}."
        ),
    ]
    for n, (p, requirement) in enumerate(plan["proof"], 2):
        lines += [
            f"{n}. PROOF of this need (do not quote it): {gap_text(requirement)}",
            f"   Evidence: {p['evidence']}",
        ]
        if p["proves"]:
            lines.append(f"   Point to land, in your own words: the candidate can {p['proves']}.")
    n = 2 + len(plan["proof"])
    lines.append(
        f"{n}. INITIATIVE: one or two short stories, each what went wrong, what the candidate did, what changed."
    )
    for p in plan["initiative"]:
        lines.append(f"   Evidence: {p['evidence']}")
        if p["proves"]:
            lines.append(f"   Point to land, in your own words: the candidate can {p['proves']}.")
    lines += [f"   Pattern you may show with facts: {t}" for t in context["inferences"]]
    lines.append(f"{n + 1}. TRANSFERABLE AND HONEST.")
    lines += [f"   Other results (figures exact): {t}" for t in context["transferable"]] or [
        "   Other results: none"
    ]
    if context["map"]["gaps"]:
        lines.append(
            "   The one gap, named plainly in your own words in one short sentence (no numbers): "
            + gap_text(context["map"]["gaps"][0])
        )
        lines += [f"   Bridge it with: {c}" for c in context["learning"]]
    means = [p["means"] for p, _ in plan["proof"] if p["means"]]
    lines.append(
        f"{n + 2}. VALUE: what the candidate would do early in the role, concretely, tied to "
        f"teams or people named in the ad ({', '.join(context['details'][:3]) or 'the team'})."
    )
    lines += [f"   Build it from, in your own words: {m}" for m in means]
    if not means:
        lines += [f"   What the candidate brings: {v}" for v in context["values"]]
    lines += [
        f"{n + 3}. WHY {context['company'].upper()}.",
        f"   About them (from their ad): {context['company_fact'] or 'not given'}",
        f"   The candidate's motivation (adapt freely): {' '.join(context['motivation'])}",
        "",
        "SKELETON (shape only; never use these words):",
        s["skeleton"].strip(),
    ]
    if context.get("avoid_phrases"):
        lines += [
            "",
            f"Do not use these phrases (overused in earlier letters): {', '.join(context['avoid_phrases'])}",
        ]
    return "\n".join(lines)


SYSTEM_LETTER = (
    "You are an expert cover-letter writer. You turn an outline of verified facts into a letter "
    "that reads like a thoughtful person wrote it for this one employer. Use only the facts given: "
    "never invent figures, employers, tools, clients or results. "
    'Reply as JSON: {"paragraphs": ["...", "..."]}'
)


def letter_context(bank, profile, job, ad_text, *, bridges=None, avoid=()):
    rows = requirement_map(bank, ad_text, job["company"], avoid=set(avoid))
    lower = ad_text.casefold()
    motivation = sorted(
        bank["motivation"],
        key=lambda m: -sum(len(re.findall(rf"\b{re.escape(w)}\b", lower)) for w in m["when"]),
    )[:2]
    family = "project" if jd_family(job["title"]) == "project" else "bd"
    rows["gaps"] = met_year_asks(rows["gaps"], family_years(profile, family))
    from . import plan as planner  # the honest "not yet" is the least core gap, for every writer

    rows["gaps"] = planner.minor_gaps(rows["gaps"], job, planner.pick_angle(job, ad_text)[1])
    values = [v["text"] for v in bank["values"] if family in v["families"]][:3]
    learning = [
        "completed " + f.get("text", "")
        for f in bank["facts"]
        if f["type"] == "certification"
        and set(f["skills"]) & {"ai-tools", "project-coordination", "planning"}
    ][:3]
    used = {row["proofs"][0]["id"] for row in rows["rows"][:2]}  # the outline's proof stories
    initiative = sorted(
        (s for s in bank["stories"] if s["id"] not in used and family in s["families"]),
        key=lambda s: (s["id"] in avoid, len(s["families"]) < 2, not (bridges or {}).get(s["id"])),
    )[:2]
    cited = {key for story in bank["stories"] if story["id"] in used for key in story["evidence"]}
    transferable = [
        f["text"]
        for f in bank["facts"]
        if f["type"] == "achievement"
        and f["id"] not in cited
        and re.search(r"(\$|USD|EUR|£|€)\s?\d", f["text"])
    ][:2]
    learned = " ".join(learning).casefold()
    for i in bank.get("inferences", []):
        shown = i.get("shown_as") or ""
        if learning and len(compose.content_words(shown) & compose.content_words(learned)) >= 3:
            learning = [
                shown
            ]  # "completed Google's ... certificates ... in 2026", not catalogue text
            break
    inferences = [
        i["shown_as"]
        for i in bank.get("inferences", [])
        if i.get("shown_as")
        and not (
            learning
            and len(compose.content_words(i["shown_as"]) & compose.content_words(learned)) >= 3
        )
    ][:1]
    context = {
        "family": family,
        "bridges": bridges or {},
        "details": ad_details(ad_text, job["company"], title=job["title"]),
        "initiative": initiative,
        "transferable": transferable,
        "inferences": inferences,
        "role": job["title"],
        "company": job["company"],
        "name": profile["name"],
        "title": bank["current_title"],
        "experience": experience_facts(profile),
        "map": rows,
        "values": values,
        "motivation": [m["text"] for m in motivation],
        "company_fact": jd.company_fact(ad_text, job["company"]),
        "learning": learning,
        "projects": relevant_projects(bank, ad_text),
    }
    context["outline"] = outline(context)
    return context


def jd_family(title):
    from ..models import resolve_family

    name, _ = resolve_family(title)
    return "project" if name == "project_delivery" else "bd"


def letter_problems(paragraphs, source, ad_text, company, details=()):
    """Hard problems: length, the company named, and truth. A draft with any is rejected."""
    s = style()
    text = "\n\n".join(paragraphs)
    words = len(re.findall(r"[^\W_]+", text))
    problems = []
    if not s["paragraphs"][0] <= len(paragraphs) <= s["paragraphs"][1]:
        problems.append(
            f"{len(paragraphs)} paragraphs, needs {s['paragraphs'][0]}-{s['paragraphs'][1]}"
        )
    if not s["words"][0] <= words <= s["words"][1] * 1.1:  # asked for the range; 10% slack
        problems.append(f"{words} words, needs {s['words'][0]}-{s['words'][1]}")
    if company.split()[0].casefold() not in text.casefold():
        problems.append(f"name {company} at least once")
    return problems + truth_problems(text, source, ad_text, company, details)


def bridge_lines(context):
    plan = context["outline"]
    points = [p for p, _ in plan["proof"]] + plan["initiative"]
    return [line for p in points for line in (p["proves"], p["means"]) if line]


def outline_points(context):
    plan = context["outline"]
    return [p for p, _ in plan["proof"]] + plan["initiative"][:1]


def write_letter(
    bank,
    profile,
    job,
    ad_text,
    *,
    provider,
    model,
    drafts=3,
    log=None,
    bridges=None,
    history=(),
    banned=(),
    folder=None,
):
    """The whole letter in one call per draft. Drafts must pass the truth checks; among those, the
    one with the fewest style problems wins, and a clean one stops early. None if none is true."""
    from . import style as stylecheck

    if provider in ("ollama", "mlx"):  # small local models: sentence by sentence
        from . import sentences

        paragraphs, context, problems = sentences.write(
            bank, profile, job, ad_text, provider=provider, model=model, tries=drafts, log=log,
            bridges=bridges, history=history, banned=banned, folder=folder,
        )
        return (paragraphs if not problems else None), context

    avoid = stylecheck.stories_used_at(history, job["company"])
    context = letter_context(bank, profile, job, ad_text, bridges=bridges, avoid=avoid)
    source = truth_source(bank, profile, context["experience"])
    habits = stylecheck.habit_phrases(history, source) | set(banned)
    context["avoid_phrases"] = sorted(habits)[:12]
    user = letter_prompt(context)
    feedback, best = "", None
    for attempt in range(drafts):
        try:
            answer = llm.complete(
                provider,
                model,
                SYSTEM_LETTER,
                user + feedback,
                temperature=0.7,
                seed=attempt,
                schema=LETTER_SCHEMA,
            )
            paragraphs = [p.strip() for p in answer.get("paragraphs", []) if p.strip()]
            problems = letter_problems(
                paragraphs, source, ad_text, job["company"], context["details"]
            )
        except Exception as error:  # noqa: BLE001 — a broken draft is just a failed draft
            paragraphs, problems = [], [f"model error: {error}"]
        style_problems = (
            []
            if problems
            else stylecheck.problems(
                paragraphs,
                history=list(history),
                facts=source,
                bridges=bridge_lines(context),
                details=context["details"],
                outline=outline_points(context),
                banned=banned,
            )
        )
        if log is not None:
            log.append(
                {
                    "slot": "letter",
                    "attempt": attempt,
                    "text": paragraphs,
                    "problems": problems,
                    "style": style_problems,
                }
            )
        if not problems and (best is None or len(style_problems) < len(best[1])):
            best = (paragraphs, style_problems)
        if best and not best[1]:
            break
        feedback = (
            "\n\nYour last draft needs changes: "
            + "; ".join((problems or style_problems)[:8])
            + ". Rewrite it and fix that."
        )
    context["stories"] = [p["label"] for p in outline_points(context)]
    return (best[0] if best else None), context


SYSTEM_PARAGRAPH = (
    "You write one paragraph of a cover letter at a time, from verified facts only: never invent "
    "figures, employers, tools, clients or results. Plain British English, first person, no "
    'clichés. Reply as JSON: {"text": "..."}'
)


def _evidence(points):
    return " ".join(
        f"Evidence: {p['evidence']}"
        + (f" Point: the candidate can {p['proves']}." if p["proves"] else "")
        for p in points
    )


def current_role(profile, title):
    """'Client Solutions & Delivery Manager at Northwind Tech Inc. since 2023', built by code so
    the model never picks the year (the employer's start year is a different, true year)."""
    roles = [e for e in profile["evidence"].values() if e.get("type") == "role" and e.get("start")]
    now = [r for r in roles if not r.get("end")] or roles
    if not now:
        return title
    role = max(now, key=lambda r: r["start"])
    return f"{role.get('title') or title} at {role.get('company', '')} since {role['start'][:4]}"


def paragraph_plan(context):
    """The letter as five paragraph tasks, built from the outline (for small local models)."""
    plan, details = context["outline"], context["details"]
    gap = gap_text(context["map"]["gaps"][0]) if context["map"]["gaps"] else ""
    means = " ".join(p["means"] for p, _ in plan["proof"] if p["means"])
    means = means or "; ".join(context["values"])
    honest = "Paragraph 4. What my commercial results add (figures exactly as given): " + " ".join(
        context["transferable"]
    )
    if gap:
        honest += (
            f" Then one plain sentence on what I have not done yet: {gap}."
            f" Then what I did about it: {' '.join(context['learning'])}."
        )
    value = f"Paragraph 5. What I would do early in the role, concretely: {means} "
    if len(details) > 1:
        value += f"Refer to their {details[1]} as theirs. "
    value += f"Then why {context['company']}: {context['company_fact'] or ''} "
    value += " ".join(context["motivation"][:1])
    return [
        (
            "hook",
            (25, 70),
            (
                f"Paragraph 1. In one sentence, who depends on a {context['role']} and for what (your "
                f"own words). In one sentence: this is my job now, using these words exactly: "
                f"{context.get('current') or context['title']}. Mention: "
                f"{details[0] if details else context['company']}."
            ),
        ),
        (
            "proof",
            (60, 100),
            "Paragraph 2. How I meet their top needs, with specifics. "
            + _evidence([p for p, _ in plan["proof"]]),
        ),
        (
            "initiative",
            (55, 95),
            "Paragraph 3. A time something went wrong or no one asked: what was at stake, what I "
            "did, what changed. " + _evidence(plan["initiative"][:1]),
        ),
        ("honest", (45, 90), honest),
        ("value", (50, 95), value),
    ]


def strip_banned(text):
    """Cut whole sentences that contain a banned phrase; code fixes it, no retry needed."""
    from . import style as stylecheck

    banned = [b.casefold() for b in [*compose.template()["banned"], *EXTRA_BANNED]]
    kept = [
        sentence
        for sentence in stylecheck.sentences(text)
        if not any(re.search(rf"\b{re.escape(b)}\b", sentence.casefold()) for b in banned)
    ]
    return " ".join(kept)


def write_letter_local(
    bank,
    profile,
    job,
    ad_text,
    *,
    provider,
    model,
    drafts=3,
    log=None,
    bridges=None,
    history=(),
    banned=(),
):
    """Paragraph by paragraph for small local models: code owns the structure and length, the
    model writes one short paragraph per call. The shared system prompt (rules, candidate) is
    identical for every call, so the local runtime reuses it from its cache."""
    from . import style as stylecheck

    avoid = stylecheck.stories_used_at(history, job["company"])
    context = letter_context(bank, profile, job, ad_text, bridges=bridges, avoid=avoid)
    context["stories"] = [p["label"] for p in outline_points(context)]
    source = truth_source(bank, profile, [*context["experience"], context["name"]])
    locks = fact_locks(profile)
    context["current"] = current_role(profile, context["title"])
    shared = "\n".join(
        [
            SYSTEM_PARAGRAPH,
            "Rules:",
            *[f"- {rule}" for rule in style()["rules"]],
            f"CANDIDATE: {context['name']}, currently {context['title']}.",
            *[f"- {fact}" for fact in context["experience"]],
            f"ROLE: {context['role']} at {context['company']}.",
        ]
    )
    paragraphs = []
    for name, (low, high), task in paragraph_plan(context):
        feedback, done = "", None
        for attempt in range(drafts):
            before = "\n\nThe letter so far:\n" + "\n\n".join(paragraphs) if paragraphs else ""
            user = f"{task}\nLength: {low}-{high} words. Do not repeat the letter so far.{before}{feedback}"
            try:
                answer = llm.complete(
                    provider,
                    model,
                    shared,
                    user,
                    temperature=0.6,
                    seed=attempt,
                    schema=llm.SLOT_SCHEMA,
                    max_tokens=320,
                )
                raw = answer.get("text", "").strip().replace("\n", " ")
                text = strip_banned(raw)
            except Exception as error:  # noqa: BLE001 — a broken try is just a failed try
                text, problems = "", [f"model error: {error}"]
            else:
                words = len(text.split())
                if raw and not text:
                    problems = [
                        "every sentence used a banned cliché; write plain, specific sentences"
                    ]
                elif not low * 0.6 <= words <= high * 1.25:  # short is fine: topped up below
                    problems = [f"{words} words, needs {low}-{high}"]
                else:
                    problems = []
                problems += truth_problems(
                    text, source, ad_text, job["company"], context["details"]
                )
                problems += lock_problems(text, source, locks)
                problems += paragraph_problems(name, text, context)
            if log is not None:
                log.append(
                    {
                        "slot": f"letter:{name}",
                        "attempt": attempt,
                        "text": text,
                        "problems": problems,
                    }
                )
            if not problems:
                done = text
                break
            feedback = "\nYour last try was rejected: " + "; ".join(problems[:5]) + ". Fix that."
        if done is None:
            return None, context
        paragraphs.append(done)
    plan = {name: (low, high, task) for name, (low, high), task in paragraph_plan(context)}
    names = list(plan)
    minimum = style()["words"][0]
    for round_ in range(3):  # too short overall: lengthen the paragraph with the most room
        total = len(re.findall(r"[^\W_]+", "\n\n".join(paragraphs)))
        if total >= minimum:
            break
        room = [plan[n][1] - len(p.split()) for n, p in zip(names, paragraphs, strict=True)]
        i = max(range(len(paragraphs)), key=room.__getitem__)
        low, high, task = plan[names[i]]
        need = max(20, minimum - total + 10)
        user = (
            f"{task}\nHere is the paragraph so far:\n{paragraphs[i]}\n\nWrite {need // 20 + 1} more "
            f"sentences (about {need} words) that continue it: add specifics from the facts above "
            "(what, for whom, how). No new numbers or names. Do not repeat what it already says."
        )
        try:
            answer = llm.complete(provider, model, shared, user, temperature=0.6,
                                  seed=10 + round_, schema=llm.SLOT_SCHEMA, max_tokens=360)
            more = strip_banned(answer.get("text", "").strip().replace("\n", " "))
            text = f"{paragraphs[i]} {more}".strip()  # added to the paragraph, not a rewrite
            problems = [] if len(more.split()) >= 8 else ["nothing added"]
            problems += truth_problems(text, source, ad_text, job["company"], context["details"])
            problems += lock_problems(text, source, locks)
            problems += paragraph_problems(names[i], text, context)
        except Exception as error:  # noqa: BLE001
            text, problems = "", [f"model error: {error}"]
        if log is not None:
            log.append({"slot": f"letter:{names[i]}", "attempt": f"lengthen-{round_}",
                        "text": text, "problems": problems})
        if not problems:
            paragraphs[i] = text
    problems = letter_problems(paragraphs, source, ad_text, job["company"], context["details"])
    problems += lock_problems("\n\n".join(paragraphs), source, locks)
    style_problems = stylecheck.problems(
        paragraphs,
        history=list(history),
        facts=source,
        bridges=bridge_lines(context),
        details=context["details"],
        outline=outline_points(context),
        banned=banned,
    )
    if log is not None:
        log.append(
            {
                "slot": "letter",
                "attempt": "assembled",
                "text": paragraphs,
                "problems": problems,
                "style": style_problems,
            }
        )
    return (paragraphs if not problems else None), context


# --------------------------------------------------------------------------- fact locks

CERT_GENERIC = {"certificate", "professional", "specialization", "specialisation", "course",
                "essentials", "principles", "overview", "for", "the", "and", "with", "skills", "of"}
DURATION = re.compile(r"\b(\d+|[a-z]+)\s+(hour|day|week|month|quarter)s?\b", re.IGNORECASE)
NEGATIVE = re.compile(r"\b(not yet|yet to|have not|haven't|never)\b", re.IGNORECASE)


def _words(text):
    return {w.casefold().removesuffix("'s") for w in re.findall(r"[\w'&]+", text)}


def _issuer_key(issuer):
    """The word a letter uses for an issuer: 'Vanderbilt University' -> vanderbilt,
    'University of Michigan' -> michigan, 'Google Cloud' -> google."""
    words = [w for w in re.findall(r"[A-Za-z]+", issuer) if w.casefold() not in
             {"university", "the", "of", "institute", "college", "school"}]
    return words[0].casefold() if words else ""


def fact_locks(profile):
    """What must stay paired exactly as in the facts: each role title with its years, each
    certificate with its issuer. Small models glue true pieces together wrongly."""
    evidence = profile["evidence"].values()
    roles = [
        (re.sub(r"\s*&\s*", " and ", e["title"]).casefold(), int(e["start"][:4]),
         int((e.get("end") or "9999")[:4]))
        for e in evidence if e.get("type") == "role" and e.get("start") and e.get("title")
    ]
    certs = []
    for e in evidence:
        if e.get("type") != "certification" or not e.get("title"):
            continue
        title = e["title"]
        found = re.search(r"\(([^)]+)\)", title)
        certs.append({"title": title, "issuer": _issuer_key(found.group(1)) if found else "",
                      "name": re.sub(r"\([^)]*\)", "", title)})
    issuers = {c["issuer"] for c in certs if c["issuer"]}
    for c in certs:  # 'Google Project Management ...' is issued by the Google of 'Google Cloud'
        first = c["name"].split()[0].casefold() if c["name"].split() else ""
        if not c["issuer"] and first in issuers:
            c["issuer"] = first
    counts = {}
    for c in certs:
        c["words"] = {w for w in _words(c["name"]) if len(w) > 2} - CERT_GENERIC - issuers
        for w in c["words"]:
            counts[w] = counts.get(w, 0) + 1
    for c in certs:  # only words no other certificate shares tell them apart
        c["words"] = {w for w in c["words"] if counts[w] == 1}
    return {"roles": roles, "certs": certs}


def lock_problems(text, source, locks):
    """Role years, certificate issuers and durations must match the facts, not just exist there."""
    problems = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        flat = re.sub(r"\s*&\s*", " and ", sentence).casefold()
        roles = [r for r in locks["roles"] if r[0] in flat]
        for year in map(int, re.findall(r"\b(?:19|20)\d{2}\b", sentence)) if roles else ():
            since = re.search(rf"\bsince {year}\b", flat)
            fits = [r for r in roles if (r[1] == year if since else r[1] <= year <= r[2])]
            if not fits:
                names = ", ".join(f"{r[0]} {r[1]}" for r in roles)
                problems.append(f"{year} does not match the role's dates (facts: {names})")
        for clause in re.split(r"[,;:]|\band\b", sentence):
            words = _words(clause)
            for issuer in {c["issuer"] for c in locks["certs"] if c["issuer"]} & words:
                own = set().union(*(c["words"] for c in locks["certs"] if c["issuer"] == issuer))
                other = set().union(*(c["words"] for c in locks["certs"] if c["issuer"] != issuer))
                if words & (other - own) and not words & own:
                    titles = "; ".join(c["title"] for c in locks["certs"] if c["issuer"] == issuer)
                    problems.append(f"pairs {issuer.title()} with the wrong certificate (facts: {titles})")

    def pairs(value):
        found = set()
        for n, unit in DURATION.findall(value):
            n = n.casefold()
            if n.isdigit() or n in WORDS_BACK:
                found.add((int(n) if n.isdigit() else WORDS_BACK[n], unit.casefold()))
        return found

    extra = pairs(text) - pairs(source)
    if extra:
        problems.append(
            "durations not in the facts: "
            + ", ".join(f"{n} {u}s" for n, u in sorted(extra))
            + " (use the exact range the facts give)"
        )
    return problems


def paragraph_problems(name, text, context):
    """Checks a paragraph's job, not just its facts: the honest gap names a skill (it does not
    deny being the role), and the closing paragraph says why this company."""
    problems = []
    if name == "honest" and context["map"]["gaps"]:
        role = {w for w in _words(context["role"]) if len(w) > 2} - {"senior", "lead", "and"}
        for sentence in re.split(r"(?<=[.!?])\s+", text):
            if NEGATIVE.search(sentence) and len(role & _words(sentence)) >= min(2, len(role)):
                problems.append(
                    f"the gap sentence says I am not a {context['role']}; name the specific "
                    "thing I have not done yet instead"
                )
        if not NEGATIVE.search(text):
            problems.append("say in one plain sentence what I have not done yet")
    if name == "value" and context["company"].split()[0].casefold() not in text.casefold():
        problems.append(f"say why {context['company']}, by name")
    return problems


# --------------------------------------------------------------------------- 3. CV


NOT_CV_SKILLS = NOT_NEEDS | {
    "marketing",
    "education",
    "demos",
    "volunteering",
    "health-safety",
    "kyc",
}


def ad_skill_phrases(context, bank):
    """Skills line in the ad's language, only for skills the candidate has evidence of."""
    evidenced = {skill for fact in bank["facts"] for skill in fact["skills"]}
    evidenced |= {skill for story in bank["stories"] for skill in story["skills"]}
    out = []
    for skill, phrase in jd.requirements(context["ad_text"], context["company"], needs_only=True):
        if skill not in evidenced or skill in NOT_CV_SKILLS:
            continue
        # the ad's own words when they name a skill (two words or more), else a plain label
        label = phrase if len(phrase.split()) >= 2 else skill.replace("-", " ")
        label = label[:1].upper() + label[1:]
        if label.casefold() not in {o.casefold() for o in out}:
            out.append(label)
    return out


def relevance(text, skills):
    return len(set(kb.tag(text)) & skills)


SYSTEM_BULLETS = (
    "You rewrite CV bullet points so they speak the language of a job ad, without changing the "
    "facts. Keep every figure, tool and name exactly; add nothing that is not in the bullet. "
    "Start with a strong past-tense verb, at most 30 words each. "
    'Reply as JSON: {"bullets": ["...", ...]} in the same order and number.'
)


def bullet_problems(new, old, ad_text):
    problems = []
    if set(NUMBER.findall(new)) != set(NUMBER.findall(old)):
        problems.append("figures changed")
    if len(new.split()) > 32:
        problems.append("too long")
    known = (old + " " + ad_text).casefold()
    names = {
        w
        for w in re.findall(r"(?<!^)\b[A-Z][A-Za-z]+\b", new)
        if w not in compose.COMMON_CAPS and w.casefold() not in known
    }
    if names:
        problems.append(f"new names {sorted(names)}")
    kept = compose.content_words(old) & compose.content_words(new)
    if len(kept) < 0.45 * len(compose.content_words(old)):
        problems.append("changed the meaning")
    words_old = re.findall(r"[a-z]+", old.casefold())
    words_new = re.findall(r"[a-z]+", new.casefold())
    ad_words = " ".join(re.findall(r"[a-z]+", ad_text.casefold()))
    old_text = " ".join(words_old)
    for i in range(len(words_new) - 2):
        gram = " ".join(words_new[i : i + 3])
        if gram in ad_words and gram not in old_text and len(compose.content_words(gram)) >= 2:
            problems.append(f"pads with the ad's wording: '{gram}'")
            break
    added = compose.content_words(new) - compose.content_words(old)
    if len(added) > 4:
        problems.append(f"adds claims: {sorted(added)[:6]}")
    result_verbs = {"closed", "generated", "won", "saved", "booked", "grew", "sold"}
    first_old, first_new = (re.findall(r"[a-z]+", t.casefold())[:1] for t in (old, new))
    if first_old and first_old[0] in result_verbs and first_old != first_new:
        problems.append("keep the result verb")
    return problems


def tailor_cv(cv, bank, profile, job, ad_text, context, *, provider, model, log=None):
    """Reorder, reword and re-skill the CV toward the ad. Returns the new CV model."""
    need_skills = {s for row in context["map"]["rows"] for s in row["skills"]}
    blocks = [dict(b) for b in cv["blocks"]]
    # bullets most relevant to the ad first, within each section/role (stable otherwise)
    start = 0
    while start < len(blocks):
        if blocks[start]["type"] != "bullet":
            start += 1
            continue
        end = start
        while end < len(blocks) and blocks[end]["type"] == "bullet":
            end += 1
        run = sorted(
            enumerate(blocks[start:end]),
            key=lambda ib: (-relevance(ib[1]["text"], need_skills), ib[0]),
        )
        blocks[start:end] = [b for _, b in run]
        start = end
    # reword bullets toward the ad, one call, each bullet checked against its original
    bullets = [i for i, b in enumerate(blocks) if b["type"] == "bullet"]
    asks = "\n".join(f"- {row['requirement']}" for row in context["map"]["rows"])
    user = (
        f"Job: {job['title']} at {job['company']}. What they ask for:\n{asks}\n\n"
        "Rewrite each bullet so its wording matches what they ask for where it honestly fits:\n"
        + "\n".join(f"{n}. {blocks[i]['text']}" for n, i in enumerate(bullets, 1))
    )
    try:
        answer = llm.complete(
            provider, model, SYSTEM_BULLETS, user, temperature=0.4, schema=BULLETS_SCHEMA
        )
        rewritten = answer.get("bullets", [])
    except Exception as error:  # noqa: BLE001
        rewritten = []
        if log is not None:
            log.append({"slot": "cv_bullets", "problems": [f"model error: {error}"]})
    if len(rewritten) == len(bullets):
        for i, new in zip(bullets, rewritten, strict=True):
            problems = bullet_problems(new.strip(), blocks[i]["text"], ad_text)
            if log is not None:
                log.append(
                    {
                        "slot": "cv_bullet",
                        "old": blocks[i]["text"],
                        "text": new,
                        "problems": problems,
                    }
                )
            if not problems:
                blocks[i]["text"] = new.strip()
    # skills line: the ad's phrases the candidate can evidence, then the confirmed ones
    for block in blocks:
        if block["type"] == "skills":
            existing = [s.strip() for s in block["text"].split("|")]
            merged = ad_skill_phrases({**context, "ad_text": ad_text}, bank)
            stems = lambda label: {w[:6] for w in re.findall(r"[a-z]+", label.casefold())}
            merged = [  # drop "Scope" when "Scope management" is already there, and so on
                m for m in merged if not any(stems(m) <= stems(e) and m != e for e in existing)
            ]
            merged += [s for s in existing if s.casefold() not in {m.casefold() for m in merged}]
            block["text"] = " | ".join(merged[:12])
    return {**cv, "blocks": blocks}


SYSTEM_PROFILE = (
    "You write the profile paragraph at the top of a CV: no 'I', no 'my', crisp and specific, "
    "using only the facts given. Never invent figures, employers or tools. "
    'Reply as JSON: {"text": "..."}'
)


def write_profile(bank, profile, context, *, provider, model, drafts=3, log=None):
    source = truth_source(bank, profile, context["experience"])
    proofs = []
    for row in context["map"]["rows"][:3]:
        proofs += [p["result"] for p in row["proofs"][:1]]
    family = jd_family(context["role"])
    quantified = [  # only this role family's results, so sales cycles don't leak into delivery
        st["situation"] if NUMBER.search(st["situation"]) else st["result"]
        for st in bank["stories"]
        if family in st["families"] and NUMBER.search(st["situation"] + st["result"])
    ][:3]
    title = context["title"]
    user = "\n".join(
        [
            f"CV profile for a {context['role']} application at {context['company']}, 55-85 words.",
            (
                f"Start with exactly: '{title}' and the candidate's experience, then the two or "
                "three things this employer needs most, each backed by a fact, then what the "
                "candidate brings."
            ),
            "The employer needs: "
            + "; ".join(r["requirement"] for r in context["map"]["rows"][:3]),
            "Facts: " + "; ".join([*context["experience"], *proofs, *quantified]),
            "What the candidate brings: " + "; ".join(context["values"]),
            (
                "Write natural sentences; do not echo the employer's wording as labels "
                "('To plan…', 'Problem solve…'). Example of the style (different person): "
                "'Delivery manager with seven years in B2B software. Runs four to six client "
                "rollouts at a time, keeping schedules, risks and owners visible to engineering and "
                "the customer; rescued two at-risk launches by resetting scope with the client. "
                "Brings calm, structured communication and a habit of closing issues before they "
                "reach the deadline.'"
            ),
        ]
    )
    feedback = ""
    for attempt in range(drafts):
        try:
            text = str(
                llm.complete(
                    provider, model, SYSTEM_PROFILE, user + feedback, temperature=0.6, seed=attempt
                )["text"]
            ).strip()
        except Exception as error:  # noqa: BLE001
            text, problems = "", [f"model error: {error}"]
        else:
            words = len(text.split())
            problems = truth_problems(text, source, "", context["company"])
            if not 50 <= words <= 90:
                problems.append(f"{words} words, needs 55-85")
            if not text.startswith(title):
                problems.append(f"start with exactly '{title}'")
            if re.search(r"\bI\b|\bmy\b", text):
                problems.append("no 'I' or 'my'")
        if log is not None:
            log.append(
                {"slot": "cv_profile", "attempt": attempt, "text": text, "problems": problems}
            )
        if not problems:
            return text
        feedback = "\nYour last draft was rejected: " + "; ".join(problems) + ". Fix that."
    return None


# --- first look: the model arranges the top third, the check measures it -----------------------

FIRST_LOOK_SCHEMA = {
    "type": "object",
    "properties": {
        "title_line": {"type": "string"},
        "profile": {"type": "string"},
        "skills": {"type": "array", "items": {"type": "string"}},
        "skills_first": {"type": "boolean"},
    },
    "required": ["title_line", "profile", "skills", "skills_first"],
    "additionalProperties": False,
}
SYSTEM_FIRST_LOOK = (
    "You arrange the top third of a CV so a recruiter sees in six seconds that the candidate fits "
    "the job. Use only the facts given: never invent figures, employers, titles or tools. The "
    "candidate's held title stays exactly as it is; the job they are applying for may appear only "
    "as their aim (for example 'Applying for Account Executive roles'), never as a title they "
    "held. Prefer the employer's exact phrases wherever the candidate's facts support them. "
    "Reply as JSON only."
)
AIM = re.compile(r"\b(applying for|target(?:ed|ing)? role|seeking|aiming for|next role|open to)\b", re.I)


def evidenced_skills(bank):
    found = {skill for fact in bank["facts"] for skill in fact["skills"]}
    return found | {skill for story in bank["stories"] for skill in story["skills"]}


def allowed_skill_labels(cv, bank, context, ad_text):
    """Labels the skills line may use: the current ones, the ad's phrases the candidate has
    evidence for, and the gate's keywords whose canonical skill the candidate has evidence for."""
    current = next((b["text"] for b in cv["blocks"] if b["type"] == "skills"), "")
    labels = [s.strip() for s in current.split("|") if s.strip()]
    labels += ad_skill_phrases({**context, "ad_text": ad_text}, bank)
    have = evidenced_skills(bank)
    labels += [k for k in cv.get("requirements", []) if set(kb.tag(k)) & have]
    out, seen = [], set()
    for label in labels:
        if label.casefold() not in seen:
            seen.add(label.casefold())
            out.append(label)
    return out


def first_look_facts(bank, context):
    family = jd_family(context["role"])
    need = {skill for row in context["map"]["rows"] for skill in row["skills"]}
    # figures the candidate gave directly come first: they are usually the strongest
    facts = [
        f.get("text", "")
        for f in bank["facts"]
        if f.get("source", "").startswith("candidate-") and NUMBER.search(f.get("text", ""))
        and set(f.get("skills", [])) & need
    ]
    facts += list(context["experience"])
    for row in context["map"]["rows"][:4]:
        facts += [p["result"] for p in row["proofs"][:1]]
    facts += [
        " ".join(st[k] for k in ("situation", "action", "result"))
        for st in bank["stories"]
        if family in st["families"] and NUMBER.search(st["situation"] + st["result"])
    ][:3]
    facts += [
        f.get("text", "")
        for f in bank["facts"]
        if f.get("source", "").startswith("candidate-") and NUMBER.search(f.get("text", ""))
    ]
    out = []
    for fact in facts:
        if fact and fact not in out:
            out.append(fact)
    return out


SEQUENCE = re.compile(r"\b(first|initially|then|now|later|currently|today)\s+as\b", re.I)


def tenure_problems(text, profile):
    """'6+ years as Delivery Manager' must fit the time actually spent under that title."""
    problems = []
    today = date.today()
    employers = employer_years(profile)
    for role in (e for e in profile["evidence"].values() if e.get("type") == "role"):
        if not role.get("title") or not role.get("start"):
            continue
        year, month = map(int, role["start"].split("-")[:2])
        end = role.get("end")
        ey, em = (map(int, end.split("-")[:2])) if end else (today.year, today.month)
        held_years = ((ey - year) * 12 + em - month) / 12
        for title in [role["title"], *role.get("framings", [])]:
            pattern = (
                rf"(\d+)\+?\s*years?\b(?:[^.]|\.(?!\s+[A-Z])){{0,80}}?\b(?:as|in the role of)\s+"
                rf"(?:an?\s+)?{re.escape(title)}"
            )
            for found in re.finditer(pattern, text, re.I):
                between = found.group(0)
                # "6+ years at Contoso Ltd, first as Analyst and now as Manager": the years are the
                # company's, told as a sequence of titles; they must fit the time at the company
                at = [y for name, y in employers.items()
                      if re.search(rf"(?<!\w){re.escape(name.rstrip('.'))}(?!\w)", between.casefold())]
                if at and SEQUENCE.search(between):
                    if int(found.group(1)) > max(at) + 0.5:
                        problems.append(f"'{between}' is more years than the role dates allow "
                                        "at the employer named")
                    continue
                if int(found.group(1)) > held_years + 0.5:
                    problems.append(
                        f"'{found.group(0)}' is untrue: {title} only since {role['start']}; "
                        "say the years were at the company, or name the title without years"
                    )
    return problems


def employer_years(profile):
    """{employer, casefolded: years from its first role's start to its last role's end}."""
    today = date.today()
    spans = {}
    for role in (e for e in profile["evidence"].values() if e.get("type") == "role"):
        company = " ".join(str(role.get("company") or "").split())
        if not company or not role.get("start"):
            continue
        try:
            year, month = map(int, role["start"].split("-")[:2])
            ey, em = (map(int, role["end"].split("-")[:2])) if role.get("end") else (today.year, today.month)
        except ValueError:
            continue
        first, last = spans.get(company.casefold(), ((year, month), (ey, em)))
        spans[company.casefold()] = (min(first, (year, month)), max(last, (ey, em)))
    return {name: ((last[0] - first[0]) * 12 + last[1] - first[1]) / 12
            for name, (first, last) in spans.items()}


ABBREVIATION = re.compile(r"\b(?:Inc|Ltd|Co|Corp|Plc|PLC|LLC|LLP|Pty|GmbH|Bros|St|Dr|Mr|Ms|"
                          r"Mrs|No|Dept|Univ|Intl)\.(?= )")


def years_where_problems(text, profile):
    """'N+ years' says where: an employer named in the same sentence, and no more years than
    the candidate spent there. ('2+ years as an adviser at Contoso Retail' and 'at Contoso
    Retail for 2+ years' both say where; the check once took only 'years at <Employer>' and
    turned a correct CV away twice.)"""
    employers = employer_years(profile)
    problems = []
    # "Inc." or "Ltd." inside a sentence does not end it ("6+ years at Northwind Tech Inc. leading
    # delivery" once lost its employer and was turned away): the same length, so places agree
    masked = ABBREVIATION.sub(lambda m: m.group(0).replace(".", "\u2024"), text)
    for found in re.finditer(r"\b(\d+)\+?\s*years?\b(?!\s+(?:of\s+)?experience\b)", text):
        start = max(masked.rfind(". ", 0, found.start()) + 1, 0)
        end = masked.find(". ", found.end())
        sentence = text[start:end if end >= 0 else len(text)].casefold()
        named = [years for name, years in employers.items()
                 if re.search(rf"(?<!\w){re.escape(name.rstrip('.'))}(?!\w)", sentence)]
        if not named:
            problems.append(
                f"'{found.group(0)}' must say where (e.g. '6+ years at Northwind Ltd'); "
                "years in a field are only what the role dates allow")
        elif int(found.group(1)) > max(named) + 0.5:
            problems.append(
                f"'{found.group(0)}' is more years than the role dates allow at the employer named")
    return problems


def role_timeline(profile):
    roles = sorted(
        (e for e in profile["evidence"].values() if e.get("type") == "role"),
        key=lambda e: e.get("start", ""), reverse=True,
    )
    return [f"{e['title']}, {e.get('company', '')}: {e.get('start')} to {e.get('end') or 'present'}"
            for e in roles]


def apply_first_look(cv, title_line, profile_text, skills, skills_first):
    blocks = [dict(b) for b in cv["blocks"]]
    for block in blocks:
        if block["type"] == "title_line":
            block["text"] = title_line
        if block["type"] == "skills":
            block["text"] = " | ".join(skills)
    heading = next(i for i, b in enumerate(blocks) if b["type"] == "heading")
    blocks[heading + 1] = {**blocks[heading + 1], "text": profile_text}
    if skills_first:
        index = next(i for i, b in enumerate(blocks) if b["type"] == "skills")
        skills_block = blocks.pop(index)
        blocks.insert(heading + 2, skills_block)
    return {**cv, "blocks": blocks}


def first_look_answer(answer, *, held, target, allowed, source, company, profile, ad=()):
    """Check a model's CV-top answer. Returns (title_line, profile_text, skills, problems);
    a missing aim is repaired, skills outside the allowed list are dropped."""
    title_line = " ".join(str(answer.get("title_line", "")).split())
    text = " ".join(str(answer.get("profile", "")).split())
    lookup = {label.casefold(): label for label in allowed}
    skills = [lookup[s.strip().casefold()] for s in answer.get("skills", [])
              if s.strip().casefold() in lookup][:12]
    problems = []
    if not (title_line.startswith(held) and matches(target, title_line) and AIM.search(title_line)):
        # a small model often drops the aim wording; a title it never held is not allowed
        title_line = f"{held} · Applying for {target} roles"
    if len(title_line) > 95:
        title_line = f"{held} · Applying for {target} roles"
    problems += tenure_problems(text, profile)
    # names may come from the facts or from skills already cleared as evidenced
    # names may also be the job's own title ("seeking a Warehouse Manager role")
    # and the ad's own phrases ("bringing excellent problem-solving abilities")
    problems += truth_problems(text, source, " ".join([target, *allowed, *ad]), company)
    if not 45 <= len(text.split()) <= 90:
        problems.append(f"profile has {len(text.split())} words, needs 50-85")
    if re.search(r"\bI\b|\bmy\b", text):
        problems.append("no 'I' or 'my' in the profile")
    if re.search(r"\b(?:the|this) (?:candidate|applicant)\b", text, re.I):
        problems.append("write as a CV profile, never 'the candidate'")
    problems += years_where_problems(text, profile)
    unknown = [s for s in answer.get("skills", []) if s.strip().casefold() not in lookup]
    if unknown:
        problems.append(f"skills not in the list: {', '.join(unknown[:4])}")
    if len(skills) < 6:
        problems.append("needs at least 6 skills from the list")
    return title_line, text, skills, problems


def compose_first_look(
    cv, bank, profile, job, ad_text, context, *, provider, model, measure, attempts=3, log=None
):
    """Let the model rearrange the CV's top third until the first-look check passes.

    The model decides how (title line wording, which facts and figures lead the profile, which
    skills and in what order, whether skills go above the achievements); code checks truth and
    measures the rendered page, and tells the model exactly what is still missing."""
    report = measure(cv)
    if log is not None:
        log.append({"slot": "first_look", "attempt": "before", "report": report})
    if report["ok"]:
        return cv, report
    held = next(b["text"] for b in cv["blocks"] if b["type"] == "title_line")
    target = cv["target"]
    heading = next(i for i, b in enumerate(cv["blocks"]) if b["type"] == "heading")
    allowed = allowed_skill_labels(cv, bank, context, ad_text)
    facts = first_look_facts(bank, context)
    source = truth_source(bank, profile, facts)
    achievements = [b["text"] for b in cv["blocks"] if b["type"] == "bullet"][:3]
    best, feedback = None, ""
    for attempt in range(attempts):
        user = "\n".join(
            [
                f"Job: {job['title']} at {job['company']}.",
                f"Held title (keep exactly): {held}",
                f"Job they are applying for: {target}",
                "",
                "The recruiter's scan of the top third checks three things:",
                f"1. '{target}' is visible: {'yes' if report['title'] else 'NO'}",
                f"2. at least two figures before Work Experience: found {report['numbers'] or 'none'}",
                f"3. at least five of these exact phrases: {', '.join(cv['requirements'])}",
                f"   found: {', '.join(report['matched']) or 'none'}; "
                f"missing: {', '.join(report['missing']) or 'none'}",
                "",
                "Current top of the CV:",
                f"Title line: {held}",
                f"Profile: {cv['blocks'][heading + 1]['text']}",
                "Achievements (fixed, cannot change): " + " / ".join(achievements),
                "",
                "Role history (years under each title are only what these dates allow):",
                *[f"- {line}" for line in role_timeline(profile)],
                "",
                "Confirmed facts (the only source of figures and claims):",
                *[f"- {fact}" for fact in facts],
                "",
                "Skills you may choose from (pick 8-12, most relevant first, exact wording):",
                "; ".join(allowed),
                "",
                "Write:",
                f"- title_line: '{held}' followed by ' · ' and the aim, naming '{target}'.",
                "- profile: 50-85 words, no 'I' or 'my', natural sentences; lead with the "
                "strongest figures (scale and totals first, e.g. projects delivered or revenue "
                "closed) from the facts and use the missing phrases only where a fact backs them.",
                "- skills: from the list above only.",
                "- skills_first: true if the skills line should sit above the achievements so "
                "more of the employer's phrases are seen in the first look.",
                feedback,
            ]
        )
        try:
            answer = llm.complete(
                provider, model, SYSTEM_FIRST_LOOK, user, temperature=0.5, seed=attempt,
                schema=FIRST_LOOK_SCHEMA,
            )
        except Exception as error:  # noqa: BLE001
            if log is not None:
                log.append({"slot": "first_look", "attempt": attempt, "problems": [str(error)]})
            continue
        title_line, text, skills, problems = first_look_answer(
            answer, held=held, target=target, allowed=allowed, source=source,
            company=job["company"], profile=profile,
        )
        if problems:
            if log is not None:
                log.append({"slot": "first_look", "attempt": attempt, "answer": answer,
                            "problems": problems})
            feedback = "\nYour last answer was rejected: " + "; ".join(problems) + ". Fix that."
            continue
        candidate = apply_first_look(cv, title_line, text, skills, bool(answer.get("skills_first")))
        report = measure(candidate)
        if log is not None:
            log.append({"slot": "first_look", "attempt": attempt, "answer": answer,
                        "report": report, "problems": []})
        if best is None or len(report["matched"]) > len(best[1]["matched"]):
            best = (candidate, report)
        if report["ok"]:
            return candidate, report
        feedback = (
            "\nThe page still fails the scan: "
            + ("target not visible; " if not report["title"] else "")
            + f"figures {report['numbers'] or 'none'}; still missing phrases: "
            + ", ".join(report["missing"])
            + ". Change the profile wording or skills to fix that, using only the facts."
        )
    return (best or (cv, report))
