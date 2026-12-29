"""Application emails on every computer, in the hard cases: each mailbox provider, no address,
a password store that is missing or failing, offline, a wrong app password, mailboxes in other
languages, broken email.json files, edited subjects, odd file names, and a writer that answers
badly. Only fakes: no real mailbox, password store, browser or network is touched."""

import base64
import contextlib
import imaplib
import json
import os
import smtplib
import subprocess
import sys
import tempfile
import unittest
import unicodedata
from datetime import datetime, timedelta
from email import message_from_bytes
from email.header import Header
from email.policy import default
from email.utils import format_datetime
from pathlib import Path
from unittest import mock

from ja import desktop, keystore, mail
from ja.web import emailsent, emailsetup, mailer, submit

SYSTEMS = ("darwin", "win32", "linux")
MAC_ONLY = ("osascript", "/usr/bin/open", "security", "open")


def on(system):
    return mock.patch.object(sys, "platform", system)


def utf7(text):
    """IMAP's modified UTF-7, as a mailbox sends folder names."""
    out, run = [], []

    def flush():
        if run:
            raw = "".join(run).encode("utf-16-be")
            out.append("&" + base64.b64encode(raw).decode().rstrip("=").replace("/", ",") + "-")
            run.clear()
    for ch in text:
        if 0x20 <= ord(ch) <= 0x7E:
            flush()
            out.append("&-" if ch == "&" else ch)
        else:
            run.append(ch)
    flush()
    return "".join(out)


class Box:
    """A mailbox: its folders, and what happens on append and logout."""

    def __init__(self, rows, append="OK", logout=None):
        self.rows, self.appended, self.answer, self.logout_error = rows, [], append, logout

    def list(self):
        return "OK", list(self.rows)

    def append(self, folder, flags, when, raw):
        self.appended.append((folder, flags, raw))
        return self.answer, [b""]

    def logout(self):
        if self.logout_error:
            raise self.logout_error


class Files:
    """An applications folder with a CV and letter whose names have spaces and accents."""

    def __init__(self, parent=None):
        self.tmp = tempfile.mkdtemp(dir=parent)
        self.root = (Path(self.tmp) / "Jürgen Müller data" / "applications").resolve()
        named = self.root / "APP-1" / "named"
        named.mkdir(parents=True)
        self.cv = named / "Jürgen Müller CV.pdf"
        self.letter = named / "Lettre de motivation é.pdf"
        self.cv.write_bytes(b"%PDF-1.4 cv")
        self.letter.write_bytes(b"%PDF-1.4 letter")
        self.email = {"to": "hr@northwind.example", "subject": "Application for Nurse – Jürgen",
                      "body": "Dear Hiring Manager,\n\nHello.",
                      "attachments": [str(self.cv), str(self.letter),
                                      str(named / "missing.pdf"), "/etc/passwd"]}


# ------------------------------------------------------------------ folders in any language


class FolderTests(unittest.TestCase):
    def test_sent_without_the_sent_flag_in_other_languages(self):
        for name in ("[Gmail]/Gesendet", utf7("Éléments envoyés"), "INBOX.Sent Items",
                     utf7("Отправленные")):
            with self.subTest(name):
                box = Box([b'(\\HasNoChildren) "/" "INBOX"',
                           f'(\\HasNoChildren) "/" "{name}"'.encode()])
                self.assertEqual(f'"{name}"', emailsent._sent_folder(box))  # noqa: SLF001

    def test_a_folder_name_sent_as_a_literal_is_found(self):
        box = Box([b'(\\HasNoChildren) "/" "INBOX"',
                   (b'(\\HasNoChildren \\Sent) "/" {10}', b"Sent Items")])
        self.assertEqual('"Sent Items"', emailsent._sent_folder(box))  # noqa: SLF001

    def test_the_sent_flag_wins_over_a_name(self):
        box = Box([b'(\\HasNoChildren) "/" "Sent"', b'(\\HasNoChildren \\Sent) "." "Gesendet"'])
        self.assertEqual('"Gesendet"', emailsent._sent_folder(box))  # noqa: SLF001

    def test_unquoted_names_and_no_sent_folder(self):
        self.assertEqual('"Sent"', emailsent._sent_folder(Box([b'(\\HasNoChildren) "/" Sent'])))  # noqa: SLF001
        self.assertIsNone(emailsent._sent_folder(Box([b'(\\HasNoChildren) "/" "INBOX"'])))  # noqa: SLF001
        self.assertIsNone(emailsent._sent_folder(Box([])))  # noqa: SLF001

    def test_drafts_in_german_and_none_at_all(self):
        german = utf7("Entwürfe")
        box = Box([f'(\\HasNoChildren) "/" "{german}"'.encode()])
        self.assertEqual(f'"{german}"', mailer._drafts_folder(box))  # noqa: SLF001
        with self.assertRaisesRegex(RuntimeError, "no Drafts folder"):
            mailer._drafts_folder(Box([b'(\\HasNoChildren) "/" "INBOX"']))  # noqa: SLF001

    def test_the_connection_check_shows_the_folder_in_plain_letters(self):
        german = utf7("Entwürfe")
        box = Box([f'(\\Drafts) "/" "{german}"'.encode()])
        base = {"address": "cand@gmail.com", "provider": "gmail"}
        with mock.patch.object(emailsetup, "status", return_value=base), \
                mock.patch.object(mail, "imap_for", return_value={"host": "imap.gmail.com"}):
            self.assertEqual({"ok": True, "drafts": "Entwürfe"},
                             emailsetup.test(connect=lambda settings: box))
            missing = emailsetup.test(connect=lambda settings: Box([]))
        self.assertFalse(missing["ok"])
        self.assertIn("no Drafts folder", missing["error"])
        self.assertNotIn("sign in", missing["error"])  # it signed in; the folder is missing


# ------------------------------------------------------------------ watching Sent


