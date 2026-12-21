"""Visaly's record of application forms: questions, their types, sites and what failed."""

import tempfile
import unittest
from pathlib import Path

from ja import knowledge, screening
from ja.db import transaction


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        with transaction(self.folder, create=True):
            pass

    def test_questions_are_kept_with_their_type_choices_and_sites(self):
        url = "https://job-boards.greenhouse.io/embed/job_app?for=acme"
        knowledge.record(self.folder, "APP-1", url, [
            {"label": "Do you need sponsorship?*", "type": "listbox", "options": ["Yes", "No"], "required": True},
            {"label": "Which applies to you?", "type": "ticks", "options": ["None of the above"], "left": True},
        ])
        knowledge.record(self.folder, "APP-2", "https://jobs.workable.com/x", [
            {"label": "Do you need sponsorship?", "type": "radio", "options": ["Yes", "No"]}])
        screening.remember(self.folder, "Do you need sponsorship?", "Yes", "listbox", ["Yes", "No"])
        data = knowledge.view(self.folder)
        found = {q["key"]: q for q in data["questions"]}
        sponsor = found[screening.input_key("Do you need sponsorship?")]
        self.assertEqual((2, "Yes"), (sponsor["seen"], sponsor["answer"]))
        self.assertIn("greenhouse.io", sponsor["sites"])
        self.assertEqual(["Which applies to you?"], [q["asked"] for q in data["need_answer"]])
        self.assertEqual("tick boxes", found[screening.input_key("Which applies to you?")]["kind"])
        self.assertEqual({"greenhouse", "workable"}, {s["portal"] for s in data["sites"]})

    def test_what_failed_is_kept_and_the_report_is_written(self):
        knowledge.issue(self.folder, "workday", "A new problem", "its cause", "", status="open")
        data = knowledge.view(self.folder)
        self.assertIn("A new problem", [i["problem"] for i in data["issues"]])
        self.assertGreaterEqual(len(data["issues"]), len(knowledge.SEED))
        text = knowledge.write_report(self.folder).read_text("utf-8")
        for heading in ("Questions that still need your answer", "Types of questions",
                        "Forms and types of forms", "What failed and how it was solved"):
            self.assertIn(heading, text)


if __name__ == "__main__":
    unittest.main()
