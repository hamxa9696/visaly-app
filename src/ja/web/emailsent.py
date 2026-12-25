"""An application email the candidate sends themselves is marked sent as soon as it is in their
mailbox's Sent folder, as a form is once the employer's page confirms it.

Visaly puts the email in the mailbox's Drafts (mailer.open_draft) and notes when, in the
application's email.json ("drafted_at"). The candidate reads it and presses Send in their own
mailbox; this module then finds it in Sent (the same recipient and subject, sent after the draft
was made) and records the submission. It only reads the mailbox, with the app password the
candidate stored, and never changes anything in it.
"""

import email
import imaplib
import json
import threading
import time
import unicodedata
from datetime import datetime, timedelta
from email.header import decode_header, make_header
from email.policy import default
from email.utils import parsedate_to_datetime

from .. import mail, run, tracking
from ..db import transaction
from . import state

FAST, SLOW = 15, 300  # seconds between looks: just after a draft was made, and otherwise
FRESH = timedelta(minutes=30)  # how long a new draft is looked for quickly
KEEP = timedelta(days=21)  # a draft not sent in three weeks is no longer looked for


BIGGEST = 1_000_000  # bytes: an email.json larger than this is not an email Visaly wrote
SKEW = timedelta(minutes=15)  # the mailbox's clock and the computer's may differ this much


def _when(value):
    """A time as this computer's local time without a zone, the way drafted_at is written; a
    time with a zone (edited by hand, or written elsewhere) is turned into local time: compared
    as it was, it stopped the watch (naive and aware times cannot be subtracted)."""
    try:
        found = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return found.astimezone().replace(tzinfo=None) if found.tzinfo else found


def pending(folder, now=None):
    """{app_id: email} for emails put in Drafts that are not recorded as sent yet."""
    now = now or datetime.now()
    found = {}
    root = folder / "applications"
    for path in root.glob("*/email.json") if root.is_dir() else []:
        try:
            if path.stat().st_size > BIGGEST:
                continue
            draft = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(draft, dict):
            continue  # a list or a bare value: nothing Visaly wrote
        made = _when(draft.get("drafted_at"))
        to, subject = draft.get("to"), draft.get("subject")
        if made and now - made < KEEP and isinstance(to, str) and to.strip() \
                and isinstance(subject, str) and subject.strip():
            found[path.parent.name] = draft
    if not found:
        return {}
    with transaction(folder) as connection:
        sent = {row[0] for row in connection.execute(
            "SELECT application_id FROM application_outcomes WHERE status = 'submitted'")}
    return {app_id: draft for app_id, draft in found.items() if app_id not in sent}


SENT_NAMES = ("Sent", "Sent Items", "Sent Messages", "Sent Mail", "Gesendet",
              "Gesendete Elemente", "Gesendete Objekte", "Éléments envoyés", "Messages envoyés",
              "Envoyés", "Enviados", "Elementos enviados", "Itens enviados", "Posta inviata",
              "Inviati", "Verzonden", "Verzonden items", "Skickat", "Skickade objekt", "Sendt",
              "Sendte elementer", "Lähetetyt", "Wysłane", "Odeslané", "Gönderilmiş Öğeler",
              "Отправленные")


def _sent_folder(client):
    """The mailbox's Sent folder, quoted for IMAP: the one marked \\Sent ("[Gmail]/Sent Mail",
    or its name in the account's language), else one named Sent in a language mailboxes use."""
    from .mailer import find_folder  # noqa: PLC0415

    return find_folder(client, b"\\sent", SENT_NAMES)


def _same(a, b):
    def plain(text):
        return " ".join(unicodedata.normalize("NFKC", str(text or "")).split()).casefold()
    return plain(a) == plain(b)


def _subject(raw):
    try:
        return str(make_header(decode_header(str(raw or ""))))
    except (ValueError, LookupError, UnicodeError):  # a broken or unknown encoding
        return str(raw or "")


def _sent_at(header):
    """When a message in Sent was sent, as local time without a zone, or None."""
    try:
        when = parsedate_to_datetime(str(header["Date"] or ""))
    except (TypeError, ValueError, IndexError):
        return None
    return when.astimezone().replace(tzinfo=None) if when.tzinfo else when


