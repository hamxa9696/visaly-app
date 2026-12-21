"""Sentence-by-sentence letters for small local models.

A 4B model writes well for one sentence and drifts over a paragraph. So code owns everything
except the wording of single sentences:

- the plan: every sentence's job, the facts it may use and the words it must keep exactly
  (figures, ranges, the current-role line, the company name);
- the length: the number of sentences is chosen to land inside the letter's word range;
- the checks: each sentence is checked on its own (truth, locks, its job, repetition);
- the fallback: a sentence that fails three tries is replaced by a plain one built straight
  from the facts, so a letter never fails and never contains an invented fact.

Every call is tiny: one plain-text sentence (no JSON), stopped at the first line break.
"""

import re


SYSTEM_SENTENCE = (
    "You write a cover letter one sentence at a time, in the first person, as the candidate. "
    "Plain, specific, confident English. Use only the facts given for the sentence. Keep every "
    "figure, range, name, title and year exactly as given. Never add numbers, names or tools "
    "that are not in the facts. No greetings, no thanks, no quotes around the sentence. "
    "Reply with the one sentence only."
)
WORDS = (14, 32)  # one sentence
NUMBER_WORD = (
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|a few|several)"
)
RANGE = re.compile(rf"\b{NUMBER_WORD}(?:\s+\w+)?\s+to\s+{NUMBER_WORD}(?:\s+\w+)?", re.I)
FIGURE = re.compile(
    r"(?:more than |over |about |nearly )?(?:US)?[$£€]?\d[\d,.]*\s?(?:[KkMm]\b|%|\+)?"
)


def crystals(text, limit=3):
    """The words a sentence must keep exactly: ranges ('one week to two months', 'four to
    five') and figures ('more than $2M', '30%'), as they stand in the facts."""
    found = [m.group(0).strip() for m in RANGE.finditer(text)]
    for m in FIGURE.finditer(text):
        value = m.group(0).strip().rstrip(".,")
        if re.fullmatch(r"(19|20)\d\d", value) or len(value) < 2:
            continue  # years are locked by role checks; single digits are rarely the point
        if not any(value in f for f in found):
            found.append(value)
    return found[:limit]


def _sentence(text):
    """'I did X.' from a fact written as 'Did X' / 'did X' / 'I did X'."""
    text = re.sub(r"\s+", " ", text).strip().rstrip(".;,")
    if not text:
        return ""
    first = text.split()[0]
    if first.lower() not in {"i", "my", "we", "our"} and re.fullmatch(r"[A-Za-z]+ed", first):
        text = "I " + first.lower() + text[len(first) :]
    return text[0].upper() + text[1:] + "."


STARTERS = {"i", "my", "we", "our", "the", "a", "an", "it", "this", "that", "they", "their",
            "clients", "client", "customers", "every", "each", "most", "all"}


def _result(text):
    """'Won the client's trust ...' (no subject) -> 'That won the client's trust ...'."""
    text = text.strip()
    if text and text.split()[0].lower() not in STARTERS:
        text = "That " + text[0].lower() + text[1:]
    return _sentence(text)


