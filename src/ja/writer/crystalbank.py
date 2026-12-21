"""Crystals: sentences the model wrote for letters the candidate kept, stored per story and
sentence job (writer/crystals.json, 0600).

A crystal is raw material, never a paste. It is offered to the model as "a sentence you wrote
before for another job; write a new one fitted to this job". The reuse check against earlier
letters rejects any version that copies it, so every letter is still fitted to its own job.
Only model-written sentences of kept (not preview) letters become crystals; fallbacks never do.
"""

import json
import time
from pathlib import Path

KINDS = {"proof", "meaning", "situation", "action", "result", "results", "learning"}
PER_KEY = 5  # newest kept per story and sentence job


def path(folder):
    return Path(folder) / "writer" / "crystals.json"


def load(folder):
    if folder is None or not path(folder).is_file():
        return []
    return json.loads(path(folder).read_text("utf-8"))


def find(entries, name, story, company):
    """The newest crystal for this sentence job and story, not from the same company (a letter
    to the same company must not echo the last one)."""
    if name not in KINDS:
        return None
    for entry in reversed(entries):
        if entry["name"] == name and entry["story"] == story and entry["company"] != company:
            return entry["text"]
    return None


def save(folder, job, chosen):
    entries = load(folder)
    stamp = time.strftime("%Y-%m-%d")
    for c in chosen:
        if c["source"] != "model" or c["name"] not in KINDS or not c["text"]:
            continue
        entries.append(
            {"name": c["name"], "story": c["story"], "text": c["text"], "company": job["company"],
             "role": job["title"], "at": stamp}
        )
    kept, counts = [], {}
    for entry in reversed(entries):  # newest first, PER_KEY per (name, story)
        key = (entry["name"], entry["story"])
        counts[key] = counts.get(key, 0) + 1
        if counts[key] <= PER_KEY:
            kept.append(entry)
    file = path(folder)
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    file.write_text(json.dumps(list(reversed(kept)), indent=1, ensure_ascii=False), "utf-8")
    file.chmod(0o600)
    return len(kept)
