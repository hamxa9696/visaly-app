import unittest
from unittest import mock

from ja.writer import tailor


def cv():
    return {
        "target": "Account Executive",
        "requirements": ["pipeline management", "prospecting", "negotiation", "CRM", "closing"],
        "blocks": [
            {"type": "name", "text": "Sam Lee"},
            {"type": "title_line", "text": "Business Development Executive"},
            {"type": "contact", "text": "sam@example.com"},
            {"type": "heading", "text": "Professional Profile"},
            {"type": "paragraph", "text": "Old profile."},
            {"type": "heading", "text": "Selected Achievements"},
            {"type": "bullet", "text": "Closed $2M in contracts."},
            {"type": "skills", "text": "Prospecting | Negotiation"},
            {"type": "heading", "text": "Work Experience"},
        ],
    }


BANK = {
    "facts": [{"text": "Closed $2M across 4 regions.", "skills": ["closing", "pipeline-management",
               "prospecting", "negotiation", "crm"], "source": "cv"}],
    "stories": [], "values": [], "motivation": [],
}
CONTEXT = {"role": "Account Executive", "experience": ["Closed $2M across 4 regions."],
           "map": {"rows": []}, "company": "Northwind Labs"}
PROFILE = {"evidence": {}}
JOB = {"title": "Account Executive", "company": "Northwind Labs"}
GOOD = ("Business development professional who closed $2M across 4 regions through prospecting, "
        "pipeline management, negotiation and closing, keeping every deal current in the CRM. "
        "Known for disciplined follow-up, clear proposals and steady relationships with buyers "
        "from first call to signature and handoff to delivery teams, with weekly forecasts.")


def measure(model):
    seen = " ".join(b["text"] for b in model["blocks"][:8]).casefold()
    matched = [k for k in model["requirements"] if k.casefold() in seen]
    title = "account executive" in seen
    return {"ok": title and len(matched) >= 5, "title": title, "numbers": ["2", "4"],
            "matched": matched, "missing": [k for k in model["requirements"] if k not in matched]}


class FirstLookTests(unittest.TestCase):
    def run_with(self, answers):
        with mock.patch.object(tailor.jd, "requirements", return_value=[]), \
             mock.patch.object(tailor.llm, "complete", side_effect=answers) as complete:
            result, report = tailor.compose_first_look(
                cv(), BANK, PROFILE, JOB, "", CONTEXT, provider="mlx", model="m",
                measure=measure, log=[],
            )
        return result, report, complete

    def test_rewrites_top_until_scan_passes(self):
        good = {"title_line": "Business Development Executive · Applying for Account Executive roles",
                "profile": GOOD, "skills": ["Prospecting", "Negotiation", "pipeline management",
                "CRM", "closing", "prospecting"], "skills_first": True}
        result, report, _ = self.run_with([good])
        self.assertTrue(report["ok"])
        types = [b["type"] for b in result["blocks"]]
        self.assertLess(types.index("skills"), types.index("bullet"))  # skills moved up

    def test_rejects_invented_figure_and_claimed_title(self):
        bad = {"title_line": "Account Executive", "profile": GOOD.replace("$2M", "$9M"),
               "skills": ["Prospecting"] * 6, "skills_first": False}
        good = {"title_line": "Business Development Executive · Seeking Account Executive roles",
                "profile": GOOD, "skills": ["Prospecting", "Negotiation", "pipeline management",
                "CRM", "closing", "prospecting"], "skills_first": True}
        result, report, complete = self.run_with([bad, good])
        self.assertTrue(report["ok"])
        retry_prompt = complete.call_args_list[1].args[3]
        self.assertIn("rejected", retry_prompt)
        self.assertNotIn("$9M", result["blocks"][4]["text"])

    def test_tenure_claim_must_fit_role_dates(self):
        profile = {"evidence": {"R1": {"type": "role", "title": "Delivery Manager",
                                       "company": "Lakeside", "start": "2023-10", "end": None}}}
        self.assertTrue(tailor.tenure_problems("6+ years as Delivery Manager at Lakeside.", profile))
        self.assertTrue(tailor.tenure_problems(
            "6+ years at Lakeside Inc. (2020–present) as Delivery Manager.", profile))
        self.assertFalse(tailor.tenure_problems("6+ years at Lakeside; Delivery Manager since 2023.",
                                                profile))

    def test_years_say_where_anywhere_in_the_sentence(self):
        # the writer's correct "2+ years as a Customer Service Advisor at Contoso Retail" was
        # turned away twice, so the application was never written
        profile = {"evidence": {
            "R1": {"type": "role", "title": "Operations Coordinator", "company": "Northwind Ltd",
                   "start": "2021-01", "end": None},
            "R2": {"type": "role", "title": "Customer Service Advisor", "company": "Contoso Retail",
                   "start": "2018-01", "end": "2020-06"}}}
        for fine in ("Previously 2+ years as a Customer Service Advisor at Contoso Retail.",
                     "Previously a Customer Service Advisor at Contoso Retail for 2+ years.",
                     "Operations Coordinator with 5+ years at Northwind Ltd, planning routes."):
            self.assertEqual([], tailor.years_where_problems(fine, profile), fine)
        self.assertIn("must say where", tailor.years_where_problems("With 6+ years in B2B sales.", profile)[0])
        self.assertIn("more years", tailor.years_where_problems("10+ years at Contoso Retail.", profile)[0])
        # the employer must be in the same sentence, not the one before
        self.assertTrue(tailor.years_where_problems("Worked at Contoso Retail. Then 2+ years in sales.", profile))

    def test_profile_voice_and_years_scope(self):
        bad = {"title_line": "Business Development Executive · Applying for Account Executive roles",
               "profile": "With 6+ years in B2B sales, the candidate " + GOOD,
               "skills": ["Prospecting", "Negotiation", "pipeline management", "CRM", "closing",
                          "prospecting"], "skills_first": True}
        good = {**bad, "profile": GOOD}
        _, report, complete = self.run_with([bad, good])
        retry = complete.call_args_list[1].args[3]
        self.assertIn("never 'the candidate'", retry)
        self.assertIn("must say where", retry)
        self.assertTrue(report["ok"])

    def test_missing_aim_is_repaired_not_claimed(self):
        answer = {"title_line": "Business Development Executive · Account Executive",
                  "profile": GOOD, "skills": ["Prospecting", "Negotiation", "pipeline management",
                  "CRM", "closing", "prospecting"], "skills_first": True}
        result, report, _ = self.run_with([answer])
        self.assertEqual(result["blocks"][1]["text"],
                         "Business Development Executive · Applying for Account Executive roles")

    def test_keeps_original_when_model_never_passes(self):
        bad = {"title_line": "Account Executive", "profile": "short", "skills": [], "skills_first": False}
        result, report, _ = self.run_with([bad, bad, bad])
        self.assertFalse(report["ok"])
        self.assertEqual(result["blocks"][1]["text"], "Business Development Executive")


if __name__ == "__main__":
    unittest.main()
