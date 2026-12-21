"""python -m ja.writer.bridges [--candidate ID] [--confirm]

Bridge lines for the knowledge base's stories: what each story proves, and what it would mean for
an employer in each family. Drafted once by a strong model, checked in code, confirmed by the
candidate. The letter writer uses them so a small model never has to invent the "so what".
Stored apart from kb.yaml (writer/bridges.yaml) with its own confirmation, tied to the knowledge
base it was built from: a changed knowledge base switches the bridges off until rebuilt.
"""

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path

import yaml

from .. import hosts
from ..db import candidate_root, data_root
from . import kb as kbmod

FAMILIES = {"bd": "sales or business development", "project": "project or delivery"}
NUMBER = re.compile(r"\d[\d,.]*")
CLICHES = ("passionate", "dynamic", "results-driven", "proven track record", "leverage", "synergy")


def payload(kb):
    return {
        "stories": [
            {k: s[k] for k in ("id", "families", "situation", "action", "result")}
            for s in kb["stories"]
        ],
        "values": [v["text"] for v in kb["values"]],
        "families": FAMILIES,
    }


def check(result, kb):
    """Every confirmed story gets a bridge; nothing in it goes beyond its story."""
    stories = {s["id"]: s for s in kb["stories"]}
    items = result["bridges"]
    if not isinstance(items, list):
        raise TypeError("bridges must be a list")
    out, problems = {}, []
    for item in items:
        sid = item["story"]
        if sid not in stories:
            problems.append(f"{sid}: unknown story")
            continue
        story = stories[sid]
        source = " ".join(story[k] for k in ("situation", "action", "result"))
        means = item["means"]
        if set(means) != set(story["families"]):
            problems.append(f"{sid}: means needs exactly {story['families']}")
        lines = {"proves": item["proves"], **{f"means.{k}": v for k, v in means.items()}}
        for name, text in lines.items():
            words = len(text.split())
            limit = (6, 20) if name == "proves" else (8, 24)
            if not limit[0] <= words <= limit[1] + 4:
                problems.append(f"{sid} {name}: {words} words, needs {limit[0]}-{limit[1]}")
            if set(NUMBER.findall(text)) - set(NUMBER.findall(source)):
                problems.append(f"{sid} {name}: figures not in the story")
            names = {
                w
                for w in re.findall(r"\b[A-Z][A-Za-z]+\b", text)
                if w != "I" and w.casefold() not in source.casefold()
            }
            if names:
                problems.append(f"{sid} {name}: names not in the story {sorted(names)}")
            if any(c in text.casefold() for c in CLICHES):
                problems.append(f"{sid} {name}: cliché")
        out[sid] = {
            "proves": item["proves"].strip(),
            "means": {k: v.strip() for k, v in means.items()},
        }
    missing = set(stories) - set(out)
    if missing:
        problems.append(f"missing stories {sorted(missing)}")
    if problems:
        raise ValueError("; ".join(problems))
    return out


def digest(bridges):
    return hashlib.sha256(json.dumps(bridges, sort_keys=True).encode()).hexdigest()


def save(path, data):
    path = Path(path)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100), "utf-8")
    path.chmod(0o600)


def load(folder, kb):
    """Confirmed bridges for this exact knowledge base, else {} (the writer then goes without)."""
    path = Path(folder) / "writer" / "bridges.yaml"
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text("utf-8")) or {}
    stamp = data.get("confirmed") or {}
    if data.get("kb_digest") != (kb.get("confirmed") or {}).get("digest"):
        return {}
    if stamp.get("digest") != digest(data.get("bridges", {})):
        return {}
    return data["bridges"]


def review_markdown(kb, bridges):
    lines = [
        "# Bridge lines: what each story proves",
        "",
        (
            "Each story gets one line on what it shows and one per kind of role on what you would do "
            "because of it. Letters use these as the point of each paragraph, reworded each time. "
            "Correct anything that is not true to you, then confirm."
        ),
        "",
    ]
    for story in kb["stories"]:
        b = bridges[story["id"]]
        lines += [
            f"## {story['id']}",
            f"*{story['situation']} I {story['action']}, and {story['result']}.*",
            "",
            f"- **This shows I can** {b['proves']}",
        ]
        lines += [f"- **In a {FAMILIES[f]} role, I would** {t}" for f, t in b["means"].items()]
        lines.append("")
    return "\n".join(lines)


def build(candidate, *, invoker=hosts.invoke):
    folder = candidate_root(candidate)
    kb = kbmod.confirmed_only(yaml.safe_load((folder / "writer" / "kb.yaml").read_text("utf-8")))
    host = hosts.detect_host("auto") if invoker is hosts.invoke else "claude"
    result, tier = hosts.ask(
        "compile_bridges",
        payload(kb),
        lambda r: check(r, kb),
        host=host,
        ref="bridges",
        invoker=invoker,
    )
    path = folder / "writer" / "bridges.yaml"
    old = yaml.safe_load(path.read_text("utf-8")) if path.is_file() else {}
    data = {"version": 1, "kb_digest": kb["confirmed"]["digest"], "bridges": result}
    if old and old.get("confirmed", {}).get("digest") == digest(result):
        data["confirmed"] = old["confirmed"]  # an identical rebuild keeps the confirmation
    save(path, data)
    review = folder / "writer" / "bridges-review.md"
    review.write_text(review_markdown(kb, result), "utf-8")
    review.chmod(0o600)
    return {
        "bridges": str(path),
        "review": str(review),
        "tier": tier,
        "confirmed": "confirmed" in data,
    }


def confirm(candidate):
    path = candidate_root(candidate) / "writer" / "bridges.yaml"
    data = yaml.safe_load(path.read_text("utf-8"))
    data["confirmed"] = {
        "digest": digest(data["bridges"]),
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    save(path, data)
    return data["confirmed"]


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--candidate")
    args.add_argument("--confirm", action="store_true", help="the candidate confirmed the review")
    parsed = args.parse_args()
    candidate = parsed.candidate or (data_root() / ".current").read_text("utf-8").strip()
    if parsed.confirm:
        print(json.dumps(confirm(candidate)))
        return
    try:
        print(json.dumps(build(candidate), indent=2))
    except hosts.HostPending as pending:
        print(json.dumps({"status": "needs_session", "tasks": pending.tasks}, indent=2))
        sys.exit(6)


if __name__ == "__main__":
    main()
