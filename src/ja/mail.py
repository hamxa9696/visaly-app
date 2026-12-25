"""Read employer replies from the candidate's mailbox and update application outcomes.

- Read-only IMAP over TLS: the folder is opened with EXAMINE and bodies are fetched with
  BODY.PEEK, so nothing is marked read, moved or deleted.
- The password (an app password) never lives in Rolecraft files: macOS Keychain
  (service "rolecraft-imap") or the ROLECRAFT_IMAP_PASSWORD environment variable.
- Only new messages since the last run are fetched (UID cursor), capped per run.
- Each message is matched to one submitted application by employer name (and job title
  when the same employer has several), then classified by rules in four languages. Only
  messages the rules can't settle go to the small model tier, as untrusted data.
- Outcomes only move forward (acknowledged < assessment < interview < offer); a rejection
  closes the application. Stored evidence is the sender, date, subject and a short snippet.
"""

import email
import email.policy
import hashlib
import imaplib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from datetime import UTC, datetime
from email.parser import BytesParser
from email.utils import parseaddr, parsedate_to_datetime
from html import unescape

from . import hosts, keystore, policy, tracking
from .db import transaction
from .discovery import now
from .inputs import encode
from .sponsors import core, fold

KEYCHAIN_SERVICE = "rolecraft-imap"
MAX_MESSAGES = 200
MAX_BYTES = 2_000_000
RANK = {"submitted": 0, "acknowledged": 1, "assessment": 2, "interview": 3, "offer": 4}
TERMINAL = {"offer", "rejected", "withdrawn"}
ATS_SENDERS = (
    "greenhouse.io",
    "greenhouse-mail.io",
    "lever.co",
    "ashbyhq.com",
    "myworkday.com",
    "myworkdayjobs.com",
    "smartrecruiters.com",
    "personio.de",
    "personio.com",
    "teamtailor.com",
    "recruitee.com",
    "workable.com",
    "workablemail.com",
    "jobvite.com",
    "breezy.hr",
    "pinpointhq.com",
    "join.com",
    "bamboohr.com",
    "successfactors.com",
    "icims.com",
    "taleo.net",
    "applytojob.com",
    "jazzhr.com",
    "softgarden.de",
    "softgarden.io",
    "jobylon.com",
    "homerun.co",
    "freshteam.com",
    "zohorecruit.com",
    "indeedemail.com",
)
RULES = (
    (
        "rejected",
        re.compile(
            r"regret to inform|not (?:be )?(?:moving|taking) (?:you |your application )?"
            r"forward|decided (?:to )?(?:proceed|move forward|continue|go) with (?:an)?other|"
            r"(?:will not|won.t) be (?:progressing|proceeding|moving)|decided not to (?:proceed|move|"
            r"progress)|position has (?:now )?been filled|(?:pursue|pursuing) other candidates|"
            r"not (?:been )?(?:successful|selected|shortlisted)|other candidates whose|unable to offer "
            r"you|absage|nicht berücksichtigen|afwijzing|niet verder|pas donner suite|ne pas retenir|"
            r"(?:entschieden|entscheiden)[^.]{0,80}\bander(?:e|en) (?:kandidat|bewerber)|"
            r"\bander(?:e|en) (?:kandidat|bewerber)\w*[^.]{0,40}entschieden|"
            r"voor een andere kandida|(?:retenu|retenir) (?:une autre candidature|un autre candidat)|"
            r"(?:otro|otra) (?:candidato|candidata|candidatura)|(?:altro|altra) (?:candidato|candidatura)",
            re.IGNORECASE,
        ),
    ),
    (
        "offer",
        re.compile(
            r"pleased to offer you|offer of employment|job offer|offer letter|"
            r"arbeitsvertrag|vertragsangebot|aanbod om|arbeidsovereenkomst|offre d'emploi|"
            r"proposition d'embauche",
            re.IGNORECASE,
        ),
    ),
    (
        "interview",
        re.compile(
            r"\binterview\b|invite you (?:to|for) (?:a |an )?(?:call|chat|conversation|meeting)|"
            r"schedule (?:a|an|some) (?:call|time|chat)|your availability|book a (?:time|slot)|"
            r"vorstellungsgespräch|kennenlerngespräch|sollicitatiegesprek|kennismakingsgesprek|"
            r"\bentretien\b",
            re.IGNORECASE,
        ),
    ),
    (
        "assessment",
        re.compile(
            r"\bassessment\b|online test|coding (?:challenge|exercise)|case study|take-home|"
            r"hackerrank|codility|testgorilla|questionnaire|aptitude test|"
            r"eignungstest|\btoets\b|test en ligne",
            re.IGNORECASE,
        ),
    ),
    (
        "acknowledged",
        re.compile(
            r"(?:received|receipt of) your application|thank(?:s| you) for (?:applying|your application)|"
            r"application (?:has been )?(?:received|submitted)|bewerbung (?:ist )?(?:bei uns )?"
            r"eingegangen|(?:vielen )?dank für ihre bewerbung|ihre bewerbung erhalten|"
            r"sollicitatie (?:is )?ontvangen|bedankt voor (?:je|uw) sollicitatie|"
            r"candidature (?:a bien été )?reçue|(?:bien )?reçu votre candidature|"
            r"merci pour votre candidature|(?:hemos recibido|gracias por) (?:tu|su) (?:solicitud|"
            r"candidatura|postulación)|(?:abbiamo ricevuto|grazie per) la (?:tua|sua) candidatura",
            re.IGNORECASE,
        ),
    ),
)
# Where the earlier messages of a thread begin. Bodies are read as one line, so Outlook's
# "From: ... Sent: ... To:" header counts as well as Gmail's "On ... wrote:".
QUOTED = re.compile(
    r"(?m)^>|-{2,}\s*(?:Original Message|Forwarded message|Ursprüngliche Nachricht|"
    r"Message d'origine)|\bOn .{5,80} wrote:|\bAm .{5,80} schrieb|\bOp .{5,80} schreef|"
    r"\bLe .{5,80} a écrit|\bEl .{5,80} escribió|\bIl .{5,80} ha scritto|_{8,}|"
    r"\b(?:From|Von|Van|De) ?:\s.{1,200}?\b(?:Sent|Date|Gesendet|Datum|Verzonden|Envoyé|Enviado)"
    r" ?:\s.{1,200}?\b(?:To|An|Aan|À|Para) ?:\s"
)
ALERTS = re.compile(
    r"job alert|jobs? (?:for you|you may like|matching)|recommended jobs|new jobs|newsletter|"
    r"unsubscribe from (?:job )?alerts",
    re.IGNORECASE,
)


