"""Telling an employer's reply from the rest of a candidate's inbox: hiring systems, the
employer's own domain in its many forms, newsletters and notifications that name a company,
quoted threads, replies in other languages and messages with parts missing. Mail is made up
here; no mailbox is opened."""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from test_mail import FakeIMAP, message, seed, statuses

from ja import mail, policy
from ja.db import transaction


def header(sender, subject="", body="", *, name="", received="2026-12-10T09:00:00+00:00",
           listed=False):
    return {"sender": sender, "sender_name": name, "subject": subject, "body": body,
            "received": received, "list": listed}


def app(app_id, company, title="Clerk", submitted="2026-12-08T10:00:00+00:00"):
    return {"id": app_id, "company": company, "title": title, "submitted_at": submitted}


FALLOW = app("a1", "Fallow Transit Ltd", "Project Coordinator")


class MatchingTests(unittest.TestCase):
    def test_hiring_system_replies_match_even_without_applying_words(self):
        for sender in ("noreply@inbound.workablemail.com", "no-reply@us.greenhouse-mail.io",
                       "notification@smartrecruiters.com", "careers@northwind.applytojob.com"):
            found, reason = mail.match(header(sender, "Fallow Transit - next steps",
                                              "We'd like to set up a call next week."), [FALLOW])
            self.assertEqual(("matched", "a1"), (reason, (found or {}).get("id")), sender)

    def test_the_employer_s_own_domain_counts_in_all_its_forms(self):
        apps = [FALLOW, app("a2", "Northwind Trust"), app("a3", "Café Müller GmbH", "Barista")]
        for sender, expected in (("talent@fallow-transit.com", "a1"),
                                 ("hr@mail.fallowtransit.co.uk", "a1"),
                                 ("jobs@northwindtrust.org.uk", "a2"),
                                 ("jobs@northwindtrust.org.au", "a2"),
                                 ("bewerbung@cafemueller.de", "a3"),
                                 ("bewerbung@cafe-muller.de", "a3")):
            found, _ = mail.match(header(sender, "Hello", "See you Monday."), apps)
            self.assertEqual(expected, (found or {}).get("id"), sender)

    def test_newsletters_github_and_linkedin_mail_naming_the_company_are_not_replies(self):
        for item in (header("newsletters-noreply@linkedin.com", "Top posts this week",
                            "Fallow Transit shared a post.", listed=True),
                     header("notifications@github.com", "[org/repo] Fallow Transit deploy failed",
                            "Fallow Transit pipeline run.", listed=True),
                     header("deals@shop.example", "50% off for Fallow Transit fans",
                            "Shop now.", listed=True)):
            self.assertEqual("unmatched", mail.match(item, [FALLOW])[1], item["sender"])

    def test_a_one_word_name_in_someone_else_s_receipt_is_not_theirs(self):
        signal = app("s1", "Signal", "Engineer")
        other = header("no-reply@greenhouse.io", "Thanks for applying to Northwind",
                       "Thank you for applying. We will signal next steps soon.")
        self.assertEqual("unmatched", mail.match(other, [signal])[1])
        friend = header("friend@mail.example", "Fwd: news", "Signal is hiring! Apply now.")
        self.assertEqual("unmatched", mail.match(friend, [signal])[1])
        for item in (header("no-reply@greenhouse.io", "Your application",
                            "Thank you for applying to Signal."),
                     header("no-reply@greenhouse.io", "Next steps", "The Signal team would like "
                                                                    "to talk."),
                     header("no-reply@greenhouse.io", "Thanks", "Your application.",
                            name="Signal Recruiting"),
                     header("noreply@ashbyhq.com", "Signal: your application", "We got it.")):
            self.assertEqual("matched", mail.match(item, [signal])[1], item)

    def test_two_applications_at_one_company_need_the_title_and_an_empty_title_never_wins(self):
        apps = [app("b1", "Northwind B.V.", ""), app("b2", "Northwind B.V.", "Sales Coordinator")]
        about_other = header("jobs@northwind.nl", "Your application", "About the Driver role.")
        self.assertEqual("ambiguous", mail.match(about_other, apps)[1])
        about_sales = header("jobs@northwind.nl", "Sales Coordinator", "Thanks for applying.")
        self.assertEqual("b2", mail.match(about_sales, apps)[0]["id"])

    def test_messages_from_before_the_application_are_not_its_reply(self):
        early = header("jobs@fallowtransit.com", "Re: application", "Thanks",
                       received="2026-12-01T09:00:00+00:00")
        self.assertEqual("unmatched", mail.match(early, [FALLOW])[1])
        same_day = header("jobs@fallowtransit.com", "Re: application", "Thanks",
                          received="2026-12-08T08:00:00+00:00")
        self.assertEqual("matched", mail.match(same_day, [FALLOW])[1])

    def test_replies_in_other_languages_and_scripts_are_matched(self):
        north = app("n1", "Northwind Co., Ltd.", "Engineer")
        item = header("saiyo@mail.example", "ご応募ありがとうございます", "Northwindへのご応募",
                      name="Northwind 採用担当")
        self.assertEqual("matched", mail.match(item, [north])[1])
        self.assertTrue(mail.about_applying(header("x@y.example", "", "ご応募ありがとうございます")))

    def test_missing_and_empty_fields_do_not_break_matching(self):
        for item in ({"sender": "", "sender_name": "", "subject": "", "body": "", "received": None},
                     {"sender": None, "sender_name": None, "subject": None, "body": None,
                      "received": None}):
            self.assertEqual("unmatched", mail.match(item, [FALLOW, app("z", "", "")])[1])


