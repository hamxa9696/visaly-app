"""Shared helpers: the active candidate, time, JSON."""

import json
from datetime import UTC, datetime
from pathlib import Path

from ..db import candidate_root, data_root, reading, transaction


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def now_minus(seconds):
    """The time `seconds` ago, written like now(), for comparing stored times."""
    from datetime import timedelta  # noqa: PLC0415

    return (datetime.now(UTC) - timedelta(seconds=seconds)).isoformat(timespec="seconds")


def candidate():
    marker = data_root() / ".current"
    if not marker.is_file():
        raise ValueError("No candidate is set up yet. Run onboarding first.")
    return marker.read_text("utf-8").strip()


def folder() -> Path:
    return candidate_root(candidate())


def db():
    return transaction(folder())


def read():
    """The database for reading only: does not wait while a task is saving."""
    return reading(folder())


def search_countries(where=None):
    """The countries every job search covers: those chosen in Settings ("Countries to work
    in"), else the candidate's goal countries, else the dashboard's list. (Searches once used
    fixed lists, so a goal country such as Germany or Switzerland was never searched.)"""
    from .. import policy  # noqa: PLC0415
    from . import fresh  # noqa: PLC0415

    where = where or folder()
    chosen = policy.load(where)
    for found in ((chosen.get("discovery") or {}).get("countries"),
                  (chosen.get("targets") or {}).get("countries")):
        if found:
            return [str(code).upper() for code in found]
    return list(fresh.settings(where)["countries"])


def loads(text, default=None):
    try:
        return json.loads(text) if text else default
    except (TypeError, ValueError):
        return default


def dumps(value):
    return json.dumps(value, ensure_ascii=False, default=str)
