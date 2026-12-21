import unittest

from ja.market import resolve_market, skill_root
from ja.models import evidence_score
from ja.roles import enforce_letter, phrases, resolve_family, role_catalog, sales_language_gate


class RolePlaybookTests(unittest.TestCase):
    def test_supplied_playbook_titles_and_metadata(self):
        for title, expected in (
            ("Implementation Manager", "project_delivery"),
            ("Senior Technical Project Manager", "project_delivery"),
            ("Projektleiter", "project_delivery"),
            ("Account Executive", "business_development_sales"),
            ("Commercial Coordinator", "business_development_sales"),
            ("Accountmanager", "business_development_sales"),
            ("Représentant des ventes", "business_development_sales"),
            ("Operations Analyst", None),
            ("Manager", None),
        ):
            with self.subTest(title=title):
                self.assertEqual(expected, resolve_family(title)[0])
        for family in role_catalog(skill_root())["families"].values():
            angles = phrases(family["letter_angle"])
            self.assertEqual(len(family["letter_angle"]), len(angles))
            self.assertTrue(all("[S" not in angle and "[J" not in angle for angle in angles))
        first = phrases(role_catalog(skill_root())["families"]["project_delivery"]["letter_angle"])[
            0
        ]
        self.assertIn("one delivery story", first)

    def test_sales_language_gate_requires_local_level_or_english_only(self):
        vacancy = {"country": "NL", "city": "Utrecht", "language": "en"}
        market = resolve_market(vacancy)
        family, _ = resolve_family("Business Development Executive")
        with self.assertRaisesRegex(ValueError, "LANGUAGE_REQUIREMENT_SALES"):
            sales_language_gate({**vacancy, "accepts_english": True}, market, {"nl": "B1"}, family)
        sales_language_gate(vacancy, market, {"nl": "B2"}, family)
        sales_language_gate({**vacancy, "english_only": True}, market, {}, family)

    def test_priority_is_weighted_only_when_the_posting_and_evidence_match(self):
        item = {"skills": ["onboarding", "CRM"]}
        self.assertEqual(
            1.5, evidence_score(item, ["client onboarding"], {}, ["onboarding", "CRM"])
        )
        self.assertEqual(0, evidence_score(item, ["vendor contracts"], {}, ["onboarding", "CRM"]))

    def test_letter_needs_commercial_evidence_and_rejects_weak_verbs(self):
        sales = {
            "role_family": "business_development_sales",
            "commercial_evidence_ids": ["EV-SALES"],
        }
        with self.assertRaisesRegex(ValueError, "commercial contribution"):
            enforce_letter(
                sales, [{"text": "Managed a delivery schedule.", "evidence_ids": ["EV-OTHER"]}]
            )
        enforce_letter(
            sales,
            [{"text": "Maintained a pipeline of active accounts.", "evidence_ids": ["EV-SALES"]}],
        )
        with self.assertRaisesRegex(ValueError, "weak verb"):
            enforce_letter(
                sales,
                [
                    {
                        "text": "I was involved in maintaining the pipeline.",
                        "evidence_ids": ["EV-SALES"],
                    }
                ],
            )
