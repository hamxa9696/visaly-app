"""`ja formcheck`: how it finds open jobs, answers for a made-up candidate, refuses anything that
could send an application, and records what it learned in the platform database."""

import json
import random
import shutil
import tempfile
import unittest
from pathlib import Path

import yaml

from ja import formcheck
from ja.market import skill_root


class FindingJobsTests(unittest.TestCase):
    def test_each_public_board_list_gives_job_pages(self):
        answers = {
            "https://boards-api.greenhouse.io/v1/boards/northwind/jobs":
                {"jobs": [{"absolute_url": "https://job-boards.greenhouse.io/northwind/jobs/1", "title": "Analyst"}]},
            "https://api.lever.co/v0/postings/northwind?mode=json": [],
            "https://api.eu.lever.co/v0/postings/northwind?mode=json":
                [{"hostedUrl": "https://jobs.eu.lever.co/northwind/abc", "text": "Analyst"}],
            "https://api.smartrecruiters.com/v1/companies/northwind/postings?limit=100": {"content": [{"id": "77", "name": "A"}]},
            "https://apply.workable.com/api/v1/widget/accounts/northwind": {"jobs": [{"shortcode": "AB12", "title": "A"}]},
            "https://northwind.bamboohr.com/careers/list": {"result": [{"id": "9", "jobOpeningName": "A"}]},
        }
        fetch = lambda url: json.dumps(answers[url])  # noqa: E731
        self.assertEqual([("https://job-boards.greenhouse.io/northwind/jobs/1", "Analyst")],
                         formcheck._postings("greenhouse", "northwind", fetch))
        self.assertEqual("https://jobs.eu.lever.co/northwind/abc", formcheck._postings("lever", "northwind", fetch)[0][0])
        self.assertEqual("https://jobs.smartrecruiters.com/northwind/77",
                         formcheck._postings("smartrecruiters", "northwind", fetch)[0][0])
        self.assertEqual("https://apply.workable.com/northwind/j/AB12/", formcheck._postings("workable", "northwind", fetch)[0][0])
        self.assertEqual("https://northwind.bamboohr.com/careers/9", formcheck._postings("bamboohr", "northwind", fetch)[0][0])
        xml = "<workzag-jobs><position><id>42</id><name>Analyst</name></position></workzag-jobs>"
        self.assertEqual([("https://northwind.jobs.personio.de/job/42", "Analyst")],
                         formcheck._postings("personio", "northwind", lambda url: xml))

    def test_a_board_that_moved_is_reported_and_the_run_goes_on(self):
        def fetch(url):
            if "greenhouse" in url and "typeform" in url:
                return json.dumps({"jobs": [{"absolute_url": f"https://job-boards.greenhouse.io/typeform/jobs/{n}"} for n in range(5)]})
            raise OSError("gone")
        items, quiet = formcheck.discover(["greenhouse"], per=2, pages=False, fetch=fetch, pick=random.Random(1))
        self.assertEqual(2, len(items))
        self.assertEqual({"greenhouse"}, {item["provider"] for item in items})
        self.assertTrue(quiet and all(line.startswith("greenhouse/") for line in quiet))

    def test_every_seed_page_and_board_belongs_to_a_known_system(self):
        seeds = formcheck.seeds()
        for provider in seeds["boards"]:
            self.assertIn(provider, {t["id"] for t in formcheck.formtypes.catalogue()})
        self.assertTrue(all(url.startswith("https://") for url in seeds["pages"]))


class MadeUpCandidateTests(unittest.TestCase):
    def test_questions_in_other_languages_get_fitting_answers(self):
        cases = {"Vorname": "Alex", "Nachname": "Testcase", "Prénom": "Alex", "Achternaam": "Testcase",
                 "Telefonnummer": "+44 20 7946 0123", "Kündigungsfrist": "1 month", "Wohnort": "Manchester",
                 "Etunimi": "Alex", "Gehaltsvorstellung": "45000"}
        for label, want in cases.items():
            self.assertEqual(want, formcheck.fake({"label": label, "type": "text"}), label)

    def test_list_answers_are_chosen_from_the_list(self):
        self.assertEqual("Ja", formcheck.fake({"label": "Bist du bereit, vor Ort zu arbeiten?", "options": ["Ja", "Nein"]}))
        self.assertEqual("No", formcheck.fake({"label": "Have you previously worked for us?", "options": ["Yes", "No"]}))
        self.assertEqual("Decline to self-identify", formcheck.fake(
            {"label": "Gender", "options": ["Male", "Female", "Decline to self-identify"]}))
        self.assertEqual("2 years", formcheck.fake({"label": "Odd", "options": ["Select...", "2 years"]}))

    def test_yes_no_questions_without_their_choices_get_yes_or_no(self):
        self.assertEqual("Yes", formcheck.fake({"label": "Will you now or in the future require sponsorship for a visa?"}))
        self.assertEqual("No", formcheck.fake({"label": "Have you previously worked at or consulted for Northwind?"}))
        self.assertEqual("Yes", formcheck.fake({"label": "Do you currently live or are you willing to relocate to London?"}))


