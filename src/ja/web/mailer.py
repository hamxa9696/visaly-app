"""Application emails from the candidate's own mailbox.

On a Mac they go through the Mail app (the candidate's account; no password here). On Windows
and Linux there is no Mail app to drive: `send` uses the candidate's mailbox over SMTP with the
app password they stored themselves for reading replies (Credential Manager or the desktop
keyring; Visaly never asks for it), and `open_draft` saves the email, attachments included, in
that mailbox's own Drafts and opens Drafts in the browser for the candidate to send. Without
the app password it falls back to an .eml file opened in the computer's mail program.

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


def _line(value):
    """A header's text on one line: a job title copied with a line break in it made the email
    impossible to build (header values may not hold line breaks)."""
    return " ".join(str(value or "").split())


def _files(email, root):
    """The attachments that are really there, inside the applications folder: a PDF that was
    moved or never made is left out, not taken for attached."""
    listed = email.get("attachments") if isinstance(email, dict) else None
    found = []
    for file in listed if isinstance(listed, list) else []:
        if not isinstance(file, str) or not file.strip():
            continue
        try:
            path = Path(file).resolve()
            if path.is_relative_to(root) and path.is_file():
                found.append(path)
        except (OSError, ValueError):
            continue
    return found


def _script(email, root, send, sender=None):
    # from the candidate's own address when Mail has it, not whichever account Mail starts with
    origin = f", sender:{_quote(sender)}" if sender else ""
    lines = ['tell application "Mail"',
             "if (count of accounts) is 0 then error \"Mail has no email account set up.\"",
             f"set m to make new outgoing message with properties {{subject:{_quote(_line(email['subject']))}, "
             f"content:{_quote(email['body'])} & return & return, visible:{'false' if send else 'true'}"
             f"{origin}}}",
             f"tell m to make new to recipient at end of to recipients with properties "
             f"{{address:{_quote(_line(email['to']))}}}"]
    for path in _files(email, root):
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
    return done.stdout.strip()


def _mail_sender():
    """The candidate's own address, when it is one of Mail's accounts; else None (Mail's own
    first account)."""
    own = (_sender() or "").strip().lower()
    if not own:
        return None
    try:
        listed = _run('tell application "Mail" to get email addresses of every account')
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return None
    return own if own in {a.strip().lower() for a in listed.split(",")} else None


SETTLE, PATIENCE = 8, 90  # seconds: before the first look at the Outbox, and at most in all


def _left_outbox(subject, sleep=None):
    """Whether Mail sent the email: it left the Outbox. Mail takes an email to send at once
    and keeps it in the Outbox when its account cannot send (signed out, refused), so 'send'
    alone proves nothing (six applications stayed there, recorded as sent, 2026-12-24)."""
    import time  # noqa: PLC0415

    sleep = sleep or time.sleep
    script = (f'tell application "Mail" to count (messages of outbox whose subject is '
              f'{_quote(subject)})')
    waited = 0
    sleep(SETTLE)
    waited += SETTLE
    while True:
        try:
            if _run(script).strip() in ("0", ""):
                return True
        except RuntimeError:
            return True  # Mail would not say: it took the email without an error
        if waited >= PATIENCE:
            return False
        sleep(5)
        waited += 5


def _sender():
    from . import inbox, state  # noqa: PLC0415

    return inbox._address(state.folder())  # noqa: SLF001


def _message(email, root, sender, draft):
    message = EmailMessage()
    if sender:
        message["From"] = sender
    message["To"] = _line(email["to"])
    message["Subject"] = _line(email["subject"])
    if draft:
        message["X-Unsent"] = "1"  # mail programs open it as a draft to send
    message.set_content(str(email.get("body") or ""))
    for path in _files(email, root):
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
    try:
        # the address as the store has it (lower case), not as typed on the Profile
        password = mail.secret(settings.get("user") or sender)
    except Exception as error:  # noqa: BLE001 - the store locked, refused or emptied since
        where = keystore.store_name() or "your computer's password store"
        raise RuntimeError(f"Mail: Visaly could not read your mailbox's app password from "
                           f"{where}. Store it again (see the Replies page).") from error
    return host, port, password


def _smtp_send(message, sender):
    from .emailsetup import explain  # noqa: PLC0415

    host, port, password = _server(sender)
    user = (sender or "").strip().lower()
    context = ssl.create_default_context()
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=60, context=context) as client:
                client.login(user, password)
                client.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=60) as client:
                client.starttls(context=context)
                client.login(user, password)
                client.send_message(message)
    except (smtplib.SMTPException, OSError, ValueError) as error:
        raise RuntimeError(f"Mail: the email could not be sent. {explain(error)}") from error


def _open_file(path):
    """Open a saved email in the computer's own mail program."""
    if sys.platform == "win32":
        os.startfile(str(path))  # noqa: S606 — the computer's own mail program opens it
    elif sys.platform == "darwin":
        done = subprocess.run(["/usr/bin/open", str(path)], check=False, timeout=30)  # noqa: S603
        if done.returncode:
            raise OSError("no program opened the email")
    else:
        subprocess.run(["xdg-open", str(path)], check=False, timeout=30)  # noqa: S607


