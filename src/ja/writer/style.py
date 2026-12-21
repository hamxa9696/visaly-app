"""Anti-rigidity checks for letters: code only, no model.

Truth checks (tailor.truth_problems) reject a draft. These checks only score it: every draft that
is true gets a style penalty, and the most natural one wins. A style problem never sends a letter
to the fallback writer, which would be more rigid still.

History: each letter the writer keeps is stored in writer/history/ (0600), so new letters can be
compared with the candidate's earlier ones and phrases that turn into habits get banned.
"""

import itertools
import json
import re
import statistics
import time
from collections import Counter
from pathlib import Path

import yaml

from . import compose

WORD = re.compile(r"[a-z']+")
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'(])")


def tokens(text):
    return WORD.findall(text.casefold())


def sentences(text):
    return [s for s in SENTENCE.split(text.strip()) if s]


def fact_mask(toks, facts, k=5):
    """True for each token that is part of the candidate's own fact wording (k words at a time)."""
    own = tokens(facts)
    grams = {tuple(own[i : i + k]) for i in range(len(own) - k + 1)}
    masked = [False] * len(toks)
    for i in range(len(toks) - k + 1):
        if tuple(toks[i : i + k]) in grams:
            masked[i : i + k] = [True] * k
    return masked


def shared_runs(text, other, n, facts="", k=5):
    """Runs of n words the text shares with `other`, ignoring the candidate's fact wording
    (any k words in a row that also appear in the facts)."""
    toks = tokens(text)
    masked = fact_mask(toks, facts, k)
    theirs = tokens(other)
    grams = {tuple(theirs[i : i + n]) for i in range(len(theirs) - n + 1)}
    return [
        " ".join(toks[i : i + n])
        for i in range(len(toks) - n + 1)
        if not any(masked[i : i + n]) and tuple(toks[i : i + n]) in grams
    ]


def opener(paragraph, n=3):
    return " ".join(tokens(paragraph)[:n])


# --------------------------------------------------------------------------- history


def history_dir(folder):
    return Path(folder) / "writer" / "history"


def load_history(folder):
    """Earlier letters, oldest first, plus the candidate's own voice examples (as letters)."""
    out = []
    root = history_dir(folder)
    if root.is_dir():
        for path in sorted(root.glob("*.json")):
            out.append(json.loads(path.read_text("utf-8")))
    for path in sorted((Path(folder) / "writer").glob("voice-example*.md")):
        paragraphs = [p.strip() for p in path.read_text("utf-8").split("\n\n") if p.strip()]
        out.insert(0, {"job": path.stem, "company": "", "stories": [], "paragraphs": paragraphs})
    return out


def remember(folder, job, paragraphs, stories):
    root = history_dir(folder)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = root / f"{stamp}-{job['id'] if 'id' in job else job.get('external_id', 'job')}.json"
    record = {
        "job": job.get("id") or job.get("external_id"),
        "company": job["company"],
        "role": job["title"],
        "stories": stories,
        "paragraphs": paragraphs,
        "at": stamp,
    }
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False), "utf-8")
    path.chmod(0o600)
    return path


def banned_phrases(folder):
    """Phrases the weekly style review banned (writer/style-banned.yaml)."""
    path = Path(folder) / "writer" / "style-banned.yaml"
    if not path.is_file():
        return []
    return [
        p.casefold() for p in (yaml.safe_load(path.read_text("utf-8")) or {}).get("phrases", [])
    ]


def habit_phrases(history, facts="", n=4, share=0.25, minimum=4):
    """4-word phrases found in more than `share` of earlier letters (needs `minimum` letters)."""
    if len(history) < minimum:
        return set()
    counts = Counter()
    for letter in history:
        toks = tokens(" ".join(letter["paragraphs"]))
        masked = fact_mask(toks, facts)
        grams = {
            tuple(toks[i : i + n])
            for i in range(len(toks) - n + 1)
            if not any(masked[i : i + n])
            and len(compose.content_words(" ".join(toks[i : i + n]))) >= 1
        }
        counts.update(grams)
    return {" ".join(g) for g, c in counts.items() if c / len(history) > share}


def stories_used_at(history, company):
    """Stories already used in letters to this company: the next letter there should rotate."""
    return {s for letter in history if letter.get("company") == company for s in letter["stories"]}


# --------------------------------------------------------------------------- the checks


