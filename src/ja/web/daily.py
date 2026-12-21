"""The daily job search: `python -m ja.web.daily`.

Once every 24 hours (and when the candidate presses Find jobs) Visaly refreshes the official
sponsor lists, reads the employer job boards and the open job APIs again, and checks the
mailbox for employer replies when one is connected. No model is used: postings are stored with
their visa evidence, and the Jobs page tags them from their titles.
"""

import json
import sys
from datetime import UTC, datetime, timedelta

from .. import hosts, policy, run
from . import sources, state

EVERY = timedelta(hours=24)


def settings(folder=None):
    """{'on': bool, 'last': ISO time or None, 'next': ISO time or None}; on by default."""
    data = policy.load(folder or state.folder()).get("dashboard", {}).get("daily_search", {})
    last = data.get("last")
    on = data.get("on", True)
    upcoming = (datetime.fromisoformat(last) + EVERY).isoformat(timespec="seconds") if last else None
    return {"on": on, "last": last, "next": upcoming if on else None}


def save(**changes):
    folder = state.folder()
    data = policy.load(folder)
    data.setdefault("dashboard", {}).setdefault("daily_search", {}).update(changes)
    policy.save(folder, data)
    return settings(folder)


def countries_chosen(folder=None):
    """Whether the candidate has said where to work (set-up's goals or Settings), or skipped
    set-up to look at jobs first. Before that a search reads a default list of countries: a
    new person's first ten minutes went on countries they never chose."""
    chosen = policy.load(folder or state.folder())
    return bool(((chosen.get("discovery") or {}).get("countries"))
                or ((chosen.get("targets") or {}).get("countries"))
                or (chosen.get("setup") or {}).get("skipped"))


def wait_until(now=None):
    """When the next search may start (24 hours after the last one started), or None when it
    may start now. Pressing Find jobs follows the same rule as the schedule."""
    last = settings()["last"]
    if not last:
        return None
    upcoming = datetime.fromisoformat(last) + EVERY
    return upcoming.isoformat(timespec="seconds") if (now or datetime.now(UTC)) < upcoming else None


def due(now=None):
    current = settings()
    if not current["on"] or not countries_chosen():
        return False
    now = now or datetime.now(UTC)
    return not current["last"] or now - datetime.fromisoformat(current["last"]) >= EVERY


def main():
    folder = state.folder()
    chosen = policy.load(folder)
    summary = {}
    # sponsor lists, employer replies in the mailbox (rules only), employer job boards
    finding = dict(chosen.get("discovery", {}))
    finding.setdefault("countries", state.search_countries(folder))  # the candidate's goals
    run.search(folder, summary, finding, finding.get("seeds"), chosen, None, hosts.invoke)
    ready = [name for name, source in sources.SOURCES.items() if name != "boards" and (
        not source["key"] or sources.keychain("visaly-adzuna", "app_id"))]
    summary["sources"] = sources.search(state.db, "", ready)
    found = sum(board.get("new", 0) for board in summary.get("discovered", []))
    found += sum(s.get("new", 0) for s in summary["sources"].values())
    print(json.dumps({"ok": True, "new": found,
                      "boards": len(summary.get("discovered", [])),
                      "sources": summary["sources"]}, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