# ---------------------------------------------------------------- configuration


def configure(folder, *, host, user, mailbox="INBOX", port=993):
    if not re.fullmatch(r"[A-Za-z0-9.-]+", host or ""):
        raise ValueError("Give the IMAP server host name, e.g. imap.gmail.com.")
    if not user or len(user) > 200:
        raise ValueError("Give the mailbox user name (usually the email address).")
    data = policy.load(folder)
    data["mailbox"] = {"host": host, "port": int(port), "user": user, "folder": mailbox}
    policy.save(folder, data)
    return {
        "mailbox": data["mailbox"],
        "store_password": (
            keystore.store_command(KEYCHAIN_SERVICE, user)
            or "export ROLECRAFT_IMAP_PASSWORD=<app password>  # in the scheduler environment"
        ),
        "note": "Use an app password (Gmail, Outlook and iCloud offer them). "
        "Rolecraft opens the mailbox read-only and never stores the password.",
    }


def has_secret(user):
    """True when an app password for this mailbox is stored (the Mac's Keychain or Windows
    Credential Manager); it is not read here."""
    if os.environ.get("ROLECRAFT_IMAP_PASSWORD"):
        return True
    if not user:
        return False
    return keystore.has(KEYCHAIN_SERVICE, user)


IMAP_HOSTS = {"gmail.com": "imap.gmail.com", "googlemail.com": "imap.gmail.com",
              "outlook.com": "outlook.office365.com", "hotmail.com": "outlook.office365.com",
              "live.com": "outlook.office365.com", "icloud.com": "imap.mail.me.com",
              "me.com": "imap.mail.me.com", "yahoo.com": "imap.mail.yahoo.com"}


def imap_for(address):
    """The mailbox settings for an address whose app password is in the Keychain, else None."""
    address = (address or "").strip().lower()
    host = IMAP_HOSTS.get(address.rsplit("@", 1)[-1])
    if not host or not has_secret(address):
        return None
    return {"host": host, "port": 993, "user": address, "folder": "INBOX"}


def secret(user):
    value = os.environ.get("ROLECRAFT_IMAP_PASSWORD")
    if value:
        return value
    found = keystore.get(KEYCHAIN_SERVICE, user)
    if found:
        return found
    raise ValueError(
        f"MAIL_NO_PASSWORD: store an app password in {keystore.store_name() or 'the Keychain'} "
        "(see `ja mail setup`)."
    )


# ---------------------------------------------------------------- IMAP


def connect(settings):
    client = imaplib.IMAP4_SSL(settings["host"], settings.get("port", 993), timeout=60)
    client.login(settings["user"], secret(settings["user"]))
    return client


MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def imap_date(day):
    return f"{day.day:02d}-{MONTHS[day.month - 1]}-{day.year}"


def fetch_new(client, mailbox, cursor, since=None):
    """Yield (uid, raw_bytes) for messages newer than the cursor. Never alters the mailbox."""
    status, _ = client.select(f'"{mailbox}"', readonly=True)
    if status != "OK":
        raise ValueError(f"MAIL_FOLDER: cannot open {mailbox}.")
    validity = int(client.response("UIDVALIDITY")[1][0])
    start = cursor["last_uid"] + 1 if cursor and cursor["uidvalidity"] == validity else None
    if start is None:
        # First run (or the server reset UIDs): look back to the oldest open submission.
        day = since or datetime.now(UTC).date()
        _, data = client.uid("SEARCH", "SINCE", imap_date(day))
    else:
        _, data = client.uid("SEARCH", "UID", f"{start}:*")
    uids = [int(item) for item in (data[0] or b"").split()]
    uids = [uid for uid in uids if start is None or uid >= start][-MAX_MESSAGES:]
    messages = []
    for uid in uids:
        _, sized = client.uid("FETCH", str(uid), "(RFC822.SIZE)")
        match = re.search(rb"RFC822\.SIZE (\d+)", sized[0] if sized and sized[0] else b"")
        if match and int(match[1]) > MAX_BYTES:
            messages.append((uid, None))
            continue
        _, parts = client.uid("FETCH", str(uid), "(BODY.PEEK[])")
        raw = next((part[1] for part in parts if isinstance(part, tuple)), None)
        messages.append((uid, raw))
    return validity, messages


