import tempfile
import sys
import unittest

from ja.writer import lessons
from ja.writer.cloud import opening_problem
from ja.writer.plan import minor_gaps, rank_stories, used_stories

ANGLE = {"words": ["sales", "pipeline", "closing"]}
STORIES = [
    {"id": "S-A", "families": ["bd"], "situation": "Buyers in North America bought cloud work.",
     "action": "ran each deal through pricing and negotiation",
     "result": "closed more than $2M in contract value"},
    {"id": "S-B", "families": ["bd"], "situation": "A frustrated client was ready to quit.",
     "action": "brought everyone onto a call", "result": "restored trust and delivered"},
]


class PlanTest(unittest.TestCase):
    def test_the_writers_guidance_assumes_nothing_about_one_candidate(self):
        # the angles and the social-good line named one person's own certificate, AI building
        # and education startup, so every candidate's letters were steered toward them
        from pathlib import Path  # noqa: PLC0415

        from ja.writer import plan  # noqa: PLC0415

        told = " ".join(a["lead"] for a in plan.angles().values())
        told += Path(plan.__file__).read_text("utf-8")
        for theirs in ("fellowship)", "the startup", "AI building", "the project management certificate",
                       "the education and programme background"):
            self.assertNotIn(theirs, told)

    def test_opening_that_restates_the_employer(self):
        self.assertTrue(opening_problem(["Databricks wants its team to grow. More."], "Databricks"))
        self.assertTrue(opening_problem(["At Cohere, AI is built."], "Cohere Inc."))
        self.assertFalse(opening_problem(["One question has followed me for years."], "Cohere"))

    def test_minor_gap_first(self):
        job = {"title": "Technical Program Manager, AI Delivery"}
        gaps = ["technical program manager experience", "public sector procurement"]
        self.assertEqual(minor_gaps(gaps, job, {"words": ["delivery"]})[0],
                         "public sector procurement")

    def test_stories_sent_to_company_are_left_out(self):
        history = [{"company": "Acme", "stories": ["S-A"], "paragraphs": []}]
        chosen, left = rank_stories({"stories": STORIES}, {"company": "Acme"}, "sales", ANGLE,
                                    "bd", history)
        self.assertEqual([s["id"] for s in chosen], ["S-B"])
        self.assertEqual([s["id"] for s in left], ["S-A"])

    def test_detects_told_story(self):
        letter = ["I ran each deal through pricing and negotiation for cloud buyers in North "
                  "America and closed more than $2M in contract value."]
        self.assertEqual(used_stories(letter, STORIES), ["S-A"])

    def test_lessons_saved_and_annotated(self):
        with tempfile.TemporaryDirectory() as root:
            lessons.save(root, {"job_id": "J-1", "output": {"letter": ["x"]}})
            lessons.annotate(root, "J-1", rating=4, edit="better")
            row = lessons.load(root)[0]
            self.assertEqual((row["rating"], row["edit"]), (4, "better"))
            if sys.platform != "win32":  # Windows has no owner-only file modes
                self.assertEqual(oct(lessons.path(root).stat().st_mode)[-3:], "600")


if __name__ == "__main__":
    unittest.main()
