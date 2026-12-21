"""python -m ja.writer.style_review [--candidate ID] [--sample 5]

Weekly read of recent letters by a strong model: does the candidate's writing read templated?
Phrases it flags are checked in code (they must really occur in the sample and must not be the
candidate's facts) and added to writer/style-banned.yaml, which the writer avoids from then on.
"""

import argparse
import json
import sys
import time

import yaml

from .. import hosts
from ..db import candidate_root, data_root
from . import style


def check(result, letters, facts):
    phrases = result["phrases"]
    if not isinstance(phrases, list) or not isinstance(result["templated"], bool):
        raise TypeError("phrases must be a list and templated a boolean")
    text = " ".join(style.tokens(" ".join(" ".join(l["paragraphs"]) for l in letters)))
    fact_text = " ".join(style.tokens(facts))
    kept = []
    for phrase in phrases[:10]:
        folded = " ".join(style.tokens(phrase))
        if not 3 <= len(folded.split()) <= 8 or f" {folded} " not in f" {text} ":
            continue  # must be a real phrase from the sample
        if f" {folded} " in f" {fact_text} ":
            continue  # the candidate's own facts are never banned
        kept.append(folded)
    return {"templated": result["templated"], "phrases": kept, "notes": result.get("notes", [])[:3]}


def review(candidate, sample=5, *, invoker=hosts.invoke):
    folder = candidate_root(candidate)
    letters = [l for l in style.load_history(folder) if l.get("at")][-sample:]
    if len(letters) < 2:
        return {"status": "skipped", "reason": "fewer than two letters in history"}
    kb_text = (folder / "writer" / "kb.yaml").read_text("utf-8")
    host = hosts.detect_host("auto") if invoker is hosts.invoke else "claude"
    payload = {"letters": [{"role": l["role"], "paragraphs": l["paragraphs"]} for l in letters]}
    result, tier = hosts.ask(
        "style_review",
        payload,
        lambda r: check(r, letters, kb_text),
        host=host,
        ref="style-review",
        invoker=invoker,
    )
    path = folder / "writer" / "style-banned.yaml"
    data = yaml.safe_load(path.read_text("utf-8")) if path.is_file() else {}
    phrases = sorted(set(data.get("phrases", [])) | set(result["phrases"]))
    reviews = (data.get("reviews") or [])[-11:] + [
        {
            "at": time.strftime("%Y-%m-%d"),
            "letters": len(letters),
            "templated": result["templated"],
            "notes": result["notes"],
        }
    ]
    path.write_text(
        yaml.safe_dump({"phrases": phrases, "reviews": reviews}, sort_keys=False), "utf-8"
    )
    path.chmod(0o600)
    return {"tier": tier, **result, "banned_total": len(phrases)}


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--candidate")
    args.add_argument("--sample", type=int, default=5)
    parsed = args.parse_args()
    candidate = parsed.candidate or (data_root() / ".current").read_text("utf-8").strip()
    try:
        print(json.dumps(review(candidate, parsed.sample), indent=2))
    except hosts.HostPending as pending:
        print(json.dumps({"status": "needs_session", "tasks": pending.tasks}, indent=2))
        sys.exit(6)


if __name__ == "__main__":
    main()
