"""Change a CV or cover letter in the browser, part by part.

The candidate selects any words in one part of a document (a paragraph, a bullet, the skills
line, a heading) and says what to change. The AI rewrites only those words, through the same
writer and the same facts check as every letter: a figure, an amount or a name that is in
neither the candidate's facts, the document itself nor the candidate's own instruction is sent
back to the AI, and never shown. The candidate sees the old and new words side by side; only
what they accept is written, and the PDF and Word files are made again from it. Each accepted
change is kept as feedback (writer/feedback.jsonl), which every later CV and letter is written
with. The documents of a sent application stay as sent.
"""

import json
import re
import threading
import time

from .. import hosts, render
from ..writer import feedback
from . import state

APP_ID = re.compile(r"APP-[0-9a-f]{6,32}")
KINDS = ("cv", "letter")
EDITABLE = ("paragraph", "bullet", "skills", "title_line", "heading")
HISTORY = "edits"  # applications/<id>/edits/<time>.json: the document before each change
KIND = "rewrite_part"
FACT_TYPES = ("achievement", "project", "duty", "role", "certification", "education", "tool",
              "language", "award", "promotion", "volunteer", "initiative")
LONGEST = 1500  # characters of instruction or replacement
_locks: dict = {}
_guard = threading.Lock()


class Refused(ValueError):
    """Said to the candidate as it is."""


def _folder(app_id):
    if not APP_ID.fullmatch(str(app_id)):
        raise Refused("Unknown application.")
    docs = state.folder() / "applications" / app_id
    if not (docs / "doc-model.json").is_file():
        raise Refused("This application has no CV or letter yet.")
    return docs


def _lock(app_id):
    with _guard:
        return _locks.setdefault(app_id, threading.Lock())


def _model(docs):
    return json.loads((docs / "doc-model.json").read_text("utf-8"))


def why_locked(app_id):
    """Why this application's documents can no longer change, or None."""
    with state.db() as connection:
        sent = connection.execute(
            "SELECT 1 FROM application_outcomes WHERE application_id=? UNION "
            "SELECT 1 FROM submission_attempts WHERE application_id=? AND state='confirmed'",
            (app_id, app_id)).fetchone()
    if sent:
        return "This application was sent, so its CV and letter stay as the employer has them."
    from . import handoff  # noqa: PLC0415

    with handoff._lock:  # noqa: SLF001 - a form open in the browser uses these files now
        open_now = app_id in handoff._slots or app_id in handoff._handed()  # noqa: SLF001
    if open_now:
        return "Its form is open in your browser. Close the form to change the CV or letter."
    return None


def _blocks(model, kind):
    return [{"i": n, "type": b.get("type"), "text": b.get("text", ""),
             "editable": b.get("type") in EDITABLE and bool(b.get("text"))}
            for n, b in enumerate((model.get(kind) or {}).get("blocks", []))]


def document(app_id):
    docs = _folder(app_id)
    model = _model(docs)
    locked = why_locked(app_id)
    history = sorted((docs / HISTORY).glob("*.json")) if (docs / HISTORY).is_dir() else []
    return {"editable": locked is None, "why": locked, "can_undo": bool(history) and not locked,
            "cv": _blocks(model, "cv"), "letter": _blocks(model, "letter"),
            "learned": learned()}


def learned(limit=8):
    """The latest changes the candidate made, as the writer reads them."""
    rows = feedback.edits(state.folder())
    return [{"part": r.get("part"), "note": r.get("note"), "before": r.get("before"),
             "after": r.get("after"), "company": r.get("company"), "at": r.get("at")}
            for r in reversed(rows[-limit:])]


# --------------------------------------------------------------------------- the AI's rewrite

def _context(app_id):
    """(job, profile, facts text) the documents were written from."""
    with state.db() as connection:
        row = connection.execute(
            "SELECT j.job_json, p.profile_json FROM applications a JOIN jobs j ON j.id = a.job_id "
            "JOIN profile_revisions p ON p.digest = a.profile_digest WHERE a.id = ?",
            (app_id,)).fetchone()
    if not row:
        raise Refused("Unknown application.")
    job, profile = json.loads(row["job_json"]), json.loads(row["profile_json"])
    return job, profile, facts_text(profile)


def facts_text(profile):
    """The candidate's confirmed facts, as plain lines: the only source of new claims."""
    lines = []
    for key, item in (profile.get("evidence") or {}).items():
        if not isinstance(item, dict):
            continue
        text = item.get("bullet") or item.get("description") or item.get("text") or ""
        head = " ".join(str(item.get(k) or "") for k in ("title", "company", "name")).strip()
        lines.append(f"{key}: {' - '.join(p for p in (head, text) if p)}")
    folder = state.folder()
    for name in ("kb.yaml", "bank.yaml"):
        path = folder / "writer" / name
        if path.is_file():
            try:
                from ..writer import compose  # noqa: PLC0415

                bank = compose.load_bank(path, profile)
                from ..writer import tailor  # noqa: PLC0415

                lines.append(tailor.truth_source(bank, profile))
            except Exception:  # noqa: BLE001, S110 - the profile alone is still the truth
                pass
            break
    return "\n".join(lines)


