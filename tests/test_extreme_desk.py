"""The Application desk under the real journeys and the worst data: Job Bank and EURES postings
with every way (and no way) to apply, slow and broken pages, links with no posting number,
look-alike hosts, Send all over mixed cards, hundreds of applications, broken files beside them,
unicode names and a data folder with spaces in its path, on a Mac and on Windows."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ja import tracking
from ja.db import transaction
from ja.web import autopilot, campaign, desk, jobbank, submit

GIVEN = {"Full name": "Alex Example", "Email": "alex@example.com", "Phone": "+44 1", "City": "Bristol"}
JOB_BANK = "https://www.jobbank.gc.ca/jobsearch/jobposting/50268690"
EURES = "https://europa.eu/eures/portal/jv-se/jv-details/SlY6MDgzZDk3?lang=en"
NOTHING = {"site": None, "careers": None, "job": None, "emails": [], "pages": []}


def folder_with_spaces(test):
    """A data folder whose path has spaces and letters outside ASCII, as on many computers."""
    tmp = tempfile.TemporaryDirectory(prefix="visaly desk ")
    test.addCleanup(tmp.cleanup)
    home = Path(tmp.name) / "Zoë Müller – données" / "candidate"
    home.mkdir(parents=True)
    return home


class BoardOnlyTests(unittest.TestCase):
    """Job Bank and EURES are read from the address's own host (a look-alike once counted)."""

    def test_the_boards_in_every_spelling_count(self):
        for url in (JOB_BANK, "http://www.jobbank.gc.ca/jobsearch/jobposting/1",
                    "HTTPS://WWW.JOBBANK.GC.CA/jobsearch/jobposting/50268690",
                    "https://jobbank.gc.ca/jobsearch/jobpostingtfw/1?source=searchresults#x",
                    "https://www.jobbank.gc.ca./jobsearch/", "https://www.jobbank.gc.ca/jobsearch",
                    "https://www.jobbank.gc.ca/JobSearch/jobposting/7", EURES,
                    "https://ec.europa.eu/eures/portal/jv-se/jv-details/X",
                    "  https://europa.eu/eures/  "):
            with self.subTest(url=url):
                self.assertTrue(autopilot.board_only(url))

    def test_look_alikes_and_other_sites_do_not(self):
        for url in ("https://jobbank.gc.ca.evil.com/jobsearch/jobposting/1",
                    "https://notjobbank.gc.ca/jobsearch/jobposting/1",
                    "https://evil.com/jobbank.gc.ca/jobsearch/jobposting/1",
                    "https://evil.com/?next=https://www.jobbank.gc.ca/jobsearch/jobposting/1",
                    "https://europa.eu.evil.com/eures/x", "https://evileuropa.eu/eures/x",
                    "https://www.jobbank.gc.ca/jobsearchers/x", "https://europa.eu/euresx/",
                    "ftp://www.jobbank.gc.ca/jobsearch/x", "javascript:alert('jobbank.gc.ca/jobsearch/')",
                    "https://job-boards.greenhouse.io/northwind/jobs/1", "http://[", "", None, 42):
            with self.subTest(url=url):
                self.assertFalse(autopilot.board_only(url))

    def test_a_look_alike_job_bank_link_is_not_sent_to_job_bank(self):
        self.assertTrue(submit._on_job_bank("HTTP://JOBBANK.GC.CA/jobsearch/jobposting/1"))  # noqa: SLF001
        self.assertFalse(submit._on_job_bank("https://jobbank.gc.ca.evil.com/jobsearch/jobposting/1"))  # noqa: SLF001
        self.assertFalse(submit._on_job_bank("https://evil.com/?u=jobbank.gc.ca"))  # noqa: SLF001
        self.assertFalse(submit._on_job_bank(None))  # noqa: SLF001


