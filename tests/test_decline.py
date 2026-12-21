"""Declining a waiting job with a reason: it is set aside, kept out of the lists, and can be
taken back. Fake data."""

import contextlib
import sqlite3
import unittest
from unittest import mock

from ja.web import decline


class DeclineTest(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("CREATE TABLE applications (id TEXT, state TEXT, park_reason TEXT)")
        self.connection.execute("CREATE TABLE run_events (id INTEGER PRIMARY KEY, at TEXT, kind TEXT, "
                                "ref TEXT, detail TEXT)")
        self.connection.executemany("INSERT INTO applications VALUES (?, ?, ?)", [
            ("APP-1", "docs_ready", None), ("APP-2", "parked", "TASK_FAILED")])

        @contextlib.contextmanager
        def db():
            yield self.connection
            self.connection.commit()
        patch = mock.patch.object(decline.state, "db", db)
        patch.start()
        self.addCleanup(patch.stop)

    def reason(self, app_id):
        return self.connection.execute("SELECT park_reason FROM applications WHERE id=?",
                                       (app_id,)).fetchone()[0]

    def test_a_declined_job_is_set_aside_with_its_reason_and_kept_out_of_the_lists(self):
        said = decline.decline("APP-1", "blocked", "CV-Library turned the browser away")
        self.assertIn("blocked Visaly", said["said"])
        self.assertTrue(self.reason("APP-1").startswith("DISMISSED: declined: "))
        self.assertEqual({"APP-1"}, decline.declined(self.connection))
        kind = self.connection.execute("SELECT kind FROM run_events").fetchone()[0]
        self.assertEqual("declined", kind)

    def test_a_decline_can_be_taken_back_and_the_job_is_as_it_was(self):
        decline.decline("APP-2", "expired")
        decline.decline("APP-2", "not_fit")  # a second reason: still undone to the first state
        decline.take_back("APP-2")
        self.assertEqual("TASK_FAILED", self.reason("APP-2"))
        decline.decline("APP-1", "other", "found a better one")
        decline.take_back("APP-1")
        self.assertIsNone(self.reason("APP-1"))
        self.assertEqual(set(), decline.declined(self.connection))

    def test_an_unknown_reason_or_application_is_refused(self):
        with self.assertRaises(ValueError):
            decline.decline("APP-1", "bored")
        with self.assertRaises(ValueError):
            decline.decline("APP-9", "expired")
        with self.assertRaises(ValueError):
            decline.take_back("APP-1")  # never declined

    def test_every_reason_has_words_the_candidate_reads(self):
        codes = [r["code"] for r in decline.reasons()]
        self.assertTrue({"not_fit", "blocked", "expired", "other"} <= set(codes))
        self.assertTrue(all(r["label"] for r in decline.reasons()))


if __name__ == "__main__":
    unittest.main()
