import tempfile
import unittest

from ja.writer import crystalbank, sentences

CONTEXT = {"company": "Northwind Labs", "role": "Program Manager", "details": ["Applied AI", "Platform Team"],
           "current": "Delivery Lead at Lakeside Systems Inc. since 2022"}
TASK = {"name": "proof", "aim": "customer-facing delivery for Applied AI", "story": "S-1",
        "facts": "I ran rollouts for twelve clients and kept every milestone on time."}


class PolishTests(unittest.TestCase):
    def test_openings_use_job_and_candidate(self):
        self.assertEqual(sentences.openings(TASK, CONTEXT, set()), ["At Lakeside Systems, "])
        why = sentences.openings({**TASK, "name": "why"}, CONTEXT, set())
        self.assertIn("Northwind Labs", why[0])

    def test_openings_skip_recently_used(self):
        used = {"at lakeside systems"}
        self.assertEqual(sentences.openings(TASK, CONTEXT, used), [])

    def test_score_prefers_specific_over_filler(self):
        specific = "I ran customer-facing delivery for twelve clients, the kind of Applied AI rollout Northwind Labs runs."
        filler = "I successfully delivered innovative solutions and ensured significant value for various clients."
        self.assertGreater(sentences.score(specific, TASK, CONTEXT, -0.5),
                           sentences.score(filler, TASK, CONTEXT, -0.5))

    def test_score_prefers_natural_when_equal(self):
        text = "I ran rollouts for twelve clients on time."
        self.assertGreater(sentences.score(text, TASK, CONTEXT, -0.2), sentences.score(text, TASK, CONTEXT, -1.5))

    def test_crystal_bank_keeps_model_sentences_only_and_skips_same_company(self):
        with tempfile.TemporaryDirectory() as folder:
            job = {"company": "Northwind Labs", "title": "Program Manager"}
            crystalbank.save(folder, job, [
                {"name": "proof", "story": "S-1", "text": "I kept twelve rollouts on time.", "source": "model"},
                {"name": "proof", "story": "S-2", "text": "fallback text", "source": "fallback"},
            ])
            entries = crystalbank.load(folder)
            self.assertEqual(len(entries), 1)
            self.assertIsNone(crystalbank.find(entries, "proof", "S-1", "Northwind Labs"))
            self.assertEqual(crystalbank.find(entries, "proof", "S-1", "Other Co"), "I kept twelve rollouts on time.")

    def test_copy_share(self):
        self.assertGreater(sentences._copied("I kept twelve rollouts on time for clients.", "I kept twelve rollouts on time."), 0.5)


if __name__ == "__main__":
    unittest.main()


class LetterWideTests(unittest.TestCase):
    def test_repeated_key_phrase(self):
        earlier = ["I agree scope, milestones and acceptance with each client early."]
        text = "Early on I would set scope, milestones and acceptance with Northwind Labs."
        self.assertTrue(sentences.letter_wide(text, {"name": "early", "facts": ""}, earlier))

    def test_pasted_notes(self):
        notes = "What I would do: pin down scope and acceptance before engineering starts"
        text = "I would pin down scope and acceptance before engineering starts."
        self.assertTrue(sentences.letter_wide(text, {"name": "early", "facts": notes}, []))

    def test_three_starts_in_a_row_scores_lower(self):
        earlier = ["I ran the rollouts.", "I kept owners clear."]
        self.assertTrue(sentences.same_start("I closed the deals.", earlier))
        self.assertFalse(sentences.same_start("Clients trusted the plan.", earlier))
        a = sentences.score("I closed twelve rollouts on time.", TASK, CONTEXT, -0.5, earlier)
        b = sentences.score("Twelve rollouts closed on time.", TASK, CONTEXT, -0.5, earlier)
        self.assertGreater(b, a)


class SteeringTests(unittest.TestCase):
    def test_keywords_leave_no_sentence_to_copy(self):
        k = sentences.keywords("keep one shared view of milestones, risks and owners")
        self.assertIn("·", k)
        self.assertNotIn("keep one shared view of", k)

    def test_distinctive_company_term(self):
        self.assertEqual(sentences.distinctive("Northwind Labs is a privacy-first analytics firm.", "Northwind Labs"), "privacy-first")
        self.assertEqual(sentences.distinctive("", "X"), "")

    def test_steering_inputs(self):
        task = {"facts": "Rolled out dashboards for twelve hospitals", "aim": "clinical analytics", "must": ["Northwind Labs"]}
        st = sentences.steering(task, CONTEXT, ["I agree scope, milestones and acceptance early."], set())
        self.assertIn("hospitals", st["boost"])
        self.assertIn("successfully", st["soften"])
        self.assertIn(["scope,", "milestones", "and", "acceptance"], st["block"])
        self.assertNotIn("successfully", sentences.steering(task, CONTEXT, [], {"successfully"})["soften"])

    def test_rhythm_default(self):
        self.assertEqual(sentences.rhythm(None), sentences.RHYTHM)


class GrammarTests(unittest.TestCase):
    def test_subjectless(self):
        self.assertTrue(sentences.grammar("Generated more than $1.5M through expansion."))
        self.assertTrue(sentences.grammar("To close that gap, completed two certificates."))
        self.assertFalse(sentences.grammar("To close that gap, I completed two certificates."))
        self.assertFalse(sentences.grammar("Clients trusted the plan."))

    def test_keyword_chunks_stay_phrases(self):
        k = sentences.keywords("keep one shared view of milestones, risks and owners")
        self.assertIn("shared view of milestones", k)
