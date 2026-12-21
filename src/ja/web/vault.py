"""The candidate's documents and what Visaly knows from them.

Documents (CVs, letters, certificates, LinkedIn export, notes) live in onboarding/sources with
their extracted text beside them (0 tokens). The knowledge base (writer/kb.yaml) organises them
into facts, stories, strengths, motivations and open questions, each tied to its source; it is
rebuilt on request with one strong-model call and used by the writer only once confirmed.

Run as `python -m ja.web.vault --rebuild` by the dashboard's task worker.
"""

import base64
import json
import re
import shutil
import sys
import time
from pathlib import Path

import yaml

from .. import desktop, onboard
from . import state

NOTES = "candidate-interview-notes.txt"  # the candidate's own answers: read first by the build
KINDS = (
    ("linkedin", r"linkedin"),
    ("cv", r"resum|\bcvs?\b|_cv|cv_|curriculum"),
    ("letter", r"letter|\bcl\b"),
    ("degree", r"degree|diploma|transcript|bachelor|master|\b(bsc|msc|mba|bba|phd|ba|ma)\b|graduat"),
    ("certificate", r"certif|coursera|alison|udemy|edx|award|licen[cs]e|course"),
)
LABELS = {"cv": "CV", "letter": "Cover letter", "certificate": "Certificate", "degree": "Degree",
          "linkedin": "LinkedIn profile", "notes": "Your answers", "other": "Other"}
CHOSEN = "kinds.json"  # document name -> the kind the candidate put it under (it wins)
# a CV says so by its headings: at least two of these on lines of their own
CV_HEADINGS = re.compile(r"^\s*(work |professional |employment )?(experience|history)\s*:?\s*$|"
                         r"^\s*education( and training)?\s*:?\s*$|^\s*(key |core )?skills\s*:?\s*$|"
                         r"^\s*(professional )?summary\s*:?\s*$|^\s*profile\s*:?\s*$|"
                         r"^\s*(certifications?|qualifications)\s*:?\s*$", re.I | re.M)


def _sources():
    return onboard.workspace(state.folder())


def _kb_path():
    return state.folder() / "writer" / "kb.yaml"


FOLDERS = "folders.json"  # document name -> the folder it was given from ("Certificates/2024")