class PlainReasonTests(unittest.TestCase):
    """The one sentence a batch's row shows is a sentence (two stops gave the card's tuple)."""

    def test_every_stop_reads_as_one_sentence(self):
        for detail in ("EMAIL_STUCK: the email to a@b.ca is still in the Outbox",
                       "NO_ROUTE: EURES lists this job but names no form. Nothing was sent.",
                       "NO_ROUTE:", "EMAIL_APPLY: the employer takes applications by email at a@b.ca.",
                       "NEEDS_ACCOUNT: Job Bank Direct Apply needs your own Job Bank sign-in.",
                       "FORM_UNAVAILABLE: timed out", "", None):
            with self.subTest(detail=detail):
                said = autopilot.plain_reason(detail)
                self.assertIsInstance(said, str)
                self.assertTrue(said)
        self.assertIn("Outbox", autopilot.plain_reason("EMAIL_STUCK: x"))
        self.assertEqual("EURES lists this job but names no form. Nothing was sent.",
                         autopilot.plain_reason("NO_ROUTE: EURES lists this job but names no form. "
                                                "Nothing was sent."))
        self.assertNotIn("(", desk._plain(autopilot.plain_reason("NO_ROUTE: x")))  # noqa: SLF001


class JobBankRouteTests(unittest.TestCase):
    """Every way a Job Bank posting says to apply, and the card each one leads to."""

    def setUp(self):
        self.docs = folder_with_spaces(self) / "applications" / "APP-1"
        self.docs.mkdir(parents=True)
        candidate = mock.patch.object(submit.state, "folder", return_value=self.docs.parent.parent)
        candidate.start()
        self.addCleanup(candidate.stop)
        letter = mock.patch("ja.screening.letter_text", return_value="")
        letter.start()
        self.addCleanup(letter.stop)

    def route(self, how, url=JOB_BANK, found=None, given=None):
        package = {"apply_url": url, "title": "Customer service representative",
                   "company": "Société Northwind Ltée – 北风", "country": "CA"}
        return submit.job_bank(package, lambda fields: given or GIVEN, self.docs,
                               how_of=lambda *a: how, find=lambda *a, **k: {**NOTHING, **(found or {})},
                               ask=False)

    def how(self, **given):
        return {"email": None, "website": None, "direct_apply": False, "include": "",
                "questions": [], "number": "3665116", "employer_site": None, **given}

    def card(self, error):
        kind, title, steps, actions = autopilot._help("submit_blocked", str(error))  # noqa: SLF001
        if autopilot.board_only(JOB_BANK) and kind not in autopilot.BOARD_KINDS \
                and "NEEDS_ACCOUNT" not in str(error).upper():
            kind, title, steps, actions = autopilot.BOARD_STOP
        return {"type": kind, "title": title, "steps": steps, "actions": actions,
                "questions": getattr(error, "questions", [])}

    def test_an_email_gets_the_ready_email_with_the_posting_s_number(self):
        with self.assertRaises(submit.EmailReady) as caught:
            self.route(self.how(email="jobs@northwind.ca"))
        self.assertEqual("jobs@northwind.ca", caught.exception.email["to"])
        self.assertIn("3665116", caught.exception.email["subject"])
        saved = json.loads((self.docs / "how-to-apply.json").read_text("utf-8"))
        self.assertEqual("jobs@northwind.ca", saved["email"])

    def test_unanswered_screening_questions_are_asked_not_tried_again(self):
        # the stop had no code: on Job Bank it became "Let Visaly try again", which asked
        # nothing and stopped the same way every time
        asks = ["Do you have a valid driver's licence?", "Are you available on weekends?"]
        with self.assertRaises(ValueError) as caught:
            self.route(self.how(email="jobs@northwind.ca", questions=asks))
        self.assertEqual(asks, caught.exception.questions)
        card = self.card(caught.exception)
        self.assertEqual("question", card["type"])
        self.assertEqual("answer", desk.CODE_OF[card["type"]])

    def test_a_website_is_where_it_is_sent(self):
        site = "https://careers.northwind.ca/jobs/7?utm_source=jobbank"
        self.assertEqual(site, self.route(self.how(website=site))["apply_url"])

    def test_a_website_on_job_bank_itself_is_no_form(self):
        with self.assertRaisesRegex(ValueError, "NO_ROUTE"):
            self.route(self.how(website="https://www.jobbank.gc.ca/login"))

    def test_direct_apply_is_the_posting_with_your_own_sign_in(self):
        with self.assertRaisesRegex(ValueError, "NEEDS_ACCOUNT") as caught:
            self.route(self.how(direct_apply=True))
        card = self.card(caught.exception)
        self.assertEqual(("signin", autopilot.JOB_BANK_APPLY), (card["type"], card["title"]))
        row = desk_card(card, JOB_BANK)
        self.assertEqual("signin", row["code"])
        self.assertEqual(["posting"], row["actions"])  # no filled form to open on Job Bank
        self.assertIn("Apply on Job Bank", row["todo"])
        self.assertIn("own Job Bank", row["todo"])

    def test_only_by_mail_or_in_person_says_so_and_offers_the_posting(self):
        # it said "Job Bank shows no online way" as a form that did not load: a "try again"
        # card that read the same page and stopped again, for ever
        with self.assertRaisesRegex(ValueError, "NO_ROUTE") as caught:
            self.route(self.how(other=["By mail", "In person"]))
        self.assertIn("by mail or in person", str(caught.exception))
        card = self.card(caught.exception)
        self.assertEqual("posting", card["type"])
        self.assertIn("by mail or in person", card["steps"][0])
        row = desk_card(card, JOB_BANK)
        self.assertEqual(("posting", ["posting"]), (row["code"], row["actions"]))
        self.assertIn("by mail or in person", row["todo"])

    def test_no_way_at_all_is_find_how_to_apply(self):
        with self.assertRaisesRegex(ValueError, "NO_ROUTE") as caught:
            self.route(self.how())
        self.assertEqual("posting", self.card(caught.exception)["type"])

    def test_the_employer_s_own_site_is_tried_and_its_address_gets_the_email(self):
        with self.assertRaises(submit.EmailReady) as caught:
            self.route(self.how(employer_site="HTTP://northwind.ca"),
                       found={"site": "https://northwind.ca/", "emails": ["hr@northwind.ca"]})
        self.assertEqual(("hr@northwind.ca", "https://northwind.ca/"),
                         (caught.exception.email["to"], caught.exception.email["found_on"]))

    def test_a_link_with_no_posting_number_is_find_how_to_apply(self):
        # it was a "no working link" stop, shown on Job Bank as "try again": trying again can
        # never add the number
        for url in ("https://www.jobbank.gc.ca/jobsearch/jobsearch?searchstring=cook",
                    "https://www.jobbank.gc.ca/", ""):
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "NO_ROUTE") as caught:
                self.route(self.how(email="jobs@northwind.ca"), url=url)
            self.assertEqual("posting", self.card(caught.exception)["type"])

    def test_query_strings_uppercase_and_a_half_answer_still_read_the_posting(self):
        seen = []

        def how_of(job_id, path):
            seen.append((job_id, path))
            return {"email": "jobs@northwind.ca"}  # what a newer page gave: not every key
        package = {"apply_url": "HTTPS://WWW.JOBBANK.GC.CA/jobsearch/JobPostingTFW/42?source=x#top",
                   "title": "Cook", "company": "Northwind", "country": "CA"}
        with self.assertRaises(submit.EmailReady) as caught:
            submit.job_bank(package, lambda fields: GIVEN, self.docs, how_of=how_of, ask=False)
        self.assertEqual([("42", "jobpostingtfw")], seen)
        self.assertIn("42", caught.exception.email["subject"])
        with self.assertRaisesRegex(ValueError, "NO_ROUTE"):  # Job Bank answered nothing
            submit.job_bank({**package, "apply_url": JOB_BANK}, lambda f: GIVEN, self.docs,
                            how_of=lambda *a: None, find=lambda *a, **k: None, ask=False)