def problems(text, source, company):
    """What the facts check finds in `text` (the same check as every letter)."""
    from ..writer import tailor  # noqa: PLC0415

    return tailor.truth_problems(text, source, "", company or "")


def kept_words(model, kind, text):
    """The ad's keywords this part of the CV shows: applicant tracking systems rank the CV on
    them, and its top third must show five, so a change keeps them."""
    if kind != "cv":
        return []
    from ..inputs import matches  # noqa: PLC0415

    return [k for k in (model.get("cv") or {}).get("requirements", []) if matches(k, text)]


def _validator(block_text, start, end, source, company, keep=()):
    from ..inputs import matches  # noqa: PLC0415

    before = set(problems(block_text, source, company))

    def validate(answer):
        if not isinstance(answer, dict) or not isinstance(answer.get("text"), str):
            raise ValueError('reply with {"text": "the new words"}')
        new = " ".join(answer["text"].split()) if "\n" not in block_text else answer["text"].strip()
        if not new:
            raise ValueError("the new words are empty")
        if len(new) > max(LONGEST, 4 * (end - start)):
            raise ValueError("far longer than the selected words; rewrite only them")
        whole = block_text[:start] + new + block_text[end:]
        found = [p for p in problems(whole, source, company) if p not in before]
        lost = [k for k in keep if not matches(k, whole)]
        if lost:
            found.append(f"keep these words from the job ad: {', '.join(lost)}")
        if found:
            raise ValueError("; ".join(found))
        return new, _new_fact(answer.get("new_fact"), source, company)
    return validate


def _new_fact(fact, source, company):
    """The new fact the candidate's instruction gave, with the kind the AI picked; only what
    the instruction (or the facts) says, never more."""
    if not fact:
        return None
    if not isinstance(fact, dict) or not isinstance(fact.get("text"), str):
        raise ValueError('new_fact is null or {"type": "...", "text": "..."}')
    text = " ".join(fact["text"].split())
    if len(text) < 8:
        raise ValueError("new_fact.text should be one full sentence")
    found = problems(text, source, company)
    if found:
        raise ValueError(f"new_fact says more than the instruction: {'; '.join(found)}")
    kind = fact.get("type") if fact.get("type") in FACT_TYPES else "achievement"
    return {"type": kind, "text": text[:LONGEST]}


def rewrite(app_id, kind, index, start, end, instruction, *, invoker=hosts.invoke):
    """The AI's new words for the selected ones. Nothing is saved: see `apply`."""
    docs = _folder(app_id)
    locked = why_locked(app_id)
    if locked:
        raise Refused(locked)
    instruction = " ".join(str(instruction or "").split())[:LONGEST]
    if not instruction:
        raise Refused("Say what to change.")
    model = _model(docs)
    block = _block(model, kind, index)
    text = block["text"]
    start, end = _span(text, start, end)
    job, profile, source = _context(app_id)
    whole = "\n".join(b.get("text", "") for k in KINDS for b in (model.get(k) or {}).get("blocks", []))
    # the document as it stands and the candidate's own words are facts too
    allowed = "\n".join([source, whole, instruction])
    from .extract import cloud_host  # noqa: PLC0415

    host = cloud_host()
    if not host:
        raise Refused("Choose a writer (Claude or Codex) in Settings first.")
    if hosts.limited(host):
        host = hosts.fallback(host) or host
    others = [b.get("text", "") for n, b in enumerate(model[kind]["blocks"])
              if n != index and b.get("type") in EDITABLE][:30]
    payload = {
        "document": "CV" if kind == "cv" else "cover letter",
        "job": {"title": job.get("title"), "company": job.get("company"),
                "country": job.get("country")},
        "part": {"kind": block.get("type"), "before": text[:start], "selected": text[start:end],
                 "after": text[end:]},
        "instruction": instruction,
        "writer": _writer(job),
        "keep_words": kept_words(model, kind, text),
        "rest_of_document": others,
        "facts": source[:12000],
        "guidance": feedback.guidance(state.folder())[:2000],
    }

    def log(kind_, ref, host_name, tier, est_in, est_out, outcome):
        with state.db() as connection:
            hosts.record(connection, kind_, ref, host_name, tier, est_in, est_out, outcome)

    try:
        (new, fact), _tier = hosts.ask(KIND, payload, _validator(text, start, end, allowed,
                                                         job.get("company"),
                                                         payload["keep_words"]),
                               host=host, ref=job.get("title"), log=log, invoker=invoker)
    except hosts.TaskFailed as error:
        detail = str(error).split(": ", 1)[-1]
        raise Refused("The AI's new words did not pass the facts check, so they are not shown"
                      f" ({detail[:300]}). If it is true, say it in your request (for example 'say I cut costs by "
                      "20%'), and it joins your facts; or type the words yourself.") from error
    return {"selected": text[start:end], "replacement": new,
            "text": text[:start] + new + text[end:], "start": start, "end": end, "fact": fact}


