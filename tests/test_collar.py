import unittest
import sys

from ja.web import places


class Relevance(unittest.TestCase):
    def test_own_roles_are_white_collar(self):
        for title in ("Enterprise Account Executive", "Business Development Representative",
                      "Technical Program Manager, AI Delivery", "Project Coordinator",
                      "Customer Success Manager", "Lakebase Sales Specialist",
                      "Senior Partner Manager - Channels (Security)", "Office administrator"):
            self.assertEqual(places.collar_of(title), "white", title)

    def test_other_professions_and_senior_roles_are_never_picked(self):
        for title in ("Machine Learning Engineer", "Senior Full-Stack Developer", "Sales Engineer",
                      "Solutions Architect", "Senior Counsel", "Revenue Operations Analyst",
                      "VP of Sales - Public Sector", "Director, Enterprise Sales", "Cook",
                      "Truck driver", "Product Manager, Inference", "Manager of Technical Writing",
                      "Software Engineering Intern (2027)"):
            self.assertIsNone(places.collar_of(title), title)

    def test_hands_on_jobs_are_blue_collar(self):
        for title in ("Farm worker", "Mushroom harvester", "Storekeeper", "Store clerk",
                      "Fish plant worker", "Food counter attendant", "General labourer",
                      "Warehouse associate", "Light duty cleaner"):
            self.assertEqual(places.collar_of(title), "blue", title)

    def test_titles_aimed_at_another_region(self):
        self.assertTrue(places.aimed_elsewhere("Account Executive, Australia", "CA"))
        self.assertTrue(places.aimed_elsewhere("Business Development Representative (APAC)", "CA"))
        self.assertTrue(places.aimed_elsewhere("SDR, SME & Growth, Benelux", "GB"))
        self.assertFalse(places.aimed_elsewhere("SDR, SME & Growth, Benelux", "NL"))
        self.assertFalse(places.aimed_elsewhere("Enterprise Account Executive UKI", "GB"))
        self.assertFalse(places.aimed_elsewhere("Account Executive", "CA"))


if __name__ == "__main__":
    unittest.main()


class Reachable(unittest.TestCase):
    def test_citizens_only_and_clearance_jobs_are_dropped(self):
        self.assertEqual(places.restriction("a", "Account Executive", "<p>US citizenship is required.</p>"),
                         "Requires citizenship")
        self.assertEqual(places.restriction("b", "CSM (Top Secret Clearance)", ""),
                         "Requires security clearance")
        self.assertEqual(places.restriction("c", "TPM", "Must be eligible for Secret clearance."),
                         "Requires security clearance")
        self.assertIsNone(places.restriction("d", "Account Executive", "No security clearance is needed."))
        self.assertIsNone(places.restriction("e", "Account Executive", "We sell to citizens and firms."))

    def test_small_fresh_matching_jobs_come_first(self):
        from datetime import date

        card = {"category": "sales", "collar": "white", "route_kind": "register",
                "title": "Business Development Representative", "first_seen": "2026-12-11"}
        today = date(2026, 12, 12)
        small = places.chance(card, 3, {"sales"}, today)
        large = places.chance(card, 400, {"sales"}, today)
        senior = places.chance({**card, "title": "Enterprise Account Executive"}, 3, {"sales"}, today)
        blue = places.chance({**card, "category": None, "collar": "blue", "title": "Farm worker"},
                             3, {"sales"}, today)
        self.assertGreater(small, large)
        self.assertGreater(small, senior)
        self.assertGreater(small, blue)


class StandingAnswers(unittest.TestCase):
    def facts(self):
        import json
        import tempfile
        from pathlib import Path

        from ja import screening

        folder = Path(tempfile.mkdtemp())
        (folder / "onboarding" / "sources").mkdir(parents=True)
        (folder / "onboarding" / "sources" / "onboarding-answers.json").write_text(json.dumps(
            {"nationality": "Pakistani", "needs_sponsorship": {"default": True}}), "utf-8")
        (folder / "answers.json").write_text(json.dumps({"needs_sponsorship": {"IE": False}}), "utf-8")
        return screening, screening.Facts(folder, {"name": "A B"}, {"country": "CA"})

    def ask(self, label, kind="radio", options=("Yes", "No")):
        screening, facts = self.facts()
        category = screening.rule_category(screening.input_key(label))
        return screening.rule_answer(category, {"label": label, "type": kind,
                                                "options": list(options)}, facts)

    def test_clearance_and_citizenship_never_wait_for_the_candidate(self):
        self.assertEqual(self.ask("Do you have active clearance, if so which level?", "text", ()), "None")
        self.assertEqual(self.ask("Do you hold a security clearance?"), "No")
        self.assertEqual(self.ask("This role requires Canadian citzenship and eligiblity for "
                                  "security clearance."), "No")
        self.assertEqual(self.ask("Are you a Canadian citizen or permanent resident?"), "No")
        self.assertEqual(self.ask("Are you legally authorized to work in Canada?"), "No")
        self.assertEqual(self.ask("Will you now or in the future require sponsorship?"), "Yes")

    def test_one_countrys_answer_keeps_the_default(self):
        _, facts = self.facts()
        self.assertEqual(facts.get("needs_sponsorship"), {"default": True, "IE": False})


