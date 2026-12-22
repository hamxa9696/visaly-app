"""The candidate's feedback on finished applications, and the short guidance it becomes.

writer/feedback.jsonl (private): one record per verdict on an application's CV, letter, form
answers or the whole application. `guidance` turns these and the sentence verdicts (the
dashboard's sentence_feedback table) into a few plain lines every writing call carries, so even a
light model writes the way the candidate asked.
"""

import json
import sqlite3
from contextlib import closing
import time
from pathlib import Path

PARTS = ("overall", "cv", "letter", "answers")
LIMIT = 2800  # characters of guidance in the prompt: the latest feedback wins


def path(folder):
    return Path(folder) / "writer" / "feedback.jsonl"


def save(folder, record):
    target = path(folder)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    record = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), **record}
    with target.open("a", encoding="utf-8") as out:
        out.write(json.dumps(record, ensure_ascii=False) + "\n")
    target.chmod(0o600)
    return record


def load(folder, app_id=None):
    target = path(folder)
    if not target.is_file():
        return []
    rows = [json.loads(line) for line in target.read_text("utf-8").splitlines() if line.strip()]
    return [r for r in rows if app_id is None or r.get("app_id") == app_id]


def latest(folder, app_id):
    """The current verdict per part (and per question) of one application."""
    out = {}
    for row in load(folder, app_id):
        key = row["part"] if row["part"] != "answers" else f"answers:{row.get('question', '')}"
        out[key] = row
    return out


def _sentences(folder):
    db = Path(folder) / "profile.db"
    if not db.is_file():
        return []
    try:
        # closed, not only committed: Windows keeps an open database file locked
        with closing(sqlite3.connect(db)) as connection:
            return connection.execute(
                "SELECT text, verdict, note FROM sentence_feedback WHERE verdict IN "
                "('no', 'cut', 'edit') ORDER BY at DESC LIMIT 20").fetchall()
    except sqlite3.Error:
        return []


def edits(folder):
    """Changes the candidate made to a CV or letter in the browser and kept (not undone)."""
    rows = load(folder)
    undone = {r.get("undoes") for r in rows if r.get("verdict") == "undone"}
    return [r for r in rows if r.get("verdict") == "edit" and r.get("id") not in undone]


def _edit_line(row):
    where = "CV" if row.get("part") == "cv" else "letter"
    before, after = str(row.get("before") or "")[:140], str(row.get("after") or "")[:180]
    note = str(row.get("note") or "").strip()
    if note:
        return (f"- On a {where} the candidate asked: {note} (changed “{before}” to “{after}”)")
    return f"- On a {where} the candidate rewrote “{before}” as “{after}”"


def guidance(folder, collar=None):
    """A few plain lines from the candidate's feedback, newest first; empty when there is none.
    `collar` ('white' or 'blue'): the job's kind of work, so only the changes the candidate
    applied for that writer are given (None: every change)."""
    lines, seen = [], set()
    for row in reversed(edits(folder)[-12:]):  # the candidate's own changes, newest first
        line = _edit_line(row)
        if line.casefold() not in seen:
            seen.add(line.casefold())
            lines.append(line)
    for row in reversed(latest_notes(folder)):
        note = row["note"].strip()
        if note.casefold() in seen:
            continue
        seen.add(note.casefold())
        where = {"cv": "CV", "letter": "letter", "overall": "application"}.get(row["part"], "")
        verdict = "liked" if row.get("verdict") == "good" else "disliked"
        lines.append(f"- On an earlier {where} ({row.get('company', 'an employer')}) the candidate "
                     f"{verdict}: {note}")
    for text, verdict, note in _sentences(folder):
        if verdict == "no":
            lines.append(f"- Not right ({note or 'no reason given'}): “{text[:160]}”")
        elif verdict == "cut":
            lines.append(f"- Cut by the candidate, never write lines like: “{text[:160]}”")
        elif verdict == "edit" and note:
            lines.append(f"- The candidate rewrote “{text[:120]}” as “{note[:160]}”")
    from . import review  # noqa: PLC0415

    from . import results  # noqa: PLC0415

    reviewed = review.rules(folder)
    changes = results.active(folder, collar)
    learned = [*[f"- {rule}" for rule in changes["writing_rule"]],
               *[f"- Lead with: {line}" for line in changes["lead_with"]]]
    if not lines and not reviewed and not learned:
        return ""
    out, size = [], 0
    if learned:  # changes the candidate applied after reviewing what employers answered
        out += ["CHANGES THE CANDIDATE APPLIED AFTER REVIEWING WHAT EMPLOYERS ANSWERED (follow them; "
                "they never allow a claim outside the candidate's facts):", *learned]
        size = sum(len(line) + 1 for line in out)
    if reviewed:  # the latest critical review of recent CVs and letters, applied automatically
        out += ["RULES FROM THE LATEST REVIEW OF THIS CANDIDATE'S CVS AND LETTERS (follow them; "
                "they never allow a claim outside the candidate's facts):",
                *[f"- {rule}" for rule in reviewed]]
        size = sum(len(line) + 1 for line in out)
    if not lines:
        return "\n".join(out)
    head = ("THE CANDIDATE'S FEEDBACK ON EARLIER APPLICATIONS (follow it; it outranks the "
            "examples):")
    out, size = [*out, head], size + len(head)
    for line in lines:
        if size + len(line) > LIMIT:
            break
        out.append(line)
        size += len(line) + 1
    return "\n".join(out)


def latest_notes(folder):
    """Notes on CVs, letters and whole applications that say something, oldest first."""
    return [r for r in load(folder) if r.get("part") in ("overall", "cv", "letter")
            and r.get("verdict") not in ("edit", "undone")
            and str(r.get("note") or "").strip()][-12:]