def plan(context, story_by_id):
    """[(paragraph, [task, ...]), ...]; a task is a dict: name, job, facts, must, fallback."""
    from . import tailor

    company, role = context["company"], context["role"]
    details = context["details"]
    current = context.get("current") or context["title"]
    outline = context["outline"]
    paragraphs = []

    def task(name, job, facts, must=(), fallback="", story="", aim=""):
        return {"name": name, "job": job, "facts": facts.strip(), "must": [m for m in must if m],
                "fallback": fallback, "story": story, "aim": aim}

    hook = [
        task(
            "need",
            f"Say, in your own words, who depends on a {role} at {company} and for what"
            + (f"; mention their {details[0]}" if details else "")
            + ". Do not talk about yourself yet.",
            f"Role: {role} at {company}. " + (f"From their ad: {details[0]}." if details else ""),
            [company],
            f"The {role} role at {company} is close to the work I do every day.",
            aim=" ".join([role, *details[:1]]),
        ),
        task(
            "me",
            "Say that this is the work you do now, naming your current role exactly.",
            f"Current role: {current}.",
            [current],
            f"That is my work now: I have been {current}.",
        ),
    ]
    paragraphs.append(("hook", hook))

    proof = []
    for point, requirement in outline["proof"]:
        story = story_by_id.get(point["label"], {})
        did = f"{story.get('action', '')}. {story.get('result', '')}"
        proof.append(
            task(
                "proof",
                f"Show how you meet this need: {tailor.gap_text(requirement)}. Say what you did "
                "and what came of it.",
                f"{story.get('situation', '')} I {did}",
                crystals(did),
                _sentence(f"I {story.get('action', '')}, and {story.get('result', '')}"),
                story=point["label"],
                aim=tailor.gap_text(requirement),
            )
        )
        meaning = point.get("means") or point.get("proves")
        lead = ("For the teams I work with, that means I can", "In practice, I can",
                "That is how I")[min(len(proof) // 2, 2)]
        if meaning:
            proof.append(
                task(
                    "meaning",
                    "In one sentence, say what this means for the people you work with.",
                    f"The point, as keywords (build your own sentence): {keywords(meaning)}",
                    (),
                    _sentence(f"{lead} {meaning}"),
                    story=point["label"],
                    aim=tailor.gap_text(requirement),
                )
            )
    paragraphs.append(("proof", proof))

    if outline["initiative"]:
        story = story_by_id.get(outline["initiative"][0]["label"], {})
        sid = outline["initiative"][0]["label"]
        paragraphs.append(
            (
                "initiative",
                [
                    task("situation", "Describe what was going wrong, briefly and concretely.",
                         story.get("situation", ""), crystals(story.get("situation", "")),
                         _sentence(story.get("situation", "")), story=sid),
                    task("action", "Say what you did about it, without being asked.",
                         f"I {story.get('action', '')}", crystals(story.get("action", "")),
                         _sentence(f"I {story.get('action', '')}"), story=sid),
                    task("result", "Say what changed because of it.",
                         story.get("result", ""), crystals(story.get("result", "")),
                         _result(story.get("result", "")), story=sid),
                ],
            )
        )

    # the candidate builds what others only sell: two or three of their own projects, by name
    projects = context.get("projects", [])[:2]
    if projects:
        names = [pr["name"] for pr in projects]
        builder = [
            task(
                "builder",
                "Say that beyond selling and delivering software you also build AI-enabled "
                f"systems yourself, naming {' and '.join(names)} exactly and what each does, "
                "in plain words.",
                " ".join(pr["what"] for pr in projects),
                names,
                _sentence(f"Beyond selling and delivering software, I also build AI-enabled "
                          f"systems myself, including {' and '.join(names)}"),
            ),
            task(
                "lesson",
                f"Say what building them has taught you that matters for a {role} at "
                f"{company}: how real teams adopt new technology, its limits, what makes "
                "people trust it.",
                "What the projects deal with, as keywords (build your own sentence): "
                + keywords(" ".join(pr["what"] for pr in projects)),
                (),
                "Building them myself shows me the practical side of adopting new technology, "
                "not only the commercial one.",
            ),
        ]
        paragraphs.append(("builder", builder))

    honest = [
        task("results", "State this commercial result, with its figures exactly as given.", fact,
             crystals(fact), _sentence(fact))
        for fact in context["transferable"][:2]
    ]
    gaps = context["map"]["gaps"]
    if gaps:
        gap = tailor.gap_text(gaps[0])
        honest.append(
            task(
                "gap",
                "In one plain sentence, say what you have not done yet. Name the skill, not a "
                "job title; do not apologise.",
                f"Not done yet: {gap}.",
                (),
                f"I have yet to work directly in {gap}.",
            )
        )
    for line in context["learning"][:1]:
        honest.append(
            task("learning", "Say what you did to close that gap, naming it exactly.", line,
                 crystals(line), _sentence(line))
        )
    paragraphs.append(("honest", honest))

    all_means = [p["means"] for p, _ in outline["proof"] if p.get("means")] or context["values"][:2]
    means = "; ".join(all_means)
    value = [
        task("early", "Say concretely what you would do early in the role.",
             f"What I would do, as keywords (build your own sentence): {keywords(means)}", (),
             _sentence(f"Early on, I would {all_means[0]}") if all_means else ""),
    ]
    # 'your X' only for the employer's own things: a tool the candidate also uses (Salesforce)
    # is not theirs to be helped with
    known = (context.get("source_text") or " ".join(context["experience"])).lower()
    ad_only = [d for d in details[1:] if d.lower() not in known][:2]
    theirs = [
        task("theirs", f"Finish the sentence: how that work would help their {d} (theirs, not "
             "yours).", f"Their {d}. What I would do, as keywords: {keywords(means)}", [d],
             f"I would bring the same discipline to your {d}.", aim=d)
        for d in ad_only
    ]
    for t_, d in zip(theirs, ad_only, strict=False):
        t_["fixed"] = f"For your {d}, "  # meets the 'theirs, not mine' rule by construction
    if theirs:
        theirs[0]["alts"] = theirs[1:]
        value.append(theirs[0])
    why = " ".join(filter(None, [context.get("company_fact"), *context["motivation"][:1]]))
    value.append(
        task("why", f"Say why you want to do this work at {company}: connect what {company} "
             "is (from the facts) to your reason.",
             why or f"Company: {company}.", [company, distinctive(context.get("company_fact"),
                                                                  company)],
             f"That is the work I want to do at {company}.",
             aim=context.get("company_fact") or "")
    )
    paragraphs.append(("value", value))

    # length is planned, not hoped for: estimate the letter from its fallback sentences (the
    # shortest it can be) and add sentences from the next story until it reaches the minimum
    minimum = tailor.style()["words"][0] + 15
    estimate = sum(len(t["fallback"].split()) for _, ts in paragraphs for t in ts)
    spare = [story_by_id.get(p["label"], {}) for p in outline["initiative"][1:]]
    spare += [s for s in story_by_id.values() if s not in spare
              and s.get("id") not in {p["label"] for p, _ in outline["proof"]}
              and s.get("id") not in {p["label"] for p in outline["initiative"][:1]}]
    extra = []
    for story in spare:
        if estimate >= minimum:
            break
        for name, job, field in (
            ("situation", "Briefly, another time something needed fixing.", "situation"),
            ("action", "Say what you did about it.", "action"),
            ("result", "Say what changed.", "result"),
        ):
            value = story.get(field, "")
            if not value:
                continue
            facts = f"I {value}" if field == "action" else value
            fallback = _result(value) if field == "result" else _sentence(facts)
            extra.append(task(name, job, facts, crystals(value), fallback, story=story.get("id", "")))
            estimate += len(fallback.split())
    if extra:
        at = next(i for i, (n, _) in enumerate(paragraphs) if n in ("honest", "value"))
        paragraphs.insert(at, ("initiative", extra))
    return paragraphs


GENERIC = {"successfully", "significant", "significantly", "various", "innovative", "strategic",
           "solutions", "leveraging", "leverage", "dynamic", "robust", "seamless", "seamlessly",
           "cutting-edge", "passionate", "driven", "excellence", "synergy", "proven", "ensuring",
           "ensure", "valuable", "key", "effectively", "efficiently", "utilize", "utilizing"}
CONTENT = re.compile(r"[a-z][a-z'-]{3,}")


def _employer(context):
    found = re.search(r" at (.+?)(?: since \d{4}|$)", context.get("current") or "")
    name = found.group(1) if found else ""
    return re.sub(r",?\s+(Inc|Ltd|LLC|GmbH|Corp|Co)\.?$", "", name).strip()


def openings(task, context, used):
    """Ways to start this sentence, built from this job and this candidate (company, the ad's
    own terms, the candidate's employer and role). Openings the recent letters or this letter
    already used are left out, so letters do not start sentences the same way."""
    company, details = context["company"], context["details"]
    employer = _employer(context)
    pool = {
        "need": [f"At {company}, "],
        "me": ["That is the work I do now: I have been "],
        "proof": [f"At {employer}, " if employer else ""],
        "meaning": ["For the customer, ", "In practice, "],
        "situation": ["On one project, "],
        "action": ["Rather than wait, "],
        "result": ["As a result, "],
        "results": ["On the commercial side, "],
        "gap": ["What I have not done yet is "],
        "learning": ["To close that gap, "],
        "early": [f"In my first months at {company}, "],
        "theirs": [f"For your {details[1]}, "] if len(details) > 1 else [],
        "why": [f"I want to do this work at {company} because "],
    }.get(task["name"], [])
    from . import style as stylecheck

    return [o for o in pool if o and stylecheck.opener(o + " x x x", 3) not in used]


def keywords(text):
    """'keep one shared view of milestones, risks and owners and raise slipping issues early'
    -> 'shared view · milestones · risks · owners · raise slipping issues early': the point
    without a sentence to copy, so the model has to build its own."""
    parts = re.split(r",|;|\band\b|\bso\b|\bwhile\b|\bbefore\b|\bthen\b", text or "")
    out = []
    for part in parts:
        words = re.findall(r"[\w$%'-]+", part)
        while words and words[0].lower() in KEY_STOP:  # trim only the edges: each chunk
            words = words[1:]  # stays a real phrase ('shared view of milestones'), so
        while words and words[-1].lower() in KEY_STOP:  # nothing broken can be copied
            words = words[:-1]
        if words:
            out.append(" ".join(words[:8]))
    return " · ".join(dict.fromkeys(out))


KEY_STOP = {"the", "a", "an", "of", "to", "for", "with", "in", "on", "at", "by", "i", "can",
            "one", "each", "every", "that", "this", "is", "are", "be", "it", "means", "same",
            "thing", "everyone", "there", "still", "time", "act", "keep", "my", "their"}


def distinctive(fact, company):
    """The term that makes this company itself ('security-first'), from the ad's company fact:
    a hyphenated term first, then a capitalised phrase that is not the company, then the
    longest word. Required in the 'why' sentence so it is about this company, not any."""
    if not fact:
        return ""
    text = re.sub(re.escape(company), "", fact, flags=re.I)
    for pattern in (r"\b[a-z]+(?:-[a-z]+)+\b", r"\b(?:[A-Z][a-z]+\s){1,2}[A-Z][a-z]+\b"):
        found = re.findall(pattern, text)
        if found:
            return found[0]
    words = [w for w in re.findall(r"[a-z]{7,}", text.lower()) if w not in KEY_STOP]
    return max(words, key=len) if words else ""


RHYTHM = (18, 26, 14, 22, 30, 16, 24, 12, 20)  # a natural short/long mix when no example exists


def rhythm(folder):
    """Sentence lengths of the candidate's own letter (voice examples), in order: new letters
    follow the candidate's natural short/long pattern instead of a flat 14-32 for all."""
    from pathlib import Path

    from . import style as stylecheck

    lengths = []
    for path in sorted((Path(folder) / "writer").glob("voice-example*.md")) if folder else []:
        for x in stylecheck.sentences(path.read_text("utf-8")):
            n = len(x.split())
            if 8 <= n <= 40:
                lengths.append(n)
    return tuple(lengths) if len(lengths) >= 6 else RHYTHM


def gold_words(folder):
    """Words the candidate uses in their own letter: never penalised as filler."""
    from pathlib import Path

    words = set()
    for path in sorted((Path(folder) / "writer").glob("voice-example*.md")) if folder else []:
        words |= set(re.findall(r"[a-z][a-z'-]+", path.read_text("utf-8").lower()))
    return words


def steering(task, context, earlier, gold):
    """What the maths layer gets for this sentence: words to lift (from this sentence's facts
    and this job's terms), filler to push down (minus words the candidate uses), and the
    letter's earlier phrases to block live."""
    terms = " ".join([task["facts"], task["aim"], *context["details"]]).lower()
    boost = {w for w in re.findall(r"[a-z][a-z'-]{4,}", terms) if w not in STOP | KEY_STOP}
    soften = GENERIC - gold
    must = " ".join(task["must"]).lower()
    block = []
    for x in earlier:
        words = x.split()
        for i in range(len(words) - 3):
            window = words[i : i + 4]
            flat = " ".join(window).lower()
            if re.search(r"\d", flat) or context["company"].lower() in flat or flat in must:
                continue
            if sum(w.lower().strip(",.") not in STOP for w in window) >= 2:
                block.append(window)
    return {"boost": sorted(boost), "soften": sorted(soften), "block": block}


def _copied(text, other, n=5):
    """Share of the sentence's words that sit in 5-word runs shared with `other`."""
    a, b = text.lower().split(), other.lower().split()
    runs = {tuple(b[i : i + n]) for i in range(len(b) - n + 1)}
    hit = set()
    for i in range(len(a) - n + 1):
        if tuple(a[i : i + n]) in runs:
            hit |= set(range(i, i + n))
    return len(hit) / max(1, len(a))


def score(text, task, context, fluency, earlier=(), target=None, gold=frozenset()):
    """Higher is better: natural (the model's own confidence), specific to this job (the ad's
    terms, the requirement this sentence answers) and to this candidate (their facts), and
    free of filler words and of pasted instructions."""
    words = set(CONTENT.findall(text.lower()))
    job_terms = set(CONTENT.findall(" ".join(
        [task["aim"], context["role"], context["company"], *context["details"]]).lower()))
    fact_terms = set(CONTENT.findall(task["facts"].lower()))
    value = max(fluency, -2.0) if fluency is not None else 0.0
    value += 0.12 * min(len(words & job_terms), 2) + 0.05 * min(len(words & fact_terms), 5)
    value -= 0.25 * sum(w.strip(",.") in GENERIC - set(gold) for w in text.lower().split())
    if target:  # close to this sentence's place in the candidate's own rhythm
        value -= 0.02 * abs(len(text.split()) - target)
    else:
        value -= 0.03 * max(0, len(text.split()) - 28)  # long sentences read as stuffed
    if _copied(text, task["facts"], 6) > 0.7:
        value -= 0.3  # a pasted fact, not a sentence
    if task["aim"] and _copied(text, task["aim"], 4) > 0.25:
        value -= 0.4  # the ad's wording pasted in: keyword stuffing, not fit
    if same_start(text, list(earlier)):
        value -= 0.2  # rhythm: prefer a version that starts differently, never at any cost
    return round(value, 3)


ABBREVIATIONS = {"inc", "ltd", "co", "corp", "llc", "plc", "dr", "mr", "ms", "st", "e.g", "i.e",
                 "u.s", "no", "vs", "etc"}


def clean(raw):
    """The first sentence of a model answer, without labels or quotes. 'Northwind Tech Inc. since
    2023' is one sentence: a full stop after an abbreviation does not end it."""
    text = re.sub(r"^\s*(?:sentence|answer)\s*:\s*", "", raw.strip(), flags=re.I)
    text = text.strip(" \"'“”")
    for end in re.finditer(r"[.!?](?=\s+[A-Z\"“]|\s*$)", text):
        before = re.findall(r"[\w.]+$", text[: end.start()])
        if before and before[0].lower().rstrip(".") in ABBREVIATIONS:
            continue
        return text[: end.end()].strip()
    return text.strip()


def _flat(text):
    return re.sub(r"\s+", " ", re.sub(r"\s*&\s*", " and ", text)).casefold()


def write(bank, profile, job, ad_text, *, provider, model, tries=3, log=None, bridges=None,
          history=(), banned=(), folder=None):
    """The letter as paragraphs, sentence by sentence. Never None: failed sentences fall back."""
    from . import crystalbank, llm
    from . import style as stylecheck
    from . import tailor

    avoid = stylecheck.stories_used_at(history, job["company"])
    context = tailor.letter_context(bank, profile, job, ad_text, bridges=bridges, avoid=avoid)
    context["stories"] = [p["label"] for p in tailor.outline_points(context)]
    context["current"] = tailor.current_role(profile, context["title"])
    source = tailor.truth_source(bank, profile, [*context["experience"], context["name"]])
    locks = tailor.fact_locks(profile)
    story_by_id = {s["id"]: s for s in bank["stories"]}
    context["source_text"] = source
    system = "\n".join(
        [SYSTEM_SENTENCE, f"CANDIDATE: {context['name']}, {context['current']}.",
         *[f"- {fact}" for fact in context["experience"]],
         f"ROLE: {context['role']} at {context['company']}."]
    )
    entries = crystalbank.load(folder)
    gold = gold_words(folder)
    pattern = [min(32, max(10, n)) for n in rhythm(folder)]
    recent_openers = {stylecheck.opener(x, 3) for letter in list(history)[-5:]
                      for para in letter.get("paragraphs", []) for x in stylecheck.sentences(para)}
    written, fallbacks, chosen, counter = [], 0, [], [0]

    def attempt(t, earlier, para):
        """Best passing sentence for task t, or None: round 1 = three versions (own start,
        openings from this job, or a crystal to adapt); round 2 = two plain retries."""
        used = recent_openers | {stylecheck.opener(x, 3) for x in earlier}
        crystal = crystalbank.find(entries, t["name"], t["story"], job["company"])
        target = t.get("target", 20)
        if t["name"] == "me":
            target = len(t["must"][0].split()) + 8 if t["must"] else target
        base = [
            f"The letter so far ends: {' '.join(earlier[-2:])}" if earlier else "",
            f"Task: {t['job']}",
            f"Facts for this sentence: {t['facts']}",
            f"Fit it to this job (in your own words): {t['aim']}"
            if t["aim"] and t["name"] in ("need", "proof", "theirs") else "",
            ("Use these words exactly: " + "; ".join(f'"{m}"' for m in t["must"]))
            if t["must"] else "",
        ]
        if t.get("fixed"):
            starts = [t["fixed"]] * 3
        else:
            starts = [""] + (openings(t, context, used) if provider == "mlx" else [])[:2]
        tries_ = [(o, "") for o in starts]
        if crystal and not t.get("fixed"):
            tries_ = tries_[:2] + [("", crystal)]
        while len(tries_) < 3:
            tries_.append(("", ""))
        steer = steering(t, context, earlier, gold) if provider == "mlx" else None
        best, feedback = None, ""
        for round_ in range(2):
            for opening, before in tries_:
                extra = (f"A sentence you wrote for another job on this story (write a new "
                         f"one fitted to this job; do not copy it): {before}") if before else ""
                start = (f"Begin the sentence with: {opening}"
                         if opening and provider != "mlx" else "")
                user = "\n".join(filter(None, [*base, extra, start,
                                  f"One sentence, about {target} words.{feedback}"]))
                llm.LAST_SCORE = None
                n = counter[0]
                counter[0] += 1
                try:
                    raw = llm.sentence(provider, model, system, user, seed=n, opening=opening,
                                       steer=steer)
                    text = tailor.strip_banned(clean(raw))
                    problems = check(text, t, context, source, locks, ad_text, job["company"],
                                     earlier)
                    if before and _copied(text, before) > 0.5:
                        problems.append("copies the earlier sentence; write a new one")
                    if t["aim"] and t["name"] != "theirs" and _copied(text, t["aim"], 4) > 0.3:
                        problems.append("pastes the ad's wording; say it in your own words")
                    if opening and not text.lower().startswith(opening.lower().strip()[:12]):
                        problems.append(f"must begin with: {opening.strip()}")
                    elif opening and re.match(r"\s*[\d'’(]", text[len(opening):]):
                        problems.append("the opening must flow into the sentence")
                except Exception as error:  # noqa: BLE001 — a broken try is a failed try
                    text, problems = "", [f"model error: {error}"]
                value = None if problems else score(text, t, context, llm.LAST_SCORE, earlier,
                                                    target=target, gold=gold)
                if log is not None:
                    log.append({"slot": f"letter:{para}:{t['name']}", "attempt": n,
                                "opening": opening, "crystal": bool(before), "text": text,
                                "problems": problems, "score": value, "target": target})
                if value is not None and (best is None or value > best[0]):
                    best = (value, text)
                elif problems and not feedback:
                    feedback = " An earlier try was rejected: " + "; ".join(problems[:3]) + "."
            if best:
                break
            tries_ = [(t["fixed"], "")] * 2 if t.get("fixed") else [("", ""), ("", "")]
        return best

    index = 0
    for para, tasks in plan(context, story_by_id):
        sentences = []
        for t in tasks:
            t["target"] = pattern[index % len(pattern)]
            index += 1
            earlier = [*(x for p in written for x in p[1]), *sentences]
            best, used_task = attempt(t, earlier, para), t
            for alt in t.get("alts", []):  # e.g. the ad's next detail, if this one would not go
                if best:
                    break
                alt["target"] = t["target"]
                best, used_task = attempt(alt, earlier, para), alt
            if best:
                done = best[1]
                chosen.append({"para": para, "name": t["name"], "story": t["story"], "text": done,
                               "source": "model"})
            else:
                done, fallbacks = t["fallback"], fallbacks + 1
                if tailor.truth_problems(done, source, ad_text, job["company"], context["details"]):
                    done = ""  # a fallback is built from facts; if a check objects, drop it
                elif t["name"] in ("meaning", "early") and letter_wide(
                    done, {**t, "facts": ""}, earlier
                ):
                    done = ""  # a plain restatement of a point already made: leave it out
                if log is not None:
                    log.append({"slot": f"letter:{para}:{t['name']}", "attempt": "fallback",
                                "text": done, "problems": []})
            del used_task
            if done:
                sentences.append(done)
        written.append((para, sentences))
    context["chosen"] = chosen
    paragraphs = [" ".join(s) for _, s in written if s]
    problems = tailor.letter_problems(paragraphs, source, ad_text, job["company"],
                                      context["details"])
    if log is not None:
        log.append({
            "slot": "letter", "attempt": "assembled", "text": paragraphs, "problems": problems,
            "fallback_sentences": fallbacks,
            "style": stylecheck.problems(
                paragraphs, history=list(history), facts=source,
                bridges=tailor.bridge_lines(context), details=context["details"],
                outline=tailor.outline_points(context), banned=banned),
        })
    return paragraphs, context, problems


def check(text, task, context, source, locks, ad_text, company, earlier):
    """One sentence: its length, its exact words, truth, locks, its job, no repeats."""
    from . import tailor

    words = len(text.split())
    if not text:
        return ["empty"]
    problems = []
    if not WORDS[0] * 0.6 <= words <= WORDS[1] * 1.4:
        problems.append(f"{words} words, needs {WORDS[0]}-{WORDS[1]}")
    missing = [m for m in task["must"] if _flat(m) not in _flat(text)]
    if missing:
        problems.append("must contain exactly: " + "; ".join(f'"{m}"' for m in missing))
    problems += tailor.truth_problems(text, source, ad_text, company, context["details"])
    problems += tailor.lock_problems(text, source, locks)
    if task["name"] == "gap":
        problems += tailor.paragraph_problems("honest", text, context)
    if task["name"] == "why":
        problems += tailor.paragraph_problems("value", text, context)
    grams = lambda s: {" ".join(w) for w in zip(*(s.lower().split()[i:] for i in range(5)))}  # noqa: E731
    seen = set().union(*(grams(s) for s in earlier)) if earlier else set()
    if grams(text) & seen:
        problems.append("repeats words from an earlier sentence; say something new")
    problems += letter_wide(text, task, earlier)
    problems += grammar(text)
    return problems


def grammar(text):
    """Cheap grammar guards for what small models break most: a sentence (or the part after
    an opening like 'To close that gap,') that starts with a verb and no subject."""
    body = re.sub(r"^[^,]{1,40},\s+", "", text) if "," in text[:42] else text
    first = (re.findall(r"[A-Za-z']+", body) or [""])[0]
    if re.fullmatch(r"[A-Za-z]+ed", first) and first.lower() not in {"united", "need", "based"}:
        return [f"starts with '{first}' and no subject; say who did it (I ...)"]
    if first in {"Ran", "Won", "Led", "Built", "Grew", "Sold", "Drove", "Took"}:
        return [f"starts with '{first}' and no subject; say who did it (I ...)"]
    return []


STOP = {"the", "and", "a", "an", "of", "to", "for", "with", "in", "on", "at", "by", "from", "so",
        "that", "this", "it", "is", "are", "was", "be", "as", "or", "my", "our", "their", "your",
        "each", "every", "before", "after", "i", "we", "they", "same", "thing", "means"}


def _key_phrases(text):
    """Three content words in a row ('scope milestones acceptance'), stopwords skipped: the
    phrases a reader notices when a letter says them twice."""
    words = [w for w in re.findall(r"[a-z][a-z'-]+", text.lower()) if w not in STOP]
    return {" ".join(words[i : i + 3]) for i in range(len(words) - 2)}


def letter_wide(text, task, earlier):
    """Checks against the whole letter so far, not just this sentence: a key phrase said
    already, a bridge line pasted instead of put in new words, and a third sentence in a row
    that starts with the same word."""
    problems = []
    said = set().union(*(_key_phrases(x) for x in earlier)) if earlier else set()
    again = sorted(_key_phrases(text) & said)
    if again and task["name"] not in ("me",):
        problems.append(f"the letter already said '{again[0]}'; make a different point")
    if task["name"] in ("meaning", "early", "theirs") and _copied(text, task["facts"], 5) > 0.4:
        problems.append("puts the point in the same words as the notes; say it your own way")
    return problems


def _first(text):
    return (re.findall(r"[A-Za-z']+", text) or [""])[0].lower()


def same_start(text, earlier):
    """A third sentence in a row starting with the same word (scored down, not rejected:
    'I have not yet ...' is often the honest way to say it)."""
    return len(earlier) >= 2 and _first(text) == _first(earlier[-1]) == _first(earlier[-2])