# ---------------------------------------------------------------- the Mac's Mail app
# Reads the inbox of the Mail app (the candidate's own account there): no password, read-only.

MAILAPP = "Mail app"
# Only the newest messages of each account's inbox, their details read in one request per
# account: asking Mail which messages arrived after a date makes it go through the whole inbox,
# which took minutes on a 55,000-message Gmail inbox (2026-12-14).
MAILAPP_LIST = """
on run argv
  set lastId to (item 1 of argv) as integer
  set newest to (item 3 of argv) as integer
  set out to ""
  set total to 0
  with timeout of 900 seconds
    tell application "Mail"
      if (count of accounts) is 0 then error "Mail has no email account set up."
      repeat with a in accounts
        try
          set mb to mailbox "INBOX" of a
          set n to count of messages of mb
          set total to total + n
          if n > newest then set n to newest
          if n > 0 then
            set ids to id of messages 1 thru n of mb
            set senders to sender of messages 1 thru n of mb
            set subjects to subject of messages 1 thru n of mb
            repeat with k from 1 to n
              set i to item k of ids
              if i > lastId then set out to out & i & (character id 30) & (item k of senders) & (character id 30) & (item k of subjects) & (character id 30) & (name of a) & (character id 31)
            end repeat
          end if
        end try
      end repeat
    end tell
  end timeout
  return (total as text) & (character id 29) & out
end run
"""
MAILAPP_SOURCE = """
on run argv
  with timeout of 300 seconds
    tell application "Mail"
      set mb to mailbox "INBOX" of account (item 2 of argv)
      set n to count of messages of mb
      if n > ((item 3 of argv) as integer) then set n to (item 3 of argv) as integer
      repeat with k from 1 to n
        if id of message k of mb is ((item 1 of argv) as integer) then return source of message k of mb
      end repeat
      return source of (first message of mb whose id is ((item 1 of argv) as integer))
    end tell
  end timeout
end run
"""
NEWEST = 60  # messages of each inbox looked at in a check (it runs every half hour)
# One message by its id, in whichever account's inbox holds it (an earlier reply read again)
MAILAPP_BY_ID = """
on run argv
  with timeout of 300 seconds
    tell application "Mail"
      repeat with acc in accounts
        try
          return source of (first message of mailbox "INBOX" of acc whose id is ((item 1 of argv) as integer))
        end try
      end repeat
    end tell
  end timeout
  return ""
end run
"""
ABOUT_APPLYING = re.compile(
    r"application|applying|applied|candidat|interview|recruit|talent|hiring|careers?|position|"
    r"vacancy|your interest|bewerbung|sollicitatie|candidature|colloquio|entretien|solicitud|"
    r"postulaci|vacature|応募|採用|面接", re.IGNORECASE)
MAX_SOURCES = 60


def mailapp_available():
    """The Mac's Mail app can be read (macOS only; elsewhere replies come by IMAP)."""
    return sys.platform == "darwin"