class StatusTests(unittest.TestCase):
    def test_an_outlook_quoted_original_does_not_decide_the_status(self):
        raw = message("hr@fallowtransit.com", "RE: Project Coordinator",
                      "Thank you, we have received your application.\n\n"
                      "________________________________\nFrom: Alex Candidate <alex@mail.example>\n"
                      "Sent: Monday, December 7, 2026 10:00 AM\nTo: hr@fallowtransit.com\n"
                      "Subject: Project Coordinator\n\nI would welcome an interview.")
        self.assertEqual(("acknowledged", True), mail.rule_status(mail.parse(raw)))
        raw = message("hr@fallowtransit.com", "AW: Bewerbung",
                      "Vielen Dank für Ihre Bewerbung. Von: Alex <alex@mail.example> Gesendet: "
                      "Montag An: hr@fallowtransit.com Betreff: Bewerbung Ich freue mich auf ein "
                      "Vorstellungsgespräch.")
        self.assertEqual(("acknowledged", True), mail.rule_status(mail.parse(raw)))

    def test_replies_in_other_languages_are_read(self):
        for subject, body, expected in (
                ("Candidature", "Nous avons bien reçu votre candidature.", ("acknowledged", True)),
                ("Ihre Bewerbung", "Vielen Dank für Ihre Bewerbung bei Northwind.",
                 ("acknowledged", True)),
                ("Su solicitud", "Hemos recibido tu solicitud para el puesto.", ("acknowledged", True)),
                ("Ihre Bewerbung", "Leider müssen wir Ihnen mitteilen, dass wir uns für einen "
                                   "anderen Kandidaten entschieden haben.", ("rejected", True)),
                ("Uw sollicitatie", "Wij hebben gekozen voor een andere kandidaat.",
                 ("rejected", True))):
            self.assertEqual(expected, mail.rule_status({"subject": subject, "body": body}), body)

    def test_empty_and_html_only_bodies(self):
        self.assertEqual((None, False), mail.rule_status({"subject": "", "body": ""}))
        raw = (b"From: jobs@northwind.nl\r\nSubject: Update\r\nContent-Type: text/html\r\n\r\n"
               b"<html><style>p{color:red}</style><script>var interview=1</script>"
               b"<p>We regret&nbsp;to inform you</p></html>")
        parsed = mail.parse(raw)
        self.assertEqual("We regret to inform you", parsed["body"])
        self.assertEqual("rejected", mail.rule_status(parsed)[0])


