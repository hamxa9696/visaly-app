import unittest

from ja.writer import bridges, style, tailor
from ja.writer.style_review import check as review_check

FACTS = "Delivery Lead at Northwind Labs since 2021"
PAST = {
    "company": "Acme",
    "stories": ["S-1"],
    "paragraphs": [
        "Delivery is about trust between the customer and the engineers who build the product.",
        "I keep one shared plan for every customer so that nobody is surprised at the deadline.",
    ],
}


class StyleChecksTest(unittest.TestCase):
    def problems(self, paragraphs, **kw):
        args = {"history": [PAST], "facts": FACTS, "bridges": (), "details": (), "outline": ()}
        args.update(kw)
        return style.problems(paragraphs, **args)

    def test_reused_wording_from_an_earlier_letter_is_flagged(self):
        letter = ["Here, I keep one shared plan for every customer so nobody is lost."]
        self.assertTrue(any("earlier letter" in p for p in self.problems(letter)))

    def test_own_fact_wording_is_not_reuse(self):
        past = {**PAST, "paragraphs": [f"I am {FACTS} and I like it."]}
        letter = [f"Since then I have been {FACTS}, which suits me."]
        self.assertFalse(any("earlier letter" in p for p in self.problems(letter, history=[past])))

    def test_three_sentences_starting_with_i_are_flagged(self):
        letter = ["I plan the work. I track the risks closely. I send updates every single week."]
        self.assertTrue(any("same word" in p for p in self.problems(letter, history=[])))

    def test_pasted_bridge_is_flagged(self):
        bridge = "raise slipping issues early while there is still time to act on them"
        letter = ["I would raise slipping issues early while there is still time to act on them."]
        self.assertTrue(
            any("outline" in p for p in self.problems(letter, history=[], bridges=[bridge]))
        )

    def test_letter_must_use_ad_details(self):
        letter = ["A generic opening that could go anywhere.", "More generic text here."]
        found = self.problems(letter, history=[], details=["Applied ML", "Strategic Customers"])
        self.assertTrue(any("details from this ad" in p for p in found))

    def test_habit_phrases_need_enough_history(self):
        letters = [{"paragraphs": ["that is the work i want to keep doing"]}] * 4
        self.assertIn("work i want to", style.habit_phrases(letters))
        self.assertEqual(style.habit_phrases(letters[:2]), set())

    def test_stories_rotate_per_company(self):
        self.assertEqual(style.stories_used_at([PAST], "Acme"), {"S-1"})
        self.assertEqual(style.stories_used_at([PAST], "Other"), set())


class AdDetailsTest(unittest.TestCase):
    def test_teams_kept_places_and_boilerplate_dropped(self):
        ad = (
            "You will work with the Applied ML team and Forward Deployed Engineering daily. "
            "Partner with Applied ML on launches in New York City. "
            "Please use the Accommodations Request Form if needed."
        )
        found = tailor.ad_details(ad, "Cohere", title="Technical Program Manager")
        self.assertIn("Applied ML", found)
        self.assertIn("Forward Deployed Engineering", found)
        self.assertFalse(any("York" in d or "Form" in d for d in found))


class BridgesTest(unittest.TestCase):
    KB = None

    def setUp(self):
        self.KB = {
            "stories": [
                {
                    "id": "S-1",
                    "families": ["project"],
                    "situation": "A client was unhappy.",
                    "action": "met them weekly",
                    "result": "kept the account",
                }
            ]
        }

    def test_valid_bridge_passes(self):
        result = {
            "bridges": [
                {
                    "story": "S-1",
                    "proves": "keep an unhappy client by meeting them every week",
                    "means": {
                        "project": "meet an unhappy customer every week until the plan is back on track"
                    },
                }
            ]
        }
        self.assertIn("S-1", bridges.check(result, self.KB))

    def test_invented_figures_and_names_are_rejected(self):
        result = {
            "bridges": [
                {
                    "story": "S-1",
                    "proves": "keep 3 unhappy clients at Google by meeting them every week",
                    "means": {
                        "project": "meet an unhappy customer every week until the plan is back on track"
                    },
                }
            ]
        }
        with self.assertRaises(ValueError):
            bridges.check(result, self.KB)


class StyleReviewTest(unittest.TestCase):
    def test_only_real_non_fact_phrases_are_banned(self):
        letters = [{"paragraphs": ["that is the problem I want to solve at Northwind Labs"]}]
        result = {
            "templated": True,
            "phrases": [
                "the problem I want to solve",
                "a phrase that never appeared",
                "at Northwind Labs",
            ],
        }
        kept = review_check(result, letters, "Manager at Northwind Labs")["phrases"]
        self.assertEqual(kept, ["the problem i want to solve"])


class TruthAdditionsTest(unittest.TestCase):
    SRC = "closed deals of US$5K to US$100K and more than $2M"
    AD = "Work with the EU AI Act in mind."

    def test_long_form_figures_match_short_forms(self):
        text = "Deals ran from 5,000 to 100,000 dollars, over $2 million in total."
        self.assertEqual(tailor.truth_problems(text, self.SRC, self.AD, "Cohere"), [])

    def test_ad_name_claimed_as_own_experience_is_rejected(self):
        text = "Managing the EU AI Act considerations is central to my work."
        found = tailor.truth_problems(text, self.SRC, self.AD, "Cohere", ["EU AI Act"])
        self.assertTrue(any("as if it were the candidate's" in p for p in found))

    def test_ad_name_used_as_the_employers_is_fine(self):
        text = "I would follow your EU AI Act guidance closely."
        self.assertEqual(
            tailor.truth_problems(text, self.SRC, self.AD, "Cohere", ["EU AI Act"]), []
        )

    def test_gap_text_drops_the_ads_numbers(self):
        line = "You have at least 5 years of experience as a Technical Program Manager"
        self.assertNotRegex(tailor.gap_text(line), r"\d")