def _osascript(script, *args, runner=subprocess.run, timeout=120):
    if not mailapp_available():
        raise ValueError("MAIL_APP: the Mail app can be read only on a Mac. Store an app "
                         "password for your mailbox so Visaly reads it directly.")
    try:
        done = runner(["osascript", "-e", script, *args], capture_output=True, timeout=timeout,
                      check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError("MAIL_APP: the Mail app did not answer in time.") from error
    if done.returncode:
        raise ValueError(f"MAIL_APP: {done.stderr.decode('utf-8', 'replace').strip()[:200]}")
    return done.stdout


def fetch_mailapp(cursor, since=None, applications=(), runner=subprocess.run):
    """(validity, [(id, raw_bytes)], messages in the inbox) from the Mail app's inbox.

    Only senders and subjects are listed; a message is read in full only when it names an
    employer the candidate applied to or its subject is about an application. The rest are
    never opened."""
    last = cursor["last_uid"] if cursor else 0
    day = since or datetime.now(UTC).date()
    back = 3 if cursor else max(1, min(90, (datetime.now(UTC).date() - day).days + 2))
    listed = _osascript(MAILAPP_LIST, str(last), str(back), str(NEWEST), runner=runner, timeout=960)
    total, _, rest = listed.partition(b"\x1d")
    messages = []
    for chunk in rest.split(b"\x1f"):
        parts = chunk.strip(b"\r\n").split(b"\x1e")
        if len(parts) == 3:
            parts.append(b"")  # an older listing without the account
        if len(parts) != 4 or not parts[0].strip().isdigit():
            continue
        account = parts[3].decode("utf-8", "replace")
        name, address = parseaddr(parts[1].decode("utf-8", "replace"))
        subject = parts[2].decode("utf-8", "replace")
        header = {"sender_name": name, "sender": address.lower(), "subject": subject,
                  "body": "", "received": None}
        wanted = ABOUT_APPLYING.search(subject) or match(header, applications)[1] != "unmatched"
        messages.append((int(parts[0]), bool(wanted), account))
    messages.sort()
    out, read = [], 0
    for number, wanted, account in messages:
        raw = None
        if wanted and read < MAX_SOURCES:
            read += 1
            try:
                raw = _osascript(MAILAPP_SOURCE, str(number), account, str(NEWEST), runner=runner,
                                 timeout=330)
            except ValueError:
                raw = None
            if raw and len(raw) > MAX_BYTES:
                raw = None
        out.append((number, raw))
    return 1, out, int(total.strip()) if total.strip().isdigit() else 0


# ---------------------------------------------------------------- parsing and matching


def strip_html(value):
    value = re.sub(r"(?is)<(script|style).*?</\1>", " ", value)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", value)).split())


def parse(raw):
    message = email.message_from_bytes(raw, policy=email.policy.default)
    plain, html_text = None, None
    for part in message.walk():
        if part.is_attachment():
            continue
        kind = part.get_content_type()
        try:
            content = part.get_content()
        except (LookupError, ValueError):
            # a character set Python does not know ("unknown-8bit", a misspelt one): the text
            # is still read, as UTF-8 where it can be
            raw_part = part.get_payload(decode=True)
            if not isinstance(raw_part, bytes):
                continue
            content = raw_part.decode("utf-8", "replace")
        if kind == "text/plain" and plain is None:
            plain = content
        elif kind == "text/html" and html_text is None:
            html_text = content
    body = " ".join((plain or "").split()) or strip_html(html_text or "")
    name, address = parseaddr(str(message.get("From", "")))
    try:
        sent = parsedate_to_datetime(str(message.get("Date")))
        # "-0000" (no zone given) is UTC, not this computer's own time zone
        received = (sent if sent.tzinfo else sent.replace(tzinfo=UTC)).astimezone(UTC).isoformat()
    except (TypeError, ValueError, OverflowError):
        received = None
    message_id = str(message.get("Message-ID", "")).strip()
    return {
        "key": hashlib.sha256((message_id or raw[:4000].hex()).encode()).hexdigest()[:32],
        "sender_name": name,
        "sender": address.lower(),
        "subject": " ".join(str(message.get("Subject", "")).split())[:300],
        "received": received,
        "body": body[:20_000],
        "list": bool(message.get("List-Unsubscribe")) and bool(message.get("List-Id")),
    }


def open_applications(connection):
    rows = connection.execute(
        "SELECT a.id, j.job_json, "
        "(SELECT at FROM application_outcomes WHERE application_id=a.id AND status='submitted') "
        "AS submitted_at, "
        "(SELECT status FROM application_outcomes WHERE application_id=a.id ORDER BY id DESC "
        "LIMIT 1) AS latest "
        "FROM applications a JOIN jobs j ON j.id = a.job_id WHERE EXISTS (SELECT 1 FROM application_outcomes o "
        "WHERE o.application_id=a.id AND o.status='submitted')"
    ).fetchall()
    result = []
    for row in rows:
        if row["latest"] in TERMINAL:
            continue
        job = json.loads(row["job_json"])
        result.append(
            {
                "id": row["id"],
                "company": str(job.get("company") or ""),
                "title": str(job.get("title") or ""),
                "submitted_at": row["submitted_at"],
                "latest": row["latest"],
            }
        )
    return result


def domain_label(address):
    host = address.rsplit("@", 1)[-1]
    if any(host == s or host.endswith("." + s) for s in ATS_SENDERS):
        return ""
    parts = host.split(".")
    return (
        parts[-3]
        if len(parts) >= 3 and parts[-2] in SECOND_LEVEL
        else parts[-2]
        if len(parts) > 1
        else host
    )


# northwind.co.uk, northwind.org.uk, northwind.com.au, northwind.ne.jp: the name is one further in
SECOND_LEVEL = {"co", "com", "org", "net", "ac", "gov", "ltd", "plc", "ne", "or", "edu", "gen"}


def _german(value):
    return str(value or "").translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae",
                                                     "Ö": "Oe", "Ü": "Ue", "ß": "ss"}))


def own_domain(address, company):
    """The sender writes from the employer's own domain: fallow-transit.com and
    fallowtransit.co.uk for Fallow Transit, cafemueller.de as well as cafemuller.de for Café
    Müller."""
    label = fold(domain_label(address or "")).replace(" ", "")
    if not label or not str(company or "").strip():
        return False
    return label in {core(company).replace(" ", ""), core(_german(company)).replace(" ", "")}


# Words around a one-word name that show it is the employer's ("applying to Signal", "the Signal
# team"); a one-word name may otherwise be any word in a receipt from someone else
NAMED_AT = r"(?:\b(?:at|to|in|with|from|join|joining|for|of|by|bei|chez|bij|presso)\s+(?:the\s+)?{key}\b|" \
           r"\b{key}\s+(?:team|talent|recruit\w*|hiring|careers?|hr|people|jobs?|ltd|limited|inc|gmbh)\b)"


