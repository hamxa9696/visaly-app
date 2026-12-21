import unittest

from ja.writer import compose, jd

AD = (
    "Northwind is a software company that builds billing tools.\n"
    "You will run outbound campaigns, qualify leads using BANT and keep a clean pipeline in Salesforce.\n"
    "You will work with existing customers on account management."
)
BANK = {
    "current_title": "Account Manager",
    "stories": [
        {
            "id": "S-1",
            "evidence": [],
            "families": ["bd"],
            "skills": ["qualification", "outbound", "pipeline-management"],
            "situation": "Our buyers were mid-sized retailers.",
            "action": "ran outbound campaigns and qualified every lead",
            "result": "booked 120 qualified meetings in a year",
        },
        {
            "id": "S-2",
            "evidence": [],
            "families": ["bd"],
            "skills": ["account-management", "upselling"],
            "situation": "Existing clients needed more support.",
            "action": "reviewed accounts every quarter",
            "result": "grew renewals across the book",
        },
    ],
    "values": [
        {
            "id": "V-1",
            "families": ["bd"],
            "skills": ["qualification"],
            "text": "structured qualification",
        }
    ],
    "motivation": [{"id": "M-1", "when": [], "text": "The role builds on my sales work"}],
}


class WriterTests(unittest.TestCase):
    def setUp(self):
        self.plan = compose.plan(BANK, "Sales Development Representative", "Northwind", AD)

    def test_requirements_skip_the_company_intro(self):
        phrases = [p for _, p in jd.requirements(AD, "Northwind", needs_only=True)]
        self.assertIn("outbound", [p.lower() for p in phrases])
        self.assertNotIn("salesforce", [p.lower() for p in phrases])  # tools are not "needs"

    def test_plan_picks_the_quantified_story_first(self):
        self.assertEqual(self.plan["main"]["id"], "S-1")
        self.assertEqual(self.plan["second"]["id"], "S-2")

    def test_check_rejects_invented_figures_and_closings(self):
        slot = next(s for s in compose.template()["slots"] if s["id"] == "evidence")
        text = (
            "Our buyers were mid-sized retailers. I ran outbound campaigns and qualified every lead, "
            "and booked 500 qualified meetings in a year. I would welcome a conversation about this."
        )
        _, problems = compose.check(slot, text, self.plan, [])
        joined = " ".join(problems)
        self.assertIn("figures not in the facts", joined)
        self.assertIn("closes the letter", joined)

    def test_fallback_is_always_checkable_and_true(self):
        for slot in compose.template()["slots"]:
            text = compose.fallback(slot["id"], self.plan)
            extra = set(compose.NUMBER.findall(text)) - set(
                compose.NUMBER.findall(compose.allowed_text(slot["id"], self.plan))
            )
            self.assertFalse(extra, slot["id"])

    def test_without_a_model_every_slot_falls_back(self):
        original = compose.llm.complete
        compose.llm.complete = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline"))
        try:
            letter = compose.write_letter(
                BANK,
                "Sales Development Representative",
                "Northwind",
                AD,
                provider="none",
                model="none",
                drafts=1,
            )
        finally:
            compose.llm.complete = original
        self.assertEqual({p["origin"] for p in letter["paragraphs"]}, {"fallback", "code"})

    def test_checks_catch_invented_amounts_placeholders_copying_and_naming_the_employer(self):
        slot = next(s for s in compose.template()["slots"] if s["id"] == "evidence")
        text = (
            "At Northwind, our buyers were mid-sized retailers [area]. Over seven years I ran outbound "
            "campaigns and qualified every lead, and booked 120 qualified meetings in a year."
        )
        _, problems = compose.check(slot, text, self.plan, [])
        joined = " ".join(problems)
        for expected in ("amounts not in the facts", "placeholder", "do not name Northwind"):
            self.assertIn(expected, joined)


if __name__ == "__main__":
    unittest.main()


class VoiceExampleTest(unittest.TestCase):
    def test_copy_check_ignores_the_candidates_own_fact_phrases(self):
        from ja.writer import tailor

        example = "I closed more than two million in contracts and then I rebuilt the whole plan for every client"
        facts = "closed more than two million in contracts and then"
        own = "I closed more than two million in contracts and then I hired a team"
        copied = "Then I rebuilt the whole plan for every client in the region"
        self.assertFalse(tailor.copies(own, example, n=8, allow=facts))
        self.assertTrue(tailor.copies(copied, example, n=8, allow=facts))