def desk_card(need, url, app_id="APP-1"):
    """The desk's card for one 'needs you' stop, the way the desk page receives it."""
    from test_desk import tasks_db  # noqa: PLC0415

    waiting = {"application_id": app_id, "company": "Northwind", "title": "Cook", "url": url,
               "at": "2026-12-24T10:00:00+00:00", **need}
    with mock.patch.object(desk.campaign, "status", return_value={"run": None}), \
            mock.patch.object(desk.campaign, "batch_of", return_value={}), \
            mock.patch.object(desk.autopilot, "status",
                              return_value={"retry_next_run": [], "needs_you": [waiting]}), \
            mock.patch.object(desk.state, "db", tasks_db([])), \
            mock.patch.object(desk, "_sent", return_value=[]), \
            mock.patch.object(desk, "_answers", return_value=[]):
        [row] = desk.view()["needs_you"]
    return row


class HowToApplyPageTests(unittest.TestCase):
    """What Job Bank's own pages give, read without the network."""

    POSTING = ('<span property="hiringOrganization"><a href="https://www.northwind.ca">Northwind</a>'
               '</span><p>Job Bank #3665116</p>')

    def read(self, answer, page=POSTING):
        calls = iter([page, answer])
        with mock.patch.object(jobbank, "_get", side_effect=lambda *a, **k: next(calls)):
            return jobbank.how_to_apply("50268690", "jobposting")

    def test_an_email(self):
        how = self.read("<h4>By email</h4><p><a href='mailto:x'>jobs@northwind.ca</a>.</p>")
        self.assertEqual(("jobs@northwind.ca", "3665116", "https://www.northwind.ca"),
                         (how["email"], how["number"], how["employer_site"]))
        self.assertEqual([], how["other"])

    def test_a_website_skips_job_bank_s_own_links(self):
        # the first link not on www.jobbank was taken: jobbank.gc.ca (no www) is Job Bank too
        how = self.read('<a href="https://jobbank.gc.ca/login">Sign in</a><h4>By website</h4>'
                        '<a href="https://careers.northwind.ca/apply?id=7&amp;src=jb">Apply</a>')
        self.assertEqual("https://careers.northwind.ca/apply?id=7&src=jb", how["website"])

    def test_direct_apply_and_ways_that_are_not_online(self):
        how = self.read("<button>Direct Apply</button><h4>By mail</h4><p>1 Main St</p>"
                        "<h4>In person</h4><p>Mon to Fri</p>")
        self.assertTrue(how["direct_apply"])
        self.assertEqual(["By mail", "In person"], how["other"])
        self.assertIsNone(how["email"])
        self.assertIsNone(how["website"])

    def test_a_broken_or_empty_page_names_no_way(self):
        for answer, page in (("", ""), ("<html><div", "<<>>"), ("\x00�", "")):
            with self.subTest(answer=answer):
                how = self.read(answer, page)
                self.assertEqual((None, None, False, None, None), (
                    how["email"], how["website"], how["direct_apply"], how["number"],
                    how["employer_site"]))

    def test_a_look_alike_employer_site_is_still_the_employer_s(self):
        page = '<span property="hiringOrganization"><a href="https://www.jobbank.gc.ca/x">x</a></span>'
        self.assertIsNone(self.read("", page)["employer_site"])
        page = '<span property="hiringOrganization"><a href="https://jobbank.gc.ca.northwind.com/">x</a></span>'
        self.assertEqual("https://jobbank.gc.ca.northwind.com/", self.read("", page)["employer_site"])

    def test_a_page_that_never_answers_stops_the_send_as_a_board_retry(self):
        with mock.patch.object(jobbank, "urlopen", side_effect=TimeoutError("The read operation timed out")), \
                mock.patch.object(jobbank.time, "sleep"), \
                self.assertRaises(OSError) as caught:
            jobbank.how_to_apply("1")
        kind = autopilot._help("submit_blocked", str(caught.exception))[0]  # noqa: SLF001
        self.assertNotIn(kind, autopilot.BOARD_KINDS)  # so the card becomes "try again"
        self.assertEqual("board", desk.CODE_OF[autopilot.BOARD_STOP[0]])