class ReadyTabs(unittest.TestCase):
    def test_refusals_are_remembered_per_employer(self):
        import tempfile
        from pathlib import Path

        from ja.web import tabs

        folder = Path(tempfile.mkdtemp())
        url = "https://jobs.ashbyhq.com/cohere/5e34/application"
        self.assertEqual(tabs.board_key(url), "ashby:cohere")
        self.assertFalse(tabs.refuses(folder, url))
        tabs.note_refusal(folder, url)
        self.assertTrue(tabs.refuses(folder, "https://jobs.ashbyhq.com/cohere/other/application"))
        self.assertFalse(tabs.refuses(folder, "https://jobs.ashbyhq.com/notion/1/application"))

    def test_business_sponsors_are_not_immigration(self):
        from ja.writer.compose import FORBIDDEN

        self.assertIsNone(FORBIDDEN.search("I kept the executive sponsor informed each week."))
        self.assertTrue(FORBIDDEN.search("I will need visa sponsorship."))
        self.assertTrue(FORBIDDEN.search("I am willing to relocate."))


class SponsorshipSupport(unittest.TestCase):
    def test_the_candidates_sentences_follow_the_relocation_line(self):
        import json
        import tempfile
        from pathlib import Path

        from ja import screening
        from ja.workflow import support_line

        folder = Path(tempfile.mkdtemp())
        self.assertIsNone(support_line(folder, {"country": "CA"}))
        (folder / "answers.json").write_text(json.dumps({
            "sponsorship_support": "I will support the process.", "needs_sponsorship": {"default": True},
            "canada_references": "I can provide Canadian references."}), "utf-8")
        self.assertEqual(support_line(folder, {"country": "GB"}), "I will support the process.")
        self.assertEqual(support_line(folder, {"country": "CA"}),
                         "I will support the process. I can provide Canadian references.")
        # notes, not sentences: each said under its topic, never run together
        (folder / "answers.json").write_text(json.dumps({
            "sponsorship_support": "Willing to provide all the support",
            "canada_references": "Renesis Tech Inc."}), "utf-8")
        self.assertEqual(support_line(folder, {"country": "CA"}),
                         "On sponsorship: Willing to provide all the support. "
                         "References in Canada: Renesis Tech Inc.")
        (folder / "answers.json").write_text(json.dumps({
            "sponsorship_support": "I will support the process.", "needs_sponsorship": {"default": True},
            "canada_references": "I can provide Canadian references."}), "utf-8")
        facts = screening.Facts(folder, {"name": "A B"}, {"country": "GB"})
        ask = lambda kind, options: screening.rule_answer(  # noqa: E731
            "sponsorship", {"label": "Do you need sponsorship?", "type": kind, "options": options}, facts)
        written = ask("textarea", [])
        self.assertTrue(written.startswith("Yes. I do not currently hold a work permit"))
        self.assertTrue(written.endswith("I will support the process."))
        self.assertEqual(ask("radio", ["Yes", "No"]), "Yes")


class StartOver(unittest.TestCase):
    def test_ready_and_waiting_lists_skip_what_was_set_aside(self):
        from ja import run
        from ja.web import autopilot, fresh
        import inspect

        self.assertIn("DISMISSED", run.READY_SQL)
        self.assertIn("DISMISSED", inspect.getsource(autopilot._last_events))
        self.assertIn("clear_queue", dir(fresh))


