"""The Gulf states and six European markets: places, visa signals, the Danish list, pay floors."""

import unittest

from ja import discovery, places, routes, sponsors
from ja.web import places as web_places


class GulfTests(unittest.TestCase):
    def test_a_gulf_job_counts_as_a_visa_job(self):
        found = discovery.classify_sponsorship("Lead our sales team in Riyadh.", country="SA")
        self.assertEqual(("B", 4, "country_rule"), (found["category"], found["tier"], found["kind"]))
        label, kind = web_places.route_of(found, "SA")
        self.assertEqual(("Gulf: the employer arranges the work visa", "register"), (label, kind))

    def test_a_role_kept_for_citizens_is_excluded(self):
        for text in (
            "This role is open to UAE nationals only.",
            "Only Saudi nationals will be considered.",
            "This is an Emiratisation role for graduates.",
        ):
            with self.subTest(text=text):
                found = discovery.classify_sponsorship(text, country="AE")
                self.assertEqual("D", found["category"])

    def test_elsewhere_nothing_changes(self):
        found = discovery.classify_sponsorship("Lead our sales team in Berlin.", country="DE")
        self.assertEqual("C", found["category"])

    def test_places(self):
        self.assertEqual("AE", places.resolve("Dubai, United Arab Emirates")["country"])
        self.assertEqual("QA", places.resolve("Doha")["country"])
        self.assertEqual("SA", places.resolve("Riyadh, KSA")["country"])
        self.assertEqual("BH", places.resolve("Manama, Bahrain")["country"])


class EuropeTests(unittest.TestCase):
    def test_places_and_ad_language(self):
        self.assertEqual("DK", places.resolve("Aarhus, Denmark")["country"])
        self.assertEqual("NO", places.resolve("Oslo")["country"])
        self.assertEqual("PT", places.resolve("Lisboa, Portugal")["country"])
        german = (
            "Wir suchen Sie für unser Team. Ihre Aufgaben und Kenntnisse: Erfahrung mit Kunden "
            "und Projekten, für unsere Partner, mit Ihre Ideen und unser Wachstum."
        )
        self.assertEqual("de", places.resolve("Berlin, Germany", german)["language"])
        self.assertEqual("en", places.resolve("Berlin, Germany", "We are hiring.")["language"])

    def test_pay_in_local_currencies(self):
        self.assertEqual((540000.0, "DKK"), routes.salary("Salary: DKK 45,000 per month"))
        flags = routes.flags("DK", "Account Manager", "Salary DKK 400,000 per year")
        self.assertEqual(["BELOW_VISA_FLOOR"], [flag["flag"] for flag in flags])
        self.assertEqual([], routes.flags("DK", "Account Manager", "Salary DKK 600,000 per year"))


class DanishListTests(unittest.TestCase):
    def test_reads_the_certified_companies_table(self):
        rows = "".join(
            f"<tr><td>Company {n} A/S&nbsp;</td><td>{30000000 + n}&nbsp;</td></tr>"
            for n in range(320)
        )
        page = f"<table><tr><td>Name of company</td><td>CVR no.</td></tr>{rows}</table>"
        found = sponsors.parse_dk(page)
        self.assertEqual(320, len(found))
        self.assertEqual(("Company 0 A/S", "30000000"), (found[0]["name"], found[0]["reference"]))
        with self.assertRaises(ValueError):
            sponsors.parse_dk("<table><tr><td>Name of company</td><td>CVR no.</td></tr></table>")
        self.assertEqual(("register", "DK", None), sponsors.describe("DK"))


class CountrySettingTests(unittest.TestCase):
    def test_countries_are_saved_in_order_and_unknown_codes_dropped(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest import mock

        from ja import policy
        from ja.web import firstrun

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            answers = folder / "onboarding" / "setup-answers.json"
            answers.parent.mkdir(parents=True)
            answers.write_text(json.dumps({"target_countries": ["GB"], "nationality": "X"}),
                               "utf-8")
            saved = {}
            with mock.patch.object(policy, "load", return_value={"discovery": {"remote_only": 1}}), \
                    mock.patch.object(policy, "save", side_effect=lambda f, d: saved.update(d)):
                self.assertEqual(["GB", "AE", "DE"],
                                 firstrun.set_countries(folder, ["gb", "AE", "ZZ", "DE", "GB"]))
                with self.assertRaises(ValueError):
                    firstrun.set_countries(folder, ["ZZ"])
            kept = json.loads(answers.read_text("utf-8"))
            self.assertEqual((["GB", "AE", "DE"], "X"), (kept["target_countries"], kept["nationality"]))
            self.assertEqual(["GB", "AE", "DE"], saved["dashboard"]["countries"])
            self.assertEqual({"remote_only": 1, "countries": ["GB", "AE", "DE"]}, saved["discovery"])


if __name__ == "__main__":
    unittest.main()