def mentions(name, haystack, strict=False):
    key = core(str(name or ""))
    if len(key) < 3 or not re.search(rf"\b{re.escape(key)}\b", haystack):
        return False
    if strict and " " not in key:
        return re.search(NAMED_AT.format(key=re.escape(key)), haystack) is not None
    return True


def hiring_system(address):
    host = (address or "").rsplit("@", 1)[-1].lower()
    return any(host == s or host.endswith("." + s) for s in ATS_SENDERS)


def about_applying(message):
    """Whether an email is about a job application at all, before any company is looked for:
    its subject says so, it comes from a hiring system, or a personal (not mailing-list) email
    speaks of applying. Newsletters, offers and notifications that only name a company
    ("anthropic" in a news digest, "Signal" in a code review) are not."""
    if hiring_system(message.get("sender")) or ABOUT_APPLYING.search(message.get("subject") or ""):
        return True
    return not message.get("list") and bool(ABOUT_APPLYING.search((message.get("body") or "")[:3000]))


def retire_unclear(connection):
    """Emails kept as 'read yourself' that the matching now sees are not about an
    application (a newsletter that named a company) are set aside. Only the sender and
    subject are kept, so those decide. Returns how many."""
    rows = connection.execute(
        "SELECT m.message_key, m.sender, m.subject, j.job_json FROM mail_seen m "
        "LEFT JOIN applications a ON a.id = m.application_id LEFT JOIN jobs j ON j.id = a.job_id "
        "WHERE m.action = 'unclear'").fetchall()
    gone = []
    for row in rows:
        company = (json.loads(row["job_json"]).get("company") or "") if row["job_json"] else ""
        own = own_domain(row["sender"], company)
        if hiring_system(row["sender"]) or ABOUT_APPLYING.search(row["subject"] or "") or own:
            continue
        gone.append(row["message_key"])
    connection.executemany(
        "UPDATE mail_seen SET action = 'skipped', application_id = NULL WHERE message_key = ?",
        [(key,) for key in gone])
    return len(gone)


def match(message, applications):
    """Return (application, reason) for exactly one plausible application, else (None, reason)."""
    head = fold(" ".join((message.get("sender_name") or "", message.get("subject") or "")))
    folded = fold(" ".join((head, (message.get("body") or "")[:6000])))
    applying = about_applying(message)
    hits = [
        app
        for app in applications
        if (
            # a one-word name in the body ("Signal", "Side") must read as the employer's
            (applying and (mentions(app["company"], head)
                           or mentions(app["company"], folded, strict=True)))
            or own_domain(message.get("sender"), app["company"])
        )
        and (
            not message["received"]
            or not app["submitted_at"]
            or message["received"] >= app["submitted_at"][:10]
        )
    ]
    if not hits:
        return None, "unmatched"
    if len(hits) > 1:
        titled = [app for app in hits
                  if fold(app.get("title") or "") and fold(app.get("title") or "") in folded]
        if len(titled) != 1:
            return None, "ambiguous"
        hits = titled
    return hits[0], "matched"


# "Unfortunately" alone proves nothing: receipts say "unfortunately we can't answer everyone".
SOFT_NO = re.compile(r"unfortunately|leider|helaas|malheureusement|purtroppo", re.IGNORECASE)
RECEIPT = re.compile(
    r"will review your application|be in touch if|high volume|(?:aren.t|not|unable) (?:be )?able to "
    r"(?:personally )?(?:respond|reply)|respond to (?:every|each)|only (?:shortlisted|successful) "
    r"candidates", re.IGNORECASE)


# A receipt often says what may come next ("if you meet our qualifications, we will reach out
# to schedule an interview"). That is not an invitation. Sentences that only say what may
# happen are left out before a receipt is read as one; if words of invitation stand elsewhere
# in the message, the model reads it.
MAYBE = re.compile(
    r"[^.!?]*\b(?:if|should|whether|in case|falls|sofern|wenn|indien|mocht)\b[^.!?]*", re.IGNORECASE)
# Nor are sentences that only describe the hiring process or offer help with it ("adjustments
# during our recruitment and interview process", "an accommodation for the interview process"),
# or an address such as interviews@...
ABOUT_PROCESS = re.compile(
    r"\S+@\S+|[^.!?]*\b(?:accommodat\w*|adjustments?|disabilit\w*|(?:interview|recruitment|hiring|"
    r"selection) process)\b[^.!?]*", re.IGNORECASE)
INVITING = re.compile(
    r"invit(?:e|ing) you|your availability|book a (?:time|slot)|calendly|are you (?:available|free)|"
    r"would (?:like|love) to (?:interview|speak|meet|talk)", re.IGNORECASE)