def problems(paragraphs, *, history, facts, bridges=(), details=(), outline=(), banned=()):
    """Style problems in a letter (empty = reads like a person and is tailored). Each is phrased
    as an instruction, so it can go straight back to the model."""
    text = "\n\n".join(paragraphs)
    out = []
    recent = history[-10:]

    # 1. memory of past letters: no 6-word run shared with an earlier letter (facts aside)
    for letter in history:
        runs = shared_runs(text, " ".join(letter["paragraphs"]), 6, facts)
        if runs:
            out.append(f"reuses wording from an earlier letter: '{runs[0]}'; say it differently")
            break

    # 2. habits: phrases in many earlier letters, and phrases the style review banned
    lower = " ".join(tokens(text))
    habits = sorted(
        p for p in habit_phrases(history, facts) | set(banned) if f" {p} " in f" {lower} "
    )
    if habits:
        out.append(f"overused phrases {habits[:3]}; find fresh wording")

    # 3. fresh openings: first sentence and paragraph openers differ from recent letters
    old_openers = {opener(p) for letter in recent for p in letter["paragraphs"]}
    same = [opener(p) for p in paragraphs if opener(p) in old_openers]
    if same:
        out.append(f"paragraphs open like earlier letters ({same[:2]}); open them differently")
    if recent and paragraphs:
        first = (
            " ".join(tokens(sentences(paragraphs[0])[0])[:5]) if sentences(paragraphs[0]) else ""
        )
        if any(
            first == " ".join(tokens(l["paragraphs"][0])[:5]) for l in recent if l["paragraphs"]
        ):
            out.append("the first sentence starts like an earlier letter; write a new hook")

    # 5. rhythm: varied sentence length, at most two sentences in a row starting with "I"
    sents = [s for p in paragraphs for s in sentences(p)]
    lengths = [len(tokens(s)) for s in sents]
    if len(lengths) >= 5 and statistics.pstdev(lengths) < 4:
        out.append("sentences are all the same length; mix short and long ones")
    firsts = [(tokens(s) or [""])[0] for s in sents]
    run = best = 1
    for a, b in itertools.pairwise(firsts):
        run = run + 1 if a == b else 1
        best = max(best, run)
    if best >= 3:
        out.append("three or more sentences in a row start with the same word; vary them")

    # 6. checklist cadence: the same two-word sentence start used twice or more
    starts = Counter(" ".join(tokens(s)[:2]) for s in sents if len(tokens(s)) > 3)
    repeated = [s for s, c in starts.items() if c >= 2 and s not in {"i have", "i am"}]
    if len(repeated) >= 2 or any(starts[s] >= 3 for s in repeated):
        out.append(f"sentences repeat the same opening ({repeated[:2]}); it reads like a checklist")

    # 7. no phrase repeated inside the letter (facts aside)
    toks = tokens(text)
    masked = fact_mask(toks, facts)
    grams = Counter(
        tuple(toks[i : i + 4])
        for i in range(len(toks) - 3)
        if not any(masked[i : i + 4]) and len(compose.content_words(" ".join(toks[i : i + 4]))) >= 2
    )
    twice = [" ".join(g) for g, c in grams.items() if c >= 2]
    if twice:
        out.append(f"repeats '{twice[0]}' within the letter")

    # 8. bridges rephrased, not pasted
    for line in bridges:
        runs = shared_runs(text, line, 8)
        if runs:
            out.append(f"pastes the outline ('{runs[0]}'); put the point in your own words")
            break

    # 9. tailored: at least two details from this ad, one of them in the opening paragraph
    if details:
        hits = [d for d in details if d.casefold() in text.casefold()]
        if len(hits) < min(2, len(details)):
            out.append(f"use at least two details from this ad, e.g. {list(details)[:4]}")
        stuffed = [
            s for s in sentences(text) if sum(d.casefold() in s.casefold() for d in details) >= 3
        ]
        if stuffed:
            out.append(
                "three or more ad names in one sentence reads like keyword stuffing; spread them"
            )
        if paragraphs and not any(d.casefold() in paragraphs[0].casefold() for d in details):
            out.append("the opening paragraph could go to any company; use a detail from this ad")

    # 10. the outline is covered (content fixed, form free)
    for point in outline:
        words = compose.content_words(point["evidence"])
        if len(words & compose.content_words(text)) < min(3, len(words)):
            out.append(f"the outline point '{point['label']}' is missing")
    return out
