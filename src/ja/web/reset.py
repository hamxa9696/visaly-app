"""python -m ja.web.reset [--yes]

Start the job search over: every found job, application and task is deleted, and the
candidate's set-up is kept. Run it with Visaly stopped. A copy of everything it deletes goes to
writer/backups/reset-<time> first, so it can be put back by hand.

Deleted: found jobs (vacancies, jobs, saved jobs), applications with their folders (CVs,
letters, answers), their outcomes and send attempts, the task list and run history, the last
batch run, Job Bank's "already seen" list, AI-call notes and board-fetch records, and the
dashboard's fresh-start markers.
Kept: the profile and its revisions, documents, goals and answers, the answer bank, what
Visaly learned about forms, the browser's sign-ins, settings, the official sponsor lists and
the employer job boards found so far.
"""

import json
import shutil
import socket
import sqlite3
import sys
import time
from contextlib import closing

from .. import policy
from ..db import data_root
from . import state

TABLES = ("application_outcomes", "submission_attempts", "applications", "saved_jobs", "jobs",
          "vacancies", "web_tasks", "tasks", "run_events", "board_fetches", "board_limits",
          "agent_calls")
FILES = ("dashboard-run.json", "jobbank-seen.json")
FOLDERS = ("applications",)


def running(port=None):
    """True when a Visaly answers on this computer (its tasks would write as this deletes)."""
    import os  # noqa: PLC0415

    port = int(port or os.environ.get("VISALY_PORT") or 8765)
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def reset(folder=None):
    """Back up, then delete the job search. Returns what was removed and where the copy is."""
    folder = folder or state.folder()
    backup = folder / "writer" / "backups" / f"reset-{time.strftime('%Y%m%d-%H%M%S')}"
    backup.mkdir(mode=0o700, parents=True, exist_ok=True)
    database = folder / "profile.db"
    removed = {}
    # closed at once: `with sqlite3.connect()` only commits, and Windows keeps an open file
    with closing(sqlite3.connect(database)) as source, \
            closing(sqlite3.connect(backup / "profile.db")) as copy:
        source.backup(copy)  # a consistent copy, the write-ahead log included
    for name in FILES:
        if (folder / name).is_file():
            shutil.copy2(folder / name, backup / name)
    for name in FOLDERS:
        if (folder / name).is_dir():
            shutil.copytree(folder / name, backup / name)
    data = policy.load(folder)
    (backup / "policy.json").write_text(json.dumps(data, indent=2), "utf-8")

    connection = sqlite3.connect(database)
    try:
        connection.execute("PRAGMA foreign_keys = OFF")
        present = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")}
        with connection:
            for table in TABLES:
                if table in present:
                    removed[table] = connection.execute(f"DELETE FROM {table}").rowcount  # noqa: S608
        connection.execute("VACUUM")
    finally:
        connection.close()
    for name in FILES:
        (folder / name).unlink(missing_ok=True)
    for name in FOLDERS:
        target = folder / name
        if target.is_dir():
            shutil.rmtree(target)
            target.mkdir(mode=0o700)
    dashboard = data.get("dashboard", {})
    for marker in ("jobs_since", "activity_since"):  # nothing is hidden any more
        dashboard.pop(marker, None)
    policy.save(folder, data)
    shutil.rmtree(data_root() / ".ai-calls", ignore_errors=True)
    return {"removed": removed, "backup": str(backup)}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if running():
        print("Visaly is running. Close it first (its window, or stop it), then run this again.")
        return 2
    folder = state.folder()
    if "--yes" not in argv:
        print(f"This deletes every found job, application and task for {folder.name}, after a "
              "copy in writer/backups. Run again with --yes to go ahead.")
        return 1
    result = reset(folder)
    for table, count in result["removed"].items():
        print(f"  {table}: {count} deleted")
    print(f"Done. The copy is in {result['backup']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