def _writer(job):
    """Who rewrites: the job's HR director (white- or blue-collar), as in the first writing."""
    from ..writer import roles  # noqa: PLC0415

    r = roles.role(roles.of(job))
    return {"who": r["who"], "leads_with": r["lead_with"],
            "never_uses": r.get("words_to_avoid", [])}


def _block(model, kind, index):
    if kind not in KINDS:
        raise Refused("Choose the CV or the letter.")
    blocks = (model.get(kind) or {}).get("blocks", [])
    if not isinstance(index, int) or not 0 <= index < len(blocks):
        raise Refused("That part is no longer in the document. Reload the page.")
    block = blocks[index]
    if block.get("type") not in EDITABLE:
        raise Refused("Your name, contact details and job titles come from your profile: "
                      "change them there.")
    return block


def _span(text, start, end):
    try:
        start, end = int(start), int(end)
    except (TypeError, ValueError):
        start, end = 0, len(text)
    if not 0 <= start < end <= len(text):
        start, end = 0, len(text)  # no selection: the whole part
    return start, end


# --------------------------------------------------------------------------- saving a change

def apply(app_id, kind, index, text, *, instruction="", selected="", replacement="", fact=None):
    """Write the candidate's accepted change and make the PDF and Word files again. A new fact
    the instruction gave (see `rewrite`) joins what Visaly knows, for every later document."""
    docs = _folder(app_id)
    with _lock(app_id):
        locked = why_locked(app_id)
        if locked:
            raise Refused(locked)
        model = _model(docs)
        block = _block(model, kind, index)
        old = block["text"]
        new = str(text or "").strip()
        if "\n" not in old:
            new = " ".join(new.split())
        if not new:
            raise Refused("A part cannot be left empty.")
        if new == old:
            return document(app_id)
        if len(new) > len(old) + LONGEST:
            raise Refused("That is far longer than the part it replaces.")
        stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{time.time_ns() % 1_000_000:06d}"
        history = docs / HISTORY
        history.mkdir(mode=0o700, exist_ok=True)
        (history / f"{stamp}.json").write_text(json.dumps(model, ensure_ascii=False),
                                               encoding="utf-8")
        changed = json.loads(json.dumps(model))
        changed[kind]["blocks"][index]["text"] = new
        try:
            render.republish(state.folder(), app_id, changed, kinds=(kind,))
        except ValueError as error:
            (history / f"{stamp}.json").unlink(missing_ok=True)
            raise Refused(plain_failure(kind, str(error), model, old, new)) from error
        job, _profile, _source = _context(app_id)
        selected = str(selected or "").strip() or old
        replacement = str(replacement or "").strip() or new
        feedback.save(state.folder(), {
            "app_id": app_id, "id": stamp, "part": kind, "verdict": "edit", "block": block.get("type"),
            "note": " ".join(str(instruction or "").split())[:LONGEST],
            "before": selected[:600], "after": replacement[:600],
            "company": job.get("company"), "title": job.get("title")})
    if isinstance(fact, dict) and fact.get("text"):
        from . import vault  # noqa: PLC0415

        kind_ = fact.get("type") if fact.get("type") in FACT_TYPES else "achievement"
        try:
            vault.add_fact(kind_, fact["text"])
        except ValueError:  # no knowledge base yet: the change itself is kept
            pass
    return document(app_id)


def plain_failure(kind, error, model, old, new):
    """Why a changed document did not pass its checks, in the candidate's words."""
    name = "CV" if kind == "cv" else "letter"
    if "CV_FIRST_LOOK" in error:
        lost = [k for k in kept_words(model, kind, old) if k not in kept_words(model, kind, new)]
        said = f" The new words leave out: {', '.join(lost)}." if lost else ""
        return ("Nothing changed: the top of your CV must still show the job title, two figures "
                "and five words from the job ad, so applicant tracking systems rank it well."
                f"{said} Keep those words, or change a part lower down.")
    if "page" in error and "budget" in error:
        return (f"Nothing changed: with the new words your {name} no longer fits its pages. "
                "Try shorter words.")
    return f"Nothing changed: the new {name} did not pass its checks ({error[:240]})."


def undo(app_id):
    """Put the document back as it was before the latest change."""
    docs = _folder(app_id)
    with _lock(app_id):
        locked = why_locked(app_id)
        if locked:
            raise Refused(locked)
        history = sorted((docs / HISTORY).glob("*.json")) if (docs / HISTORY).is_dir() else []
        if not history:
            raise Refused("There is nothing to undo.")
        previous = json.loads(history[-1].read_text("utf-8"))
        now = _model(docs)
        kinds = tuple(k for k in KINDS if previous.get(k) != now.get(k)) or KINDS
        render.republish(state.folder(), app_id, previous, kinds=kinds)
        history[-1].unlink()
        rows = feedback.load(state.folder())
        last = next((r for r in reversed(rows) if r.get("app_id") == app_id
                     and r.get("verdict") == "edit"), None)
        if last:  # the change was taken back: the writer no longer learns from it
            feedback.save(state.folder(), {"app_id": app_id, "part": last.get("part"),
                                           "verdict": "undone", "undoes": last.get("id")})
    return document(app_id)

