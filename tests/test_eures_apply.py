"""A job EURES only lists: Visaly sends it the way the posting says, and never offers a form
that does not exist (the button failed seven times on one job)."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ja.web import autopilot, desk, handoff, submit
from test_desk import tasks_db

URL = "https://europa.eu/eures/portal/jv-se/jv-details/SlY6MDgzZDk3?lang=en"
PACKAGE = {"apply_url": URL, "title": "Operations Analyst", "company": "Northwind Ltd", "country": "IE"}
GIVEN = {"Full name": "Alex Example", "Email": "alex@example.com", "Phone": "+44 1", "City": "Bristol"}


class EuresRouteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="visaly-eures-")
        self.addCleanup(tmp.cleanup)
        self.docs = Path(tmp.name) / "applications" / "APP-1"
        self.docs.mkdir(parents=True)
        candidate = mock.patch.object(submit.state, "folder", return_value=self.docs.parent.parent)
        candidate.start()
        self.addCleanup(candidate.stop)
        letter = mock.patch("ja.screening.letter_text", return_value="")
        letter.start()
        self.addCleanup(letter.stop)

    def route(self, how, found=None):
        empty = {"site": None, "careers": None, "job": None, "emails": [], "pages": []}
        return submit.eures(PACKAGE, lambda fields: GIVEN, self.docs, how_of=lambda url: how,
                            find=lambda *a, **k: {**empty, **(found or {})}, ask=False)

    def test_the_employer_s_own_page_is_where_it_is_sent(self):
        how = {"link": "https://careers.example.com/jobs/7", "emails": [], "text": ""}
        self.assertEqual(how["link"], self.route(how)["apply_url"])

    def test_an_email_address_gets_an_email_ready_to_send(self):
        (self.docs.parent.parent / "answers.json").write_text(
            json.dumps({"sponsorship_support": "I can help with sponsorship paperwork."}), "utf-8")
        with self.assertRaises(submit.EmailReady) as caught:
            self.route({"link": None, "emails": ["jobs@example.com"], "text": "jobs@example.com"})
        email = caught.exception.email
        self.assertEqual("jobs@example.com", email["to"])
        self.assertIn("on EURES", email["body"])
        self.assertNotIn("Job Bank", email["body"] + email["subject"])
        self.assertIn("relocate to Ireland", email["body"])  # the job's country, not Canada
        self.assertIn("I can help with sponsorship paperwork.", email["body"])
        self.assertTrue((self.docs / "email.json").is_file())
        kind, _, _, actions = autopilot._help("submit_blocked", str(caught.exception))
        self.assertEqual(("email", ["mail", "sent"]), (kind, actions))

    def test_no_route_finds_this_job_on_the_employer_s_own_site(self):
        job = "https://northwind.jobs.personio.com/job/42"
        self.assertEqual(job, self.route({"link": None, "emails": []}, {"job": job})["apply_url"])

    def test_no_route_finds_the_employer_s_address_and_waits_for_the_candidate(self):
        with self.assertRaises(submit.EmailReady) as caught:
            self.route({"link": None, "emails": []},
                       {"site": "https://www.northwind.com/", "emails": ["careers@northwind.com"]})
        email = caught.exception.email
        self.assertEqual("careers@northwind.com", email["to"])
        self.assertEqual("https://www.northwind.com/", email["found_on"])  # never sent unread
        saved = json.loads((self.docs / "email.json").read_text("utf-8"))
        self.assertEqual("https://www.northwind.com/", saved["found_on"])
        need = {"email": {"to": email["to"], "found_on": email["found_on"]}}
        self.assertIn("northwind.com", desk._todo("email", need, None, "Northwind Ltd")[1])

    def test_no_route_says_so_and_offers_the_posting_not_a_form(self):
        with self.assertRaisesRegex(ValueError, "NO_ROUTE") as caught:
            self.route({"link": None, "emails": [], "text": ""})
        kind, _, _, actions = autopilot._help("submit_blocked", str(caught.exception))
        self.assertEqual("posting", kind)
        self.assertNotIn("own", actions)
        self.assertEqual(["posting"], desk.ACTIONS[desk.CODE_OF[kind]])


class JobBankTests(unittest.TestCase):
    def test_direct_apply_finds_the_employer_s_site_and_email(self):
        # Job Bank offered only Direct Apply (the candidate's own sign-in) or a postal address
        tmp = tempfile.TemporaryDirectory(prefix="visaly-jobbank-")
        self.addCleanup(tmp.cleanup)
        docs = Path(tmp.name) / "applications" / "APP-2"
        docs.mkdir(parents=True)
        package = {"apply_url": "https://www.jobbank.gc.ca/jobsearch/jobposting/50268690",
                   "title": "business development manager", "company": "Northwind Brokers",
                   "country": "CA"}
        how = {"email": None, "website": None, "direct_apply": True, "include": "", "questions": [],
               "employer_site": "http://www.northwindbrokers.com", "number": "3665116"}
        seen = {}

        def find(*args, **kwargs):
            seen.update(kwargs)
            return {"site": "https://northwindbrokers.com/", "careers": None, "job": None,
                    "emails": ["office@northwindbrokers.com"], "pages": []}
        with mock.patch("ja.screening.letter_text", return_value=""), \
                mock.patch.object(submit.state, "folder", return_value=Path(tmp.name)), \
                self.assertRaises(submit.EmailReady) as caught:
            submit.job_bank(package, lambda fields: GIVEN, docs, how_of=lambda *a: how,
                            find=find, ask=False)
        email = caught.exception.email
        self.assertEqual("https://www.northwindbrokers.com", seen["website"])  # https only
        self.assertEqual("office@northwindbrokers.com", email["to"])
        self.assertEqual("https://northwindbrokers.com/", email["found_on"])
        self.assertIn("Job Bank #3665116", email["subject"])  # the posting's number, not the link's
        self.assertIn("job number 3665116", email["body"])
        self.assertIn("relocate to Canada", email["body"])


class StuckCardTests(unittest.TestCase):
    def test_a_card_whose_form_never_opens_offers_try_again_first(self):
        rows = []
        db = tasks_db(rows)
        with db() as connection:
            connection.execute(
                "INSERT INTO web_tasks (id, kind, ref, payload_json, status, error, created_at, "
                "finished_at) VALUES ('W-h', 'handover', 'APP-1', '{}', 'failed', ?, "
                "'2026-12-24T17:00:00+00:00', '2026-12-24T17:00:00+00:00')",
                ("EURES only lists this job and names no form to fill. How to apply, as the "
                 "posting says: not stated.",))
        item = {"vacancy_id": "V-1", "job_id": "J-1", "app_id": "APP-1", "stage": "needs_you",
                "country": "IE", "title": "Operations Analyst", "company": "Northwind Ltd",
                "url": URL, "documents": [], "at": "2026-12-24T16:00:00+00:00"}
        run = {"status": "done", "batch": 2, "items": [item], "countries": []}
        with mock.patch.object(desk.campaign, "status", return_value={"run": run}), \
                mock.patch.object(desk.campaign, "_existing", return_value=None), \
                mock.patch.object(desk.autopilot, "status",
                                  return_value={"retry_next_run": [], "needs_you": []}), \
                mock.patch.object(desk.state, "db", db), \
                mock.patch.object(desk, "_sent", return_value=[]), \
                mock.patch.object(desk.autopilot, "_who", return_value={}):
            card = next(r for r in desk.view()["needs_you"] if r["app_id"] == "APP-1")
        self.assertEqual("retry", card["actions"][0])
        self.assertNotIn("own", card["actions"])
        self.assertIn("no form to open", card["todo"])


class PostingTests(unittest.TestCase):
    def test_the_posting_opens_in_visaly_s_browser_not_the_everyday_one(self):
        # Open the posting went to Safari, away from the filled forms and the sign-ins kept there
        tmp = tempfile.TemporaryDirectory(prefix="visaly-posting-")
        self.addCleanup(tmp.cleanup)
        opened = []
        with mock.patch.object(handoff.state, "folder", return_value=Path(tmp.name)), \
                mock.patch.object(handoff, "browser_binary", return_value=Path(tmp.name) / "chrome"), \
                mock.patch.object(handoff, "_main_pid", return_value=None):
            handoff.open_page(URL, opener=lambda home, url, folder: opened.append((home, url, folder)))
            with self.assertRaisesRegex(ValueError, "no web address"):
                handoff.open_page("javascript:alert(1)", opener=lambda *a: opened.append(a))
        self.assertEqual([("window", URL)], [(home, url) for home, url, _ in opened])
        self.assertTrue((opened[0][2] / "manifest.json").is_file())  # the form helper rides along


class EmailRecordTests(unittest.TestCase):
    def test_an_email_visaly_handed_to_mail_can_be_taken_back(self):
        import sqlite3  # noqa: PLC0415

        from ja import tracking  # noqa: PLC0415

        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE application_outcomes (id INTEGER PRIMARY KEY, application_id TEXT, "
                   "status TEXT, reference TEXT, evidence_json TEXT)")
        db.execute("CREATE TABLE submission_attempts (application_id TEXT, state TEXT)")
        db.execute("INSERT INTO application_outcomes (application_id, status, evidence_json) VALUES "
                   "('APP-1', 'submitted', ?)", (json.dumps({"observed": "Emailed to a@b.ca from Mail: x"}),))
        db.execute("INSERT INTO application_outcomes (application_id, status, evidence_json) VALUES "
                   "('APP-2', 'submitted', ?)", (json.dumps({"observed": "Thank you for applying"}),))
        self.assertTrue(tracking.take_back_self_report(db, "APP-1")["removed"])
        with self.assertRaisesRegex(ValueError, "stays as sent"):  # the employer's own words stay
            tracking.take_back_self_report(db, "APP-2")

    def test_a_stuck_email_says_so_and_offers_send_now(self):
        kind, _, steps, actions = autopilot._help(
            "submit_blocked", "EMAIL_STUCK: the email to a@b.ca is still waiting in Mail's Outbox")
        self.assertEqual(("stuck", ["retry"]), (kind, desk.ACTIONS[desk.CODE_OF[kind]]))
        self.assertIn("Outbox", steps[0])


class WrittenEmailTests(unittest.TestCase):
    """The email's middle is written by the candidate's writer for this job, and checked: no
    figure or name the CV, letter and posting do not give (it was one letter paragraph and
    fixed lines, the same for every employer)."""

    CV = ("Business Development Manager, Northwind Ltd. Closed more than $2M in contracts. "
          "Assigned weekly work to two junior colleagues. Tools: Salesforce, HubSpot.")
    POSTING = "Tasks: Plan and control budgets. Hire, train and motivate staff. Salesforce."
    GOOD = ["At Northwind Ltd I closed more than $2M in contracts, from the first call to the "
            "signed agreement, and kept every account in Salesforce up to date. " * 2,
            "Your posting asks for someone to hire, train and motivate staff. I assigned weekly "
            "work to two junior colleagues and coached them. Insurance would be new to me, but "
            "the selling and the follow-up carry over directly. I would start by meeting each "
            "account holder and agreeing which renewals and new clients come first.",
            "I moved from teaching into selling because I like seeing a plan turn into signed "
            "work, and I still enjoy coaching the people who do it with me. The CV shows how "
            "that has gone so far, and I would value the chance to talk it through with you."]

    def test_an_honest_specific_answer_passes(self):
        self.assertEqual(3, len(submit.check_pitch(self.GOOD, self.CV, "Contoso", self.POSTING)))

    def test_invented_figures_names_and_cliches_are_sent_back(self):
        bad = [self.GOOD[0].replace("$2M", "$9M") + " I used Workday daily.",
               self.GOOD[1] + " I am passionate about this!"]
        with self.assertRaises(ValueError) as caught:
            submit.check_pitch(bad, self.CV, "Contoso", self.POSTING)
        for word in ("9", "Workday", "passionate", "!"):
            self.assertIn(word, str(caught.exception))

    def test_the_writer_s_paragraphs_replace_the_plain_one_and_are_saved(self):
        import tempfile  # noqa: PLC0415

        folder = Path(tempfile.mkdtemp())
        docs = folder / "applications" / "APP-1"
        docs.mkdir(parents=True)
        (docs / "doc-model.json").write_text(json.dumps({"cv": {"blocks": [
            {"type": "paragraph", "text": self.CV}]}, "letter": {"blocks": []}}), "utf-8")
        email = {"to": "hr@example.com", "body": "Dear Hiring Manager,\n\nPLAIN\n\nKind regards",
                 "pitch": "PLAIN"}
        answer = json.dumps({"paragraphs": self.GOOD})
        with mock.patch.object(submit, "_posting_text", return_value=self.POSTING), \
                mock.patch.object(submit, "screening_letter", return_value=""):
            better = submit.better_email(folder, docs, {"company": "Contoso"}, email,
                                         host="codex", invoker=lambda *a: answer)
        self.assertEqual("writer", better["written"])
        self.assertNotIn("PLAIN", better["body"])
        self.assertIn("Insurance would be new to me", better["body"])
        self.assertTrue(better["body"].startswith("Dear Hiring Manager"))
        self.assertEqual(better, json.loads((docs / "email.json").read_text("utf-8")))

    def test_without_a_passing_answer_the_plain_email_stays(self):
        import tempfile  # noqa: PLC0415

        folder = Path(tempfile.mkdtemp())
        docs = folder / "applications" / "APP-1"
        docs.mkdir(parents=True)
        email = {"body": "Dear team,\n\nPLAIN", "pitch": "PLAIN"}
        with mock.patch.object(submit, "_posting_text", return_value=""), \
                mock.patch.object(submit, "screening_letter", return_value=""):
            same = submit.better_email(folder, docs, {"company": "Contoso"}, email, host="codex",
                                       invoker=lambda *a: '{"paragraphs": ["too short", "x"]}')
        self.assertEqual(email, same)


class BoardCardTests(unittest.TestCase):
    """Job Bank and EURES take no application themselves: a stop there is never 'open the
    filled form' (a Job Bank page that timed out showed as a form to fill)."""

    def test_a_slow_job_bank_page_is_tried_again_not_offered_as_a_form(self):
        self.assertTrue(autopilot.board_only("https://www.jobbank.gc.ca/jobsearch/jobposting/50586670"))
        self.assertTrue(autopilot.board_only("https://europa.eu/eures/portal/jv-se/jv-details/X"))
        self.assertFalse(autopilot.board_only("https://job-boards.greenhouse.io/northwind/jobs/1"))
        kind, _, _, actions = autopilot.BOARD_STOP
        self.assertEqual(("board", ["retry", "posting"]), (kind, actions))
        self.assertEqual(["retry", "posting"], desk.ACTIONS[desk.CODE_OF[kind]])
        self.assertNotIn("own", desk.ACTIONS["board"])

    def test_job_bank_is_asked_again_when_it_does_not_answer_in_time(self):
        from ja.web import jobbank  # noqa: PLC0415

        calls = []

        class Page:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, limit):
                return b"<html>How to apply</html>"

        def opener(request, timeout):
            calls.append(request.full_url)
            if len(calls) == 1:
                raise TimeoutError("The read operation timed out")
            return Page()
        with mock.patch.object(jobbank, "urlopen", side_effect=opener), \
                mock.patch.object(jobbank.time, "sleep"):
            self.assertIn("How to apply", jobbank._get("https://www.jobbank.gc.ca/jobsearch/jobposting/1"))  # noqa: SLF001
        self.assertEqual(2, len(calls))