def _folders():
    try:
        return json.loads((_sources().parent / FOLDERS).read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def _chosen():
    try:
        return json.loads((_sources().parent / CHOSEN).read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def set_kind(name, kind):
    """The candidate puts a document under another kind (this one is my CV)."""
    name = Path(str(name)).name
    if kind not in LABELS or kind == "notes":
        raise ValueError("Pick CV, cover letter, certificate, degree, LinkedIn profile or other.")
    if not (_sources() / name).is_file() and not (_sources().parent / f"{name}.txt").is_file():
        raise ValueError("That document is not among yours.")
    chosen = _chosen()
    chosen[name] = kind
    desktop.write_private(_sources().parent / CHOSEN, json.dumps(chosen, ensure_ascii=False, indent=1))
    return documents()


def kind_of(name, text):
    """What a document is: the kind the candidate chose for it, else from its name, the folder
    it came from, and its words."""
    chosen = _chosen().get(name)
    if chosen in LABELS:
        return chosen
    folder = _folders().get(name) or ""
    kind = _kind(name, text)
    if kind == "other" and folder:
        kind = _kind(f"{folder}/{name}", text)
    return kind


def _kind(name, text):
    if name.startswith("candidate-interview"):
        return "notes"
    low = name.casefold()
    for kind, pattern in KINDS:
        if re.search(pattern, low):
            return kind
    # a CV named after its owner ("Jane Doe.pdf"): read as one by its headings (before the
    # words below, which a CV's summary may hold: "Master of Business Administration")
    if len(CV_HEADINGS.findall(text[:20000])) >= 2 and len(text.strip()) > 1200:
        return "cv"
    head = text[:600].casefold()
    if re.search(r"bachelor of|master of|doctor of|degree of|has been conferred|conferred upon|"
                 r"academic transcript|statement of results", head):
        return "degree"
    if re.search(r"certificate|has successfully completed|certifies that", head):
        return "certificate"
    if re.search(r"dear (hiring|sir|madam)|yours sincerely|kind regards", text[:3000].casefold()):
        return "letter"
    return "other"


def _kb():
    path = _kb_path()
    return (yaml.safe_load(path.read_text("utf-8")) or {}) if path.is_file() else {}


def documents():
    sources = _sources()
    built = _kb_path().stat().st_mtime if _kb_path().is_file() else 0
    kb = _kb()
    cited = {str(f.get("source")) for f in kb.get("facts", []) if f.get("source")}
    cited |= {str(m.get("source")) for m in kb.get("motivation", []) if m.get("source")}
    rows = []
    for text_file in sorted(sources.parent.glob("*.txt")):
        name = text_file.name[: -len(".txt")]
        original = sources / name
        text = text_file.read_text("utf-8", errors="replace")
        added = (original if original.is_file() else text_file).stat().st_mtime
        kind = kind_of(name, text)
        rows.append({
            "name": name, "kind": kind, "label": LABELS[kind], "characters": len(text.strip()),
            "added": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(added)),
            "readable": len(text.strip()) >= 80, "has_file": original.is_file(),
            "new": added > built, "cited": name in cited,
            "preview": " ".join(text.split())[:240], "folder": _folders().get(name),
        })
    rows.sort(key=lambda r: (list(LABELS).index(r["kind"]), r["name"].casefold()))
    return {"documents": rows, "pending": sum(r["new"] for r in rows),
            "supported": sorted(onboard.SUPPORTED)}


def upload(name, data, folder=None):
    name = Path(str(name)).name.strip()
    folder = "/".join(part for part in str(folder or "").replace("\\", "/").split("/")
                      if part and part not in (".", ".."))[:200]
    if not name or name.startswith(".") or name.endswith(".txt") and name.startswith("candidate-"):
        raise ValueError("Give the file a normal name.")
    if Path(name).suffix.lower() not in onboard.SUPPORTED:
        raise ValueError("Visaly reads PDF, Word (.docx), text and Markdown files. Save images "
                         "of certificates as PDF first.")
    raw = base64.b64decode(data.split(",", 1)[-1], validate=False)
    if len(raw) > 20_000_000:
        raise ValueError("Files up to 20 MB.")
    target = _sources() / name
    if target.is_file():
        if target.read_bytes() == raw:  # the same document again (a folder given twice)
            return {"name": name, "same": True, "characters": 0, "warning": None}
        stem, suffix = Path(name).stem, Path(name).suffix
        tag = Path(folder).name if folder else ""
        for n in range(2, 500):  # another document of the same name, from another folder
            name = f"{stem} ({tag})" + suffix if n == 2 and tag else f"{stem} ({n}){suffix}"
            target = _sources() / name
            if not target.exists():
                break
    target.write_bytes(raw)
    target.chmod(0o600)
    try:
        content = onboard.extract_text(target).strip()
    except Exception as error:  # noqa: BLE001 - a damaged file is reported, not fatal
        target.unlink(missing_ok=True)
        raise ValueError(f"Could not read {name}: {str(error)[:120]}") from error
    text_file = target.parent.parent / f"{name}.txt"
    text_file.write_text(content, "utf-8")
    text_file.chmod(0o600)
    if folder:
        known = _folders()
        known[name] = folder
        path = _sources().parent / FOLDERS
        path.write_text(json.dumps(known, ensure_ascii=False, indent=1), "utf-8")
        path.chmod(0o600)
    # a scan is said as a scan; a short typed file (a reference, a note) is fine as it is
    if not content.strip():
        warning = ("No words could be read: a scanned image or photo? Visaly can only use text "
                   "it can read. Save it as a text PDF if you can.") if Path(name).suffix.lower() == ".pdf" \
            else "This file is empty."
    elif len(content) < 80 and Path(name).suffix.lower() == ".pdf":
        warning = "Almost no text could be read: a scanned image? Visaly can only use text it can read."
    else:
        warning = None
    return {"name": name, "characters": len(content), "warning": warning}


def remove(name):
    """Move a document out of use (kept in onboarding/removed, never deleted)."""
    name = Path(str(name)).name
    sources = _sources()
    shelf = sources.parent / "removed"
    shelf.mkdir(mode=0o700, exist_ok=True)
    found = False
    for path in (sources / name, sources.parent / f"{name}.txt"):
        if path.is_file():
            shutil.move(str(path), shelf / path.name)
            found = True
    if not found:
        raise ValueError("No such document.")
    return documents()


def answer_gap(question, answer):
    """The candidate's answer to a question the documents leave open: kept as their own words,
    read first at the next rebuild."""
    question, answer = str(question).strip()[:400], str(answer).strip()[:3000]
    if not question or not answer:
        raise ValueError("Write an answer first.")
    notes = _sources().parent / NOTES
    entry = f"Q: {question}\nA: {answer}\n\n"
    with notes.open("a", encoding="utf-8") as out:
        out.write(entry)
    notes.chmod(0o600)
    answered = _answered()
    answered[question] = answer
    (state.folder() / "writer" / "gap-answers.json").write_text(
        json.dumps(answered, ensure_ascii=False, indent=1), "utf-8")
    return knowledge()


def _answered():
    path = state.folder() / "writer" / "gap-answers.json"
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return {}


SEEN = "kb-confirmed-items.json"  # the wording of every item the candidate last confirmed


def _item_key(item):
    text = item.get("text") or item.get("description") or item.get("claim") or \
        " ".join(str(item.get(k) or "") for k in ("situation", "action", "result"))
    return " ".join(str(text).casefold().split())[:400]


def _confirmed_seen():
    try:
        return set(json.loads((state.folder() / "writer" / SEEN).read_text("utf-8")))
    except (OSError, ValueError):
        return None


def knowledge():
    kb = _kb()
    if not kb:
        return {"built": False}
    seen = _confirmed_seen()
    stamp = kb.get("confirmed") or {}
    if seen is None and stamp and all(i.get("confirmed") for key in ("stories", "values", "motivation", "inferences")
                                      for i in kb.get(key, [])):
        # confirmed before this record existed: what is there now is what was confirmed
        seen = {_item_key(i) for key in ("facts", "stories", "values", "motivation", "inferences")
                for i in kb.get(key, [])}
        path = state.folder() / "writer" / SEEN
        path.write_text(json.dumps(sorted(seen), ensure_ascii=False), "utf-8")
        path.chmod(0o600)

    def new(item, flag=True):
        """Not yet confirmed by the candidate: its own flag, or (for facts, which have none)
        wording that was not there when they last confirmed."""
        if seen is not None:
            return _item_key(item) not in seen
        if not stamp:
            return True
        return not flag
    sources = {}
    for fact in kb.get("facts", []):
        sources.setdefault(fact.get("type", "other"), []).append(
            {"id": fact.get("id"), "key": _item_key(fact), "edited": bool(fact.get("edited_from")),
             "own": fact.get("source") == "your own words",
             "text": fact.get("text") or fact.get("description"),
             "source": fact.get("source"), "skills": fact.get("skills", [])[:6],
             "new": new(fact)})
    answered = _answered()
    path = _kb_path()
    fresh = {
        "facts": sum(1 for f in kb.get("facts", []) if new(f)),
        **{key: sum(1 for item in kb.get(key, []) if new(item, bool(item.get("confirmed"))))
           for key in ("stories", "values", "motivation", "inferences")},
    }
    return {
        "built": True,
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(path.stat().st_mtime)),
        "confirmed": bool(stamp) and not sum(fresh.values()), "confirmed_at": stamp.get("at") if stamp else None,
        "unconfirmed": sum(fresh.values()), "new_by_tab": fresh,
        "current_title": kb.get("current_title"),
        "facts": sources,
        "stories": [{"id": s.get("id"), "key": _item_key(s), "situation": s.get("situation"), "action": s.get("action"),
                     "result": s.get("result"), "skills": s.get("skills", [])[:6],
                     "confirmed": bool(s.get("confirmed")), "new": new(s, bool(s.get("confirmed")))} for s in kb.get("stories", [])],
        "values": [{"key": _item_key(v), "text": v.get("text"), "families": v.get("families", []),
                    "confirmed": bool(v.get("confirmed")), "new": new(v, bool(v.get("confirmed")))} for v in kb.get("values", [])],
        "motivation": [{"key": _item_key(m), "text": m.get("text"), "when": m.get("when", [])[:5],
                        "confirmed": bool(m.get("confirmed")), "new": new(m, bool(m.get("confirmed")))} for m in kb.get("motivation", [])],
        "inferences": [{"key": _item_key(i), "claim": i.get("claim"), "shown_as": i.get("shown_as"),
                        "confidence": i.get("confidence"), "confirmed": bool(i.get("confirmed")), "new": new(i, bool(i.get("confirmed")))}
                       for i in kb.get("inferences", [])],
        "gaps": [{"question": g if isinstance(g, str) else g.get("question", str(g)),
                  "answer": answered.get(g if isinstance(g, str) else g.get("question", ""))}
                 for g in kb.get("gaps", [])],
        "answered": len(answered),
    }


