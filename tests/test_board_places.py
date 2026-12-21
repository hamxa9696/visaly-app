"""Which listed employers get their job boards looked up first: UK licence holders on the
routes office roles use, the larger first, and those in the candidate's preferred places
(a city, or a region such as Scotland) taking half of every batch."""

import sqlite3
import unittest

from ja import boards
from ja.web import sources


def registers(rows):
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("""CREATE TABLE employers (source TEXT, kind TEXT, country TEXT, region TEXT,
        name TEXT, core TEXT, city TEXT, route TEXT, rating TEXT, reference TEXT,
        occupations TEXT, permits INTEGER)""")
    for name, city, route, rating in rows:
        connection.execute("INSERT INTO employers VALUES ('GB','register','GB',NULL,?,?,?,?,?,NULL,NULL,NULL)",
                           (name, name.lower(), city, route, rating))
    return connection


class BoardPlacesTests(unittest.TestCase):
    def test_a_region_stands_for_its_towns(self):
        towns = boards.preferred(["Scotland", "Leeds"])
        self.assertTrue({"edinburgh", "aberdeen", "st andrews", "leeds"} <= towns)
        self.assertNotIn("london", towns)

    def test_uk_licence_holders_are_checked_preferred_places_and_larger_ones_first(self):
        connection = registers([
            ("Northwind Energy Ltd", "Aberdeen", "Skilled Worker", "A"),
            ("Northwind Energy Ltd", "Aberdeen", "Global Business Mobility: Senior or Specialist Worker", "A"),
            ("Contoso Analytics Ltd", "Edinburgh", "Skilled Worker", "A"),
            ("Fabrikam Systems Ltd", "London", "Global Business Mobility: Senior or Specialist Worker", "A"),
            ("Corner Taxis Ltd", "Glasgow", "Skilled Worker", "A"),          # not an office employer
            ("Downgraded Ltd", "Edinburgh", "Skilled Worker", "B"),          # not in good standing
            ("Seasonal Farm Ltd", "Dundee", "Seasonal Worker", "A"),         # not an office route
        ])
        picked = [row["name"] for row in boards.targets(connection, ["GB"], 4, ["Scotland"])]
        self.assertEqual(["Northwind Energy Ltd", "Contoso Analytics Ltd", "Fabrikam Systems Ltd"], picked)
        anywhere = [row["name"] for row in boards.targets(connection, ["GB"], 4)]
        self.assertEqual("Northwind Energy Ltd", anywhere[0])
        self.assertNotIn("Corner Taxis Ltd", anywhere)

    def test_a_board_named_for_a_place_or_a_day_is_never_taken_for_an_employer(self):
        self.assertNotIn("london", boards.slugs("Northwind Ltd T/A 1947 London"))
        self.assertNotIn("sunday", boards.slugs("Contoso Hospitality Ltd t/a Sunday in Brooklyn"))
        self.assertIn("nasdaq", boards.slugs("Nasdaq Canada Inc."))

    def test_a_greenhouse_board_must_name_the_employer(self):
        self.assertTrue(boards.same_company("Databricks Canada ULC", "Databricks"))
        self.assertTrue(boards.same_company("Northwind Ltd t/a Fabrikam Labs", "Fabrikam Labs"))
        self.assertFalse(boards.same_company("Futuremaxx Ltd T/A 1947 London", "Aimé Leon Dore EU"))
        self.assertFalse(boards.same_company("Northwind Ltd", ""))
        self.assertFalse(boards.same_company("Contoso Ltd o/a Wasabi Asian Cuisine", "Wasabi Technologies"))

    def test_finland_is_searched_on_workable(self):
        self.assertEqual("finland", sources.WORKABLE_COUNTRIES["FI"])


class PreferredPlacesSettingTests(unittest.TestCase):
    def test_only_the_places_change(self):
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
            answers.write_text(json.dumps({"target_countries": ["GB"], "nationality": "X",
                                           "target_cities": []}), "utf-8")
            saved = {}
            with mock.patch.object(policy, "load", return_value={"targets": {"countries": ["GB"]}}), \
                    mock.patch.object(policy, "save", side_effect=lambda f, d: saved.update(d)):
                self.assertEqual(["Scotland", "Dublin"],
                                 firstrun.set_places(folder, [" Scotland", "Dublin", "", "Scotland"]))
            kept = json.loads(answers.read_text("utf-8"))
            self.assertEqual((["Scotland", "Dublin"], ["GB"], "X"),
                             (kept["target_cities"], kept["target_countries"], kept["nationality"]))
            self.assertEqual({"countries": ["GB"], "cities": ["Scotland", "Dublin"]}, saved["targets"])


if __name__ == "__main__":
    unittest.main()
