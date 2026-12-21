"""The job analysis Visaly does before anyone writes: the nuance decisions, made in code.

A small local model writes well to a clear plan and badly when it must work out what matters, so
the plan settles the decisions and every writer (local or cloud) receives them:
- angle: which kind of job this is, and what leads;
- positioning: the one claim this letter argues (the candidate's thesis, seen through the angle);
- stories: which of the candidate's stories to tell, rotating away from ones already sent to this
  company or used in the last few letters;
- gap: the honest "not yet", chosen to be minor (scale, sector, product, sales model), never the
  role's core function;
- opening: start from the candidate, never by restating the ad;
- avoid: phrases the candidate's earlier letters overuse.
"""

import re
from pathlib import Path

import yaml

from . import compose

OPENINGS = (
    "a question about the employer's problem that the candidate genuinely cares about, answered "
    "through their own experience",
    "the candidate's path (education entrepreneur -> international technology sales and delivery "
    "-> building AI systems) and why it leads to this job",
    "one concrete moment from the candidate's work that shows the problem this employer solves",
)


OPENING_KINDS = dict(zip(("question", "path", "moment"), OPENINGS, strict=True))
PATH_WORDS = re.compile(r"\b(?:began|started|career|path|journey|moved|moving|went from|"
                        r"first job)\b",
                        re.IGNORECASE)
MISSION_WORDS = ["nonprofit", "nonprofits", "non-profit", "charity", "charities", "social impact",
                 "beneficial", "underserved", "under-served", "public good", "humanitarian",
                 "global health", "education", "educators", "mission-driven", "civil society",
                 "social good", "equity", "access to"]
TEACHING = re.compile(r"\b(?:students?|education|fellowship|teach\w*|school\w*|learners?)\b",
                      re.IGNORECASE)


def opening_kind(letter):
    """How an earlier letter opened: 'question', 'path' or 'moment'."""
    if letter.get("opening") in OPENING_KINDS:
        return letter["opening"]
    paragraphs = letter.get("paragraphs") or []
    if not paragraphs:
        return None
    first = re.split(r"(?<=[.!?])\s+", paragraphs[0])[0]
    if first.rstrip().endswith("?"):
        return "question"
    return "path" if PATH_WORDS.search(first) else "moment"


def pick_opening(history, mission=False):
    """One kind of opening: the one least used in the last four letters (all employers), never
    the last letter's; ties go to the job's natural order. The same opening every time reads
    like a template."""
    order = ["path", "moment", "question"] if mission else ["moment", "question", "path"]
    recent = [k for k in (opening_kind(h) for h in history[-4:]) if k]
    choices = [k for k in order if not recent or k != recent[-1]]
    return min(choices, key=lambda k: (recent.count(k), order.index(k)))


def is_mission(ad_text):
    """The employer works for social good (nonprofits, education, access)."""
    return hits(MISSION_WORDS, core_ad(ad_text)) >= 3


def angles():
    from ..market import skill_root

    return yaml.safe_load((skill_root() / "standards/writer/angles.yaml").read_text("utf-8"))[
        "angles"]


def hits(words, text):
    text = f" {(text or '').casefold()} "
    return sum(len(re.findall(rf"(?<![\w-]){re.escape(w.casefold())}(?![\w-])", text))
               for w in words)


def core_ad(ad_text, limit=5000):
    """The ad without legal, pay and benefits boilerplate (it is not the job)."""
    found = BOILERPLATE.search(ad_text)
    return (ad_text[: found.start()] if found and found.start() > 800 else ad_text)[:limit]


BOILERPLATE = re.compile(
    r"\n\s*(?:the annual compensation|annual salary|compensation|logistics|benefits|"
    r"how we're different|come work with us|your safety matters|for roles performing work in "
    r"california|equal opportunity|we encourage you to apply even|guidance on candidates)",
    re.IGNORECASE,
)


HANDS_ON = "hands_on"  # the angle of every hands-on job, and of no other


def pick_angle(job, ad_text):
    """The job type. A title that names one decides; the ad breaks ties. Returns (key, angle)."""
    from . import roles  # noqa: PLC0415

    everything = angles()
    if roles.of(job) == "blue" and HANDS_ON in everything:
        return HANDS_ON, everything[HANDS_ON]  # hands-on work: the blue-collar director's angle
    table = {k: a for k, a in everything.items() if k != HANDS_ON}
    title = {key: hits(a["words"], job["title"]) for key, a in table.items()}
    best = max(title.values())
    shortlist = [key for key in table if title[key] == best]  # every angle when the title is silent
    key = max(shortlist, key=lambda k: hits(table[k]["words"], core_ad(ad_text)))
    return key, table[key]


def thesis(folder):
    """The candidate's own one-line positioning (writer/letter-style.yaml `thesis`)."""
    path = Path(folder) / "writer" / "letter-style.yaml" if folder else None
    if path and path.is_file():
        found = (yaml.safe_load(path.read_text("utf-8")) or {}).get("thesis")
        if found:
            return " ".join(str(found).split())
    return ""


def story_text(story):
    return " ".join(str(story.get(k, "")) for k in ("situation", "action", "result"))