WEBMAIL_DRAFTS = {"imap.gmail.com": "https://mail.google.com/mail/u/?authuser={user}#drafts",
                  "outlook.office365.com": "https://outlook.live.com/mail/0/drafts",
                  "imap.mail.me.com": "https://www.icloud.com/mail/",
                  "imap.mail.yahoo.com": "https://mail.yahoo.com/d/folders/3"}


def _utf7(name):
    """A folder name as IMAP sends it (modified UTF-7: "&AMk-l&AOk-ments envoy&AOk-s") in plain
    letters ("Éléments envoyés")."""
    import base64  # noqa: PLC0415
    import re  # noqa: PLC0415

    def plain(found):
        inner = found.group(1)
        if not inner:
            return "&"
        try:
            raw = base64.b64decode(inner.replace(",", "/") + "=" * (-len(inner) % 4))
            return raw.decode("utf-16-be")
        except (ValueError, UnicodeDecodeError):
            return found.group(0)
    return re.sub(r"&([A-Za-z0-9+,]*)-", plain, name)


def folders(client):
    """[(flags, name quoted for IMAP, name to show)] of every folder in the mailbox. A name
    with characters outside plain ASCII may come as a literal of its own ({12} and then the
    name); such rows were skipped, so a Sent or Drafts folder named that way was never found."""
    import re  # noqa: PLC0415

    kind, rows = client.list()
    found, rows = [], list(rows or []) if kind == "OK" else []
    for row in rows:
        if isinstance(row, tuple) and len(row) >= 2:  # (b'(\\Sent) "/" {10}', b'Sent Items')
            head = row[0] if isinstance(row[0], bytes) else b""
            row = re.sub(rb"\{\d+\}$", b"", head) + b'"' + bytes(row[1]).replace(b'"', b'\\"') + b'"'
        if not isinstance(row, bytes):
            continue
        match = re.match(rb'\((?P<flags>[^)]*)\) (?:"(?:[^"\\]|\\.)*"|NIL) (?P<name>.+)$', row)
        if not match:
            continue
        name = match["name"].decode("utf-8", "replace").strip()
        quoted = name if name.startswith('"') else f'"{name}"'
        shown = name[1:-1].replace('\\"', '"').replace("\\\\", "\\") if name.startswith('"') else name
        found.append((match["flags"].lower(), quoted, _utf7(shown)))
    return found


def find_folder(client, flag, names):
    """The folder marked with `flag` (b"\\drafts", b"\\sent"), else the first whose name, or
    its last part ("[Gmail]/Gesendet", "INBOX.Sent"), is one of `names` (any case); or None."""
    listed = folders(client)
    for flags, quoted, _shown in listed:
        if flag in flags.split():
            return quoted
    wanted = [n.casefold() for n in names]
    for want in wanted:
        for _flags, quoted, shown in listed:
            last = shown.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[-1]
            if want in (shown.casefold(), last.casefold()):
                return quoted
    return None


