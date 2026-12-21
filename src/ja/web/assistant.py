"""The assistant: plain-language requests turned into the app's own actions.

Clear requests ("find project manager jobs in Sweden", "how are my applications", "what needs
me") are recognised by rules and answered from the database at once, no model needed. Anything
else goes to the local model in a short child process, with a compact summary of the
candidate's state as context, and never while another model task is running.
"""

import json
import os
import re
import subprocess
import sys

from .. import tracking
from . import state, tasks

SEARCH = re.compile(r"\b(find|search|look for|get me|show me)\b(.*?)\b(jobs?|roles?|positions?)\b"
                    r"(.*)", re.I)
STATUS = re.compile(r"\b(status|how are|applications?|progress|report)\b", re.I)
NEEDS = re.compile(r"\b(needs? me|to do|todo|waiting|blocked|action)\b", re.I)


LABEL = {"qualified": "need documents", "docs_ready": "ready to apply", "parked": "need you",
         "uncertain": "need an email check", "submitted": "applied", "acknowledged": "acknowledged",
         "assessment": "in assessment", "interview": "at interview", "offer": "offers",
         "rejected": "closed", "withdrawn": "withdrawn"}
REASON = {"parked": "needs you", "uncertain": "check your email before retrying"}


def summary():
    with state.db() as connection:
        report = tracking.report(connection)
        vacancies = connection.execute(
            "SELECT COUNT(*) FROM vacancies WHERE missed_runs < 2"
        ).fetchone()[0]
    return report, vacancies


def reply(message):
    message = message.strip()[:1000]
    found = SEARCH.search(message)
    if found:
        query = " ".join(filter(None, [found.group(2).strip(), found.group(4).strip()]))
        query = re.sub(r"\b(some|new|me|the|any|for|in|at)\b", " ", query, flags=re.I)
        query = re.sub(r"\s+", " ", query).strip() or "project manager"
        task = tasks.add("search", query, {"query": query, "sources": ["arbeitnow", "jobtech",
                                                                       "adzuna"]})
        return {"text": f"Searching for “{query}” across the job APIs now. New jobs will appear "
                        "in Jobs, ranked by visa route.", "action": {"task": task, "go": "/jobs"}}
    report, vacancies = summary()
    if NEEDS.search(message):
        stuck = [a for a in report["applications"] if a["status"] in ("parked", "uncertain")]
        if not stuck:
            return {"text": "Nothing is waiting on you right now."}
        lines = [f"• {a['title']} at {a['company']}: {REASON[a['status']]}" for a in stuck[:8]]
        return {"text": "These need you:\n" + "\n".join(lines), "action": {"go": "/applications"}}
    if STATUS.search(message):
        counts = ", ".join(f"{n} {LABEL.get(k, k)}" for k, n in sorted(report["counts"].items(),
                                                                  key=lambda kv: -kv[1]))
        counts = counts or "none yet"
        return {"text": f"Applications: {counts}. {vacancies} open jobs are in your search.",
                "action": {"go": "/applications"}}
    running = [t for t in tasks.listing(10)
               if t["status"] == "running" and t["kind"] in tasks.MODEL_KINDS]
    if running:
        return {"text": "The local model is busy with a task right now. Ask me again when it "
                        "finishes (see Activity)."}
    if tasks.free_percent() < 25:
        return {"text": "There isn't enough free memory to load the local model. Close a few "
                        "apps and ask again."}
    context = (f"Applications: {json.dumps(report['counts'])}. Open jobs in search: "
               f"{vacancies}.")
    child = subprocess.run(
        [sys.executable, "-m", "ja.web.chat"], input=json.dumps({"message": message,
                                                                "context": context}),
        capture_output=True, text=True, timeout=180, cwd=tasks.ROOT,
        env={**os.environ, "PYTHONPATH": str(tasks.ROOT / "src")}, check=False,
    )
    lines = [line for line in child.stdout.splitlines() if line.startswith("{")]
    if not lines:
        return {"text": "The local model didn't answer. Try again in a moment."}
    return {"text": json.loads(lines[-1]).get("text", "")}


def history(limit=60):
    with state.db() as connection:
        rows = connection.execute(
            "SELECT role, content, at FROM chat_messages ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in reversed(rows)]


def talk(message):
    answer = reply(message)
    with state.db() as connection:
        connection.execute("INSERT INTO chat_messages(role, content, at) VALUES ('user', ?, ?)",
                           (message[:2000], state.now()))
        connection.execute(
            "INSERT INTO chat_messages(role, content, at) VALUES ('assistant', ?, ?)",
            (answer["text"][:4000], state.now()),
        )
    return answer
