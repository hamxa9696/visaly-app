import tempfile
import unittest
from pathlib import Path

from ja.writer import kb

PROFILE = {
    "evidence": {
        "EV-ACH-001": {
            "type": "achievement",
            "description": "Closed $2M in B2B sales through negotiation.",
            "bullet": "Closed $2M in B2B sales",
            "skills": ["Pipeline management"],
            "source": "cv.pdf",
        },
        "EV-LANG-001": {
            "type": "language",
            "description": "English, used in onboarding answers",
            "source": "cv.pdf",
        },
    }
}
GOOD = {
    "extra_facts": [
        {
            "id": "EX-001",
            "type": "award",
            "text": "Won a pitch contest.",
            "source": "cv.pdf",
            "source_span": "pitch",
        }
    ],
    "stories": [
        {
            "id": "S-1",
            "evidence": ["EV-ACH-001"],
            "skills": ["closing"],
            "families": ["bd"],
            "situation": "Buyers were in North America.",
            "action": "ran each deal",
            "result": "closed $2M in sales",
            "inferred": ["situation"],
        }
    ],
    "values": [
        {
            "id": "V-1",
            "families": ["bd"],
            "skills": ["closing"],
            "evidence": ["EV-ACH-001"],
            "text": "careful deal work",
        }
    ],
    "motivation": [{"id": "M-1", "when": [], "text": "I like selling.", "origin": "inferred"}],
    "inferences": [
        {
            "id": "I-1",
            "claim": "Builds things",
            "evidence": ["EX-001"],
            "confidence": "high",
            "shown_as": "won a pitch contest",
        }
    ],
    "gaps": ["Proudest project?"],
}


class KnowledgeBaseTests(unittest.TestCase):
    def test_facts_are_tagged_with_canonical_skills_but_languages_are_not(self):
        facts = {f["id"]: f for f in kb.facts_from_profile(PROFILE)}
        self.assertIn("pipeline-management", facts["EV-ACH-001"]["skills"])
        self.assertEqual(facts["EV-LANG-001"]["skills"], [])

    def test_good_build_passes_and_is_unconfirmed(self):
        kb.check(GOOD, PROFILE, {"cv.pdf"})
        base = kb.assemble(GOOD, PROFILE, {}, "Manager")
        self.assertFalse(any(s["confirmed"] for s in base["stories"]))
        self.assertTrue(any(f.get("extra") for f in base["facts"]))
        self.assertIn("missing", kb.completeness(base)["bd"])

    def test_invented_figures_unknown_ids_and_bad_sources_are_rejected(self):
        bad = {
            **GOOD,
            "extra_facts": [{**GOOD["extra_facts"][0], "source": "other.pdf"}],
            "stories": [{**GOOD["stories"][0], "result": "closed $9M in sales"}],
            "values": [{**GOOD["values"][0], "evidence": ["EV-NOPE"]}],
        }
        with self.assertRaises(ValueError) as caught:
            kb.check(bad, PROFILE, {"cv.pdf"})
        message = str(caught.exception)
        for expected in ("source must be", "figures not in its evidence", "unknown"):
            self.assertIn(expected, message)

    def test_confirmation_is_required_kept_on_identical_rebuild_and_lost_on_change(self):
        base = kb.assemble(GOOD, PROFILE, {}, "Manager")
        with self.assertRaises(ValueError):
            kb.confirmed_only(base)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "kb.yaml"
            kb.save(path, base)
            kb.confirm(path)
            same = kb.keep_confirmation(kb.assemble(GOOD, PROFILE, {}, "Manager"), path)
            self.assertEqual(len(kb.confirmed_only(same)["stories"]), 1)
            changed_result = {**GOOD, "values": [{**GOOD["values"][0], "text": "something else"}]}
            changed = kb.keep_confirmation(
                kb.assemble(changed_result, PROFILE, {}, "Manager"), path
            )
            self.assertFalse(changed.get("confirmed"))


if __name__ == "__main__":
    unittest.main()