def rule_status(message):
    current = QUOTED.split(message["body"])[0]
    text = " ".join((message["subject"], current[:6000]))
    found = [status for status, pattern in RULES if pattern.search(text)]
    if "interview" in found and "acknowledged" in found:
        flat = " ".join(text.split())
        if not dict(RULES)["interview"].search(ABOUT_PROCESS.sub(" ", MAYBE.sub(" ", flat))):
            if INVITING.search(flat):
                return "interview", False
            found.remove("interview")  # the receipt only says an interview may follow
    if SOFT_NO.search(text) and "rejected" not in found:
        if found == ["acknowledged"] and RECEIPT.search(text):
            return "acknowledged", True  # a receipt that apologises for not answering everyone
        return "rejected", False  # might be a rejection: not sure enough to record
    if not found:
        return None, False
    # A rejection that mentions the interview stage is still a rejection; other conflicts
    # (e.g. interview + assessment) take the further stage but are flagged as unsure.
    if found[0] == "rejected":
        return "rejected", not {"offer"} & set(found)
    top = found[0]
    certain = len(set(found) - {"acknowledged"}) <= 1
    return top, certain


def classify_with_model(items, *, host, invoker, log):
    payload = {
        "replies": [
            {
                "key": item["key"],
                "employer": item["company"],
                "subject": item["subject"],
                "text": item["body"][:1500],
            }
            for item in items
        ]
    }
    allowed = {"acknowledged", "assessment", "interview", "offer", "rejected", "unrelated"}

    def validate(result):
        replies = result["replies"]
        if [entry["key"] for entry in replies] != [item["key"] for item in items]:
            raise ValueError("Return one reply per key, in order.")
        for entry in replies:
            if entry["status"] not in allowed or entry["confidence"] not in ("high", "low"):
                raise ValueError("Use only the allowed status and confidence values.")
        return {entry["key"]: entry for entry in replies}

    value, _ = hosts.ask(
        "classify_reply", payload, validate, host=host, ref="mail", log=log, invoker=invoker
    )
    return value


# ---------------------------------------------------------------- the check


def evidence(message):
    snippet = message["body"][:280]
    return (
        f"Email {message['received'] or ''} from {message['sender']}: "
        f"{message['subject']} — {snippet}"
    )[:1400]


def check(folder, *, host=None, invoker=hosts.invoke, client_factory=connect):
    settings = policy.load(folder).get("mailbox")
    if not settings:
        return {"status": "not_configured"}
    via_app = settings.get("via") == "mailapp"
    mailbox = MAILAPP if via_app else settings.get("folder", "INBOX")
    with transaction(folder) as connection:
        retire_unclear(connection)
        cursor = connection.execute(
            "SELECT * FROM mail_cursor WHERE mailbox = ?", (mailbox,)
        ).fetchone()
        waiting = open_applications(connection)
        dates = [a["submitted_at"][:10] for a in waiting if a["submitted_at"]]
    since = datetime.fromisoformat(min(dates)).date() if dates else None
    in_inbox = None
    if via_app:
        validity, raw_messages, in_inbox = fetch_mailapp(cursor, since, waiting)
    else:
        client = client_factory(settings)
        try:
            validity, raw_messages = fetch_new(client, mailbox, cursor, since)
        finally:
            try:
                client.logout()
            except (imaplib.IMAP4.error, OSError):
                pass

    summary = {
        "status": "ok",
        "fetched": len(raw_messages),
        "recorded": [],
        "unclear": 0,
        "unmatched": 0,
        "ambiguous": 0,
    }
    if in_inbox is not None:
        summary["in_inbox"] = in_inbox
    pending_model = []
    decisions = []
    own_address = str(settings.get("user") or "").strip().lower()
    with transaction(folder) as connection:
        applications = open_applications(connection)
        seen = {row[0] for row in connection.execute("SELECT message_key FROM mail_seen")}
        for uid, raw in raw_messages:
            if raw is None:
                continue
            message = parse(raw)
            if message["key"] in seen:
                continue
            message["uid"] = uid
            if "@" in own_address and message["sender"] == own_address:
                # the candidate's own email (a copy of an application): never a reply
                decisions.append((message, None, None, "skipped"))
                continue
            if message["list"] and ALERTS.search(message["subject"] + " " + message["body"][:2000]):
                decisions.append((message, None, None, "skipped"))
                continue
            app, reason = match(message, applications)
            if not app:
                decisions.append((message, None, None, reason))
                continue
            status, certain = rule_status(message)
            if status and certain:
                decisions.append((message, app, status, "rule"))
            else:
                pending_model.append(
                    {**message, "company": app["company"], "app": app, "hint": status}
                )

    if pending_model and host:

        def log(kind, ref, host_name, tier, est_in, est_out, outcome):
            with transaction(folder) as connection:
                hosts.record(connection, kind, ref, host_name, tier, est_in, est_out, outcome)

        try:
            verdicts = classify_with_model(pending_model, host=host, invoker=invoker, log=log)
        except hosts.HostLimit:
            summary["limit"] = True
            verdicts = {}
        except (hosts.HostError, hosts.TaskFailed):
            verdicts = {}
        for item in pending_model:
            verdict = verdicts.get(item["key"])
            if verdict and verdict["confidence"] == "high" and verdict["status"] != "unrelated":
                decisions.append((item, item["app"], verdict["status"], "model"))
            elif verdict and verdict["status"] == "unrelated":
                decisions.append((item, None, None, "skipped"))
            elif verdicts or not host:
                decisions.append((item, item["app"], None, "unclear"))
            # no verdict because of a limit: leave unseen so the next run retries
    elif pending_model:
        decisions.extend((item, item["app"], None, "unclear") for item in pending_model)

    retried = {item["key"] for item in pending_model} - {d[0]["key"] for d in decisions}
    with transaction(folder) as connection:
        for message, app, status, how in decisions:
            action = how
            if status and app:
                current = connection.execute(
                    "SELECT status FROM application_outcomes WHERE application_id=? "
                    "ORDER BY id DESC LIMIT 1",
                    (app["id"],),
                ).fetchone()["status"]
                forward = status == "rejected" or RANK.get(status, 0) > RANK.get(current, 0)
                if current in TERMINAL or not forward:
                    action = "unchanged"
                else:
                    tracking.record_outcome(
                        connection, folder, app["id"], status, None, evidence(message)
                    )
                    action = "recorded"
                    summary["recorded"].append(
                        {
                            "application_id": app["id"],
                            "company": app["company"],
                            "status": status,
                            "subject": message["subject"][:120],
                        }
                    )
            elif how in ("unmatched", "ambiguous", "unclear"):
                summary[how] += 1
            connection.execute(
                "INSERT OR IGNORE INTO mail_seen(message_key, mailbox, uid, received_at, sender, "
                "subject, application_id, status, action, seen_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    message["key"],
                    mailbox,
                    message["uid"],
                    message["received"],
                    message["sender"],
                    message["subject"][:300],
                    app["id"] if app else None,
                    status,
                    action
                    if action
                    in ("recorded", "unchanged", "unmatched", "ambiguous", "unclear", "skipped")
                    else "unclear",
                    now(),
                ),
            )
        uids = [uid for uid, raw in raw_messages]
        blocked = [d for d in pending_model if d["key"] in retried]
        last = (
            (min(item["uid"] for item in blocked) - 1) if blocked else (max(uids) if uids else None)
        )
        if last is None and cursor and cursor["uidvalidity"] == validity:
            last = cursor["last_uid"]
        connection.execute(
            "INSERT OR REPLACE INTO mail_cursor(mailbox, uidvalidity, last_uid, checked_at) "
            "VALUES (?, ?, ?, ?)",
            (mailbox, validity, last or 0, now()),
        )
    if via_app:  # receipts an earlier rule read as interview calls are put right
        try:
            summary["put_right"] = reread_interviews(folder)
        except Exception:  # noqa: BLE001 - never worth failing the inbox check for
            pass
    return summary