class Sent:
    """Sent: (to, subject, date, multipart) messages; searches by TO as a server does."""

    def __init__(self, messages, refuse_non_ascii=True):
        self.messages, self.searches = messages, []
        self.refuse = refuse_non_ascii

    def list(self):
        return "OK", [b'(\\HasNoChildren \\Sent) "/" "[Gmail]/Sent Mail"']

    def select(self, name, readonly=False):
        assert readonly
        return "OK", [b"1"]

    def search(self, charset, *criteria):
        if self.refuse and not all(str(c).isascii() for c in criteria):
            raise UnicodeEncodeError("ascii", str(criteria), 0, 1, "not ascii")  # as imaplib
        self.searches.append(criteria)
        to = criteria[1].strip('"').lower()
        found = [str(i + 1).encode() for i, m in enumerate(self.messages) if m[0].lower() == to]
        return "OK", [b" ".join(found)]

    def fetch(self, number, what):
        to, subject, date, multipart = self.messages[int(number) - 1]
        kind = "multipart/mixed; boundary=x" if multipart else "text/plain"
        raw = f"Subject: {subject}\r\nDate: {date}\r\nContent-Type: {kind}\r\n\r\n".encode()
        return "OK", [(b"1 (BODY[HEADER.FIELDS (SUBJECT DATE CONTENT-TYPE)] {80}", raw), b")"]

    def logout(self):
        pass


class Stop:
    """The watch's stop signal, without the waiting."""

    def __init__(self):
        self.stopped = False

    def set(self):
        self.stopped = True

    def wait(self, seconds):
        return self.stopped


