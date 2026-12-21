import tempfile
import unittest
from pathlib import Path

from ja.web import vault
from ja.writer import feedback


class FeedbackGuidance(unittest.TestCase):
    def test_notes_become_plain_lines_and_repeat_once(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(feedback.guidance(root), "")
            for _ in range(2):
                feedback.save(root, {"app_id": "A", "part": "letter", "verdict": "bad",
                                     "company": "Acme", "note": "Too formal; lead with the $2M."})
            feedback.save(root, {"app_id": "A", "part": "answers", "question": "Q", "note": ""})
            text = feedback.guidance(root)
            self.assertIn("FEEDBACK", text)
            self.assertEqual(text.count("Too formal"), 1)
            self.assertIn("disliked", text)
            self.assertEqual(set(feedback.latest(root, "A")), {"letter", "answers:Q"})

    def test_guidance_is_capped(self):
        with tempfile.TemporaryDirectory() as root:
            for n in range(40):
                feedback.save(root, {"app_id": "A", "part": "cv", "verdict": "bad",
                                     "note": f"note {n} " + "x" * 200})
            self.assertLessEqual(len(feedback.guidance(root)), feedback.LIMIT + 300)


class DocumentKinds(unittest.TestCase):
    def test_kinds_from_name_then_text(self):
        self.assertEqual(vault._kind("Morgan_Telnyx_BDR_CV.pdf", ""), "cv")
        self.assertEqual(vault._kind("Coursera 26SDJ.pdf", ""), "certificate")
        self.assertEqual(vault._kind("scan.pdf", "This certifies that Alex"), "certificate")
        self.assertEqual(vault._kind("note.pdf", "Dear Hiring Manager, ..."), "letter")
        self.assertEqual(vault._kind("candidate-interview-notes", ""), "notes")
        self.assertEqual(vault._kind("misc.pdf", "hello"), "other")

    def test_a_cv_named_after_its_owner_and_degrees_are_known(self):
        # "Jane Doe.pdf" was 'other': its details were never read into set-up
        cv = ("Jane Doe\nLondon\n\nSummary\nDelivery lead with a Master of Science.\n\nExperience\n"
              + "Delivery Lead, Northwind Ltd, 2020 to now. Led releases for eight teams.\n" * 20
              + "\nEducation\nMSc Management, 2019\n\nSkills\nPlanning, budgets\n")
        self.assertEqual("cv", vault._kind("Jane Doe.pdf", cv))
        self.assertEqual("degree", vault._kind("BSc Business.pdf", ""))
        self.assertEqual("degree", vault._kind("scan2.pdf", "This is to certify that the degree of Bachelor of Arts has been conferred"))
        self.assertEqual("certificate", vault._kind("Udemy course.pdf", ""))


if __name__ == "__main__":
    unittest.main()