def confirm():
    from ..writer import kb as kbmod  # noqa: PLC0415

    kbmod.confirm(_kb_path())
    kb = _kb()
    items = [_item_key(item) for key in ("facts", "stories", "values", "motivation", "inferences")
             for item in kb.get(key, [])]
    path = state.folder() / "writer" / SEEN
    path.write_text(json.dumps(sorted(set(items)), ensure_ascii=False), "utf-8")
    path.chmod(0o600)
    return knowledge()


SECTIONS = {  # what the candidate may change in each part of the knowledge base
    "facts": ("text",), "stories": ("situation", "action", "result"), "values": ("text",),
    "motivation": ("text",), "inferences": ("claim", "shown_as"),
}
EDITS = "kb-edits.json"  # the candidate's own changes, put back after every update


def _edits():
    try:
        return json.loads((state.folder() / "writer" / EDITS).read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def _write_json(name, value):
    path = state.folder() / "writer" / name
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1), "utf-8")
    path.chmod(0o600)


def _apply(item, section, change):
    for field in SECTIONS[section]:
        if field in change:
            item[field] = str(change[field]).strip()
    if section == "facts" and "text" in change:
        item["description"] = item["text"]
    item["confirmed"] = True  # the candidate's own words need no further check
    return item


def _remember_seen(items):
    seen = _confirmed_seen() or set()
    _write_json(SEEN, sorted(seen | {_item_key(i) for i in items}))


