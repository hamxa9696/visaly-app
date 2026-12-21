"""Candidate run policy: the one-time onboarding decisions that let Rolecraft act unattended."""

import json
import os
from datetime import UTC, datetime
from pathlib import Path

SUBMISSION_MODES = ("auto", "review")
CONSENT_TEXT = (
    "I authorise Rolecraft to submit applications on my behalf, using only my confirmed "
    "profile, to vacancies that pass every automated check. I can pause or revoke this at "
    "any time with `ja candidate policy --submission review`."
)
DEFAULTS = {"submission": {"mode": "review", "consented_at": None, "consent_text": None}}


def policy_path(folder: Path) -> Path:
    return folder / "policy.json"


def load(folder: Path) -> dict:
    path = policy_path(folder)
    if path.is_symlink():
        raise ValueError("The candidate policy must be a local file.")
    if not path.is_file():
        return json.loads(json.dumps(DEFAULTS))
    data = json.loads(path.read_text("utf-8"))
    submission = data.get("submission", {})
    if submission.get("mode") not in SUBMISSION_MODES:
        raise ValueError("The candidate policy has an unknown submission mode.")
    return data


def save(folder: Path, data: dict) -> None:
    from . import desktop  # noqa: PLC0415

    desktop.write_private(policy_path(folder), json.dumps(data, indent=2, sort_keys=True) + "\n")


def set_submission(folder: Path, mode: str, *, consent: bool = False) -> dict:
    if mode not in SUBMISSION_MODES:
        raise ValueError(f"Submission mode must be one of {', '.join(SUBMISSION_MODES)}.")
    if mode == "auto" and not consent:
        raise ValueError(
            "Automatic submission needs the candidate's one-time consent. "
            f"Show them this text and rerun with --consent: {CONSENT_TEXT}"
        )
    data = load(folder)
    data["submission"] = {
        "mode": mode,
        "consented_at": datetime.now(UTC).isoformat(timespec="seconds") if mode == "auto" else None,
        "consent_text": CONSENT_TEXT if mode == "auto" else None,
    }
    save(folder, data)
    return data


def auto_submit_enabled(folder: Path) -> bool:
    submission = load(folder)["submission"]
    return submission["mode"] == "auto" and bool(submission.get("consented_at"))