def find(client, folder_name, draft, taken=None, alone=False):
    """When the email was sent (its Date header), if it is in Sent, else None. A message counts
    when it went to the draft's address after the draft was made (an earlier email with the
    same subject, an application to the same employer before, is not it) and has its subject.
    When the candidate changed the subject, it still counts if it is the only email waiting
    for that address and the message carries attachments. `taken` holds the messages already
    matched to another draft in this look, so one email in Sent is one application."""
    taken = set() if taken is None else taken
    made = _when(draft["drafted_at"]) or datetime.now()
    to = " ".join(str(draft["to"]).split())
    if not to or '"' in to or "\\" in to or not to.isascii():
        return None  # not an address the search could ask for
    since = mail.imap_date(made - timedelta(days=1))  # English month names, whatever the language
    kind, data = client.search(None, "TO", f'"{to}"', "SINCE", since)
    if kind != "OK":
        return None
    other = None
    for number in reversed((data[0] or b"").split() if data else []):
        if number in taken:
            continue
        kind, parts = client.fetch(number, "(BODY.PEEK[HEADER.FIELDS (SUBJECT DATE CONTENT-TYPE)])")
        if kind != "OK" or not parts or not isinstance(parts[0], tuple):
            continue
        header = email.message_from_bytes(parts[0][1], policy=default)
        when = _sent_at(header)
        if when and when < made - SKEW:
            continue  # sent before the draft was made
        if _same(_subject(header["Subject"]), draft["subject"]):
            taken.add(number)
            return str(header["Date"] or "") or "now"
        if alone and when and other is None \
                and str(header.get_content_type()).startswith("multipart/mixed"):
            other = (number, str(header["Date"] or "") or "now")
    if other:
        taken.add(other[0])
        return other[1]
    return None


def check(folder=None, connect=None, now=None):
    """Look once: record every drafted email now in Sent. Returns the app ids recorded."""
    from .inbox import _address  # noqa: PLC0415

    folder = folder or state.folder()
    waiting = pending(folder, now)
    if not waiting:
        return []
    settings = mail.imap_for(_address(folder))
    if not settings:
        return []
    recorded, taken = [], set()
    per_address = {}
    for draft in waiting.values():
        key = " ".join(str(draft["to"]).split()).casefold()
        per_address[key] = per_address.get(key, 0) + 1
    client = (connect or mail.connect)(settings)
    try:
        sent_folder = _sent_folder(client)
        if not sent_folder or client.select(sent_folder, readonly=True)[0] != "OK":
            return []
        # the draft made first is matched first: two drafts with one subject, two emails
        order = sorted(waiting.items(), key=lambda item: _when(item[1]["drafted_at"]) or datetime.min)
        for app_id, draft in order:
            alone = per_address[" ".join(str(draft["to"]).split()).casefold()] == 1
            try:
                when = find(client, sent_folder, draft, taken, alone)
            except (imaplib.IMAP4.error, ValueError, TypeError, IndexError) as error:
                if isinstance(error, imaplib.IMAP4.abort):
                    raise  # the connection itself is gone: looked at again later
                continue  # this one email could not be looked for; the others still are
            if not when:
                continue
            observed = (f"Emailed to {draft['to']} from your mailbox: \"{draft['subject']}\", "
                        f"found in Sent ({when}).")
            with transaction(folder) as connection:
                try:
                    tracking.record_outcome(connection, folder, app_id, "submitted", None, observed)
                except ValueError:
                    continue  # recorded already, or no longer an application
                run.event(connection, "submitted", app_id, observed[:500])
            recorded.append(app_id)
    finally:
        try:
            client.logout()
        except (imaplib.IMAP4.error, OSError):
            pass
    return recorded


def due(folder, now=None):
    """Seconds until the next look: soon after a fresh draft, else every few minutes."""
    now = now or datetime.now()
    waiting = pending(folder, now)
    if any(now - (_when(d.get("drafted_at")) or now - KEEP) < FRESH for d in waiting.values()):
        return FAST
    return SLOW


def watch(stop):
    """Runs beside the app: looks in Sent while any drafted email waits to be sent."""
    wait = FAST
    while not stop.wait(wait):
        try:
            folder = state.folder()
        except ValueError:  # no candidate yet
            wait = SLOW
            continue
        try:
            check(folder)
        except Exception:  # noqa: BLE001, S110 - offline, signed out, a broken email.json:
            pass  # looked at again later; the watch itself must not stop for good
        try:
            wait = due(folder)
        except Exception:  # noqa: BLE001
            wait = SLOW


def start(stop):
    threading.Thread(target=watch, args=(stop,), name="visaly-sent", daemon=True).start()


def note_drafted(path, sender):
    """Mark an email.json as put in the mailbox's Drafts now, so Sent is watched for it."""
    draft = json.loads(path.read_text("utf-8"))
    draft.update(drafted_at=datetime.now().isoformat(timespec="seconds"), drafted_in=sender)
    path.write_text(json.dumps(draft, ensure_ascii=False, indent=1), "utf-8")
    return time.time()
