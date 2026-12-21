"""Dashboard: country, visa route and category per job; a reversible fresh start. Fake data."""

import contextlib
import sys
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ja.web import fresh, places


class PlacesTest(unittest.TestCase):
    def test_country_from_stored_text_or_board(self):
        self.assertEqual(places.country_of("ca", "", ""), "CA")
        self.assertEqual(places.country_of(None, "Halifax, Nova Scotia", ""), "CA")
        self.assertEqual(places.country_of(None, "Remote - Milano", ""), "IT")
        self.assertEqual(places.country_of(None, "Paris or London", ""), "FR")  # first named
        self.assertEqual(places.country_of(None, "", "adzuna-fr"), "FR")
        self.assertIsNone(places.country_of(None, "Anywhere", "arbeitnow"))

    def test_a_place_inside_a_longer_name_is_not_that_country(self):
        # "New South Wales, au" was read as Wales: Australian jobs reached a UK-only batch
        self.assertEqual("AU", places.country_of(None, "New South Wales, REF29063D, au", ""))
        self.assertEqual("AU", places.country_of(None, "Wyong, NSW", ""))
        self.assertEqual("US", places.country_of(None, "New England region", ""))
        self.assertEqual("GB", places.country_of(None, "Cardiff, Wales", ""))
        self.assertEqual("GB", places.country_of(None, "Leeds, England", ""))

    def test_route_names_the_programme_or_list(self):
        programme = {"kind": "employer_programme", "tier": 2, "programme": {
            "programme": "Atlantic Immigration Program (Nova Scotia)"}}
        self.assertEqual(places.route_of(programme, "CA"),
                         ("Atlantic Immigration Program (Nova Scotia)", "programme"))
        lmia = {"kind": "employer_register", "tier": 4,
                "evidence": {"source": "https://open.canada.ca/x.xlsx"}}
        self.assertEqual(places.route_of(lmia, "CA")[0], "Positive LMIA employer (Canada)")
        uk = {"category": "B", "evidence": {"source": "https://assets.publishing.service.gov.uk/a"}}
        self.assertEqual(places.route_of(uk, "GB")[1], "register")
        self.assertEqual(places.route_of({"category": "A"}, "FR"),
                         ("The ad offers visa sponsorship", "ad"))
        self.assertEqual(places.route_of({"category": "C"}, "IT")[1], "none")

    def test_categories(self):
        self.assertEqual(places.category_of("Customer Success Manager, EMEA"), "customer_success")
        self.assertEqual(places.category_of("Enterprise Account Executive"), "sales")
        self.assertEqual(places.category_of("Senior Project Manager"), "delivery")
        self.assertIsNone(places.category_of("Staff Software Engineer"))

    def test_a_stored_time_is_counted_on_the_day_of_this_computers_clock(self):
        from datetime import datetime, timezone

        from ja import run

        utc = datetime(2026, 12, 16, 21, 30, tzinfo=timezone.utc)
        self.assertEqual(utc.astimezone().date(), run.local_day(utc.isoformat()))
        self.assertEqual("2026-12-17", str(run.local_day("2026-12-17T00:18:30")))  # already local
        self.assertEqual(datetime.fromtimestamp(1797448689).date(), run.local_day(1797448689))
        self.assertIsNone(run.local_day("not a time"))

    def test_a_part_of_a_country_is_known_from_the_location(self):
        self.assertEqual("GB-SCT", places.region_of("GB", "Bellshill, North Lanarkshire, Scotland"))
        self.assertEqual("GB-SCT", places.region_of("GB", "Glasgow"))
        self.assertEqual("GB-WLS", places.region_of("GB", "Cardiff, Wales, United Kingdom"))
        self.assertIsNone(places.region_of("GB", "Bristol, England, United Kingdom"))
        self.assertIsNone(places.region_of("CA", "Perth"))  # a part is only looked for in its country
        self.assertEqual("Scotland", places.place_name("GB-SCT"))
        self.assertEqual("Canada", places.place_name("CA"))

    def test_country_order(self):
        order = ["CA", "FR", "IT"]
        ranked = sorted(["US", None, "IT", "CA"], key=lambda c: places.country_rank(c, order))
        self.assertEqual(ranked, ["CA", "IT", "US", None])


class FreshStartTest(unittest.TestCase):
    def test_fresh_start_is_reversible(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.execute("CREATE TABLE applications (id TEXT, state TEXT, park_reason TEXT)")
        connection.executemany("INSERT INTO applications VALUES (?, ?, ?)", [
            ("APP-1", "parked", "TASK_FAILED"), ("APP-2", "docs_ready", None)])

        @contextlib.contextmanager
        def db():
            yield connection
            connection.commit()

        with tempfile.TemporaryDirectory() as root, \
                mock.patch.object(fresh.state, "db", db):
            folder = Path(root)
            (folder / "policy.json").write_text(json.dumps({"submission": {"mode": "review"}}))
            done = fresh.start(folder, countries=["ca", "fr"], categories=["sales", "bogus"])
            self.assertEqual(done["dismissed"], ["APP-1"])
            marks = fresh.settings(folder)
            self.assertEqual((marks["countries"], marks["categories"]), (["CA", "FR"], ["sales"]))
            self.assertTrue(marks["jobs_since"])
            reason = connection.execute("SELECT park_reason FROM applications WHERE id='APP-1'")
            self.assertTrue(reason.fetchone()[0].startswith(fresh.DISMISSED))
            backup = Path(done["backup"])
            if sys.platform != "win32":  # Windows has no owner-only file modes
                self.assertEqual(oct(backup.stat().st_mode)[-3:], "600")
            self.assertEqual(backup.parent.name, "backups")
            fresh.undo(folder, backup)
            self.assertIsNone(fresh.settings(folder)["jobs_since"])
            self.assertEqual(connection.execute(
                "SELECT park_reason FROM applications WHERE id='APP-1'").fetchone()[0],
                "TASK_FAILED")


if __name__ == "__main__":
    unittest.main()
