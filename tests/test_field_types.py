"""The platform database (form-types.yaml) and the field-type database (field-types.yaml) agree
with each other and with the code that uses them."""

import re
import unittest
from pathlib import Path

import yaml

from ja import formtypes
from ja.market import skill_root

FILL = Path(__file__).resolve().parents[1] / "src" / "ja" / "web" / "fill.js"


def field_types():
    return yaml.safe_load((skill_root() / "standards/field-types.yaml").read_text("utf-8"))["types"]


class DatabaseTests(unittest.TestCase):
    def test_every_field_type_a_platform_uses_is_in_the_field_type_database(self):
        known = {t["id"] for t in field_types()}
        for platform in formtypes.catalogue():
            for kind in platform.get("fields") or []:
                self.assertIn(kind, known, f"{platform['id']} uses unknown field type {kind}")

    def test_every_field_type_names_helper_functions_that_exist(self):
        code = FILL.read_text("utf-8")
        for kind in field_types():
            for name in kind["uses"]:
                self.assertRegex(code, rf"var {re.escape(name)} = ", f"{kind['id']}: {name} is not in fill.js")
            for part in ("recognise", "fill", "check", "leave"):
                self.assertTrue(str(kind.get(part) or "").strip(), f"{kind['id']} has no {part}")

    def test_every_platform_says_how_its_form_is_reached(self):
        gates = {"none", "account", "email_first", "code", "robot_check", "consent"}
        for platform in formtypes.catalogue():
            self.assertIn(platform.get("gate"), gates, platform["id"])
            self.assertIsInstance(platform.get("start"), list, platform["id"])
            rule = platform.get("form_path")
            if rule:
                re.compile(rule[0])

    def test_direct_form_pages_follow_the_platform_rules(self):
        cases = {
            "https://jobs.lever.co/northwind/0b6ca4c4-1b52-4a8b-9b8d-1f2e3a4b5c6d":
                "https://jobs.lever.co/northwind/0b6ca4c4-1b52-4a8b-9b8d-1f2e3a4b5c6d/apply",
            "https://apply.workable.com/northwind/j/D19535F5E9/":
                "https://apply.workable.com/northwind/j/D19535F5E9/apply/",
            "https://jobs.ashbyhq.com/northwind/0b6ca4c4-1b52-4a8b-9b8d-1f2e3a4b5c6d":
                "https://jobs.ashbyhq.com/northwind/0b6ca4c4-1b52-4a8b-9b8d-1f2e3a4b5c6d/application",
        }
        for job, form in cases.items():
            self.assertEqual(form, formtypes.form_page(job))
        # already the form, an unknown site, and a page the rule does not describe: unchanged
        self.assertIsNone(formtypes.form_page(cases[next(iter(cases))]))
        self.assertIsNone(formtypes.form_page("https://careers.example.com/jobs/1"))
        self.assertEqual("https://careers.example.com/o/analyst/c/new",
                         formtypes.form_page("https://careers.example.com/o/analyst", "recruitee"))

    def test_the_buttons_of_a_platform_come_before_the_general_ones(self):
        buttons = formtypes.starts("https://northwind.jobs.personio.de/job/1")
        self.assertLess(buttons.index("Apply for this job"), buttons.index("Postuler"))
        self.assertEqual(len(buttons), len(set(buttons)))


if __name__ == "__main__":
    unittest.main()