class NothingIsSentTests(unittest.TestCase):
    def test_requests_that_could_send_or_upload_are_refused(self):
        self.assertTrue(formcheck.risky("POST", "xhr", "application/json", "https://x.test/api/v1/applications", "{}"))
        self.assertTrue(formcheck.risky("POST", "document", "", "https://x.test/jobs/1", "a=b"))
        self.assertTrue(formcheck.risky("PUT", "xhr", "multipart/form-data; boundary=x", "https://x.test/f", "x"))
        self.assertTrue(formcheck.risky("POST", "fetch", "", "https://bucket.s3.amazonaws.com/x", ""))
        self.assertTrue(formcheck.risky("POST", "xhr", "application/json", "https://x.test/graphql",
                                        '{"operationName":"SubmitApplication"}'))
        self.assertFalse(formcheck.risky("GET", "document", "", "https://x.test/apply", ""))
        self.assertFalse(formcheck.risky("POST", "xhr", "application/json", "https://x.test/analytics/event", '{"e":1}'))


class LearningTests(unittest.TestCase):
    RESULTS = [
        {"name": "a", "url": "https://job-boards.greenhouse.io/x/jobs/1", "verdict": "filled", "ai": []},
        {"name": "b", "url": "https://job-boards.greenhouse.io/y/jobs/2", "verdict": "partly", "ai": [],
         "result": {"ok": True, "left": ["Country"]}, "audit": {"emptyRequired": []}},
        {"name": "c", "url": "https://x.myworkdayjobs.com/en-US/X/job/1", "verdict": "yours", "ai": [],
         "result": {"ok": False, "signin": True}},
        {"name": "d", "url": "https://jobs.example.org/1", "verdict": "not_opened",
         "ai": [{"step": "guide", "label": None}], "result": {"ok": False, "why": "did not open"}},
    ]

    def test_verdicts(self):
        self.assertEqual("yours", formcheck.verdict({"result": {"signin": True, "gate": "robot"}}))
        self.assertEqual("filled", formcheck.verdict({"result": {"ok": True, "left": []}, "audit": {"emptyRequired": []}}))
        self.assertEqual("partly", formcheck.verdict({"result": {"ok": True, "left": []}, "audit": {"emptyRequired": ["Email*"]}}))
        self.assertEqual("nothing", formcheck.verdict({"result": {"ok": False, "filled": 0,
                                                                  "why": "Visaly found the form but could not fill any of it."}}))
        self.assertEqual("gone", formcheck.verdict({"gone": True}))
        self.assertEqual("error", formcheck.verdict({"error": "Timeout"}))

    def test_what_was_learned_is_written_per_platform_into_the_database(self):
        found = formcheck.summary(self.RESULTS)
        self.assertEqual({"filled": 1, "partly": 1}, found["platforms"]["greenhouse"]["verdicts"])
        self.assertEqual({"sign-in": 1}, found["platforms"]["workday"]["gates"])
        self.assertEqual({"guide:none": 1}, found["ai"])
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        copy = folder / "form-types.yaml"
        shutil.copy(skill_root() / "standards" / "form-types.yaml", copy)
        formcheck.record_in(found, copy, today="2026-12-16")
        types = {t["id"]: t for t in yaml.safe_load(copy.read_text("utf-8"))["types"]}
        self.assertEqual("form check: 2 forms: 1 filled, 1 partly filled", types["greenhouse"]["checked"]["result"])
        self.assertIn("1 left for you (sign-in: 1)", types["workday"]["checked"]["result"])
        self.assertEqual("2026-12-16", str(types["workday"]["checked"]["date"]))
        report = formcheck.report(self.RESULTS, found)
        self.assertIn("| greenhouse |", report)
        self.assertIn("**d** (not_opened)", report)


if __name__ == "__main__":
    unittest.main()