@unittest.skipUnless(sys.platform == "darwin", "the Mail app is read only on a Mac")
class MailAppInbox(unittest.TestCase):
    def test_messages_are_read_from_the_mail_app_output(self):
        from types import SimpleNamespace
        from ja import mail

        raw = b"From: Jo <jo@acme.com>\nSubject: Interview invitation\nMessage-ID: <1@acme>\n\nWe would like to invite you to an interview."
        listing = (b"412\x1d" + b"17\x1eJo <jo@acme.com>\x1eInterview invitation\x1f"
                   + b"18\x1eShop <deals@shop.com>\x1e50% off this weekend\x1f\n")
        seen = {"sources": []}

        def runner(command, **_):
            if "source of" in command[2]:
                seen["sources"].append(command[3])
                return SimpleNamespace(returncode=0, stdout=raw, stderr=b"")
            seen["args"] = command[3:5]
            return SimpleNamespace(returncode=0, stdout=listing, stderr=b"")

        validity, messages, total = mail.fetch_mailapp({"last_uid": 16, "uidvalidity": 1}, runner=runner)
        self.assertEqual((validity, total), (1, 412))
        self.assertEqual(seen["args"], ["16", "3"])
        self.assertEqual([m[0] for m in messages], [17, 18])
        self.assertIsNone(messages[1][1])  # not about an application: never opened
        self.assertEqual(seen["sources"], ["17"])
        parsed = mail.parse(messages[0][1])
        self.assertEqual(parsed["sender"], "jo@acme.com")
        self.assertEqual(mail.rule_status(parsed)[0], "interview")

    def test_a_mail_app_error_is_reported(self):
        from types import SimpleNamespace
        from ja import mail

        runner = lambda *a, **k: SimpleNamespace(returncode=1, stdout=b"", stderr=b"Mail has no email account set up.")  # noqa: E731
        with self.assertRaisesRegex(ValueError, "MAIL_APP"):
            mail.fetch_mailapp(None, runner=runner)


class ReplyRules(unittest.TestCase):
    def status(self, subject, body):
        from ja import mail
        return mail.rule_status({"subject": subject, "body": body})

    def test_a_receipt_that_says_unfortunately_is_not_a_rejection(self):
        body = ("Thank you for applying to the role at Cohere! A member of our Talent team will review your "
                "application and be in touch if your qualifications match. Unfortunately, due to the high "
                "volume of interest, we aren't able to personally respond to every candidate.")
        self.assertEqual(self.status("Thanks for applying to Cohere!", body), ("acknowledged", True))

    def test_real_rejections_are_still_caught(self):
        self.assertEqual(self.status("Your application", "Thank you for applying. Unfortunately, we have "
                                     "decided to move forward with other candidates."), ("rejected", True))
        self.assertEqual(self.status("Update", "We won't be moving forward with your application."),
                         ("rejected", True))

    def test_unfortunately_alone_is_left_for_the_candidate(self):
        self.assertEqual(self.status("Your application", "Unfortunately this time it did not work out."),
                         ("rejected", False))


class DocumentNames(unittest.TestCase):
    def test_name_says_who_what_employer_and_job(self):
        from ja import naming

        self.assertEqual(naming.build("Alex Morgan", "cv", "Cohere", "Customer Success Manager", ".pdf"),
                         "Alex Morgan - CV - Cohere - Customer Success Manager.pdf")
        name = naming.build("A B", "letter", 'Acme/Co: "North"', "Sales <Lead> | EMEA " + "x" * 90, ".pdf")
        self.assertTrue(name.startswith("A B - Cover Letter - Acme Co North - Sales Lead EMEA"))
        self.assertNotRegex(name, r'[\\/:*?"<>|]')
        self.assertLessEqual(len(name), naming.MOST)

    def test_a_long_name_is_kept_short_enough_for_job_sites(self):
        from ja import naming

        name = naming.build("Alex Morgan", "cv", "Northwind Ltd",
                            "Account Manager Flexi-Seal - North England Scotland", ".pdf")
        self.assertLessEqual(len(name), naming.MOST)
        self.assertTrue(name.startswith("Alex Morgan - CV - Northwind Ltd"))
        self.assertTrue(name.endswith(".pdf"))
        long = naming.build("Alexandra Montgomery-Fitzwilliam", "letter",
                            "The Northwind Engineering and Construction Group", "Programme Manager", ".docx")
        self.assertLessEqual(len(long), naming.MOST)
        self.assertTrue(long.startswith("Alexandra Montgomery-Fitzwilliam - Cover Letter"))

    def test_unknown_files_keep_their_name(self):
        from ja import naming

        self.assertEqual(naming.display_name("/tmp/x/answers.json"), "answers.json")
        self.assertEqual(naming.display_name("/tmp/elsewhere/cv.pdf"), "cv.pdf")


