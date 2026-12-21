"""A form's published questions, answered before the candidate opens it."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ja.web import ahead

GREENHOUSE = {"questions": [
    {"label": "First Name", "required": True, "fields": [{"name": "first_name", "type": "input_text"}]},
    {"label": "Resume/CV", "required": True, "fields": [{"name": "resume", "type": "input_file"}]},
    {"label": "LinkedIn Profile", "required": False, "fields": [{"name": "q1", "type": "input_text"}]},
    {"label": "Will you require immigration sponsorship?", "required": True,
     "fields": [{"name": "q2", "type": "multi_value_single_select",
                 "values": [{"label": "Yes", "value": 1}, {"label": "No", "value": 0}]}]},
]}


class QuestionsTests(unittest.TestCase):
    def test_greenhouse_links_of_every_shape_are_read(self):
        for url in ("https://job-boards.greenhouse.io/northwind/jobs/123",
                    "https://boards.greenhouse.io/northwind/jobs/123?gh_src=x",
                    "https://job-boards.greenhouse.io/embed/job_app?for=northwind&token=123"):
            self.assertEqual(("northwind", "123"), ahead.greenhouse_ids(url))
        self.assertIsNone(ahead.greenhouse_ids("https://northwind.example/careers/123"))
        self.assertEqual(("northwind", "project-manager"),
                         ahead.recruitee_ids("https://northwind.recruitee.com/o/project-manager/c/new"))

    def test_a_greenhouse_job_on_the_employers_own_site_is_named_by_its_board(self):
        url = "https://northwind.example/careers/?gh_jid=123"
        self.assertEqual(("northwind", "123"), ahead.greenhouse_ids(url, "greenhouse:northwind"))
        self.assertIsNone(ahead.greenhouse_ids(url, "lever:northwind"))
        asked = []
        ahead.questions(url, get=lambda u: asked.append(u) or GREENHOUSE, board="greenhouse:northwind")
        self.assertEqual(["https://boards-api.greenhouse.io/v1/boards/northwind/jobs/123?questions=true"],
                         asked)

    def test_only_questions_the_profile_does_not_fill_are_kept_with_their_choices(self):
        asked = ahead.questions("https://job-boards.greenhouse.io/northwind/jobs/123",
                                get=lambda url: GREENHOUSE)
        self.assertEqual(["LinkedIn Profile", "Will you require immigration sponsorship?"],
                         [q["label"] for q in asked])
        self.assertEqual({"type": "select", "options": ["Yes", "No"], "required": True},
                         {k: asked[1][k] for k in ("type", "options", "required")})


class AnswerAheadTests(unittest.TestCase):
    def test_answers_are_kept_with_the_application_and_not_asked_twice(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        (folder / "applications" / "APP-abcdef").mkdir(parents=True)
        seen = []

        def resolver(asked):
            seen.append([q["label"] for q in asked])
            return {"Will you require immigration sponsorship?": "Yes"}

        resolver.report = {"unknown": ["LinkedIn Profile"]}
        package = {"apply_url": "https://job-boards.greenhouse.io/northwind/jobs/123", "company": "Northwind"}
        with mock.patch.object(ahead.state, "folder", return_value=folder), \
                mock.patch.object(ahead.state, "db"), \
                mock.patch.object(ahead.tracking, "ready_package", return_value=package), \
                mock.patch.object(ahead, "resolve", side_effect=lambda url, company: url), \
                mock.patch.object(ahead.screening, "resolver_for", return_value=resolver):
            first = ahead.answer_ahead("APP-abcdef", host="codex", get=lambda url: GREENHOUSE)
            record = json.loads((folder / "applications/APP-abcdef/answers.json").read_text("utf-8"))
            self.assertEqual({"app": "APP-abcdef", "asked": 2, "answered": 1}, first)
            self.assertEqual("Yes", record["answers"]["Will you require immigration sponsorship?"])
            self.assertIn("ahead", record)
            ahead.answer_ahead("APP-abcdef", host="codex", get=lambda url: GREENHOUSE)
        self.assertEqual([["LinkedIn Profile", "Will you require immigration sponsorship?"],
                          ["LinkedIn Profile"]], seen)  # the answered one is not asked again


if __name__ == "__main__":
    unittest.main()
