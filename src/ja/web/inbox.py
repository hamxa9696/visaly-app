"""Employer replies, read automatically from the candidate's inbox.

On a Mac the inbox is by default the Mail app (the same account application emails are sent
from): no password is needed and nothing in the mailbox is changed. An IMAP mailbox set up
with `ja mail setup` is used instead when there is one. On Windows and Linux there is no Mail
app to read: the mailbox is read by IMAP once its app password is stored (Windows Credential
Manager on Windows). Replies are sorted by rules only (no
model): a clear rejection, interview, test, offer or receipt is recorded on its application;
an email that matches an application but is not clear is listed for the candidate to read.
"""

import threading
from datetime import UTC, datetime, timedelta

from .. import keystore, mail, policy
from . import state

EVERY = timedelta(minutes=30)
_lock = threading.Lock()


def _note(folder, **changes):
    data = policy.load(folder)
    data.setdefault("dashboard", {}).setdefault("replies_check", {}).update(changes)
    policy.save(folder, data)


def status():
    folder = state.folder()
    data = policy.load(folder)
    box = data.get("mailbox") or {}
    last = data.get("dashboard", {}).get("replies_check", {})
    address = _address(folder)
    return {"connected": bool(box), "via": "mailapp" if box.get("via") == "mailapp" else "imap" if box else None,
            "address": address,
            "keychain": keystore.store_command(mail.KEYCHAIN_SERVICE, address) if address else None,
            "system": "windows" if keystore.windows() else "mac" if mail.mailapp_available() else "other",
            "mailapp": mail.mailapp_available(),
            "checked_at": last.get("at"), "error": last.get("error"), "in_inbox": last.get("in_inbox"),
            "recorded": last.get("recorded", 0)}


def check():
    """Read new mail and record what employers answered. Returns the summary."""
    folder = state.folder()
    if not _lock.acquire(blocking=False):
        return {"status": "busy"}
    try:
        data = policy.load(folder)
        # the mailbox itself (IMAP) once its app password is in the Keychain: fast and reliable;
        # the Mail app until then (slow on a large inbox)
        direct = mail.imap_for(_address(folder))
        if direct and data.get("mailbox") != direct:
            data["mailbox"] = direct
            policy.save(folder, data)
        elif not direct and (not data.get("mailbox") or data["mailbox"].get("host") and
                             not mail.has_secret(data["mailbox"].get("user"))):
            if not mail.mailapp_available():  # Windows and Linux: IMAP only
                error = ("Store an app password for your mailbox (see Read your mailbox "
                         "directly below), then press Read inbox now.")
                _note(folder, at=state.now(), error=error)
                return {"status": "error", "error": error}
            data["mailbox"] = {"via": "mailapp"}
            policy.save(folder, data)
        try:
            summary = mail.check(folder, host=None)
        except Exception as error:  # noqa: BLE001 - shown to the candidate, tried again later
            _note(folder, at=state.now(), error=str(error)[:200])
            return {"status": "error", "error": str(error)[:200]}
        _note(folder, at=state.now(), error=None, in_inbox=summary.get("in_inbox"),
              recorded=len(summary.get("recorded", [])))
        return summary
    finally:
        _lock.release()


def _address(folder):
    """The candidate's email address, the one employers write to (their answers)."""
    import json  # noqa: PLC0415
    import re  # noqa: PLC0415

    for path in (folder / "answers.json", folder / "onboarding" / "sources" / "onboarding-answers.json"):
        try:
            value = json.loads(path.read_text("utf-8")).get("email")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(value, str) and re.fullmatch(r"[^@\s]+@[^@\s]+", value.strip()):
            return value.strip()
    return ""


def due(now=None):
    last = status()["checked_at"]
    now = now or datetime.now(UTC)
    return not last or now - datetime.fromisoformat(last) >= EVERY


def waiting():
    """True when at least one sent application has no final answer yet."""
    with state.db() as connection:
        return bool(mail.open_applications(connection))


def unclear():
    """Emails that match an application but could not be sorted by the rules."""
    with state.db() as connection:
        rows = connection.execute(
            "SELECT m.application_id, m.sender, m.subject, m.received_at, j.job_json FROM mail_seen m "
            "JOIN applications a ON a.id = m.application_id JOIN jobs j ON j.id = a.job_id "
            "WHERE m.action = 'unclear' ORDER BY m.received_at DESC LIMIT 20").fetchall()
    out = []
    for row in rows:
        job = state.loads(row["job_json"], {})
        out.append({"application_id": row["application_id"], "sender": row["sender"],
                    "subject": row["subject"], "received_at": row["received_at"],
                    "company": job.get("company"), "title": job.get("title")})
    return out