class Batches(unittest.TestCase):
    def test_matching_runs_after_database_transaction_closes(self):
        from contextlib import contextmanager
        from unittest import mock
        from ja.web import campaign

        card = {"id": "V-1", "company": "Northwind", "title": "Coordinator",
                "collar": "white", "chance": 1, "sendable": True, "category": "other",
                "lane": "visa", "route": "ad", "size": "small"}
        locked = False

        @contextmanager
        def database():
            nonlocal locked
            locked = True
            try:
                yield mock.Mock(execute=mock.Mock(return_value=[]))
            finally:
                locked = False

        def match(*args, **kwargs):
            self.assertFalse(locked)
            self.assertIsNone(kwargs["own"])
            return {"fits": True, "close": 1, "matched": 0}

        with mock.patch.object(campaign.state, "folder", return_value=mock.Mock()), \
             mock.patch.object(campaign.policy, "load", return_value={}), \
             mock.patch.object(campaign.fresh, "settings", return_value={"countries": ["CA"]}), \
             mock.patch.object(campaign, "_tried", return_value=set()), \
             mock.patch.object(campaign.fit, "profile", return_value=None), \
             mock.patch.object(campaign, "shortlist", return_value=[card]), \
             mock.patch.object(campaign, "_all_cards", return_value=[card]), \
             mock.patch.object(campaign.state, "read", side_effect=database), \
             mock.patch.object(campaign, "_existing", return_value=None), \
             mock.patch.object(campaign.fit, "of", side_effect=match):
            self.assertEqual(campaign.batches()["jobs"], 1)

    def test_a_batch_run_keeps_the_candidates_own_run_settings(self):
        import inspect
        from ja.web import campaign

        source = inspect.getsource(campaign.start)
        self.assertIn("if only is None:", source)  # a batch never overwrites per-country defaults
        self.assertIn("batch", inspect.signature(campaign.start).parameters)


class RunFailures(unittest.TestCase):
    """What the first real batch hit: memory kills, a busy database, a slow writer."""

    def test_hiccups_are_retried_and_the_job_stays_available(self):
        from ja.web import campaign

        for error in ("database is locked", "codex timed out.", "Interrupted by a restart",
                      "The model step stopped: ja.hosts.HostError: Not logged in · Please run /login"):
            self.assertTrue(campaign.transient(error), error)
        for error in ("CV_FIRST_LOOK: 3 relevant, approved harvard achievements are required.",
                      "EXTRACT_THIN: could not read enough requirements from this ad."):
            self.assertFalse(campaign.transient(error), error)

    def test_skip_reasons_are_plain(self):
        from ja.web import campaign

        said = campaign.skip_reason("CV_FIRST_LOOK: 3 relevant, approved harvard achievements "
                                    "are required. Requirements read: a; b")
        self.assertIn("Not a match", said)
        self.assertNotIn("CV_FIRST_LOOK", said)
        self.assertNotIn("HostError", campaign.skip_reason(
            "The model step stopped: ja.hosts.HostError: Not logged in · Please run /login"))

    def test_a_long_or_two_line_hiring_problem_does_not_fail_the_job(self):
        from ja.web import extract

        ad = ("We are hiring a coordinator to support our growing community of volunteers "
              "across Scotland. " + "The team runs clubs in schools and libraries. " * 12)
        long = ("We are hiring a coordinator to support our growing community of volunteers "
                "across Scotland.\n" + "The team runs clubs in schools and libraries. " * 8)
        fields = extract.checked({"requirements": [], "hiring_problem": long}, ad, "https://x")
        problem = fields.get("hiring_problem", "")
        self.assertLessEqual(len(problem), 300)
        self.assertNotIn("\n", problem)
        self.assertTrue(problem.startswith("We are hiring a coordinator"))

    def test_the_cloud_writer_reads_the_ad_before_any_local_model(self):
        from unittest import mock

        from ja.web import extract

        calls = []

        def invoker(host, tier, system, prompt, schema):
            calls.append((host, tier, schema.get("additionalProperties")))
            return {"requirements": ["stakeholder management"]}, {}

        with mock.patch.object(extract, "cloud_host", return_value="codex"), \
                mock.patch.object(extract, "spent"), \
                mock.patch.object(extract, "provider", side_effect=AssertionError("local model")):
            answer = extract.read_ad("ad", invoker=invoker)
        self.assertEqual(answer["requirements"], ["stakeholder management"])
        self.assertEqual(calls, [("codex", "small", False)])

    def test_no_local_draft_on_a_small_mac(self):
        from unittest import mock

        from ja.web import tasks
        from ja.writer import cloud

        log = []
        with mock.patch.object(tasks, "total_gb", return_value=8.0):
            self.assertEqual(cloud.local_drafts([{"job_id": "J-1"}], "m", log=log), {})
        self.assertIn("GB", log[0]["skipped"])


