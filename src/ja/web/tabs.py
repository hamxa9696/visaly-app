"""Which employers turn automatic sends away (their robot check), remembered per board.

Until 2026-12-13 this module also kept a program-driven browser window of "ready tabs". That
window is gone: every form now opens in Visaly's browser, filled in by its helper
(handoff.py), where no program drives the page.
"""

import json
from datetime import date, timedelta
from urllib.parse import urlsplit

from .. import forms, portal
from . import state


# --- which employers turn automatic sends away ----------------------------------------------

def board_key(url):
    """'ashby:cohere' for a form on a known provider, else the site's host."""
    try:
        parts = urlsplit(forms.safe_url(url))
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    try:
        vendor = portal.portal_vendor(url)
    except ValueError:
        return host or None
    slug = next((p for p in parts.path.split("/") if p and p not in ("embed", "job_app")), "")
    return f"{vendor}:{slug.lower()}" if slug else vendor


def _refused_file(folder):
    return folder / "robot-checks.json"


def refused(folder):
    path = _refused_file(folder)
    return state.loads(path.read_text("utf-8"), {}) if path.is_file() else {}


def note_refusal(folder, url):
    """This employer's robot check turned an automatic send away: remember it for two weeks, so
    the next application there goes straight to the candidate instead of a doomed attempt."""
    key = board_key(url)
    if not key:
        return
    known = refused(folder)
    known[key] = date.today().isoformat()
    path = _refused_file(folder)
    path.write_text(json.dumps(known, indent=1), "utf-8")
    path.chmod(0o600)


def refuses(folder, url):
    seen = refused(folder).get(board_key(url) or "")
    return bool(seen) and date.fromisoformat(seen) >= date.today() - timedelta(days=14)
