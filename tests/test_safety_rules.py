import os
import tempfile
import unittest
from unittest.mock import patch

from ja import db
from ja.models import CLOSING, held_title, spread


class SafetyRuleTests(unittest.TestCase):
    def test_second_writer_is_refused(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {"JA_DATA_HOME": home}):
            with db.exclusive(), self.assertRaises(db.Busy), db.exclusive():
                pass
            with db.exclusive():  # released after the first holder finishes
                pass

    def test_headline_uses_a_held_title(self):
        evidence = {
            "R1": {
                "type": "role",
                "title": "Business Development Executive",
                "start": "2020-06",
                "end": "2024-05",
            },
            "R2": {
                "type": "role",
                "title": "Client Solutions & Delivery Manager",
                "start": "2023-10",
                "end": None,
            },
        }
        self.assertEqual(
            held_title(
                evidence, "Business Development Representative", "Business Development Manager"
            ),
            "Business Development Executive",
        )
        self.assertEqual(
            held_title(evidence, "Growth Lead", "Growth Lead"),
            "Client Solutions & Delivery Manager",
        )

    def test_first_look_leaves_each_role_a_bullet(self):
        items = [{"id": f"A{i}", "parent_id": "R1"} for i in range(4)] + [
            {"id": "B0", "parent_id": "R2"},
            {"id": "B1", "parent_id": "R2"},
        ]
        variants = {item["id"]: "text" for item in items}
        chosen = spread(items, items, variants, 3)
        self.assertEqual(len(chosen), 3)
        self.assertLessEqual(sum(item["parent_id"] == "R1" for item in chosen), 2)

    def test_closing_phrases_are_detected(self):
        self.assertTrue(CLOSING.search("I would welcome the opportunity to discuss the role."))
        self.assertFalse(CLOSING.search("I closed more than $2M in contracts."))


if __name__ == "__main__":
    unittest.main()