class CurlyQuotes(unittest.TestCase):
    def test_curly_apostrophes_are_typed_before_documents_are_made(self):
        from ja import render

        model = {"cv": {"blocks": [{"type": "text", "text": "Completed Google’s “PM” course"}]}}
        out = render.plain_quotes(model)
        self.assertEqual(out["cv"]["blocks"][0]["text"], "Completed Google's \"PM\" course")


class JobFit(unittest.TestCase):
    """A batch holds only jobs the CV can be written for (the CV builder's own test, early)."""

    def setUp(self):
        from ja.web import fit

        self.fit = fit
        fit._cache.clear()
        fit._profile.clear()
        fit._profile.update(
            digest="d", synonyms={},
            achievements=[{"id": f"a{n}", "skills": [skill], "bullet": "Did it."}
                          for n, skill in enumerate(["Negotiation", "Prospecting",
                                                     "Account management", "Pipeline management"])],
            titles=[{"account", "executive"}, {"project", "coordinator"}])
        self.patch = unittest.mock.patch.object(fit, "profile", lambda: fit._profile)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_a_job_the_cv_supports_fits_and_its_title_counts(self):
        ad = ("You will own account management for key clients, lead negotiation of renewals, "
              "run sales forecasting and build the sales pipeline through prospecting.")
        got = self.fit.of("V-1", "Account Executive", "Acme", ad)
        self.assertTrue(got["fits"], got)
        self.assertEqual(got["close"], 2)

    def test_explicitly_missing_profile_does_not_read_database_again(self):
        from unittest import mock

        with mock.patch.object(self.fit, "profile", side_effect=AssertionError("unexpected read")):
            result = self.fit.of("V-1", "Coordinator", "Northwind", "", own=None)
        self.assertTrue(result["fits"])

    def test_another_trade_with_a_shared_word_is_left_out(self):
        ad = ("Manage changes to temporary works on site, check scaffolding designs and "
              "supervise temporary works supervisors under CDM regulations.")
        got = self.fit.of("V-2", "Temporary Works Coordinator", "Bridges", ad)
        self.assertFalse(got["fits"])
        self.assertIn("CV", got["why"])

    def test_a_title_unlike_any_cv_role_is_left_out(self):
        got = self.fit.of("V-3", "Nurse Practitioner", "Clinic", "negotiation, prospecting, "
                          "sales pipeline and account management")
        self.assertFalse(got["fits"])
        self.assertIn("title", got["why"])

    def test_hands_on_work_needs_no_cv_role_to_fit(self):
        # blue-collar jobs were all left out as 'the job title is unlike any role on your CV'
        got = self.fit.of("V-4", "Warehouse Operative", "Depot", "Pick and pack orders.", collar="blue")
        self.assertTrue(got["fits"], got)

    def test_batches_take_visa_routes_first_then_the_rest_as_chosen(self):
        from contextlib import contextmanager
        from unittest import mock
        from ja.web import campaign

        def card(n, country, lane, collar):
            return {"id": f"V-{n}", "company": f"Northwind {n}", "title": f"Role {n}", "collar": collar,
                    "chance": 50, "sendable": True, "category": "other", "lane": lane, "route": "",
                    "size": "small", "location": ""}
        cards = {"GB": [card(1, "GB", "open", "white"), card(2, "GB", "visa", "blue")],
                 "IE": [card(3, "IE", "visa", "white"), card(4, "IE", "open", "blue")]}

        @contextmanager
        def database():
            yield mock.Mock(execute=mock.Mock(return_value=[]))

        def plan(**choice):
            with mock.patch.object(campaign.state, "folder", return_value=mock.Mock()), \
                 mock.patch.object(campaign.policy, "load", return_value={}), \
                 mock.patch.object(campaign.fresh, "settings", return_value={"countries": ["GB", "IE"]}), \
                 mock.patch.object(campaign, "_tried", return_value=set()), \
                 mock.patch.object(campaign.fit, "profile", return_value=None), \
                 mock.patch.object(campaign, "shortlist", side_effect=lambda code, **k: cards[code]), \
                 mock.patch.object(campaign, "_all_cards", return_value=[]), \
                 mock.patch.object(campaign.state, "read", side_effect=database), \
                 mock.patch.object(campaign, "_existing", return_value=None), \
                 mock.patch.object(campaign, "_applied", return_value=set()):
                got = campaign.batches(size=10, **choice)
            return [j["id"] for b in got["batches"] for j in b["jobs"]]

        every = plan()
        self.assertEqual({"V-2", "V-3"}, set(every[:2]))  # every visa route before any without
        self.assertEqual({"V-1", "V-4"}, set(every[2:]))
        self.assertEqual({"V-2", "V-3"}, set(plan(routes="only")))
        self.assertEqual({"V-2", "V-4"}, set(plan(collar="blue")))
        self.assertEqual({"V-3", "V-4"}, set(plan(place="IE")))
        self.assertEqual({"V-1", "V-2", "V-3", "V-4"}, set(plan(place="GB,IE")))
        self.assertEqual(["V-3"], plan(place="IE", collar="white", routes="only"))

        # the changes applied on the Strategy page: a role stopped, a role and a country first
        cards["GB"].append({**card(5, "GB", "visa", "white"), "title": "Senior Project Manager"})
        cards["IE"].append({**card(6, "IE", "visa", "white"), "title": "Project Coordinator"})
        changes = {"stop_role": ["Senior Project Manager"], "focus_role": ["Project Coordinator"],
                   "country_first": ["IE"], "writing_rule": [], "lead_with": []}
        with mock.patch("ja.writer.results.active", return_value=changes):
            chosen = plan()
        self.assertNotIn("V-5", chosen)
        self.assertEqual("V-6", chosen[0])