def reread_interviews(folder, runner=subprocess.run):
    """Put right replies that an earlier rule read as an invitation to an interview when they
    were receipts. Each such message is read again from the Mail app; when today's rules call
    it a receipt, the interview on record is removed and the receipt kept. Returns what was
    put right. Run with each inbox check (each message once: one that stays an interview is not
    read again); a mailbox on a mail server is not re-read."""
    fixed = []
    kept_path = Path(folder) / "mail-reread.json"  # messages read again that stay interviews
    try:
        kept = set(json.loads(kept_path.read_text("utf-8")))
    except (OSError, ValueError):
        kept = set()
    with transaction(folder) as connection:
        rows = connection.execute(
            "SELECT message_key, uid, received_at, sender, subject, application_id FROM mail_seen "
            "WHERE mailbox = ? AND status = 'interview' AND action = 'recorded'", (MAILAPP,)
        ).fetchall()
        for row in [r for r in rows if r["message_key"] not in kept]:
            try:
                message = parse(_osascript(MAILAPP_BY_ID, str(row["uid"]), runner=runner, timeout=320))
            except ValueError:
                message = None  # the message has gone from the inbox: nothing to go on
            if not message or rule_status(message) != ("acknowledged", True):
                kept.add(row["message_key"])
                continue
            start = f"Email {row['received_at'] or ''} from {row['sender']}: {row['subject']}"[:200]
            outcomes = connection.execute(
                "SELECT id, status, evidence_json FROM application_outcomes WHERE application_id = ? "
                "ORDER BY id", (row["application_id"],)).fetchall()
            wrong = [o for o in outcomes if o["status"] == "interview" and str(json.loads(
                o["evidence_json"] or "{}").get("observed", "")).startswith(start)]
            if len(wrong) != 1:
                continue  # not found: leave the record alone (a later answer, a rejection, stays)
            connection.execute("DELETE FROM application_outcomes WHERE id = ?", (wrong[0]["id"],))
            if not any(o["status"] in ("acknowledged", "rejected", "offer", "assessment")
                       or (o["status"] == "interview" and o["id"] != wrong[0]["id"])
                       for o in outcomes):
                tracking.record_outcome(connection, folder, row["application_id"], "acknowledged",
                                        None, evidence({**message, "received": row["received_at"],
                                                        "sender": row["sender"]}))
            connection.execute("UPDATE mail_seen SET status = 'acknowledged', action = 'unchanged' "
                               "WHERE message_key = ?", (row["message_key"],))
            fixed.append({"application_id": row["application_id"], "subject": row["subject"][:120]})
    try:
        kept_path.write_text(json.dumps(sorted(kept)), "utf-8")
    except OSError:
        pass
    return fixed


