import json
import sys
import os
import re
import tempfile
import unittest
from email.message import EmailMessage
from pathlib import Path
from unittest.mock import patch

from ja import mail, policy
from ja.db import transaction


def message(
    sender,
    subject,
    body,
    *,
    name="",
    date="Thu, 10 Dec 2026 09:00:00 +0000",
    ident=None,
    html=False,
    alert=False,
):
    item = EmailMessage()
    item["From"] = f"{name} <{sender}>" if name else sender
    item["To"] = "candidate@example.com"
    item["Subject"] = subject
    item["Date"] = date
    item["Message-ID"] = ident or f"<{abs(hash((sender, subject, body)))}@example.com>"
    if alert:
        item["List-Id"] = "alerts.example.com"
        item["List-Unsubscribe"] = "<https://example.com/u>"
    if html:
        item.set_content("<html><body><p>" + body + "</p></body></html>", subtype="html")
    else:
        item.set_content(body)
    return item.as_bytes()


class FakeIMAP:
    """Minimal read-only IMAP double; records commands so tests can assert nothing is altered."""

    def __init__(self, messages, validity=7):
        self.messages = dict(messages)
        self.validity = validity
        self.commands = []
        self.readonly = None

    def select(self, mailbox, readonly=False):
        self.readonly = readonly
        self.commands.append(("SELECT", mailbox, readonly))
        return "OK", [str(len(self.messages)).encode()]

    def response(self, code):
        return code, [str(self.validity).encode()]

    def uid(self, command, *args):
        self.commands.append((command, *args))
        if command == "SEARCH":
            if args[0] == "UID":
                start = int(args[1].split(":")[0])
                found = [uid for uid in sorted(self.messages) if uid >= start] or [
                    max(self.messages, default=0)
                ]
            else:
                found = sorted(self.messages)
            return "OK", [" ".join(map(str, found)).encode()]
        uid, what = int(args[0]), args[1]
        raw = self.messages.get(uid, b"")
        if what == "(RFC822.SIZE)":
            return "OK", [f"{uid} (UID {uid} RFC822.SIZE {len(raw)})".encode()]
        assert what == "(BODY.PEEK[])", what
        return "OK", [(f"{uid} (UID {uid} BODY[] {{{len(raw)}}}".encode(), raw), b")"]

    def logout(self):
        self.commands.append(("LOGOUT",))


def seed(folder, apps):
    with transaction(folder, create=True) as connection:
        connection.execute("INSERT INTO profile_revisions VALUES ('p', '{}', '2026-12-01')")
        for app_id, company, title in apps:
            job = {
                "company": company,
                "title": title,
                "apply_url": f"https://jobs.example.com/{app_id}",
            }
            connection.execute(
                "INSERT INTO jobs(id, source, external_id, content_hash, job_json) VALUES (?,?,?,?,?)",
                (f"j-{app_id}", "test", app_id, "h", json.dumps(job)),
            )
            connection.execute(
                "INSERT INTO applications(id, job_id, profile_digest, state, model_json) "
                "VALUES (?, ?, 'p', 'docs_ready', '{}')",
                (app_id, f"j-{app_id}"),
            )
            connection.execute(
                "INSERT INTO application_outcomes(application_id, status, at, evidence_json) "
                "VALUES (?, 'submitted', '2026-12-08T10:00:00+00:00', ?)",
                (app_id, json.dumps({"observed": "Thank you for applying"})),
            )


def statuses(folder):
    with transaction(folder) as connection:
        rows = connection.execute(
            "SELECT application_id, status FROM application_outcomes ORDER BY id"
        ).fetchall()
    result = {}
    for row in rows:
        result.setdefault(row["application_id"], []).append(row["status"])
    return result


class MailTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        seed(
            self.folder,
            [
                ("a1", "Fallow Transit Ltd", "Project Coordinator"),
                ("a2", "Northwind B.V.", "Business Development Manager"),
                ("a3", "Northwind B.V.", "Sales Coordinator"),
            ],
        )
        data = policy.load(self.folder)
        data["mailbox"] = {"host": "imap.example.com", "user": "c@example.com"}
        policy.save(self.folder, data)

    def check(self, imap, **kwargs):
        return mail.check(self.folder, client_factory=lambda settings: imap, **kwargs)

    def test_rules_record_forward_outcomes_and_never_alter_the_mailbox(self):
        imap = FakeIMAP(
            {
                1: message(
                    "no-reply@greenhouse.io",
                    "Your application to Fallow Transit",
                    "Thank you for applying to Fallow Transit. We have received your application.",
                ),
                2: message(
                    "talent@fallowtransit.co.uk",
                    "Next steps",
                    "We would like to invite you to "
                    "an interview for the Project Coordinator role. Please share your availability.",
                    name="Fallow Transit Recruiting",
                ),
                3: message(
                    "jobs@northwind.nl",
                    "Sales Coordinator application",
                    "Unfortunately we have decided to proceed with other candidates for the "
                    "Sales Coordinator position at Northwind.",
                    html=True,
                ),
            }
        )
        summary = self.check(imap)
        self.assertEqual(3, summary["fetched"])
        self.assertEqual(
            {
                "a1": ["submitted", "acknowledged", "interview"],
                "a2": ["submitted"],
                "a3": ["submitted", "rejected"],
            },
            statuses(self.folder),
        )
        self.assertTrue(imap.readonly)
        verbs = {command[0] for command in imap.commands}
        self.assertLessEqual(verbs, {"SELECT", "SEARCH", "FETCH", "LOGOUT"})
        self.assertFalse(any("STORE" in str(c) or "\\Seen" in str(c) for c in imap.commands))

    def test_second_run_fetches_only_new_messages_and_never_goes_backwards(self):
        first = FakeIMAP(
            {
                1: message(
                    "hr@fallowtransit.com",
                    "Interview",
                    "Fallow Transit would like to schedule a call - interview invite.",
                )
            }
        )
        self.check(first)
        later = FakeIMAP(
            {
                1: first.messages[1],
                2: message(
                    "noreply@fallowtransit.com",
                    "Fallow Transit application received",
                    "Thank you for your application to Fallow Transit.",
                ),
            }
        )
        summary = self.check(later)
        self.assertEqual(1, summary["fetched"])
        self.assertIn(("SEARCH", "UID", "2:*"), later.commands)
        self.assertEqual(["submitted", "interview"], statuses(self.folder)["a1"])

    def test_same_employer_needs_the_title_and_unknown_senders_are_ignored(self):
        imap = FakeIMAP(
            {
                1: message(
                    "jobs@northwind.nl", "Your application", "Thanks for applying to Northwind."
                ),
                2: message("news@unrelated.example", "Hello", "Unfortunately the weather is bad."),
                3: message(
                    "alerts@jobsite.example",
                    "Job alert: 20 new jobs for you",
                    "Northwind is hiring. Recommended jobs.",
                    alert=True,
                ),
            }
        )
        summary = self.check(imap)
        self.assertEqual(1, summary["ambiguous"])
        self.assertEqual(1, summary["unmatched"])
        self.assertEqual(
            {"a1": ["submitted"], "a2": ["submitted"], "a3": ["submitted"]}, statuses(self.folder)
        )

    def test_newsletters_and_notifications_that_name_an_employer_are_not_replies(self):
        # "Signal" in a code review, "anthropic" in a news digest, offers: all matched once
        imap = FakeIMAP(
            {
                1: message("notifications@github.com", "[team/crm] PR run failed: Fallow Transit fixes",
                           "Fallow Transit Ltd workflow failed. Hiring pipeline step.", alert=True),
                2: message("dailydozen@email.news.example", "A Look Back At 2026",
                           "Fallow Transit is hiring across Europe. Careers news.", alert=True),
                3: message("support@email.classes.example", "Christmas Eve only: 50% off",
                           "Learn from Fallow Transit leaders.", alert=True),
                4: message("notification@smartrecruiters.com",
                           "Fallow Transit & Alex / Thanks for your application / Project Coordinator",
                           "Thank you for applying to Fallow Transit Ltd. We will review your application."),
            }
        )
        summary = self.check(imap)
        self.assertEqual(3, summary["unmatched"])
        self.assertEqual(["submitted", "acknowledged"], statuses(self.folder)["a1"])

    def test_wrong_emails_already_kept_to_read_yourself_are_set_aside(self):
        with transaction(self.folder) as connection:
            for key, sender, subject in (
                    ("k1", "newsletters-noreply@linkedin.com", "AI helped your team ship twice as fast"),
                    ("k2", "notification@smartrecruiters.com", "Thanks for your application")):
                connection.execute(
                    "INSERT INTO mail_seen(message_key, mailbox, uid, sender, subject, application_id, "
                    "action, seen_at) VALUES (?, 'INBOX', 1, ?, ?, 'a1', 'unclear', '2026-12-24')",
                    (key, sender, subject))
            self.assertEqual(1, mail.retire_unclear(connection))
            left = [r[0] for r in connection.execute(
                "SELECT message_key FROM mail_seen WHERE action = 'unclear'")]
        self.assertEqual(["k2"], left)

    def test_unclear_messages_go_to_the_small_model_as_data(self):
        calls = []

        def invoker(host, tier, prompt, config):
            calls.append((tier, prompt))
            key = re.search(r'"key":"([0-9a-f]{32})"', prompt)[1]
            return {"replies": [{"key": key, "status": "assessment", "confidence": "high"}]}

        imap = FakeIMAP(
            {
                1: message(
                    "talent@fallowtransit.com",
                    "Fallow Transit - next stage",
                    "Please complete the short exercise linked below by Friday.",
                )
            }
        )
        summary = self.check(imap, host="claude", invoker=invoker)
        self.assertEqual("small", calls[0][0])
        self.assertIn("classify_reply", calls[0][1])
        self.assertEqual("assessment", summary["recorded"][0]["status"])

    def test_model_limit_leaves_the_message_for_the_next_run(self):
        from ja import hosts

        def limited(*_args):
            raise hosts.HostLimit("usage limit")

        imap = FakeIMAP(
            {
                1: message(
                    "talent@fallowtransit.com",
                    "Fallow Transit - next stage",
                    "Please complete the short exercise linked below.",
                )
            }
        )
        summary = self.check(imap, host="claude", invoker=limited)
        self.assertTrue(summary["limit"])
        retry = FakeIMAP(imap.messages)
        self.check(retry, host="claude", invoker=lambda *a: {"replies": []})
        self.assertIn(("SEARCH", "UID", "1:*"), retry.commands)

    def test_quoted_thread_does_not_decide_the_status(self):
        body = (
            "Good news - Fallow Transit would like to invite you to an interview next week.\n\n"
            "On Mon, 7 Dec 2026, Candidate wrote:\n> Unfortunately I missed your call."
        )
        self.check(FakeIMAP({1: message("hr@fallowtransit.com", "Re: Project Coordinator", body)}))
        self.assertEqual(["submitted", "interview"], statuses(self.folder)["a1"])

    def test_a_receipt_that_says_an_interview_may_follow_is_not_an_invitation(self):
        receipt = (
            "Dear Candidate,\n\nThank you for applying to the Project Coordinator position. We "
            "have received your application. If you meet our qualifications, we will reach out to\n"
            "you to schedule a phone/video interview.\n\nBest regards"
        )
        self.check(FakeIMAP({1: message("hr@fallowtransit.com", "Project Coordinator", receipt)}))
        self.assertEqual(["submitted", "acknowledged"], statuses(self.folder)["a1"])
        # a real invitation that also thanks for applying is still one
        self.assertEqual(("interview", True), mail.rule_status({"subject": "Next step", "body": (
            "Thank you for applying. We would like to invite you to an interview on Monday.")}))
        # and one that hangs on an 'if' is left to the model, not waved through as a receipt
        self.assertEqual(("interview", False), mail.rule_status({"subject": "Next step", "body": (
            "Thank you for applying. If you are still interested, we would like to invite you "
            "to an interview.")}))

    def test_a_receipt_that_describes_the_interview_process_is_not_an_invitation(self):
        for body in (
            "Thank you for applying to the Account Executive role with Northwind. If your "
            "background is a match, a team member will reach out to schedule next steps. If you "
            "need an accommodation, please email us at interviewhelp@northwind.com. This is used "
            "only to determine an appropriate accommodation for the interview process.",
            "Your application was submitted successfully. Thanks for applying to Northwind. Do you "
            "require any reasonable adjustments to support you during our recruitment and "
            "interview process?",
        ):
            seen = mail.parse(message("jobs@northwind.com", "Thanks for applying to Northwind", body))
            self.assertEqual(("acknowledged", True), mail.rule_status(seen))
        invite = mail.parse(message("jobs@northwind.com", "Thanks for applying", (
            "Thank you for applying. We would like to invite you to an interview on Monday.")))
        self.assertEqual("interview", mail.rule_status(invite)[0])

    @unittest.skipUnless(sys.platform == "darwin", "the Mail app is read only on a Mac")
    def test_a_receipt_once_read_as_an_interview_is_put_right_and_a_real_one_is_kept(self):
        from types import SimpleNamespace

        from ja import tracking

        sources = {
            7: message("hr@fallowtransit.com", "Project Coordinator", (
                "Thank you for applying. We have received your application. If you meet our "
                "qualifications, we will reach out to you to schedule a phone/video interview.")),
            9: message("jobs@northwind.nl", "Business Development Manager", (
                "Thank you for applying. We would like to invite you to an interview on Monday.")),
        }
        with transaction(self.folder) as connection:
            for uid, app in ((7, "a1"), (9, "a2")):
                seen = {**mail.parse(sources[uid]), "received": "2026-12-12T19:42:44+00:00"}
                tracking.record_outcome(connection, self.folder, app, "interview", None,
                                        mail.evidence(seen))
                connection.execute(
                    "INSERT INTO mail_seen(message_key, mailbox, uid, received_at, sender, subject, "
                    "application_id, status, action, seen_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (f"k{uid}", mail.MAILAPP, uid, seen["received"], seen["sender"], seen["subject"],
                     app, "interview", "recorded", "2026-12-12T20:09:39+00:00"))

        def runner(command, **_):
            return SimpleNamespace(returncode=0, stdout=sources[int(command[-1])], stderr=b"")

        fixed = mail.reread_interviews(self.folder, runner=runner)
        self.assertEqual(["a1"], [item["application_id"] for item in fixed])
        self.assertEqual(["submitted", "acknowledged"], statuses(self.folder)["a1"])
        self.assertEqual(["submitted", "interview"], statuses(self.folder)["a2"])
        self.assertEqual([], mail.reread_interviews(self.folder, runner=runner))  # once

    def test_password_comes_from_environment_or_keychain_only(self):
        with patch.dict(os.environ, {"ROLECRAFT_IMAP_PASSWORD": "app-pass"}):
            self.assertEqual("app-pass", mail.secret("c@example.com"))
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("shutil.which", return_value=None),
            self.assertRaisesRegex(ValueError, "MAIL_NO_PASSWORD"),
        ):
            mail.secret("c@example.com")
        setup = mail.configure(self.folder, host="imap.gmail.com", user="c@example.com")
        self.assertNotIn("password", json.dumps(policy.load(self.folder)).lower())
        self.assertIn("app password", setup["note"])