class BatchReading(unittest.TestCase):
    def test_one_call_reads_every_ad_and_each_job_reuses_its_reading(self):
        import tempfile
        from pathlib import Path
        from unittest import mock

        from ja.web import extract

        ads = {"V-1": {"title": "Account Executive", "company": "Acme", "description": "Ad one " * 50},
               "V-2": {"title": "Project Manager", "company": "Beta", "description": "Ad two " * 50}}
        calls = []

        def invoker(host, tier, system, prompt, schema, timeout=None):
            calls.append((tier, prompt.count("AD V-"), timeout))
            return {"ads": [{"id": "V-1", "requirements": ["one"]},
                            {"id": "V-2", "requirements": ["two"]},
                            {"id": "V-9", "requirements": ["made up"]}]}, {}

        class Db:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(extract, "cloud_host", return_value="codex"), \
                mock.patch.object(extract.state, "folder", return_value=Path(folder)), \
                mock.patch.object(extract.state, "db", return_value=Db()), \
                mock.patch.object(extract.discovery, "vacancy",
                                  side_effect=lambda _c, key: (None, ads[key])):
            self.assertEqual(extract.read_many(["V-1", "V-2"], invoker=invoker), 2)
            self.assertEqual(calls, [("small", 2, 114)])  # one call holding both ads
            self.assertEqual(extract.saved("V-1", ads["V-1"]["description"])["requirements"], ["one"])
            self.assertIsNone(extract.saved("V-1", "the ad changed"))
            self.assertIsNone(extract.saved("V-9", "x"))


class AddressQuestion(unittest.TestCase):
    def test_address_is_its_own_type_and_email_address_is_not(self):
        from ja import questions

        for key in ("address", "home address", "address line 1", "address optional"):
            self.assertEqual(questions.category(key), "address", key)
        for key in ("email address", "company address", "linkedin address"):
            self.assertNotEqual(questions.category(key), "address", key)


