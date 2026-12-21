"""python -m ja.writer.review [--sample 6]

A critical review of the CVs and cover letters Visaly wrote, by the best model of the candidate's
writer (Claude's top model or Codex at high effort). It reads the latest sent applications with
the job each was written for and the candidate's confirmed facts, and returns scores, problems
with examples, and writing rules.

The rules and phrases are applied automatically: every later CV and letter is written with them
(feedback.guidance adds the rules to each writing call; the phrases join style-banned.yaml, which
the checks enforce). Rules only change how things are written: the fact checks still stop any
claim that is not in the candidate's facts. Runs weekly once five more applications were sent,
or when the candidate asks.
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path

import yaml

from .. import hosts
from ..db import candidate_root, data_root
from . import style

FILE = "review.json"
EVERY_DAYS = 7  # a review a week at most, automatically
NEW_SENT = 5  # and only when at least this many applications were sent since the last one


def _text(blocks, kinds):
    out = []
    for block in blocks:
        if block.get("type") not in kinds:
            continue
        if block.get("items"):
            out.append(", ".join(str(i) for i in block["items"]))
        elif block.get("text"):
            out.append(str(block["text"]))
    return "\n".join(out)


def sample(folder, size=6):
    """The latest sent applications that kept their documents: job, CV text and letter text."""
    import sqlite3  # noqa: PLC0415
    from contextlib import closing  # noqa: PLC0415

    rows = []
    # closed, not only committed: Windows keeps an open database file locked
    with closing(sqlite3.connect(folder / "profile.db")) as connection:
        connection.row_factory = sqlite3.Row
        for row in connection.execute(
                "SELECT a.id, j.job_json, MIN(o.at) AS at FROM applications a JOIN jobs j ON j.id = a.job_id "
                "JOIN application_outcomes o ON o.application_id = a.id "
                "GROUP BY a.id ORDER BY at DESC LIMIT ?", (size * 3,)):
            path = folder / "applications" / row["id"] / "doc-model.json"
            if not path.is_file():
                continue
            model = json.loads(path.read_text("utf-8"))
            job = json.loads(row["job_json"])
            ad = connection.execute("SELECT vacancy_json FROM vacancies WHERE id = ?",
                                    (str(job.get("external_id") or "")[:18],)).fetchone()
            job["description"] = job.get("description") or (json.loads(ad[0]).get("description") if ad else "")
            cv = _text(model.get("cv", {}).get("blocks", []), {"title_line", "paragraph", "skills", "bullet", "role", "heading"})
            letter = _text([b for b in model.get("letter", {}).get("blocks", [])
                            if b.get("type") == "paragraph" and len(str(b.get("text") or "")) > 80], {"paragraph"})
            if cv and letter:
                rows.append({"id": row["id"], "job": {"title": job.get("title"), "company": job.get("company"),
                                                      "country": job.get("country")},
                             "ad": str(job.get("description") or "")[:1200], "cv": cv[:3500], "letter": letter[:3000]})
            if len(rows) >= size:
                break
    return list(reversed(rows))


def check(result, documents, facts_text):
    """Scores in range, examples that really occur, rules short and about writing, and phrases that
    occur in the documents but are not the candidate's own facts."""
    score = result.get("score") or {}
    for part in ("cv", "letter"):
        if not isinstance(score.get(part), (int, float)) or not 1 <= score[part] <= 10:
            raise ValueError(f"score.{part} must be a number from 1 to 10")
    if not str(result.get("verdict") or "").strip():
        raise ValueError("verdict is missing")
    whole = re.sub(r"\s+", " ", documents).casefold()
    problems = []
    for item in result.get("problems") or []:
        example = re.sub(r"\s+", " ", str(item.get("example") or "")).strip()
        if item.get("where") not in ("cv", "letter") or not item.get("issue") or not item.get("fix"):
            continue
        if example and example.casefold() not in whole:
            example = ""  # an example that is not in the documents is dropped, the point kept
        problems.append({"where": item["where"], "issue": str(item["issue"])[:300],
                         "example": example[:240], "fix": str(item["fix"])[:300]})
    rules = [" ".join(str(r).split()) for r in result.get("rules") or [] if str(r).strip()]
    rules = [r for r in rules if len(r.split()) <= 40][:8]
    if len(rules) < 3:
        raise ValueError("give 3 to 8 rules of at most 30 words")
    text = " ".join(style.tokens(documents))
    fact_text = " ".join(style.tokens(facts_text))
    phrases = []
    for phrase in result.get("avoid_phrases") or []:
        folded = " ".join(style.tokens(phrase))
        if 3 <= len(folded.split()) <= 8 and f" {folded} " in f" {text} " and f" {folded} " not in f" {fact_text} ":
            phrases.append(folded)
    return {"score": {"cv": round(float(score["cv"]), 1), "letter": round(float(score["letter"]), 1)},
            "verdict": str(result["verdict"])[:600],
            "strengths": [str(s)[:240] for s in result.get("strengths") or []][:4],
            "problems": problems[:6], "rules": rules, "avoid_phrases": phrases[:8]}