class EuresRouteTests(unittest.TestCase):
    def setUp(self):
        self.docs = folder_with_spaces(self) / "applications" / "APP-1"
        self.docs.mkdir(parents=True)
        candidate = mock.patch.object(submit.state, "folder", return_value=self.docs.parent.parent)
        candidate.start()
        self.addCleanup(candidate.stop)
        letter = mock.patch("ja.screening.letter_text", return_value="")
        letter.start()
        self.addCleanup(letter.stop)

    def route(self, how, find=None):
        package = {"apply_url": EURES, "title": "Operations Analyst", "company": "Nordwind GmbH – Ærø",
                   "country": "DK"}
        return submit.eures(package, lambda fields: GIVEN, self.docs, how_of=lambda url: how,
                            find=find or (lambda *a, **k: NOTHING), ask=False)

    def test_form_email_and_nothing(self):
        self.assertEqual("https://careers.nordwind.dk/7",
                         self.route({"link": "https://careers.nordwind.dk/7"})["apply_url"])
        with self.assertRaises(submit.EmailReady):
            self.route({"emails": ["job@nordwind.dk"], "text": "Ansøgning: job@nordwind.dk"})
        for how in ({}, None, {"link": None, "emails": [], "employer": None}):
            with self.subTest(how=how), self.assertRaisesRegex(ValueError, "NO_ROUTE") as caught:
                self.route(how)
            self.assertEqual("posting", autopilot._help("submit_blocked", str(caught.exception))[0])  # noqa: SLF001
        saved = json.loads((self.docs / "how-to-apply.json").read_text("utf-8"))
        self.assertIn("found", saved)

    def test_the_employer_s_site_in_capitals_is_read_over_https_and_no_answer_is_no_route(self):
        seen = {}

        def find(*args, **kwargs):
            seen.update(kwargs)
            return None  # the search broke: nothing found, not a crash
        with self.assertRaisesRegex(ValueError, "NO_ROUTE"):
            self.route({"employer": {"name": "Nordwind", "website": " HTTP://www.nordwind.dk "}}, find)
        self.assertEqual("https://www.nordwind.dk", seen["website"])


