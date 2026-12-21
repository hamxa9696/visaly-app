"""A fresh start for the dashboard, fully reversible.

Nothing is deleted. A 'since' marker hides jobs not seen since the fresh start (a job the next
search finds again is shown again) and older activity; stuck applications are marked dismissed
(they move to Closed). The previous state is written to writer/backups first, and `undo`
restores it.
"""

import json
import time

from .. import policy
from . import places, state

DISMISSED = "DISMISSED"  # park_reason prefix: the candidate set this application aside


def settings(folder):
    """The dashboard's own settings: markers, country order and categories."""
    data = policy.load(folder).get("dashboard", {})
    return {"jobs_since": data.get("jobs_since"), "activity_since": data.get("activity_since"),
            "countries": data.get("countries") or list(places.DEFAULT_ORDER),
            "categories": data.get("categories") or list(places.CATEGORIES)}


def save(folder, **changes):
    data = policy.load(folder)
    data.setdefault("dashboard", {}).update(changes)
    policy.save(folder, data)
    return settings(folder)


def backup_path(folder):
    target = folder / "writer" / "backups"
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    return target / f"dashboard-fresh-{time.strftime('%Y%m%d-%H%M%S')}.json"


def start(folder, *, countries=None, categories=None):
    """Fresh start: mark now, set stuck applications aside, keep a backup. Returns a summary."""
    with state.db() as connection:
        stuck = [dict(r) for r in connection.execute(
            "SELECT id, park_reason FROM applications WHERE state='parked' AND "
            "(park_reason IS NULL OR park_reason NOT LIKE ?)", (f"{DISMISSED}%",))]
    previous = policy.load(folder).get("dashboard", {})
    path = backup_path(folder)
    path.write_text(json.dumps({"dashboard": previous, "dismissed": stuck}, indent=2), "utf-8")
    path.chmod(0o600)
    with state.db() as connection:
        for row in stuck:
            connection.execute("UPDATE applications SET park_reason=? WHERE id=?",
                               (f"{DISMISSED}: {row['park_reason'] or ''}".strip(), row["id"]))
    stamp = state.now()
    changes = {"jobs_since": stamp, "activity_since": stamp}
    if countries:
        changes["countries"] = [c.upper() for c in countries]
    if categories:
        changes["categories"] = [c for c in categories if c in places.CATEGORIES]
    save(folder, **changes)
    return {"since": stamp, "dismissed": [r["id"] for r in stuck], "backup": str(path)}


def undo(folder, path):
    """Restore the state a fresh start saved."""
    saved = json.loads(path.read_text("utf-8"))
    data = policy.load(folder)
    data["dashboard"] = saved["dashboard"]
    policy.save(folder, data)
    with state.db() as connection:
        for row in saved["dismissed"]:
            connection.execute("UPDATE applications SET park_reason=? WHERE id=?",
                               (row["park_reason"], row["id"]))


def clear_queue(folder):
    """Start over: every application that was not sent is set aside (it moves to Closed) and
    the last run is put away, so Jobs opens clean. Sent applications and found jobs stay.
    Reversible: the previous state is written to writer/backups first."""
    run_file = folder / "dashboard-run.json"
    with state.db() as connection:
        waiting = [dict(r) for r in connection.execute(
            "SELECT a.id, a.park_reason FROM applications a WHERE NOT EXISTS (SELECT 1 FROM "
            "application_outcomes o WHERE o.application_id = a.id) AND NOT EXISTS (SELECT 1 "
            "FROM run_events e WHERE e.ref = a.id AND e.kind = 'submitted') AND "
            "(a.park_reason IS NULL OR a.park_reason NOT LIKE ?)", (f"{DISMISSED}%",))]
    try:
        last_run = json.loads(run_file.read_text("utf-8"))
    except (OSError, ValueError):
        last_run = None
    path = backup_path(folder).with_name(f"start-over-{time.strftime('%Y%m%d-%H%M%S')}.json")
    path.write_text(json.dumps({"set_aside": waiting, "run": last_run}, indent=1), "utf-8")
    path.chmod(0o600)
    with state.db() as connection:
        for row in waiting:
            connection.execute("UPDATE applications SET park_reason=? WHERE id=?",
                               (f"{DISMISSED}: {row['park_reason'] or ''}".strip(), row["id"]))
        connection.execute("UPDATE web_tasks SET status='cancelled', finished_at=? WHERE "
                           "status='queued' AND kind IN ('prepare', 'write', 'submit')",
                           (state.now(),))
    run_file.unlink(missing_ok=True)
    return {"set_aside": len(waiting), "backup": str(path)}


def revive(app_id):
    """A new run picked a job that was set aside: it counts again."""
    with state.db() as connection:
        row = connection.execute("SELECT park_reason FROM applications WHERE id=?",
                                 (app_id,)).fetchone()
        if row and (row["park_reason"] or "").startswith(DISMISSED):
            earlier = row["park_reason"][len(DISMISSED) + 1:].strip() or None
            connection.execute("UPDATE applications SET park_reason=? WHERE id=?",
                               (earlier, app_id))