DRAFT_NAMES = ("Drafts", "Draft", "Entwürfe", "Brouillons", "Borradores", "Bozze", "Rascunhos",
               "Concepten", "Utkast", "Kladder", "Luonnokset", "Szkice", "Koncepty", "Taslaklar",
               "Черновики")


def _drafts_folder(client):
    """The mailbox's Drafts folder, quoted for IMAP: the one marked \\Drafts (Gmail's is
    "[Gmail]/Drafts", or its name in the account's language), else one named Drafts in one of
    the languages mailboxes use."""
    found = find_folder(client, b"\\drafts", DRAFT_NAMES)
    if not found:
        raise RuntimeError("Mail: your mailbox has no Drafts folder Visaly could find.")
    return found


def _save_draft(email, root, sender, settings):
    """Put the email, CV and cover letter attached, in the mailbox's own Drafts: the candidate
    opens it in their mailbox and presses Send. Returns the webmail page that shows Drafts."""
    import imaplib  # noqa: PLC0415
    import time  # noqa: PLC0415

    from .emailsetup import explain  # noqa: PLC0415

    message = _message(email, root, sender, draft=False)
    try:
        client = mail.connect(settings)
        try:
            kind, _ = client.append(_drafts_folder(client), "(\\Draft \\Seen)",
                                    imaplib.Time2Internaldate(time.time()), bytes(message))
        finally:
            try:
                client.logout()
            except (imaplib.IMAP4.error, OSError):
                pass  # the draft is saved; a dropped goodbye changes nothing
    except RuntimeError:
        raise
    except Exception as error:  # noqa: BLE001 - refused, offline, no password: said in words
        raise RuntimeError(f"Mail: the email could not be saved in your mailbox's Drafts. "
                           f"{explain(error)}") from error
    if kind != "OK":
        raise RuntimeError("Mail: your mailbox did not accept the draft.")
    return WEBMAIL_DRAFTS.get(settings["host"], "").format(user=sender)


OUTLOOK = ("outlook.com", "hotmail.com", "live.com")


def outlook(address):
    return (address or "").strip().lower().rsplit("@", 1)[-1] in OUTLOOK


def outlook_compose(email, sender):
    """Outlook on the web's new-email page with the address, subject and text filled in."""
    from urllib.parse import quote, urlencode  # noqa: PLC0415

    fields = {"to": _line(email["to"]), "subject": _line(email["subject"]),
              "body": str(email.get("body") or "")}
    return ("https://outlook.live.com/mail/0/deeplink/compose?"
            + urlencode(fields, quote_via=quote))


def _webmail(email, root, sender):
    """Gmail or Outlook on the web, the email written; a link cannot carry files, so the CV
    and letter show in their folder to drag in."""
    from .. import desktop  # noqa: PLC0415

    desktop.browse(gmail_compose(email, sender) if gmail(sender) else outlook_compose(email, sender))
    _show_attachments(email, root, everywhere=True)
    return "compose"


def _eml(email, root, sender):
    outbox = root.parent / "outbox"
    outbox.mkdir(mode=0o700, parents=True, exist_ok=True)
    name = "".join(c if c.isalnum() or c in " -_" else "_" for c in _line(email["subject"]))[:80]
    path = outbox / f"{name.strip(' ._') or 'application'}.eml"
    path.write_bytes(bytes(_message(email, root, sender, draft=True)))
    try:
        _open_file(path)
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError(f"Mail: no mail program opened the email. It is saved at {path}; "
                           "open it, or send it from your own mailbox.") from error
    _show_attachments(email, root)
    return "file"