class OpenEmailTests(unittest.TestCase):
    def test_gmail_opened_without_the_pdfs_says_how_to_have_them_attached(self):
        # the email opened in Gmail with nothing attached, and nothing said why or what to do
        from ja.web import app, mailer  # noqa: PLC0415

        home = Path(tempfile.mkdtemp())
        (home / "applications" / "APP-1").mkdir(parents=True)
        (home / "applications" / "APP-1" / "email.json").write_text(json.dumps(
            {"to": "hr@example.com", "subject": "S", "body": "B", "attachments": ["a", "b"]}), "utf-8")
        with mock.patch.object(app.state, "folder", return_value=home), \
                mock.patch.object(mailer, "open_draft", return_value="compose"), \
                mock.patch.object(mailer, "_sender", return_value="a@gmail.com"):
            result = app.run_mail({"app_id": "APP-1"})
        self.assertEqual(("compose", 0), (result["opened"], result["attached"]))
        self.assertIn("rolecraft-imap", result["store"])
        self.assertIn("a@gmail.com", result["store"])


class BatchCardTests(unittest.TestCase):
    def test_applications_set_aside_for_the_next_run_are_cards_in_their_batch(self):
        # they showed only as one grey line, and looked gone
        waiting = {"application_id": "APP-7", "type": "form", "title": "No form found",
                   "company": "Northwind Ltd", "steps": [], "actions": []}
        run = {"status": "done", "batch": 20, "items": [], "countries": []}
        with mock.patch.object(desk.campaign, "status", return_value={"run": run}), \
                mock.patch.object(desk.campaign, "batch_of", return_value={"APP-7": 18}), \
                mock.patch.object(desk.autopilot, "status",
                                  return_value={"retry_next_run": [waiting], "needs_you": []}), \
                mock.patch.object(desk.state, "db", tasks_db([])), \
                mock.patch.object(desk, "_sent", return_value=[]), \
                mock.patch.object(desk, "_answers", return_value=[]), \
                mock.patch.object(desk.autopilot, "_who", return_value={}):
            view = desk.view()
        [card] = view["needs_you"]
        self.assertEqual(("APP-7", "ready", 18), (card["app_id"], card["code"], card["batch"]))
        self.assertEqual(["retry", "own"], card["actions"])
        self.assertIn("no form found", card["todo"])
        self.assertEqual([], view["later"])


if __name__ == "__main__":
    unittest.main()