class SentWatchTests(unittest.TestCase):
    SUBJECT = "Application for Nurse (Job Bank #1234567) – Jürgen Müller"

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.made = datetime(2026, 12, 20, 10, 0)
        self.now = self.made + timedelta(minutes=30)
        self.recorded, self.submitted = [], []
        db = mock.MagicMock()
        db.execute.side_effect = lambda *a: [(x,) for x in self.submitted]
        for patch in (
                mock.patch.object(emailsent, "transaction", lambda f: contextlib.nullcontext(db)),
                mock.patch.object(emailsent.tracking, "record_outcome",
                                  side_effect=lambda c, f, app, *a: self.recorded.append(app)),
                mock.patch.object(emailsent.run, "event"),
                mock.patch.object(emailsent.mail, "imap_for", return_value={"host": "imap.gmail.com"}),
                mock.patch("ja.web.inbox._address", return_value="cand@gmail.com")):
            patch.start()
            self.addCleanup(patch.stop)

    def draft(self, app_id, content=None, **fields):
        path = self.folder / "applications" / app_id / "email.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        if content is None:
            content = json.dumps({"to": "hr@northwind.example", "subject": self.SUBJECT,
                                  "drafted_at": self.made.isoformat(), **fields})
        path.write_text(content, "utf-8")
        return path

    def at(self, minutes):
        return format_datetime((self.made + timedelta(minutes=minutes)).astimezone())

    def look(self, messages, **kwargs):
        box = Sent(messages, **kwargs)
        return emailsent.check(self.folder, connect=lambda s: box, now=self.now), box

    def test_broken_odd_and_huge_email_files_are_passed_over(self):
        self.draft("APP-LIST", "[1, 2]")
        self.draft("APP-TEXT", "not json {")
        self.draft("APP-NUMBER", to=123)
        self.draft("APP-NOSUBJECT", subject="  ")
        self.draft("APP-HUGE", json.dumps({"to": "hr@northwind.example", "subject": "S",
                                           "drafted_at": self.made.isoformat(),
                                           "body": "x" * 1_100_000}))
        self.draft("APP-GOOD")
        self.assertEqual(["APP-GOOD"], list(emailsent.pending(self.folder, self.now)))

    def test_a_draft_time_with_a_zone_does_not_stop_the_watch(self):
        zoned = self.made.astimezone().isoformat()  # "2026-12-20T10:00:00+05:00"
        self.draft("APP-1", drafted_at=zoned)
        self.assertEqual(["APP-1"], list(emailsent.pending(self.folder, self.now)))
        self.assertEqual(emailsent.FAST, emailsent.due(self.folder, self.made + timedelta(minutes=5)))

    def test_old_and_already_sent_drafts_are_not_looked_for(self):
        self.draft("APP-OLD", drafted_at=(self.now - timedelta(days=22)).isoformat())
        self.draft("APP-DONE")
        self.submitted = ["APP-DONE"]
        self.assertEqual({}, emailsent.pending(self.folder, self.now))

    def test_encoded_unicode_and_spacing_of_the_subject(self):
        self.draft("APP-1")
        encoded = Header(self.SUBJECT, "utf-8").encode()  # =?utf-8?b?...?=
        self.assertTrue(encoded.startswith("=?utf-8?"))
        recorded, _ = self.look([("HR@Northwind.example", encoded, self.at(5), True)])
        self.assertEqual(["APP-1"], recorded)
        self.recorded.clear()
        self.draft("APP-1")
        decomposed = "  " + unicodedata.normalize("NFD", self.SUBJECT).upper().replace(" ", "\t ")
        recorded, _ = self.look([("hr@northwind.example", decomposed, self.at(5), True)])
        self.assertEqual(["APP-1"], recorded)

    def test_the_search_uses_english_month_names(self):
        self.draft("APP-1")
        _, box = self.look([])
        self.assertEqual(("TO", '"hr@northwind.example"', "SINCE", "19-Dec-2026"), box.searches[0])

    def test_an_email_sent_before_the_draft_was_made_is_not_it(self):
        # an application to the same employer, same title, sent hours before this draft
        self.draft("APP-1")
        recorded, _ = self.look([("hr@northwind.example", self.SUBJECT, self.at(-240), True)])
        self.assertEqual([], recorded)

    def test_two_drafts_to_one_employer_one_email_sent(self):
        self.draft("APP-1")
        self.draft("APP-2", drafted_at=(self.made + timedelta(minutes=2)).isoformat())
        recorded, _ = self.look([("hr@northwind.example", self.SUBJECT, self.at(5), True)])
        self.assertEqual(["APP-1"], recorded)  # one email in Sent is one application
        self.recorded.clear()
        recorded, _ = self.look([("hr@northwind.example", self.SUBJECT, self.at(5), True),
                                 ("hr@northwind.example", self.SUBJECT, self.at(6), True)])
        self.assertEqual(["APP-1", "APP-2"], sorted(recorded))

    def test_two_drafts_with_their_own_subjects(self):
        self.draft("APP-1")
        self.draft("APP-2", subject="Application for Porter – Jürgen Müller")
        recorded, _ = self.look([("hr@northwind.example", "Application for Porter – Jürgen Müller",
                                  self.at(5), True)])
        self.assertEqual(["APP-2"], recorded)

    def test_a_subject_the_candidate_edited(self):
        self.draft("APP-1")
        edited = [("hr@northwind.example", "Nurse application, Jürgen", self.at(5), True)]
        recorded, _ = self.look(edited)
        self.assertEqual(["APP-1"], recorded)  # the only email waiting for that address
        self.recorded.clear()
        recorded, _ = self.look([("hr@northwind.example", "Quick question", self.at(5), False)])
        self.assertEqual([], recorded)  # no attachments: not the application
        self.draft("APP-2", subject="Application for Porter")
        recorded, _ = self.look(edited)
        self.assertEqual([], recorded)  # two waiting: which one it was cannot be told

    def test_an_address_the_search_cannot_ask_for_does_not_stop_the_others(self):
        self.draft("APP-1", to="bewerbung@müller.example")
        self.draft("APP-2", to='odd"quote@northwind.example')
        self.draft("APP-3", to="jobs@contoso.example", subject="Application for Porter")
        recorded, _ = self.look([("jobs@contoso.example", "Application for Porter", self.at(5), True)])
        self.assertEqual(["APP-3"], recorded)

    def test_the_watch_keeps_going_after_any_failure(self):
        calls = []
        stop = Stop()

        def check(folder):
            calls.append(folder)
            if len(calls) == 1:
                raise KeyError("drafted_at")  # anything at all
            stop.set()
        with mock.patch.object(emailsent.state, "folder", return_value=self.folder), \
                mock.patch.object(emailsent, "check", side_effect=check), \
                mock.patch.object(emailsent, "due", return_value=0):
            emailsent.watch(stop)
        self.assertEqual(2, len(calls))

    def test_offline_or_a_wrong_password_waits_for_the_next_look(self):
        stop = Stop()
        errors = iter([OSError("Network is unreachable"),
                       imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials")])

        def check(folder):
            error = next(errors, None)
            if error is None:
                stop.set()
                return []
            raise error
        with mock.patch.object(emailsent.state, "folder", return_value=self.folder), \
                mock.patch.object(emailsent, "check", side_effect=check), \
                mock.patch.object(emailsent, "due", return_value=0):
            emailsent.watch(stop)

    def test_no_app_password_means_no_look(self):
        self.draft("APP-1")
        with mock.patch.object(emailsent.mail, "imap_for", return_value=None):
            connect = mock.Mock()
            self.assertEqual([], emailsent.check(self.folder, connect=connect, now=self.now))
        connect.assert_not_called()


# ------------------------------------------------------------------ opening the email


class Recorder:
    """Every program started, to prove nothing Mac-only runs on Windows."""

    def __init__(self):
        self.commands = []

    def run(self, args, *a, **k):
        self.commands.append(args if isinstance(args, str) else " ".join(map(str, args)))
        return subprocess.CompletedProcess(args, 0, "", "")

    def popen(self, args, *a, **k):
        self.commands.append(" ".join(map(str, args)))
        return mock.Mock()

    def mac_only(self):
        return [c for c in self.commands
                if any(c == w or c.startswith(w + " ") or c.startswith(w) and w.startswith("/")
                       for w in MAC_ONLY)]


class OpenDraftTests(unittest.TestCase):
    def setUp(self):
        self.files = Files()
        self.root = self.files.root
        self.email = dict(self.files.email)

    def journey(self, system, address, settings=None, box=None, mail_run=None, chrome=None):
        """open_draft on `system` for `address`; returns (route, notes, recorder, pages)."""
        rec, pages, notes = Recorder(), [], []
        patches = [on(system),
                   mock.patch.object(mailer, "_sender", return_value=address),
                   mock.patch.object(mail, "imap_for", return_value=settings),
                   mock.patch.object(mail, "connect", side_effect=box if callable(box) else
                                     (lambda s: box)),
                   mock.patch.object(desktop, "_chrome_windows", return_value=chrome),
                   mock.patch.object(desktop, "_chrome_mac", return_value=chrome),
                   mock.patch.object(subprocess, "run", side_effect=rec.run),
                   mock.patch.object(subprocess, "Popen", side_effect=rec.popen),
                   mock.patch.object(desktop, "reveal",
                                     side_effect=lambda p: rec.commands.append(f"reveal {p}")),
                   mock.patch.object(os, "startfile", create=True,
                                     side_effect=lambda p: rec.commands.append(f"startfile {p}")),
                   mock.patch("webbrowser.open", side_effect=pages.append),
                   mock.patch("shutil.which", side_effect=lambda n: f"/usr/bin/{n}")]
        if mail_run is not None:
            patches.append(mock.patch.object(mailer, "_run", side_effect=mail_run))
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            route = mailer.open_draft(self.email, self.root, notes)
        return route, notes, rec, pages

    def test_gmail_with_an_app_password_attaches_the_real_pdfs_on_every_computer(self):
        settings = {"host": "imap.gmail.com", "port": 993, "user": "cand@gmail.com"}
        for system in SYSTEMS:
            with self.subTest(system):
                box = Box([b'(\\HasNoChildren \\Drafts) "/" "[Gmail]/Drafts"'])
                route, notes, rec, pages = self.journey(system, "Cand@Gmail.com", settings, box)
                self.assertEqual(("drafts", []), (route, notes))
                sent = message_from_bytes(box.appended[0][2], policy=default)
                self.assertEqual(["Jürgen Müller CV.pdf", "Lettre de motivation é.pdf"],
                                 [p.get_filename() for p in sent.iter_attachments()])
                self.assertEqual("Application for Nurse – Jürgen", sent["Subject"])
                if system == "win32":
                    self.assertEqual([], rec.mac_only())

    def test_a_dropped_goodbye_after_the_draft_is_saved_is_still_saved(self):
        settings = {"host": "imap.gmail.com", "port": 993, "user": "cand@gmail.com"}
        box = Box([b'(\\Drafts) "/" "[Gmail]/Drafts"'], logout=OSError("connection reset"))
        route, notes, _, _ = self.journey("win32", "cand@gmail.com", settings, box)
        self.assertEqual(("drafts", 1), (route, len(box.appended)))

    def test_a_wrong_app_password_or_offline_still_opens_the_email(self):
        settings = {"host": "imap.gmail.com", "port": 993, "user": "cand@gmail.com"}
        for error, words in ((imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials"),
                              "did not accept"),
                             (OSError(51, "Network is unreachable"), "offline")):
            for system in SYSTEMS:
                with self.subTest(system=system, error=words):
                    def refuse(s, error=error):
                        raise error
                    route, notes, rec, pages = self.journey(system, "cand@gmail.com", settings,
                                                            refuse)
                    self.assertEqual("compose", route)  # Gmail, written; nothing lost
                    self.assertIn(words, " ".join(notes))
                    self.assertNotIn("b'", " ".join(notes))
                    self.assertIn("mail.google.com", pages[0])

    def test_outlook_without_an_app_password(self):
        for system in ("win32", "linux"):
            with self.subTest(system):
                route, _, rec, pages = self.journey(system, "cand@hotmail.com")
                self.assertEqual("compose", route)  # not a .eml the new Outlook opens as received
                self.assertTrue(pages[0].startswith("https://outlook.live.com/mail/0/deeplink/compose?"))
                self.assertIn("subject=Application%20for%20Nurse", pages[0])
                self.assertFalse(any("startfile" in c or "xdg-open" in c and ".eml" in c
                                     for c in rec.commands))
                self.assertEqual([], rec.mac_only())
        route, _, _, _ = self.journey("darwin", "cand@outlook.com", mail_run=lambda s: "")
        self.assertEqual("mail", route)  # a Mac's Mail attaches the PDFs itself

    def test_a_mac_whose_mail_has_no_account(self):
        def no_account(script):
            raise RuntimeError("Mail: Mail has no email account set up.")
        route, notes, _, pages = self.journey("darwin", "cand@live.com", mail_run=no_account)
        self.assertEqual("compose", route)
        self.assertIn("outlook.live.com", pages[0])
        self.assertIn("no email account", " ".join(notes))
        route, notes, rec, _ = self.journey("darwin", "cand@northwind.example", mail_run=no_account)
        self.assertEqual("file", route)  # saved and opened in the Mac's own mail program
        self.assertTrue(any(c.startswith("/usr/bin/open ") and c.endswith(".eml")
                            for c in rec.commands))
        self.assertFalse(any("xdg-open" in c for c in rec.commands))

    def test_icloud_custom_domain_and_no_address(self):
        for address in ("cand@icloud.com", "cand@northwind.example", ""):
            with self.subTest(address):
                route, _, rec, _ = self.journey("win32", address)
                self.assertEqual("file", route)
                self.assertEqual([], rec.mac_only())
                opened = next(c for c in rec.commands if c.startswith("startfile "))
                path = Path(opened.removeprefix("startfile "))
                raw = path.read_bytes()
                self.assertEqual(path.parent.name, "outbox")
                self.assertIn(b"X-Unsent: 1", raw)
                self.assertEqual(address != "", b"\nFrom:" in raw or raw.startswith(b"From:"))
                route, _, rec, _ = self.journey("linux", address)
                self.assertEqual("file", route)
                self.assertTrue(any(c.startswith("xdg-open") for c in rec.commands))
                self.assertEqual([], rec.mac_only())
        route, _, _, _ = self.journey("darwin", "cand@icloud.com", mail_run=lambda s: "")
        self.assertEqual("mail", route)

    def test_a_linux_computer_with_no_mail_program_says_where_the_email_is(self):
        with on("linux"), mock.patch.object(mailer, "_sender", return_value="cand@northwind.example"), \
                mock.patch.object(mail, "imap_for", return_value=None), \
                mock.patch.object(subprocess, "run", side_effect=FileNotFoundError("xdg-open")), \
                self.assertRaisesRegex(RuntimeError, r"saved at .*\.eml"):
            mailer.open_draft(self.email, self.root)

    def test_a_job_title_with_a_line_break_still_makes_an_email(self):
        self.email["subject"] = "Application for Nurse\nBand 5 – Jürgen"
        self.email["to"] = " hr@northwind.example\n"
        route, _, rec, _ = self.journey("win32", "cand@northwind.example")
        self.assertEqual("file", route)
        path = Path(next(c for c in rec.commands if c.startswith("startfile ")).removeprefix("startfile "))
        sent = message_from_bytes(path.read_bytes(), policy=default)
        self.assertEqual("Application for Nurse Band 5 – Jürgen", sent["Subject"])
        self.assertEqual("hr@northwind.example", sent["To"])
        script = mailer._script(self.email, self.root, send=False)  # noqa: SLF001
        self.assertIn('subject:"Application for Nurse Band 5 – Jürgen"', script)

    def test_windows_folders_with_spaces_and_accents_show_the_pdfs(self):
        shown = []
        real = desktop.reveal
        with on("win32"), mock.patch.object(desktop, "reveal", side_effect=lambda p: real(
                p, runner=lambda cmd, **k: shown.append(cmd))):
            mailer._show_attachments(self.email, self.root)  # noqa: SLF001
        self.assertEqual([f'explorer /select,"{self.files.cv}"'], shown)

    def test_no_pdfs_at_all(self):
        self.email["attachments"] = [str(self.root / "APP-1" / "gone.pdf")]
        route, _, rec, pages = self.journey("win32", "cand@gmail.com")
        self.assertEqual("compose", route)
        self.assertFalse(any(c.startswith("reveal") for c in rec.commands))
        self.email["attachments"] = "not a list"
        self.assertEqual([], mailer._files(self.email, self.root))  # noqa: SLF001

    def test_chrome_is_used_when_it_is_there_on_windows(self):
        route, _, rec, pages = self.journey("win32", "cand@gmail.com",
                                            chrome=r"C:\Program Files\Google\Chrome\Application\chrome.exe")
        self.assertEqual("compose", route)
        self.assertTrue(any("chrome.exe https://mail.google.com/" in c for c in rec.commands))
        self.assertEqual([], pages)


# ------------------------------------------------------------------ sending


class SendTests(unittest.TestCase):
    def setUp(self):
        self.files = Files()

    def smtp(self):
        client = mock.MagicMock()
        client.__enter__.return_value = client
        return client

    def test_a_mac_looks_up_and_signs_in_with_the_address_in_lower_case(self):
        asked = []

        def keychain(service, account, reveal, timeout):
            asked.append(account)
            return "app-pass" if account == "cand@gmail.com" else None
        client = self.smtp()
        with on("darwin"), mock.patch.object(mailer, "_sender", return_value="Cand@Gmail.com"), \
                mock.patch.dict(os.environ, {"ROLECRAFT_IMAP_PASSWORD": ""}), \
                mock.patch.object(keystore, "_keychain", side_effect=keychain), \
                mock.patch.object(mailer.ssl, "create_default_context"), \
                mock.patch.object(smtplib, "SMTP_SSL", return_value=client), \
                mock.patch.object(mailer, "_run") as mail_app:
            mailer.check()
            went = mailer.send(self.files.email, self.files.root)
        self.assertEqual("mailbox", went)  # the desk then says "from your mailbox", not Mail
        client.login.assert_called_once_with("cand@gmail.com", "app-pass")
        self.assertEqual({"cand@gmail.com"}, set(asked))
        mail_app.assert_not_called()  # with an app password Mail is not needed, nor asked

    def test_a_wrong_app_password_is_said_in_plain_words(self):
        client = self.smtp()
        client.login.side_effect = smtplib.SMTPAuthenticationError(
            535, b"5.7.8 Username and Password not accepted. Invalid credentials")
        for system in SYSTEMS:
            with self.subTest(system), on(system), \
                    mock.patch.object(mailer, "_sender", return_value="cand@gmail.com"), \
                    mock.patch.object(mail, "imap_for", return_value={"host": "imap.gmail.com",
                                                                      "user": "cand@gmail.com"}), \
                    mock.patch.object(mail, "secret", return_value="app-pass"), \
                    mock.patch.object(mailer.ssl, "create_default_context"), \
                    mock.patch.object(smtplib, "SMTP_SSL", return_value=client), \
                    self.assertRaisesRegex(RuntimeError, "did not accept the stored app password"):
                mailer.send(self.files.email, self.files.root)

    def test_offline_while_sending(self):
        with on("win32"), mock.patch.object(mailer, "_sender", return_value="cand@outlook.com"), \
                mock.patch.object(mail, "imap_for", return_value={"host": "outlook.office365.com",
                                                                  "user": "cand@outlook.com"}), \
                mock.patch.object(mail, "secret", return_value="app-pass"), \
                mock.patch.object(mailer.ssl, "create_default_context"), \
                mock.patch.object(smtplib, "SMTP", side_effect=OSError(
                    "[WinError 10060] A connection attempt failed because the connected party "
                    "did not properly respond")), \
                self.assertRaisesRegex(RuntimeError, "offline"):
            mailer.send(self.files.email, self.files.root)

    def test_a_password_store_that_fails_after_saying_yes(self):
        with on("win32"), mock.patch.object(mailer, "_sender", return_value="cand@gmail.com"), \
                mock.patch.object(mail, "imap_for", return_value={"host": "imap.gmail.com",
                                                                  "user": "cand@gmail.com"}), \
                mock.patch.object(mail, "secret", side_effect=ValueError("MAIL_NO_PASSWORD")), \
                self.assertRaisesRegex(RuntimeError, "Windows Credential Manager"):
            mailer.check()

    def test_windows_never_drives_mail_or_keychain(self):
        rec = Recorder()
        for address in ("cand@gmail.com", "cand@icloud.com", "cand@northwind.example", ""):
            with self.subTest(address), on("win32"), \
                    mock.patch.object(mailer, "_sender", return_value=address), \
                    mock.patch.object(keystore, "_windows_read", return_value=None), \
                    mock.patch.dict(os.environ, {"ROLECRAFT_IMAP_PASSWORD": ""}), \
                    mock.patch.object(subprocess, "run", side_effect=rec.run):
                with self.assertRaisesRegex(RuntimeError, "Windows Credential Manager") as caught:
                    mailer.send(self.files.email, self.files.root)
                self.assertNotIn("Mac", str(caught.exception))
                with self.assertRaises(RuntimeError):
                    mailer.check()
        self.assertEqual([], rec.commands)


# ------------------------------------------------------------------ password stores


class StoreTests(unittest.TestCase):
    def test_credential_manager_failing_in_any_way_is_no_password(self):
        with on("win32"), mock.patch.object(keystore, "_windows_read",
                                            side_effect=RuntimeError("CredRead crashed")):
            self.assertIsNone(keystore.get("rolecraft-imap", "cand@gmail.com"))
            self.assertFalse(keystore.has("rolecraft-imap", "cand@gmail.com"))

    def test_a_mac_without_the_security_tool(self):
        with on("darwin"), mock.patch("shutil.which", return_value=None):
            self.assertIsNone(keystore.get("rolecraft-imap", "cand@gmail.com"))
            self.assertFalse(keystore.has("rolecraft-imap", "cand@gmail.com"))

    def test_keychain_refusing_or_hanging(self):
        for effect in (subprocess.TimeoutExpired("security", 20), OSError("denied"),
                       subprocess.CompletedProcess([], 44, "", "not found")):
            with self.subTest(effect), on("darwin"), mock.patch("shutil.which", return_value="/usr/bin/security"), \
                    mock.patch.object(keystore.subprocess, "run",
                                      side_effect=effect if isinstance(effect, Exception) else None,
                                      return_value=effect):
                self.assertIsNone(keystore.get("rolecraft-imap", "cand@gmail.com"))

    def test_each_computer_names_its_own_store(self):
        with on("win32"):
            self.assertEqual("Windows Credential Manager", keystore.store_name())
            self.assertIn("cmdkey", keystore.store_command("rolecraft-imap", "cand@gmail.com"))
        with on("darwin"):
            self.assertIn("Keychain", keystore.store_name())
        with on("linux"), mock.patch("shutil.which", return_value=None):
            self.assertIsNone(keystore.store_name())
            self.assertIsNone(keystore.store_command("rolecraft-imap", "cand@gmail.com"))


class SetupTests(unittest.TestCase):
    def status(self, system, address, folder=None, has=None):
        from ja.web import inbox

        folder_patch = mock.patch.object(emailsetup.state, "folder",
                                         side_effect=ValueError("no candidate")) if folder is None \
            else mock.patch.object(emailsetup.state, "folder", return_value=folder)
        with on(system), folder_patch, mock.patch.object(inbox, "_address", return_value=address), \
                mock.patch.object(mail, "has_secret", side_effect=has or (lambda a: False)) as asked:
            return emailsetup.status(), asked

    def test_before_any_candidate_is_set_up(self):
        info, _ = self.status("win32", "")
        self.assertEqual(("", None, False, None), (info["address"], info["provider"],
                                                   info["stored"], info["command"]))

    def test_an_address_typed_with_capitals_is_stored_in_lower_case(self):
        for system in ("darwin", "win32"):
            with self.subTest(system):
                info, asked = self.status(system, "Cand@Gmail.com", Path(tempfile.mkdtemp()))
                self.assertIn("cand@gmail.com", info["command"])
                self.assertNotIn("Cand@Gmail.com", info["command"])
                asked.assert_called_once_with("cand@gmail.com")

    def test_a_failing_password_store_is_not_connected(self):
        def broken(address):
            raise RuntimeError("store crashed")
        info, _ = self.status("win32", "cand@gmail.com", Path(tempfile.mkdtemp()), broken)
        self.assertFalse(info["stored"])
        self.assertEqual("windows", info["system"])
        self.assertNotIn("Mac", info["store"])

    def test_offline_in_each_system_s_own_words(self):
        for text in ("[WinError 10060] A connection attempt failed because the connected party "
                     "did not properly respond after a period of time",
                     "[WinError 10051] A socket operation was attempted to an unreachable network",
                     "[Errno 11001] getaddrinfo failed",
                     "[Errno -3] Temporary failure in name resolution",
                     "[Errno 8] nodename nor servname provided, or not known", "timed out"):
            with self.subTest(text):
                self.assertIn("offline", emailsetup.explain(OSError(text)))
        self.assertIn("certificate", emailsetup.explain(OSError("[SSL: CERTIFICATE_VERIFY_FAILED]")))
        self.assertIn("did not accept", emailsetup.explain(
            imaplib.IMAP4.error("b'[AUTHENTICATIONFAILED] Invalid credentials (Failure)'")))
        for text in ("LOGIN failed.", "AUTHENTICATIONFAILED"):
            self.assertIn("did not accept", emailsetup.explain(imaplib.IMAP4.error(text)))

    def test_custom_domains_and_no_address(self):
        for address, words in (("cand@northwind.example", "Yours is not one of those"),
                               ("", "Profile")):
            with self.subTest(address), mock.patch.object(
                    emailsetup, "status", return_value={"address": address,
                                                        "provider": emailsetup.provider(address)}):
                self.assertIn(words, emailsetup.test()["error"])


# ------------------------------------------------------------------ the browser


class BrowserTests(unittest.TestCase):
    def test_chrome_that_will_not_start_falls_back_to_the_default_browser(self):
        opener = mock.Mock()
        with on("win32"), mock.patch.object(desktop, "_chrome_windows", return_value=r"C:\x\chrome.exe"):
            self.assertEqual("default", desktop.browse(
                "https://mail.google.com/", opener=opener, starter=mock.Mock(side_effect=OSError)))
        runner = mock.Mock(side_effect=subprocess.TimeoutExpired("open", 15))
        with on("darwin"), mock.patch.object(desktop, "_chrome_mac", return_value="/Applications/x"):
            self.assertEqual("default", desktop.browse("https://mail.google.com/", runner=runner,
                                                       opener=opener))
        self.assertEqual(2, opener.call_count)

    def test_chrome_in_the_candidate_s_own_applications_folder(self):
        home = Path(tempfile.mkdtemp())
        (home / "Applications" / "Google Chrome.app").mkdir(parents=True)
        runner = mock.Mock(return_value=mock.Mock(returncode=0))
        with on("darwin"), mock.patch.object(desktop.os.path, "expanduser",
                                             return_value=str(home / "Applications" / "Google Chrome.app")), \
                mock.patch.object(desktop, "CHROME_MAC", str(home / "none")):
            self.assertEqual("chrome", desktop.browse("https://x.example/", runner=runner))

    def test_no_chrome_anywhere(self):
        for system in SYSTEMS:
            with self.subTest(system), on(system), \
                    mock.patch.object(desktop, "_chrome_mac", return_value=None), \
                    mock.patch.object(desktop, "_chrome_windows", return_value=None):
                runner, opener = mock.Mock(), mock.Mock()
                self.assertEqual("default", desktop.browse("https://x.example/", runner=runner,
                                                           opener=opener))
                runner.assert_not_called()

    def test_showing_a_file_never_raises(self):
        for system in SYSTEMS:
            with self.subTest(system), on(system), mock.patch("shutil.which", return_value="/x"):
                self.assertFalse(desktop.reveal("/a b/cv.pdf", runner=mock.Mock(side_effect=OSError)))


# ------------------------------------------------------------------ the writer's email


class PitchTests(unittest.TestCase):
    CV = ("Ward Nurse, Northwind Ltd. Cared for 24 patients a shift. Trained 3 new nurses. "
          "Tools: Epic. Languages: English, German.")
    GOOD = ["At Northwind Ltd I cared for 24 patients a shift on a busy surgical ward and kept "
            "every record in Epic up to date, from admission to discharge. " * 2,
            "Your posting asks for someone who can train new staff. I trained 3 new nurses and "
            "showed them how the ward runs day to day, which is the part of the work I enjoy "
            "most and would bring to Contoso's team from the first week.",
            "I would value the chance to talk about how my ward experience fits your team, and "
            "I can start in January after my notice period ends."]

    def check(self, paragraphs, company="Contoso"):
        return submit.check_pitch(paragraphs, self.CV, company, "Train new staff.")

    def test_a_good_answer_with_a_possessive_and_a_month_passes(self):
        self.assertEqual(3, len(self.check(self.GOOD)))

    def bad(self, paragraphs, words):
        with self.assertRaises(ValueError) as caught:
            self.check(paragraphs)
        for word in words:
            self.assertIn(word, str(caught.exception))

    def test_too_short_too_long_too_few_too_many(self):
        self.bad(["One short line.", "Another."], ["words"])
        self.bad([self.GOOD[0] * 4, self.GOOD[1]], ["words"])
        for paragraphs in ([self.GOOD[0]], self.GOOD * 2, [], "text", None, [self.GOOD[0], "  "]):
            with self.subTest(paragraphs=str(paragraphs)[:20]):
                self.bad(paragraphs, ["two to four"])

    def test_invented_figures_and_names(self):
        self.bad([self.GOOD[0].replace("24 patients", "40 patients"), *self.GOOD[1:]], ["40"])
        self.bad([self.GOOD[0] + " I also used Cerner daily.", *self.GOOD[1:]], ["Cerner"])
        self.bad([self.GOOD[0] + " I worked with Ørsted on the rota.", *self.GOOD[1:]], ["Ørsted"])

    def test_greetings_and_sign_offs(self):
        for line in ("Dear Hiring Manager,", "Good morning,", "Best,", "Yours sincerely,",
                     "Warm regards", "To whom it may concern,"):
            with self.subTest(line):
                self.bad([line + "\n" + self.GOOD[0], *self.GOOD[1:]], ["greeting"])

    def test_dashes_spaced_or_not(self):
        for dash in (" — ", "—", " – ", " - ", " -- "):
            with self.subTest(dash):
                self.bad([self.GOOD[0].replace(", from admission", dash + "from admission"),
                          *self.GOOD[1:]], ["dashes"])
        self.assertEqual(3, len(self.check([self.GOOD[0].replace("up to date", "up-to-date"),
                                            *self.GOOD[1:]])))  # a hyphen in a word is fine

    def make(self, how=None, doc_model=None):
        folder = Path(tempfile.mkdtemp())
        docs = folder / "applications" / "APP-1"
        docs.mkdir(parents=True)
        if how is not None:
            (docs / "how-to-apply.json").write_text(how, "utf-8")
        if doc_model is not None:
            (docs / "doc-model.json").write_text(doc_model, "utf-8")
        return folder, docs

    def better(self, answer, **kwargs):
        folder, docs = self.make(**kwargs)
        email = {"to": "hr@northwind.example", "body": "Dear Hiring Manager,\n\nPLAIN\n\nKind regards",
                 "pitch": "PLAIN"}

        def invoker(*a):
            if isinstance(answer, Exception):
                raise answer
            return answer
        with mock.patch.object(submit, "screening_letter", return_value=""), \
                mock.patch.object(submit, "_cv_text", return_value=self.CV):
            return submit.better_email(folder, docs, {"company": "Contoso"}, email,
                                       host="codex", invoker=invoker), email

    def test_the_writer_timing_out_or_answering_junk_keeps_the_plain_email(self):
        for answer in (TimeoutError("timed out"), "I cannot help with that.", "[1, 2, 3]",
                       '{"paragraphs": "one string"}', '{"text": "no paragraphs"}',
                       json.dumps({"paragraphs": [self.GOOD[0] + " I am passionate!", *self.GOOD[1:]]})):
            with self.subTest(str(answer)[:30]):
                better, email = self.better(answer)
                self.assertEqual(email, better)

    def test_a_good_answer_is_used(self):
        better, _ = self.better(json.dumps({"paragraphs": self.GOOD}))
        self.assertEqual("writer", better["written"])

    def test_odd_how_to_apply_and_doc_model_files(self):
        for how in ("[1]", '"text"', '{"found": "x", "employer": "Northwind Ltd", "text": 5}', "{bad"):
            with self.subTest(how):
                better, _ = self.better(json.dumps({"paragraphs": self.GOOD}), how=how)
                self.assertEqual("writer", better["written"])
                _, docs = self.make(how=how)
                self.assertEqual("", submit._posting_text({}, docs))  # noqa: SLF001
        for model in ('{"cv": {"blocks": ["text", 3, {"text": "Epic"}]}}', '{"cv": {"blocks": 5}}',
                      '{"cv": null}', "[]"):
            with self.subTest(model):
                folder, _ = self.make(doc_model=model)
                text = submit._cv_text(folder, "APP-1")  # noqa: SLF001
                self.assertIn(text, ("", "Epic"))

    def test_the_posting_is_used_when_there_is_one_and_missing_is_fine(self):
        _, docs = self.make(how=json.dumps({"text": "Train new staff.",
                                            "employer": {"about": "A hospital in Leeds."}}))
        self.assertEqual("Train new staff.\n\nA hospital in Leeds.",
                         submit._posting_text({}, docs))  # noqa: SLF001
        _, docs = self.make()
        self.assertEqual("", submit._posting_text({}, docs))  # noqa: SLF001

    def test_a_letter_written_on_windows_still_gives_its_proof(self):
        story = "I moved from teaching into nursing because I like caring for people and seeing them recover."
        proof = ("On my ward I cared for 24 patients a shift and trained 3 new nurses, keeping "
                 "every record current from admission to discharge.")
        letter = "Dear team,\r\n\r\n" + story + "\r\n \r\n" + proof + "\r\n\r\nKind regards"
        self.assertEqual(proof, submit._pitch(letter))  # noqa: SLF001
        self.assertEqual("", submit._pitch(""))  # noqa: SLF001

    def test_the_subject_without_a_name_has_no_dangling_dash(self):
        folder, docs = self.make()
        with mock.patch("ja.screening.letter_text", return_value=""), \
                mock.patch.object(submit, "support_line", return_value=""), \
                mock.patch.object(submit.state, "folder", return_value=folder):
            email = submit.application_email({"title": "Nurse\nBand 5", "company": "Northwind Ltd"},
                                             {"email": "hr@northwind.example", "questions": [],
                                              "include": []}, {}, None, docs, where="on EURES")
            self.assertEqual("Application for Nurse Band 5", email["subject"])
            named = submit.application_email({"title": "Nurse", "company": "Northwind Ltd"},
                                             {"email": "hr@northwind.example", "questions": [],
                                              "include": []}, {"Full name": "Jürgen Müller"},
                                             None, docs, where="on EURES")
        self.assertEqual("Application for Nurse – Jürgen Müller", named["subject"])


# ------------------------------------------------------------------ the app's routes


class RouteTests(unittest.TestCase):
    def setUp(self):
        from ja.web import app

        self.app = app
        self.home = Path(tempfile.mkdtemp())
        self.files = Files(self.home)
        self.apps = self.files.root
        patch = mock.patch.object(app.state, "folder", return_value=self.apps.parent)
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, content):
        path = self.apps / "APP-1" / "email.json"
        path.write_text(content if isinstance(content, str) else json.dumps(content), "utf-8")
        return path

    def call(self, **body):
        from fastapi import HTTPException

        try:
            return self.app.run_mail({"app_id": "APP-1", **body})
        except HTTPException as error:
            return error

    def test_broken_or_incomplete_email_files_are_said_plainly(self):
        from fastapi import HTTPException

        for content in ("{not json", "[1, 2]", {"to": "hr@northwind.example", "subject": "S"},
                        {"to": "", "subject": "S", "body": "B"},
                        {"to": "nobody", "subject": "S", "body": "B"}):
            with self.subTest(str(content)[:30]), mock.patch.object(mailer, "open_draft") as opened:
                self.write(content)
                error = self.call()
                self.assertIsInstance(error, HTTPException)
                self.assertEqual(422, error.status_code)
                opened.assert_not_called()
        for app_id in ("", "..", "../..", "APP-NONE"):
            with self.subTest(app_id):
                error = self.call(app_id=app_id)
                self.assertEqual(404, error.status_code)

    def test_only_the_pdfs_really_attached_are_counted(self):
        self.write(self.files.email)
        with mock.patch.object(mailer, "open_draft", return_value="file"), \
                mock.patch.object(mailer, "_sender", return_value="cand@northwind.example"):
            result = self.call()
        self.assertEqual(2, result["attached"])  # the missing PDF and /etc/passwd are not

    def test_a_refused_app_password_still_opens_gmail_and_says_why(self):
        self.write(self.files.email)

        def refuse(settings):
            raise imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials (Failure)")
        with on("win32"), mock.patch.object(mailer, "_sender", return_value="Cand@Gmail.com"), \
                mock.patch.object(mail, "imap_for", return_value={"host": "imap.gmail.com",
                                                                  "user": "cand@gmail.com"}), \
                mock.patch.object(mail, "connect", side_effect=refuse), \
                mock.patch.object(desktop, "browse"), mock.patch.object(desktop, "reveal"):
            result = self.call()
        self.assertEqual("compose", result["opened"])
        self.assertIn("did not accept", result["note"])
        self.assertIn('"rolecraft-imap:cand@gmail.com"', result["store"])

    def test_the_draft_saved_but_not_noted_is_still_open(self):
        self.write(self.files.email)
        with mock.patch.object(mailer, "open_draft", return_value="drafts"), \
                mock.patch.object(mailer, "_sender", return_value="cand@gmail.com"), \
                mock.patch("ja.web.emailsent.note_drafted", side_effect=OSError("disk full")):
            result = self.call()
        self.assertEqual("drafts", result["opened"])
        self.assertIn("mark it sent", result["note"])

    def test_the_connection_page_before_any_candidate(self):
        with mock.patch.object(emailsetup.state, "folder", side_effect=ValueError("none")):
            self.assertEqual("", self.app.email_connection()["address"])


if __name__ == "__main__":
    unittest.main()