def load(folder):
    try:
        return json.loads((Path(folder) / "writer" / FILE).read_text("utf-8"))
    except (OSError, ValueError):
        return {"reviews": [], "rules": []}


def rules(folder):
    """The rules of the latest review that the candidate has not switched off."""
    saved = load(folder)
    off = set(saved.get("off") or [])
    return [r for r in saved.get("rules") or [] if r not in off]


def due(folder, sent_total):
    """True when a weekly review should run: a week since the last one and five more sent."""
    saved = load(folder)
    last = (saved.get("reviews") or [{}])[-1]
    if sent_total - int(last.get("sent_total") or 0) < NEW_SENT:
        return False
    at = last.get("at")
    return not at or time.time() - time.mktime(time.strptime(at[:10], "%Y-%m-%d")) >= EVERY_DAYS * 86400


def review(folder, size=6, *, invoker=hosts.invoke, sent_total=None):
    from . import strategy  # noqa: PLC0415
    from .build import choose_host  # noqa: PLC0415

    apps = sample(folder, size)
    if len(apps) < 2:
        raise ValueError("A review needs at least two sent applications with their CV and letter.")
    facts = strategy.payload(folder)["facts"]
    facts_text = " ".join(str(f.get("text") or "") for f in facts)
    host = choose_host(folder) if invoker is hosts.invoke else "claude"
    if host is None:
        raise ValueError("The review uses the best model of Claude or Codex: sign in to one of them first.")
    documents = "\n".join(f"{a['cv']}\n{a['letter']}" for a in apps)
    payload = {"applications": [{k: a[k] for k in ("job", "ad", "cv", "letter")} for a in apps],
               "facts": [f.get("text") for f in facts][:120]}
    result, tier = hosts.ask("document_review", payload, lambda r: check(r, documents, facts_text),
                             host=host, ref="document-review", invoker=invoker)
    saved = load(folder)
    entry = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "writer": host, "tier": tier,
             "applications": [a["id"] for a in apps], "sent_total": sent_total or 0, **result}
    saved["reviews"] = (saved.get("reviews") or [])[-11:] + [entry]
    saved["rules"] = result["rules"]  # the latest review's rules replace the earlier ones
    saved["off"] = [r for r in saved.get("off") or [] if r in result["rules"]]
    out = folder / "writer" / FILE
    out.write_text(json.dumps(saved, ensure_ascii=False, indent=1), "utf-8")
    out.chmod(0o600)
    if result["avoid_phrases"]:  # enforced by the checks from now on
        path = folder / "writer" / "style-banned.yaml"
        data = yaml.safe_load(path.read_text("utf-8")) if path.is_file() else {}
        data = data or {}
        data["phrases"] = sorted(set(data.get("phrases") or []) | set(result["avoid_phrases"]))
        path.write_text(yaml.safe_dump(data, sort_keys=False), "utf-8")
        path.chmod(0o600)
    return entry


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--candidate")
    args.add_argument("--sample", type=int, default=6)
    args.add_argument("--sent-total", type=int, default=0)
    parsed = args.parse_args()
    candidate = parsed.candidate or (data_root() / ".current").read_text("utf-8").strip()
    try:
        entry = review(candidate_root(candidate), parsed.sample, sent_total=parsed.sent_total)
    except (ValueError, hosts.HostError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(2)
    print(json.dumps({"score": entry["score"], "rules": len(entry["rules"])}))


if __name__ == "__main__":
    main()