# ---------------------------------------------------------------- manual import
# `ja application email ID FILE`: one saved message, matched by the exact employer reference.

MANUAL_PATTERNS = (
    ("rejected", r"not moving forward|will not be moving forward|unsuccessful|not selected"),
    ("offer", r"pleased to offer you|offer of employment|job offer"),
    (
        "assessment",
        r"complete (?:the |an |your )?assessment|assessment invitation|technical exercise",
    ),
    (
        "interview",
        r"interview invitation|schedule (?:an |your )?interview|invite you to (?:an )?interview",
    ),
    ("acknowledged", r"received your application|thank you for applying|application received"),
)


def check_text(folder, text, app_id=None, sender="", status=None):
    """An employer's email the candidate pasted (or forwarded the words of). Matched to an
    application and read by the same rules as the inbox; recorded when it is clear. Returns
    what happened, and the applications to choose from when it matches none or several."""
    text = str(text or "").strip()
    if len(text) < 20 or len(text) > 60_000:
        raise ValueError("Paste the whole email: its subject and its words.")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    found_sender = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text[:2000])
    message = {
        "key": "pasted-" + hashlib.sha256(text.encode()).hexdigest()[:24],
        "sender_name": "", "sender": (sender or (found_sender[0] if found_sender else "")).lower(),
        "subject": re.sub(r"^subject:\s*", "", lines[0], flags=re.I)[:300] if lines else "",
        "received": None, "body": " ".join(text.split())[:20_000], "list": False, "uid": 0,
    }
    with transaction(folder) as connection:
        applications = open_applications(connection)
        sent = [a for a in applications]
        if app_id:
            app = next((a for a in sent if a["id"] == app_id), None)
            if not app:
                raise ValueError("That application is not waiting for an answer.")
        else:
            app, reason = match(message, sent)
            if not app:
                return {"status": reason, "choose": [{"application_id": a["id"], "company": a["company"],
                                                      "title": a["title"]} for a in sent]}
        if status:  # the candidate said what the email means
            if status not in RANK and status not in TERMINAL:
                raise ValueError("Unknown answer.")
            certain = True
        else:
            status, certain = rule_status(message)
        if not status:
            return {"status": "unclear", "application_id": app["id"], "company": app["company"],
                    "choose_status": ["acknowledged", "assessment", "interview", "offer", "rejected"]}
        current = connection.execute(
            "SELECT status FROM application_outcomes WHERE application_id=? ORDER BY id DESC LIMIT 1",
            (app["id"],)).fetchone()["status"]
        forward = status == "rejected" or RANK.get(status, 0) > RANK.get(current, 0)
        if current in TERMINAL or not forward:
            return {"status": "unchanged", "application_id": app["id"], "company": app["company"],
                    "read_as": status, "already": current}
        tracking.record_outcome(connection, folder, app["id"], status, None,
                                encode({"source": "pasted_email", "subject": message["subject"],
                                        "certain": certain}))
        connection.execute(
            "INSERT OR IGNORE INTO mail_seen(message_key, mailbox, uid, received_at, sender, subject, "
            "application_id, status, action, seen_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (message["key"], "pasted", 0, now(), message["sender"], message["subject"], app["id"],
             status, "recorded", now()))
        return {"status": "recorded", "application_id": app["id"], "company": app["company"],
                "title": app["title"], "read_as": status}


def import_email(connection, folder, app_id, path):
    if path.stat().st_size > 2_000_000:
        raise ValueError("Import an email message under 2 MB.")
    msg = BytesParser(policy=email.policy.default).parsebytes(path.read_bytes())
    reference = connection.execute(
        "SELECT reference FROM application_outcomes WHERE application_id=? AND status='submitted'",
        (app_id,),
    ).fetchone()
    if not reference or not reference["reference"]:
        raise ValueError(
            "Record the employer's submission reference before matching email outcomes."
        )
    value = reference["reference"]
    body = msg.get_body(preferencelist=("plain",))
    subject = str(msg.get("Subject", "")).strip()
    text = body.get_content() if body and not body.is_attachment() else ""
    if not re.search(rf"(?<!\w){re.escape(value)}(?!\w)", f"{subject}\n{text}", re.IGNORECASE):
        raise ValueError("The email does not contain the exact application reference.")
    # Classify the new message, ignoring quoted threads and automatic forwards.
    current = re.split(
        r"(?m)^>|^-{2,}.*(?:Original Message|Forwarded message)|^On .+ wrote:", text
    )[0]
    content = " ".join(f"{subject} {current}".split())
    for status, pattern in MANUAL_PATTERNS:
        if match := re.search(pattern, content, re.IGNORECASE):
            evidence = encode(
                {
                    "source": "imported_email",
                    "message_id": str(msg.get("Message-ID", ""))[:250],
                    "subject": " ".join(subject.split())[:500],
                    "matched_phrase": match[0],
                }
            )
            return tracking.record_outcome(connection, folder, app_id, status, value, evidence)
    raise ValueError("The referenced email needs a manual outcome classification.")