def used_stories(paragraphs, stories):
    """Story ids a letter actually told: most of a story's distinctive words appear in one
    paragraph."""
    found = []
    for story in stories:
        words = compose.content_words(story_text(story))
        if len(words) < 4:
            continue
        best = max((len(words & compose.content_words(p)) / len(words) for p in paragraphs),
                   default=0)
        if best >= 0.3:
            found.append(story["id"])
    return found


def rank_stories(bank, job, ad_text, angle, family, history, limit=4):
    """Stories for this job, best first, and the ones to leave out (already sent here)."""
    company = job["company"]
    sent_here = [letter for letter in history if letter.get("company") == company][-2:]
    at_company = {s for letter in sent_here for s in letter.get("stories", [])}
    if len(bank["stories"]) - len(at_company) < 6:  # keep enough to choose from: rotate only
        at_company = set(sent_here[-1].get("stories", [])) if sent_here else set()  # the last
    recent = {s for letter in history[-3:] for s in letter.get("stories", [])}
    ad = compose.content_words(core_ad(ad_text))

    def score(story):
        text = story_text(story)
        return (hits(angle["words"], text) * 2
                + len(compose.content_words(text) & ad) * 0.5
                + (2 if family in story.get("families", []) else 0)
                - (1.5 if story["id"] in recent else 0))

    fresh = [s for s in bank["stories"] if s["id"] not in at_company]
    chosen = sorted(fresh, key=score, reverse=True)[:limit]
    left_out = [s for s in bank["stories"] if s["id"] in at_company]
    return chosen, left_out


def minor_gaps(gaps, job, angle):
    """The listed gaps, least core first: one naming the job's title or main function is a bad
    'not yet' (it says the candidate cannot do the job)."""
    title = compose.content_words(job["title"])

    def coreness(gap):
        return 3 * len(compose.content_words(gap) & title) + hits(angle["words"], gap)

    return sorted(gaps, key=coreness)


def limit_of(chosen):
    return max(len(chosen), 4)


def build(folder, bank, job, ad_text, context, history, banned=()):
    """The plan for one application (a dict any writer can follow)."""
    key, angle = pick_angle(job, ad_text)
    chosen, left_out = rank_stories(bank, job, ad_text, angle, context.get("family", "bd"),
                                    history)
    mission = is_mission(ad_text)
    if mission:  # the candidate's education work is the heart of the case here, so it leads
        teaching = [s for s in bank["stories"] if TEACHING.search(story_text(s))
                    and s not in left_out]
        chosen = (teaching[:1] + [s for s in chosen if s not in teaching[:1]])[:limit_of(chosen)]
    gaps = minor_gaps(context["map"]["gaps"], job, angle)
    from .style import habit_phrases

    own_words = " ".join([*(story_text(s) for s in bank["stories"]),
                          *(f.get("description") or f.get("text", "") for f in bank["facts"]),
                          *(v.get("text", "") for v in bank.get("values", [])),
                          *(m.get("text", "") for m in bank.get("motivation", [])),
                          *(i.get("shown_as") or "" for i in bank.get("inferences", []))])
    from .style import tokens

    texts = [(h.get("company") or h.get("job") or n,
              f' {" ".join(tokens(" ".join(h.get("paragraphs") or [])))} ')
             for n, h in enumerate(history)]

    def employers(phrase):  # a habit shows across employers, not in reruns of one job
        return len({who for who, text in texts if f" {phrase} " in text})

    habits = [p for p in habit_phrases(history, own_words) if employers(p) >= 3]
    habits.sort(key=lambda p: (-employers(p), p))
    kept = []
    for phrase in habits:  # one fragment per overused passage
        if not any(len(set(phrase.split()) & set(k.split())) >= 3 for k in kept):
            kept.append(phrase)
    avoid = [*sorted(set(banned)), *kept][:10]
    kind = pick_opening(history, mission)
    lead = angle["lead"] + (
        " This employer works for social good: if the candidate's facts show their own work for "
        "a similar cause, lead with it and why it matters to them; it is their strongest reason, "
        "so never spend it as the 'not yet'. If the facts show none, invent none."
        if mission else "")
    own = thesis(folder)
    focus = angle["label"].lower()
    return {
        "angle": key,
        "angle_label": angle["label"],
        "lead": lead,
        "mission": mission,
        "opening": kind,
        "positioning": (
            "the candidate's real experience of organising people and keeping work moving, told "
            "in hands-on terms" if key == HANDS_ON  # their office thesis is not the lead here
            else f"{own}, shown through {focus}" if own
            else f"the candidate's strongest experience in {focus}"),
        "stories": [{"id": s["id"], "story": story_text(s)} for s in chosen],
        "do_not_use": [s["id"] for s in left_out],
        "do_not_use_text": [story_text(s)[:90] for s in left_out],
        "gap": gaps[0] if gaps else "",
        "openings": [OPENING_KINDS[kind]],
        "avoid_phrases": avoid,  # for the record; the history check enforces them
        "all_projects": bool(angle.get("all_projects")),
        "angle_words": angle["words"],
    }