def open_draft(email, root, notes=None):
    """Show the email, attachments included, for the candidate to send. Returns where it is:
    "drafts" (their mailbox's Drafts, opened in the browser), "compose" (Gmail's or Outlook's
    new email, written; no app password stored), "mail" (the Mac's Mail app) or "file" (a saved
    .eml opened in the computer's mail program).

    When a way fails (the mailbox refused the app password, the computer is offline, Mail has
    no account) the next one is used, so the candidate can still send the email; why is added
    to `notes`, a list, when one is given."""
    from .. import desktop  # noqa: PLC0415

    notes = [] if notes is None else notes
    root = Path(root).resolve()
    sender = (_sender() or "").strip()
    settings = mail.imap_for(sender) if sender else None
    if settings:  # every computer: the mailbox's own Drafts, CV and letter attached
        try:
            page = _save_draft(email, root, sender, settings)
        except RuntimeError as error:
            notes.append(str(error).removeprefix("Mail: "))
        else:
            if page:
                desktop.browse(page)
            return "drafts"
    if gmail(sender) or (outlook(sender) and not mail_app()):
        return _webmail(email, root, sender)
    if mail_app():
        try:
            _run(_script(email, root, send=False, sender=_mail_sender()))
            return "mail"
        except (RuntimeError, OSError, subprocess.SubprocessError) as error:
            notes.append(str(error).removeprefix("Mail: "))
            if outlook(sender):
                return _webmail(email, root, sender)
    try:
        return _eml(email, root, sender)
    except RuntimeError:
        if notes:  # what went wrong first is what to fix
            raise RuntimeError("Mail: " + " ".join(notes)) from None
        raise


def gmail(address):
    return (address or "").strip().lower().rsplit("@", 1)[-1] in ("gmail.com", "googlemail.com")


def gmail_compose(email, sender):
    """Gmail's own new-email page with the address, subject and text filled in."""
    from urllib.parse import quote, urlencode  # noqa: PLC0415

    fields = {"view": "cm", "fs": "1", "authuser": sender, "to": _line(email["to"]),
              "su": _line(email["subject"]), "body": str(email.get("body") or "")}
    return f"https://mail.google.com/mail/?{urlencode(fields, quote_via=quote)}"


def _show_attachments(email, root, everywhere=False):
    """Windows: also show the CV and cover letter, selected in File Explorer. The new Outlook
    (and webmail) opens a saved email as a message received, not a draft: a reply, or the text
    pasted into a new email, leaves the attachments behind, so they are one drag away."""
    if sys.platform != "win32" and not everywhere:
        return
    from .. import desktop  # noqa: PLC0415

    for path in _files(email, root)[:1]:
        desktop.reveal(path)


def send(email, root):
    """Send the email. Returns how it went: "mailbox" (from the candidate's own mailbox) or
    "mail" (the Mac's Mail app)."""
    root = Path(root).resolve()
    own = (_sender() or "").strip()
    if mail.imap_for(own):
        # from the candidate's mailbox itself: it sends or says why, and the copy is in their
        # own Sent folder (Mail's Outbox can keep an email without a word)
        _smtp_send(_message(email, root, own, draft=False), own)
        return "mailbox"
    if mail_app():
        sender = _mail_sender()
        _run(_script(email, root, send=True, sender=sender))
        if not _left_outbox(_line(email["subject"])):
            raise RuntimeError(
                f"Mail: the email to {email['to']} is still waiting in Mail's Outbox, so it was "
                f"not sent. Open Mail and see what it says about "
                f"{sender or 'your email account'} (often: sign in again), then send it from "
                "there or press Send now in Visaly once Mail can send.")
        return "mail"
    _smtp_send(_message(email, root, own, draft=False), own)
    return "mailbox"


def check():
    """Mail can send (asked before a send is recorded): with an app password stored, the
    mailbox itself (every computer, the Mac too: send() then goes from it, not from Mail);
    else on a Mac, Mail has an account; on Windows and Linux there is no other way."""
    own = (_sender() or "").strip()
    if not mail_app() or mail.imap_for(own):
        _server(own)
        return
    _run('tell application "Mail" to if (count of accounts) is 0 then error '
         '"Mail has no email account set up."')