class BatchesFileTests(unittest.TestCase):
    """batches.json: missing, broken, or not what Visaly wrote."""

    def setUp(self):
        self.home = folder_with_spaces(self)
        patch = mock.patch.object(campaign.state, "folder", return_value=self.home)
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, text):
        (self.home / "batches.json").write_text(text, "utf-8")

    def test_missing_or_broken_is_no_batches(self):
        self.assertEqual({}, campaign.batch_of())
        for text in ("", "{", "[1, 2]", '"text"', "null", "42", "﻿{}"):
            with self.subTest(text=text):
                self.write(text)
                self.assertEqual({}, campaign.batch_of())

    def test_only_whole_batch_numbers_are_kept(self):
        self.write(json.dumps({"A": 3, "B": "4", "C": None, "D": [1], "E": True, "F": -1, "G": "x"}))
        self.assertEqual({"A": 3, "B": 4}, campaign.batch_of())

    def test_a_broken_file_is_written_again_with_the_run_s_batch(self):
        for broken in ("[1, 2]", "{", '{"OLD": "x"}'):
            with self.subTest(broken=broken):
                self.write(broken)
                campaign.remember_batches({"batch": 7, "items": [{"app_id": "APP-1"}, {"app_id": None},
                                                                 "junk", {"app_id": "APP-2"}]})
                self.assertEqual({"APP-1": 7, "APP-2": 7}, campaign.batch_of())
                (self.home / "batches.json").unlink()

    def test_the_first_batch_is_kept_and_a_bad_run_writes_nothing(self):
        campaign.remember_batches({"batch": "3", "items": [{"app_id": "APP-1"}]})
        campaign.remember_batches({"batch": 4, "items": [{"app_id": "APP-1"}, {"app_id": "APP-9"}]})
        self.assertEqual({"APP-1": 3, "APP-9": 4}, campaign.batch_of())
        for data in (None, [], {"batch": None}, {"batch": "x", "items": [{"app_id": "Z"}]}):
            campaign.remember_batches(data)
        self.assertEqual({"APP-1": 3, "APP-9": 4}, campaign.batch_of())

    def test_on_windows_too(self):
        with mock.patch.object(sys, "platform", "win32"):
            campaign.remember_batches({"batch": 2, "items": [{"app_id": "APP-ü"}]})
            self.assertEqual({"APP-ü": 2}, campaign.batch_of())
        self.assertEqual({"APP-ü": 2}, json.loads((self.home / "batches.json").read_text("utf-8")))


