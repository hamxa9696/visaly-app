"""The two writers: a white-collar and a blue-collar HR director (standards/writer/roles.yaml).

Every job is written by one of them, chosen by the kind of job its title names, the same way
the job lists sort jobs (places.collar_of): hands-on work gets the blue-collar director, every
other job the white-collar one. Both guides sit in the fixed part of each writing call (the
same text on every call, so a host reuses it from its cache), and each job names its writer.
"""

import re
from functools import lru_cache

import yaml

from ..market import skill_root

KINDS = ("white", "blue")
# hands-on work the job lists leave out (it asks for a licence or a trade) but a candidate may
# still apply to: written by the blue-collar director too
HANDS_ON = re.compile(
    r"\b(drivers?|forklift|hgv|lgv|courier|delivery (rider|operative|associate|assistant)|chauffeur|operatives?|operators?|"
    r"technicians?|mechanics?|electricians?|plumbers?|carpenters?|joiners?|welders?|fitters?|"
    r"painters?|decorators?|bricklayers?|roofers?|plasterers?|installers?|engineer on site|"
    r"chefs?|cooks?|baristas?|bartenders?|waiters?|waitress|servers?|kitchen|catering|"
    r"care (assistant|worker|giver)|carers?|support worker|healthcare assistant|"
    r"security (officer|guard)|door ?supervisor|caretaker|porters?|handyman|maintenance|"
    r"store assistant|shop assistant|sales assistant|retail assistant|crew member|team member|"
    r"picker|loader|stacker|machinist|production|shift (lead|leader|supervisor|manager)|"
    r"site (supervisor|manager)|foreman|forewoman|yard)\b", re.IGNORECASE)
# titles that are office work even when they name hands-on fields
OFFICE = re.compile(r"\b(coordinator|analyst|administrator|planner|consultant|account|sales "
                    r"(executive|manager|representative)|recruiter|marketing|software|data|"
                    r"project manager|product)\b", re.IGNORECASE)


@lru_cache(maxsize=1)
def _load():
    return yaml.safe_load((skill_root() / "standards/writer/roles.yaml").read_text("utf-8"))["roles"]


def role(kind):
    return _load()[kind if kind in KINDS else "white"]


def of(job):
    """'blue' for a hands-on job, else 'white'."""
    from ..web.places import collar_of  # noqa: PLC0415

    title = str((job or {}).get("title") or "")
    try:
        if collar_of(title) == "blue":
            return "blue"
    except Exception:  # noqa: BLE001, S110 - an unreadable title: the words alone decide
        pass
    return "blue" if HANDS_ON.search(title) and not OFFICE.search(title) else "white"


def words(kind, style):
    """The letter's word range: the candidate's own length (Settings), else the standard. Both
    writers write the same length; only how they write differs."""
    return list(style["words"])


def paragraphs(kind, style):
    return list(style.get("paragraphs", role(kind)["letter_paragraphs"]))


SLACK = (0.85, 1.1)  # a letter this much shorter or longer than asked is still kept


def shape(low, high, p_low, p_high):
    """The length in the terms models keep to: paragraphs of whole sentences. Asked for a word
    count, Claude and Codex wrote 281-318 words for every one of 60 letters asked for 540-640
    (and each was written again); asked for paragraphs and sentences they come close."""
    middle = round((low + high) / 2 / 5) * 5
    paras = max(p_low, min(p_high, round(middle / 80)))
    return (f"About {middle} words of body text: {paras} paragraphs (between {p_low} and "
            f"{p_high}) of 3-5 full sentences each, about {round(middle / paras / 5) * 5} words a "
            "paragraph. Count before answering.")


def keeps(count, low, high):
    """A letter of `count` words is kept: within the asked range give or take SLACK."""
    return low * SLACK[0] <= count <= high * SLACK[1]


def guide(style):
    """Both writers, for the fixed part of every writing call."""
    lines = ["TWO WRITERS (each job below names the one who writes it; both use only the "
             "candidate's facts, never invent, and follow every rule below):"]
    for kind in KINDS:
        r = role(kind)
        low, high = words(kind, style)
        p_low, p_high = paragraphs(kind, style)
        lines += [
            "", f"{r['name'].upper()} ({kind}):",
            f"- Who: {r['who']}",
            f"- Leads with: {r['lead_with']}",
            f"- Letter: {shape(low, high, p_low, p_high)} Arc: {r['letter_arc']}",
            f"- CV: {r['cv']}",
        ]
        if r.get("words_to_avoid"):
            lines.append(f"- Never uses: {', '.join(r['words_to_avoid'])}.")
    return "\n".join(lines)


def for_job(kind, style):
    r = role(kind)
    low, high = words(kind, style)
    p_low, p_high = paragraphs(kind, style)
    line = (f"- Writer: {r['name']} ({kind}). {shape(low, high, p_low, p_high)} Lead with what "
            "this writer leads with.")
    if kind == "blue":  # the plan's angle and positioning are built for office work
        line += (" Where the angle, lead or positioning below speak of office work, this writer's "
                 "way wins: keep the plan's stories and facts, told in hands-on terms.")
    return line
