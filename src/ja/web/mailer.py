"""Application emails from the candidate's own mailbox.

On a Mac they go through the Mail app (the candidate's account; no password here). On Windows
and Linux there is no Mail app to drive: `send` uses the candidate's mailbox over SMTP with the
app password they stored themselves for reading replies (Credential Manager or the desktop
keyring; Visaly never asks for it), and `open_draft` opens the email, attachments included, in
the computer's own mail program for the candidate to send.

`open_draft` shows the email for the candidate to send; `send` sends it, only when the candidate
turned on automatic email applications.
"""

import mimetypes
import os
import smtplib
import ssl
import subprocess
import sys
from email.message import EmailMessage
from pathlib import Path

from .. import keystore, mail

SMTP_HOSTS = {"imap.gmail.com": ("smtp.gmail.com", 465), "outlook.office365.com":
              ("smtp.office365.com", 587), "imap.mail.me.com": ("smtp.mail.me.com", 587),
              "imap.mail.yahoo.com": ("smtp.mail.yahoo.com", 465)}


def _quote(value):
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _script(email, root, send):
    lines = ['tell application "Mail"',
             "if (count of accounts) is 0 then error \"Mail has no email account set up.\"",
             f"set m to make new outgoing message with properties {{subject:{_quote(email['subject'])}, "
             f"content:{_quote(email['body'])} & return & return, visible:{'false' if send else 'true'}}}",
             f"tell m to make new to recipient at end of to recipients with properties "
             f"{{address:{_quote(email['to'])}}}"]
    for file in email.get("attachments", []):
        path = Path(file).resolve()
        if path.is_relative_to(root) and path.is_file():
            lines.append(f"tell content of m to make new attachment with properties "
                         f"{{file name:(POSIX file {_quote(path)})}} at after last paragraph")
    lines += ["delay 2", "send m"] if send else ["activate"]  # attachments load before sending
    lines.append("end tell")
    return "\n".join(lines)


def mail_app():
    """The Mac's Mail app sends and shows application emails (macOS only)."""
    return sys.platform == "darwin"


def _run(script):
    done = subprocess.run(["osascript", "-e", script], capture_output=True, text=True,
                          timeout=60, check=False)
    if done.returncode:
        raise RuntimeError(f"Mail: {done.stderr.strip()[:200]}")


def _sender():
    from . import inbox, state  # noqa: PLC0415

    return inbox._address(state.folder())  # noqa: SLF001


def _message(email, root, sender, draft):
    message = EmailMessage()
    if sender:
        message["From"] = sender
    message["To"] = email["to"]
    message["Subject"] = email["subject"]
    if draft:
        message["X-Unsent"] = "1"  # mail programs open it as a draft to send
    message.set_content(email["body"])
    for file in email.get("attachments", []):
        path = Path(file).resolve()
        if path.is_relative_to(root) and path.is_file():
            kind = (mimetypes.guess_type(path.name)[0] or "application/octet-stream").split("/")
            message.add_attachment(path.read_bytes(), maintype=kind[0], subtype=kind[1],
                                   filename=path.name)
    return message


def _server(sender):
    """(host, port, password) for sending from the candidate's mailbox, or a RuntimeError that
    says what to set up."""
    settings = mail.imap_for(sender) if sender else None
    if not settings or settings["host"] not in SMTP_HOSTS:
        where = keystore.store_name() or "a password store"
        raise RuntimeError(
            "Mail: to send email applications from this computer, store an app password for "
            f"your mailbox in {where} (see the Replies page). Gmail, Outlook, iCloud and Yahoo "
            "addresses are supported.")
    host, port = SMTP_HOSTS[settings["host"]]
    return host, port, mail.secret(sender)


def _smtp_send(message, sender):
    host, port, password = _server(sender)
    context = ssl.create_default_context()
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=60, context=context) as client:
                client.login(sender, password)
                client.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=60) as client:
                client.starttls(context=context)
                client.login(sender, password)
                client.send_message(message)
    except (smtplib.SMTPException, OSError) as error:
        raise RuntimeError(f"Mail: the email could not be sent: {str(error)[:200]}") from error


def _open_file(path):
    if sys.platform == "win32":
        os.startfile(str(path))  # noqa: S606 — the computer's own mail program opens it
    else:
        subprocess.run(["xdg-open", str(path)], check=False, timeout=30)  # noqa: S607


def open_draft(email, root):
    root = Path(root).resolve()
    if mail_app():
        _run(_script(email, root, send=False))
        return
    outbox = root.parent / "outbox"
    outbox.mkdir(mode=0o700, parents=True, exist_ok=True)
    name = "".join(c if c.isalnum() or c in " -_" else "_" for c in email["subject"])[:80]
    path = outbox / f"{name.strip() or 'application'}.eml"
    path.write_bytes(bytes(_message(email, root, _sender(), draft=True)))
    try:
        _open_file(path)
    except OSError as error:
        raise RuntimeError(f"Mail: no mail program opened the email. It is saved at {path}; "
                           "open it, or send it from your own mailbox.") from error


def send(email, root):
    root = Path(root).resolve()
    if mail_app():
        _run(_script(email, root, send=True))
        return
    sender = _sender()
    _smtp_send(_message(email, root, sender, draft=False), sender)


def check():
    """Mail can send (asked before a send is recorded): on a Mac, Mail has an account; on
    Windows and Linux, the mailbox's app password is stored."""
    if not mail_app():
        _server(_sender())
        return
    _run('tell application "Mail" to if (count of accounts) is 0 then error '
         '"Mail has no email account set up."')