if __name__ == "__main__":
    unittest.main()


class PastedReplyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        seed(self.folder, [("a1", "Fallow Transit Ltd", "Project Coordinator"),
                           ("a2", "Northwind B.V.", "Business Development Manager")])

    def test_a_pasted_rejection_is_recorded_on_its_application(self):
        out = mail.check_text(self.folder, "Your application to Fallow Transit\n\nDear Alex, thank you "
                              "for your interest. Unfortunately you have not been selected for the "
                              "Project Coordinator role at Fallow Transit.")
        self.assertEqual(("recorded", "a1", "rejected"), (out["status"], out["application_id"], out["read_as"]))
        self.assertEqual(["submitted", "rejected"], statuses(self.folder)["a1"])

    def test_an_email_naming_no_application_asks_which_one_and_what_it_means(self):
        out = mail.check_text(self.folder, "Update on your application\n\nWe would like to talk again soon.")
        self.assertEqual({"a1", "a2"}, {a["application_id"] for a in out["choose"]})
        out = mail.check_text(self.folder, "Update on your application\n\nWe would like to talk again soon.",
                              "a2", status="interview")
        self.assertEqual("recorded", out["status"])
        self.assertEqual(["submitted", "interview"], statuses(self.folder)["a2"])


@unittest.skipUnless(sys.platform == "darwin", "the Mail app is read only on a Mac")
class MailAppListingTests(unittest.TestCase):
    def test_only_the_newest_messages_of_each_inbox_are_asked_for_and_read_by_account(self):
        calls = []

        def runner(command, **_):
            calls.append(command[3:])
            if "source of" in command[2]:
                return type("Done", (), {"returncode": 0, "stdout": b"Subject: Thanks for applying\r\n\r\nHi", "stderr": b""})()
            listing = b"120\x1d" + b"\x1e".join([b"7", b"Jobs <jobs@acme.com>", b"Thanks for applying", b"Google"]) + b"\x1f"
            return type("Done", (), {"returncode": 0, "stdout": listing, "stderr": b""})()

        _, out, total = mail.fetch_mailapp(None, runner=runner)
        self.assertEqual(120, total)
        self.assertEqual([7], [number for number, _ in out])
        self.assertEqual(str(mail.NEWEST), calls[0][2])       # the newest messages only
        self.assertEqual(["7", "Google", str(mail.NEWEST)], calls[1])  # read from its own account