def edit(section, key, change=None, delete=False):
    """Change or remove one item the candidate sees on the Documents page. The change is kept
    and put back after every update of what Visaly knows."""
    from ..writer import kb as kbmod  # noqa: PLC0415

    if section not in SECTIONS:
        raise ValueError("Unknown part of what Visaly knows.")
    kb = _kb()
    items = kb.get(section) or []
    found = next((i for i in items if _item_key(i) == key), None)
    if found is None:
        raise ValueError("That item has changed since the page was loaded: reload and try again.")
    change = {f: v for f, v in (change or {}).items() if f in SECTIONS[section]}
    if not delete and not any(str(v).strip() for v in change.values()):
        raise ValueError("Write something, or remove the item instead.")
    edits = _edits()
    origin = found.get("edited_from") or key
    if delete:
        items.remove(found)
        edits.setdefault(section, {})[origin] = {"deleted": True}
    else:
        _apply(found, section, change)
        found["edited_from"] = origin
        edits.setdefault(section, {})[origin] = {**edits.get(section, {}).get(origin, {}), **change}
        _remember_seen([found])
    kbmod.save(_kb_path(), kb)
    _write_json(EDITS, edits)
    return knowledge()


def add_fact(kind, text):
    """A fact in the candidate's own words, for something no document shows."""
    from ..writer import kb as kbmod  # noqa: PLC0415

    text = " ".join(str(text or "").split())
    if len(text) < 8:
        raise ValueError("Write the fact as a full sentence.")
    kb = _kb()
    if not kb:
        raise ValueError("Update what Visaly knows first.")
    item = {"id": f"OWN-{len(_edits().get('added', [])) + 1:03d}", "type": str(kind or "achievement"),
            "text": text, "description": text, "source": "your own words", "skills": [], "confirmed": True}
    kb.setdefault("facts", []).append(item)
    edits = _edits()
    edits.setdefault("added", []).append(item)
    _remember_seen([item])
    kbmod.save(_kb_path(), kb)
    _write_json(EDITS, edits)
    return knowledge()


def reapply_edits():
    """After an update, the candidate's own changes, removals and added facts are put back."""
    from ..writer import kb as kbmod  # noqa: PLC0415

    kb, edits = _kb(), _edits()
    if not kb or not edits:
        return
    changed = []
    for section in SECTIONS:
        wanted = edits.get(section) or {}
        kept = []
        for item in kb.get(section) or []:
            change = wanted.get(_item_key(item))
            if change and change.get("deleted"):
                continue
            if change:
                item["edited_from"] = _item_key(item)
                changed.append(_apply(item, section, change))
            kept.append(item)
        kb[section] = kept
    have = {i.get("id") for i in kb.get("facts", [])}
    for item in edits.get("added") or []:
        if item.get("id") not in have:
            kb.setdefault("facts", []).append(item)
            changed.append(item)
    kbmod.save(_kb_path(), kb)
    if changed:
        _remember_seen(changed)


def rebuild():
    from ..writer import build  # noqa: PLC0415

    result = build.build(state.folder().name)
    reapply_edits()
    return {"facts": len(_kb().get("facts", [])), "completeness": result.get("completeness"),
            "tier": result.get("tier")}


if __name__ == "__main__" and "--rebuild" in sys.argv:
    print(json.dumps(rebuild()))
