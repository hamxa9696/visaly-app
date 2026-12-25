"""An email the candidate sends from their own mailbox is marked sent once it is in Sent."""

import contextlib
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from email.utils import format_datetime
from pathlib import Path
from unittest import mock

from ja.web import emailsent

SUBJECT = "Application for project coordinator (Job Bank #1234567) – Alex Doe"


class FakeMailbox:
    """Sent holds the messages given; every call is kept to check nothing is changed."""

    def __init__(self, sent):
        self.sent, self.calls = sent, []

    def list(self):
        return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren \\Sent) "/" "[Gmail]/Sent Mail"']

    def select(self, name, readonly=False):
        self.calls.append(("select", name, readonly))
        return "OK", [b"2"]

    def search(self, charset, *criteria):
        self.calls.append(("search", criteria))
        to = criteria[1].strip('"')
        return "OK", [b" ".join(str(i + 1).encode() for i, m in enumerate(self.sent) if m[0] == to)]

    def fetch(self, number, what):
        to, subject, date = self.sent[int(number) - 1]
        raw = f"Subject: {subject}\r\nDate: {date}\r\n\r\n".encode()
        return "OK", [(b"1 (BODY[HEADER.FIELDS (SUBJECT DATE)] {80}", raw), b")"]

    def logout(self):
        self.calls.append(("logout",))


class SentTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.made = datetime(2026, 12, 25, 10, 0)
        for app_id, drafted in (("APP-1", self.made), ("APP-2", None), ("APP-OLD", self.made - timedelta(days=30))):
            (self.folder / "applications" / app_id).mkdir(parents=True)
            draft = {"to": "hr@northwind.example", "subject": SUBJECT}
            if drafted:
                draft["drafted_at"] = drafted.isoformat()
            (self.folder / "applications" / app_id / "email.json").write_text(json.dumps(draft), "utf-8")
        self.recorded = []
        db = mock.MagicMock()
        db.execute.return_value = []
        patches = [
            mock.patch.object(emailsent, "transaction", lambda folder: contextlib.nullcontext(db)),
            mock.patch.object(emailsent.tracking, "record_outcome",
                              side_effect=lambda c, f, app, status, ref, seen: self.recorded.append((app, status, seen))),
            mock.patch.object(emailsent.run, "event"),
            mock.patch.object(emailsent.mail, "imap_for", return_value={"host": "imap.gmail.com"}),
            mock.patch("ja.web.inbox._address", return_value="alex@gmail.com"),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def at(self, minutes):
        """A Date header `minutes` after the draft was made, in this computer's own zone."""
        return format_datetime((self.made + timedelta(minutes=minutes)).astimezone())

    def look(self, sent):
        box = FakeMailbox(sent)
        return emailsent.check(self.folder, connect=lambda settings: box, now=self.made + timedelta(minutes=5)), box

    def test_only_drafted_recent_emails_are_watched(self):
        self.assertEqual(["APP-1"], list(emailsent.pending(self.folder, self.made + timedelta(minutes=5))))

    def test_an_email_in_sent_is_marked_sent_and_nothing_in_the_mailbox_changes(self):
        recorded, box = self.look([("hr@northwind.example", SUBJECT, self.at(3))])
        self.assertEqual(["APP-1"], recorded)
        [(app, status, seen)] = self.recorded
        self.assertEqual(("APP-1", "submitted"), (app, status))
        self.assertTrue(seen.startswith("Emailed to hr@northwind.example"))  # shown as emailed
        self.assertIn(("select", '"[Gmail]/Sent Mail"', True), box.calls)  # read-only
        self.assertIn(("logout",), box.calls)

    def test_a_different_email_to_the_same_address_is_not_taken_for_it(self):
        recorded, _ = self.look([("hr@northwind.example", "Re: something else", self.at(3))])
        self.assertEqual([], recorded)
        self.assertEqual([], self.recorded)

    def test_soon_after_a_draft_it_looks_often_then_less(self):
        self.assertEqual(emailsent.FAST, emailsent.due(self.folder, self.made + timedelta(minutes=5)))
        self.assertEqual(emailsent.SLOW, emailsent.due(self.folder, self.made + timedelta(hours=2)))

    def test_opening_the_email_in_drafts_starts_the_watch(self):
        path = self.folder / "applications" / "APP-2" / "email.json"
        emailsent.note_drafted(path, "alex@gmail.com")
        self.assertIn("drafted_at", json.loads(path.read_text("utf-8")))


if __name__ == "__main__":
    unittest.main()