class BatchLessons(unittest.TestCase):
    """What the second real batch showed."""

    def test_a_failed_document_check_is_not_written_again(self):
        from ja.web import campaign

        self.assertFalse(campaign.transient(
            "The model step stopped: ValueError: No document version passed the checks."))
        self.assertTrue(campaign.transient(
            "The model step stopped: ja.hosts.HostError: codex: codex timed out."))

    def test_local_language_sales_is_left_out_unless_english_is_enough(self):
        from ja.web import fit

        gap = fit.language_gap
        self.assertEqual(gap("Account Executive", "Vloeiend Nederlands en Engels.", "NL", {}), "Dutch")
        self.assertIsNone(gap("Account Executive", "Our working language is English.", "NL", {}))
        self.assertIsNone(gap("Account Executive", "Vloeiend Nederlands.", "NL", {"nl": "C1"}))
        self.assertIsNone(gap("Account Executive", "Sell to UK customers.", "GB", {}))

    def test_a_job_board_listing_resolves_to_the_employers_form(self):
        from ja import applylinks

        listing = "https://www.arbeitnow.co.uk/jobs/companies/acme/account-executive-london-1"
        got = applylinks.resolve(listing, "Acme",
                                 follow=lambda _url: "https://jobs.ashbyhq.com/acme/abc-123")
        self.assertEqual(got, "https://jobs.ashbyhq.com/acme/abc-123/application")
        self.assertEqual(applylinks.resolve(listing, "Acme", follow=lambda _url: None), listing)

    def test_permit_questions_are_read_by_what_they_ask(self):
        from ja import screening

        class Facts(dict):
            profile, settings, job = {}, {}, {"country": "GB"}

        def ask(label, kind="radio", options=("Yes", "No")):
            return screening.permit_answer(
                {"label": label, "type": kind, "options": list(options)}, True, Facts(), "GB")

        self.assertEqual(ask("Do you have the right to work in the UK long-term, without "
                             "requiring sponsorship"), "No")
        self.assertEqual(ask("Are you eligible to work in Ireland?"), "No")
        self.assertEqual(ask("Will you now or in the future require sponsorship?"), "Yes")
        self.assertEqual(ask("Visa status", "select", ("British citizen", "Settled status",
                                                       "I require sponsorship")),
                         "I require sponsorship")
        written = ask("What is your status related to work permit", "text", ())
        self.assertTrue(written.startswith("I do not currently hold a work permit"))
        self.assertNotIn(written, ("Yes", "No"))

    def test_salary_is_a_range_in_a_sentence(self):
        from ja import screening

        long, short, span = screening.salary_sentence(41700, "GBP")
        self.assertEqual(span, "£42,000 to £48,000 a year")
        self.assertIn(span, long)

    def test_a_feedback_widget_on_a_posting_is_not_the_application_form(self):
        from ja import forms

        self.assertFalse(forms.is_form([{"type": "radio"}, {"type": "checkbox"}]))
        self.assertTrue(forms.is_form([{"type": "radio"}, {"type": "email"}]))
        self.assertTrue(forms.is_form([{"type": "file"}]))

    def test_a_form_with_a_robot_check_goes_to_the_candidates_own_browser(self):
        from ja.web import autopilot

        kind, _, _, actions = autopilot._help(
            "submit_blocked", "CAPTCHA_REFUSED_OWN: this employer's form checks for robots "
            "when Submit is pressed, so Visaly filled it in and did not press it.")
        self.assertEqual(kind, "robot")
        self.assertIn("own", actions)  # opened, filled in, in Visaly's browser
        self.assertIn("files", actions)
        kind, _, _, actions = autopilot._help(
            "submit_blocked", "CAPTCHA_REFUSED: this employer's robot check turns automatic "
            "sends away. Nothing was sent.")
        self.assertEqual((kind, "own" in actions), ("robot", True))

    def test_a_question_the_model_could_not_answer_is_not_asked_again(self):
        from unittest.mock import patch

        from ja import screening

        class Facts(dict):
            profile, settings, job, folder = {"evidence": {}}, {}, {"country": "GB"}, None
            letter_text = cv_summary = ""

        calls = []

        def invoker(*args, **kwargs):
            calls.append(1)
            raise AssertionError("the model must not be called")

        field = {"label": "Describe your favourite spreadsheet", "type": "text", "required": True,
                 "options": []}
        with patch.object(screening, "load_bank", return_value={}, create=True), \
                patch.object(screening, "save_bank", create=True):
            answers, report = screening.resolve(
                [field], Facts(), host="codex", invoker=invoker,
                unknown=["Describe your favourite spreadsheet"])
        self.assertEqual(calls, [])
        self.assertEqual(answers, {})
        self.assertEqual(report["parked"][0]["reason"], "UNANSWERED")
