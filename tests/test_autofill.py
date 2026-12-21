"""Set-up filled from the candidate's own documents and goals, the market-salary estimate, and the
critical review of the CVs and letters whose rules apply to every later one."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ja.web import autofill
from ja.writer import review

CV = """Alex Morgan
Northwind Ltd, Bristol, United Kingdom · +44 7700 900123 · alex.morgan@example.com · linkedin.com/in/alex-morgan
Project Manager with 7 years delivering software projects.
Languages: English (Native), French (Basic), German - Professional working proficiency
Full UK driving licence."""


class QuickReadTests(unittest.TestCase):
    def test_contact_languages_and_roles_from_the_cv(self):
        found = autofill.quick_details({"cv.pdf": CV})
        self.assertEqual(found["phone"], "+44 7700 900123")
        self.assertEqual(found["email"], "alex.morgan@example.com")
        self.assertEqual(found["linkedin"], "linkedin.com/in/alex-morgan")
        # each language takes the level written after it, not the strongest on the line
        self.assertEqual(found["languages"], {"en": "C2", "fr": "A2", "de": "B2"})
        self.assertIn("project_delivery", found["role_families"])
        self.assertTrue(found["driving_licence"])

    def test_ai_details_not_in_the_documents_are_dropped(self):
        kept = autofill.check_details({
            "city": "Bristol", "nationality": "Irish", "current_title": "Project Manager",
            "languages": {"en": "C2", "xx": "Z9"}, "years_experience": 7, "role_families": ["astronaut"],
            "quotes": {"city": "Bristol", "nationality": "Irish citizen"}}, {"cv": CV})
        self.assertEqual(kept["city"], "Bristol")
        self.assertNotIn("nationality", kept)  # never written in the CV
        self.assertEqual(kept["languages"], {"en": "C2"})
        self.assertEqual(kept["years_experience"], 7)
        self.assertNotIn("role_families", kept)


class SalaryTests(unittest.TestCase):
    def test_floor_per_currency_with_usd_and_never_above_typical(self):
        value = autofill.check_salary({
            "estimates": [{"country": "GB", "currency": "GBP", "low": 40000, "typical": 50000, "high": 65000},
                          {"country": "ZZ", "currency": "EUR", "low": 1, "typical": 2, "high": 3}],
            "floor": {"GBP": 90000, "USD": 61000}, "sources": ["Glassdoor"], "note": "Mid-level"}, {"GB"})
        self.assertEqual([e["country"] for e in value["estimates"]], ["GB"])
        self.assertEqual(value["floor"], {"GBP": 50000, "USD": 61000})

    def test_needs_usd_and_ordered_numbers(self):
        good = {"country": "GB", "currency": "GBP", "low": 4, "typical": 5, "high": 6}
        with self.assertRaises(ValueError):
            autofill.check_salary({"estimates": [good], "floor": {"GBP": 4}}, {"GB"})
        with self.assertRaises(ValueError):
            autofill.check_salary({"estimates": [{**good, "low": 9}], "floor": {"USD": 4}}, {"GB"})


class StandingAnswersTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        (self.folder / "answers.json").write_text(json.dumps({"notice_period": "3 months"}), "utf-8")
        goals = {"target_countries": ["GB"], "needs_sponsorship": {"default": True},
                 "notice_period": "1 month", "salary_floor": {"GBP": 45000}, "city": "Bristol"}
        self.goals = mock.patch("ja.web.firstrun._answers", return_value=goals)
        self.goals.start()

    def tearDown(self):
        self.goals.stop()
        self.tmp.cleanup()

    def test_fills_only_empty_answers_and_not_again_after_emptied(self):
        filled = autofill.apply_standing(self.folder)
        saved = json.loads((self.folder / "answers.json").read_text("utf-8"))
        self.assertEqual(saved["notice_period"], "3 months")  # their own answer is kept
        self.assertEqual(saved["salary_floor"]["GBP"], 45000)
        self.assertTrue(saved["needs_sponsorship"]["GB"])
        self.assertIn("salary_floor.GBP", filled)
        self.assertIn("salary_floor.GBP", autofill.filled_keys(self.folder))
        autofill.confirmed(self.folder, ["salary_floor.GBP"])
        self.assertNotIn("salary_floor.GBP", autofill.filled_keys(self.folder))
        saved["salary_floor"].pop("GBP")  # the candidate emptied it: it stays empty
        (self.folder / "answers.json").write_text(json.dumps(saved), "utf-8")
        self.assertNotIn("salary_floor.GBP", autofill.apply_standing(self.folder))


    def test_the_country_the_cv_names_fills_the_country_lived_in(self):
        with mock.patch.object(autofill, "details", return_value={"found": {"country": "United Kingdom"}}):
            self.assertIn("country", autofill.apply_standing(self.folder))
        saved = json.loads((self.folder / "answers.json").read_text("utf-8"))
        self.assertEqual("United Kingdom", saved["country"])


class CommonAnswerTests(unittest.TestCase):
    def test_only_listed_questions_short_answers_with_evidence(self):
        questions = ["Do you have a driving licence?", "How many years of sales experience do you have?"]
        kept = autofill.check_common({"answers": [
            {"question": "do you have a driving licence?", "answer": "Yes", "evidence": "Full UK driving licence"},
            {"question": "How many years of sales experience do you have?", "answer": "Many", "evidence": "x"},
            {"question": "Are you a robot?", "answer": "No", "evidence": "x"},
            {"question": questions[1], "answer": "7", "evidence": ""}]}, questions)
        self.assertEqual(kept, [{"question": questions[0], "answer": "Yes", "evidence": "Full UK driving licence"}])
        self.assertTrue(autofill.common_questions())


class ReviewTests(unittest.TestCase):
    DOCS = "I am passionate about delivering results. Led the delivery of 12 software projects on time."

    def result(self, **extra):
        return {"score": {"cv": 7, "letter": 6}, "verdict": "Solid but generic.", "strengths": ["Figures"],
                "problems": [{"where": "letter", "issue": "Generic opening", "example": "I am passionate about",
                              "fix": "Open with the employer's problem"},
                             {"where": "cv", "issue": "Made up", "example": "invented words", "fix": "x"}],
                "rules": ["Open each letter with the employer's problem.", "Lead bullets with a figure.",
                          "Name the product in the first paragraph."],
                "avoid_phrases": ["passionate about delivering results", "12 software projects on time",
                                  "words never written anywhere"], **extra}

    def test_check_keeps_real_examples_and_phrases_that_are_not_facts(self):
        out = review.check(self.result(), self.DOCS, "Led the delivery of 12 software projects on time.")
        self.assertEqual(out["problems"][0]["example"], "I am passionate about")
        self.assertEqual(out["problems"][1]["example"], "")  # not in the documents
        self.assertEqual(out["avoid_phrases"], ["passionate about delivering results"])
        self.assertEqual(len(out["rules"]), 3)

    def test_check_rejects_bad_scores_and_too_few_rules(self):
        with self.assertRaises(ValueError):
            review.check(self.result(score={"cv": 11, "letter": 5}), self.DOCS, "")
        with self.assertRaises(ValueError):
            review.check(self.result(rules=["One rule."]), self.DOCS, "")

    def test_rules_reach_the_writer_and_can_be_switched_off(self):
        from ja.writer import feedback

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "writer").mkdir()
            (folder / "writer" / review.FILE).write_text(json.dumps(
                {"rules": ["Lead bullets with a figure.", "Name the product."], "off": ["Name the product."],
                 "reviews": [{"at": "2026-01-01T00:00:00", "sent_total": 3}]}), "utf-8")
            with mock.patch.object(feedback, "load", return_value=[]):
                text = feedback.guidance(folder)
            self.assertIn("Lead bullets with a figure.", text)
            self.assertNotIn("Name the product.", text)
            self.assertFalse(review.due(folder, 6))  # only three more sent
            self.assertTrue(review.due(folder, 8))


if __name__ == "__main__":
    unittest.main()