class ParsingTests(unittest.TestCase):
    def test_messages_with_headers_missing_are_read(self):
        for raw in (b"", b"\r\n\r\n", b"Subject: only\r\n\r\n", b"From: \"Broken\r\nDate: x\r\n\r\nhi"):
            parsed = mail.parse(raw)
            self.assertIsNone(parsed["received"])
            self.assertEqual(32, len(parsed["key"]))

    def test_a_body_in_a_character_set_python_does_not_know_is_still_read(self):
        for charset in ("unknown-8bit", "x-bogus"):
            raw = (f"From: jobs@northwind.nl\r\nContent-Type: text/plain; charset={charset}\r\n\r\n"
                   "Thank you for your application").encode()
            self.assertEqual("Thank you for your application", mail.parse(raw)["body"], charset)

    def test_a_date_with_no_time_zone_is_utc_on_every_computer(self):
        if not hasattr(time, "tzset"):
            self.skipTest("the time zone is set this way only on Mac and Linux")
        old = os.environ.get("TZ")
        self.addCleanup(lambda: (os.environ.__setitem__("TZ", old) if old else
                                 os.environ.pop("TZ", None), time.tzset()))
        os.environ["TZ"] = "America/New_York"
        time.tzset()
        raw = b"From: a@b.example\r\nDate: Thu, 10 Dec 2026 01:00:00 -0000\r\n\r\nx"
        self.assertEqual("2026-12-10T01:00:00+00:00", mail.parse(raw)["received"])


class CheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        seed(self.folder, [("a1", "Fallow Transit Ltd", "Project Coordinator"),
                           ("a2", "Northwind B.V.", "Business Development Manager")])
        data = policy.load(self.folder)
        data["mailbox"] = {"host": "imap.example.com", "user": "candidate@mail.example"}
        policy.save(self.folder, data)

    def check(self, messages):
        return mail.check(self.folder, client_factory=lambda s: FakeIMAP(messages))

    def test_the_candidate_s_own_copy_of_an_application_is_never_a_reply(self):
        summary = self.check({1: message(
            "Candidate@Mail.Example", "Application for Project Coordinator - Fallow Transit",
            "Dear Fallow Transit team, I am applying for the Project Coordinator role and would "
            "welcome an interview.")})
        self.assertEqual([], summary["recorded"])
        self.assertEqual(["submitted"], statuses(self.folder)["a1"])

    def test_an_ats_reply_and_a_hyphenated_domain_reply_are_recorded(self):
        self.check({1: message("no-reply@us.greenhouse-mail.io", "Fallow Transit - Project Coordinator",
                               "We regret to inform you that we will not be moving forward."),
                    2: message("talent@north-wind.nl", "Next steps",
                               "We would like to invite you to an interview. Your availability?")})
        self.assertEqual(["submitted", "rejected"], statuses(self.folder)["a1"])
        self.assertEqual(["submitted", "interview"], statuses(self.folder)["a2"])

    def test_empty_and_header_less_messages_do_not_stop_the_check(self):
        summary = self.check({1: b"", 2: b"Subject: x\r\n\r\n", 3: message(
            "hr@fallowtransit.com", "Your application", "Thank you for applying to Fallow Transit.")})
        self.assertEqual(3, summary["fetched"])
        self.assertEqual(["submitted", "acknowledged"], statuses(self.folder)["a1"])

    def test_a_job_without_a_title_or_company_does_not_stop_the_check(self):
        with transaction(self.folder) as connection:
            connection.execute("UPDATE jobs SET job_json = ? WHERE id = 'j-a2'",
                               (json.dumps({"apply_url": "https://jobs.example.com/a2"}),))
        summary = self.check({1: message("hr@fallowtransit.com", "Your application",
                                         "Thank you for applying to Fallow Transit.")})
        self.assertEqual("acknowledged", summary["recorded"][0]["status"])

    def test_kept_mail_from_the_employer_s_hyphenated_domain_is_not_set_aside(self):
        with transaction(self.folder) as connection:
            connection.execute(
                "INSERT INTO mail_seen(message_key, mailbox, uid, sender, subject, application_id, "
                "action, seen_at) VALUES ('k1', 'INBOX', 1, 'ops@fallow-transit.com', 'Monday', "
                "'a1', 'unclear', '2026-12-24')")
            self.assertEqual(0, mail.retire_unclear(connection))

    def test_the_check_reads_the_same_on_windows(self):
        with mock.patch.object(sys, "platform", "win32"):
            self.assertFalse(mail.mailapp_available())
            self.check({1: message("talent@fallow-transit.com", "Next steps",
                                   "Unfortunately we will not be moving forward with your application.")})
        self.assertEqual(["submitted", "rejected"], statuses(self.folder)["a1"])


if __name__ == "__main__":
    unittest.main()