class LiveDeskTests(unittest.TestCase):
    """desk.view() on a real database: hundreds of applications and broken files beside them."""

    def setUp(self):
        self.home = folder_with_spaces(self)
        for target in (desk.state, autopilot.state, campaign.state):
            patch = mock.patch.object(target, "folder", return_value=self.home)
            patch.start()
            self.addCleanup(patch.stop)
        pools = mock.patch.object(campaign, "_pools", return_value={})
        pools.start()
        self.addCleanup(pools.stop)
        with transaction(self.home, create=True) as connection:
            connection.execute("INSERT INTO profile_revisions VALUES ('p', '{}', '2026-12-01')")

    def app(self, connection, n, url, company=None):
        app_id = f"APP-{n}"
        job = {"company": company or f"Northwind {n}", "title": f"Role {n}", "country": "CA",
               "apply_url": url}
        connection.execute("INSERT INTO jobs(id, source, external_id, content_hash, job_json) "
                           "VALUES (?, 'test', ?, 'h', ?)", (f"J-{n}", str(n), json.dumps(job)))
        connection.execute("INSERT INTO applications(id, job_id, profile_digest, state, model_json) "
                           "VALUES (?, ?, 'p', 'docs_ready', '{}')", (app_id, f"J-{n}"))
        return app_id

    def blocked(self, connection, app_id, detail, at="2026-12-24T10:00:00"):
        connection.execute("INSERT INTO run_events(at, kind, ref, detail) VALUES (?, 'submit_blocked', ?, ?)",
                           (at, app_id, detail))

    def sent(self, connection, app_id, at, observed="Thank you for applying"):
        connection.execute("INSERT INTO application_outcomes(application_id, status, at, evidence_json) "
                           "VALUES (?, 'submitted', ?, ?)", (app_id, at, json.dumps({"observed": observed})))

    def test_hundreds_of_applications_count_every_one_sent(self):
        # the count said 60 with 300 sent, and one sent long ago came back under Needs you
        with transaction(self.home) as connection:
            for n in range(300):
                app_id = self.app(connection, n, f"https://northwind{n}.example/jobs/{n}")
                self.sent(connection, app_id, f"2026-{1 + n % 12:02}-{1 + n % 28:02}T10:00:00+00:00")
            for n in range(300, 520):
                self.blocked(connection, self.app(connection, n, JOB_BANK + f"?n={n}"),
                             "NO_ROUTE: Job Bank lists this job but names no way. Nothing was sent.")
        view = desk.view()
        self.assertEqual(300, view["counts"]["sent"])
        self.assertEqual(desk.SHOWN, len(view["sent"]))
        self.assertEqual(220, view["counts"]["needs_you"])
        self.assertEqual({"posting"}, {row["code"] for row in view["needs_you"]})
        self.assertEqual(220, len({row["app_id"] for row in view["needs_you"]}))

    def test_an_old_sent_application_never_returns_as_waiting(self):
        with transaction(self.home) as connection:
            for n in range(80):
                self.sent(connection, self.app(connection, n, "https://northwind.example/j"),
                          f"2026-12-{1 + n % 20:02}T10:00:00+00:00")
            old = self.app(connection, 999, "https://northwind.example/old")
            self.sent(connection, old, "2025-01-01T10:00:00+00:00")
        run = {"id": "R", "status": "done", "started_at": None, "per_country": 1, "current": 1,
               "batch": 3, "countries": [], "log": [],
               "items": [{"vacancy_id": "V", "job_id": "J-999", "app_id": old, "task_id": None,
                          "stage": "needs_you", "country": "CA", "title": "Role", "company": "N",
                          "url": "https://northwind.example/old", "at": None}]}
        (self.home / "dashboard-run.json").write_text(json.dumps(run), "utf-8")
        view = desk.view()
        self.assertNotIn(old, {row["app_id"] for row in view["needs_you"]})
        self.assertEqual(81, view["counts"]["sent"])

    def test_broken_files_beside_an_application_leave_the_desk_standing(self):
        with transaction(self.home) as connection:
            good = self.app(connection, 1, EURES, company="Ærø Nordwind – 北风 Ltd")
            self.blocked(connection, good, "EMAIL_APPLY: the employer takes applications by email at a@b.dk.")
            broken = self.app(connection, 2, EURES)
            self.blocked(connection, broken, "EMAIL_APPLY: the employer takes applications by email at a@b.dk.")
            listed = self.app(connection, 3, EURES)
            self.blocked(connection, listed, "EMAIL_APPLY: x")
            tab = self.app(connection, 4, "https://northwind.example/apply")
            self.blocked(connection, tab, "FORM_SUBMIT: the form did not finish")
            connection.execute(
                "INSERT INTO web_tasks (id, kind, ref, payload_json, status, result_json, created_at, "
                "finished_at) VALUES ('T', 'handover', ?, '{', 'done', '[not json', 'x', 'x')", (tab,))
        for app_id, text in ((good, json.dumps({"to": "a@b.dk", "subject": "Ansøgning", "body": "Hej"},
                                               ensure_ascii=False)),
                             (broken, '{"to": "a@b'), (listed, "[1, 2]")):
            (self.home / "applications" / app_id).mkdir(parents=True)
            (self.home / "applications" / app_id / "email.json").write_text(text, "utf-8")
        (self.home / "applications" / tab).mkdir(parents=True)
        (self.home / "applications" / tab / "answers.json").write_text('["not", "a", "record"]', "utf-8")
        (self.home / "batches.json").write_text("{broken", "utf-8")
        cards = {row["app_id"]: row for row in desk.view()["needs_you"]}
        self.assertEqual("Ansøgning", cards[good]["email"]["subject"])
        self.assertEqual("Ærø Nordwind – 北风 Ltd", cards[good]["company"])
        self.assertIsNone(cards[broken]["email"])
        self.assertIsNone(cards[listed]["email"])
        self.assertEqual("email", cards[broken]["code"])
        self.assertEqual([], cards[tab]["answers"])
        self.assertIsNone(cards[tab]["batch"])

    def test_an_email_visaly_handed_to_mail_can_be_taken_back_from_the_desk(self):
        # tracking lets it go (it may sit in the Outbox), but the desk never offered the button
        with transaction(self.home) as connection:
            mailed = self.app(connection, 1, EURES)
            self.sent(connection, mailed, "2026-12-24T10:00:00+00:00", "Emailed to a@b.dk from Mail: x")
            confirmed = self.app(connection, 2, EURES)
            self.sent(connection, confirmed, "2026-12-24T11:00:00+00:00")
            broken = self.app(connection, 3, EURES)
            connection.execute("INSERT INTO application_outcomes(application_id, status, at, evidence_json) "
                               "VALUES (?, 'submitted', '2026-12-24T12:00:00+00:00', '[1]')", (broken,))
        rows = {row["app_id"]: row for row in desk.view()["sent"]}
        self.assertTrue(rows[mailed]["can_take_back"])
        self.assertFalse(rows[confirmed]["can_take_back"])
        self.assertFalse(rows[broken]["can_take_back"])
        with transaction(self.home) as connection:
            with self.assertRaisesRegex(ValueError, "stays as sent"):  # unreadable proof stays
                tracking.take_back_self_report(connection, broken)
            self.assertTrue(tracking.take_back_self_report(connection, mailed)["removed"])

    def test_an_application_already_submitted_is_not_sent_again(self):
        from ja import run  # noqa: PLC0415

        with transaction(self.home) as connection:
            app_id = self.app(connection, 1, JOB_BANK)
            self.sent(connection, app_id, "2026-12-24T10:00:00+00:00")
        with self.assertRaisesRegex(ValueError, "already on record"):
            run.retry(self.home, app_id)

    def test_a_retried_stop_leaves_needs_you_while_it_is_sent_again(self):
        with transaction(self.home) as connection:
            app_id = self.app(connection, 1, JOB_BANK)
            self.blocked(connection, app_id, "NO_ROUTE: nothing")
            connection.execute("INSERT INTO web_tasks (id, kind, ref, payload_json, status, created_at) "
                               "VALUES ('S', 'submit', ?, '{}', 'queued', '2026-12-24T11:00:00')", (app_id,))
        view = desk.view()
        self.assertNotIn(app_id, {row["app_id"] for row in view["needs_you"]})
        self.assertIn(app_id, {row["app_id"] for row in view["now"]})

    def test_a_stuck_email_or_no_way_to_apply_is_not_picked_again_by_the_next_batch(self):
        # they counted as "tried again": the next batch wrote the email a second time beside
        # the one waiting in the Outbox, or stopped the same way again
        with transaction(self.home) as connection:
            stuck = self.app(connection, 1, JOB_BANK)
            self.blocked(connection, stuck, "EMAIL_STUCK: the email to a@b.ca is still in the Outbox")
            nowhere = self.app(connection, 2, EURES)
            self.blocked(connection, nowhere, "NO_ROUTE: EURES lists this job but names no way.")
            slow = self.app(connection, 3, "https://northwind.example/apply")
            self.blocked(connection, slow, "The browser closed unexpectedly")
            done = {a: campaign._done_before(connection, a) for a in (stuck, nowhere, slow)}  # noqa: SLF001
        self.assertEqual({stuck: True, nowhere: True, slow: False}, done)

    def test_on_windows_the_desk_reads_the_same(self):
        with transaction(self.home) as connection:
            self.blocked(connection, self.app(connection, 1, JOB_BANK),
                         "NEEDS_ACCOUNT: Job Bank Direct Apply needs your own Job Bank sign-in.")
        with mock.patch.object(sys, "platform", "win32"):
            [card] = desk.view()["needs_you"]
        self.assertEqual(("signin", ["posting"]), (card["code"], card["actions"]))


class PageSourceTests(unittest.TestCase):
    """The pages draw what the server sends (there is no browser test here: the source is read)."""

    WEB = Path(__file__).resolve().parent.parent / "web" / "src" / "components"

    def test_send_all_skips_stuck_emails_and_goes_on_past_one_that_fails(self):
        # one card that could not be sent again stopped the rest; a stuck email (still in the
        # Outbox) was sent a second time
        source = (self.WEB / "Desk.tsx").read_text("utf-8")
        group = source[source.index("function BatchGroup"):]
        group = group[:group.index("return (")]
        self.assertIn('r.code !== "stuck"', group)
        loop = group[group.index("for (const r of sendable)"):]
        self.assertLess(loop.index("try {"), loop.index("/queue/"))
        self.assertIn("failed.push", loop)

    def test_the_run_page_s_card_draws_open_the_posting(self):
        # the job boards' cards send "posting": the button was drawn empty and did nothing
        source = (self.WEB / "NeedCard.tsx").read_text("utf-8")
        self.assertIn('posting: "Open the posting"', source)
        self.assertIn("/posting`", source)
        self.assertIn("a in LABEL", source)


if __name__ == "__main__":
    unittest.main()
