"""Each finished application kept as a lesson, for training a model elsewhere later.

writer/lessons/lessons.jsonl, one JSON object per line (private, 0600): the compact input a
student model would see (job, Visaly's plan, the matching facts), the accepted output, the
rejected drafts with the reasons they failed, and room for the candidate's rating and edit.
Nothing here trains anything on this machine.
"""

import json
import threading
import time
from pathlib import Path


def path(folder):
    return Path(folder) / "writer" / "lessons" / "lessons.jsonl"


_SAVING = threading.Lock()


def save(folder, record):
    target = path(folder)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    record = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "rating": None, "edit": None, **record}
    with _SAVING, target.open("a", encoding="utf-8") as out:  # jobs written side by side
        out.write(json.dumps(record, ensure_ascii=False) + "\n")
    target.chmod(0o600)
    return target


def load(folder):
    target = path(folder)
    if not target.is_file():
        return []
    return [json.loads(line) for line in target.read_text("utf-8").splitlines() if line.strip()]


def annotate(folder, job_id, *, rating=None, edit=None):
    """The candidate's 1-5 rating or edited letter for the latest lesson of a job."""
    rows = load(folder)
    for row in reversed(rows):
        if row.get("job_id") == job_id:
            if rating is not None:
                row["rating"] = int(rating)
            if edit is not None:
                row["edit"] = edit
            break
    else:
        raise KeyError(f"No lesson for {job_id}")
    target = path(folder)
    target.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
    target.chmod(0o600)


GOOD_RATING = 4  # rated this high, or edited by the candidate: their own idea of a good answer
POOR_RATING = 2  # rated this low: never shown as an example


def _norm(text):
    return " ".join(str(text or "").split()).casefold()


def answer_of(row):
    """The accepted answer, with the candidate's edit laid over the model's output. An edit is
    either the edited letter (text) or a dict of the fields the candidate changed."""
    answer = dict(row.get("output") or {})
    edit = row.get("edit")
    if isinstance(edit, str) and edit.strip():
        answer["letter"] = [p.strip() for p in edit.split("\n\n") if p.strip()]
    elif isinstance(edit, dict):
        answer.update({k: v for k, v in edit.items() if v})
    return answer


def example_text(answer, kind):
    """A lesson's answer as an example: the letter's paragraphs, or the CV fields compactly."""
    if kind == "letter":
        return "\n\n".join(" ".join(str(p).split()) for p in answer.get("letter", []) if p)
    lines = [f"Title line: {answer.get('cv_title_line', '')}",
             f"Profile: {answer.get('cv_profile', '')}",
             "Skills: " + "; ".join(answer.get("cv_skills", []))]
    lines += ["Achievement bullets:", *[f"- {b}" for b in answer.get("cv_bullets", [])]]
    return "\n".join(lines)


def pick_example(folder, kind, *, angle=None, words=(), job_id=None, company=None,
                 rows=None):
    """The best accepted earlier answer for another job at another company, as
    {"text", "job_id", "company", "source"}, or None when there is none.

    Shared by every writer (the cloud brief now, the local writer later). Order of preference:
    rated >= 4 or edited by the candidate, then the same angle (job type), then the most words
    in common with this job, then the newest. Answers rated <= 2 are never examples. kind is
    'letter' or 'cv'."""
    from . import compose

    rows = load(folder) if rows is None else rows
    target = set(words)
    best, best_key = None, None
    for n, row in enumerate(rows):
        if not row.get("output") or (row.get("rating") or 3) <= POOR_RATING:
            continue
        job = (row.get("input") or {}).get("job") or {}
        if job_id and row.get("job_id") == job_id:
            continue
        if company and _norm(job.get("company")) == _norm(company):
            continue
        text = example_text(answer_of(row), kind)
        if not text.strip():
            continue
        good = (row.get("rating") or 0) >= GOOD_RATING or bool(row.get("edit"))
        same = bool(angle) and ((row.get("input") or {}).get("plan") or {}).get("angle") == angle
        overlap = len(compose.content_words(text) & target) if target else 0
        key = (good, same, overlap, n)
        if best_key is None or key > best_key:
            best_key = key
            best = {"text": text, "job_id": row.get("job_id"), "company": job.get("company"),
                    "source": "lesson"}
    return best
