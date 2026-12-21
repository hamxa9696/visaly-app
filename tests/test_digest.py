import json
import sys
import os
import stat
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from test_mail import seed

from ja import digest, run, screening
from ja.db import transaction


class DigestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, {"JA_NO_NOTIFY": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.folder = Path(self.tmp.name)
        seed(
            self.folder,
            [
                ("a1", "Fallow Transit Ltd", "Project Coordinator"),
                ("a2", "Northwind <script>alert(1)</script>", "Sales Coordinator"),
            ],
        )
        self.now = datetime.now()
        stamp = (self.now - timedelta(hours=2)).isoformat(timespec="seconds")
        with transaction(self.folder) as connection:
            for app_id, job_id, company, url in (
                ("b1", "jb1", "Acme Workday", "https://acme.wd3.myworkdayjobs.com/job/1"),
                ("b2", "jb2", "Acme Workday", "https://acme.wd3.myworkdayjobs.com/job/2"),
                ("b3", "jb3", "Quiz Co", "https://quiz.example.com/apply"),
                ("b4", "jb4", "Maybe Co", "https://maybe.example.com/apply"),
            ):
                job = {"company": company, "title": "Coordinator", "apply_url": url}
                connection.execute(
                    "INSERT INTO jobs(id, source, external_id, content_hash, job_json) "
                    "VALUES (?, 'test', ?, 'h', ?)",
                    (job_id, app_id, json.dumps(job)),
                )
                connection.execute(
                    "INSERT INTO applications(id, job_id, profile_digest, state, model_json) "
                    "VALUES (?, ?, 'p', 'docs_ready', '{}')",
                    (app_id, job_id),
                )
            connection.execute(
                "UPDATE application_outcomes SET at = ?",
                ((self.now - timedelta(hours=3)).astimezone(UTC).isoformat(timespec="seconds"),),
            )
            connection.execute(
                "INSERT INTO application_outcomes(application_id, status, at, evidence_json) "
                "VALUES ('a1', 'interview', ?, ?)",
                (
                    datetime.now(UTC).isoformat(timespec="seconds"),
                    json.dumps({"observed": "Email: invite you to an interview"}),
                ),
            )
            rows = [
                ("submit_blocked", "b1", "NEEDS_ACCOUNT: sign in once"),
                ("submit_blocked", "b2", "NEEDS_ACCOUNT: sign in once"),
                ("submit_blocked", "b3", "FORM_INCOMPLETE: Notice period"),
                ("submit_uncertain", "b4", "{}"),
                (
                    "daily_done",
                    None,
                    json.dumps(
                        {"discovered": [{"new": 7}], "prepared": 3, "host_error": "Not logged in"}
                    ),
                ),
                ("slot_done", None, json.dumps({"limit": True})),
            ]
            connection.executemany(
                "INSERT INTO run_events(at, kind, ref, detail) VALUES (?, ?, ?, ?)",
                [(stamp, *row) for row in rows],
            )

    def test_digest_lists_what_happened_and_what_needs_the_candidate(self):
        result = digest.build(self.folder, now=self.now)
        self.assertEqual("2 applied, 1 interview/assessment/offer, 5 need you", result["headline"])
        needs = result["needs_you"]
        self.assertTrue(needs[0].startswith("Reply to Fallow Transit Ltd"))
        self.assertIn("sign in", needs[1])
        self.assertIn("usage limit", page := Path(result["html"]).read_text())
        login = [item for item in needs if "ja portal login" in item]
        self.assertEqual(1, len(login))  # one sign-in per portal, every waiting job retried
        self.assertIn("ja retry b1 b2", login[0])
        self.assertFalse(any("usage limit" in item for item in needs))
        self.assertTrue(any("ja answer" in item and "ja retry b3" in item for item in needs))
        self.assertTrue(any("Maybe Co" in item and "no confirmation" in item for item in needs))
        page = Path(result["html"]).read_text()
        self.assertNotIn("<script>alert", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("New vacancies found: 7", page)
        self.assertIn("<code>ja portal login", page)
        if sys.platform != "win32":  # Windows has no owner-only file modes
            self.assertEqual(0o600, stat.S_IMODE(Path(result["html"]).stat().st_mode))
        self.assertTrue((self.folder / "digests/latest.html").is_file())

    def test_next_digest_starts_where_the_last_one_ended(self):
        digest.build(self.folder, now=self.now)
        later = digest.build(self.folder, now=self.now + timedelta(minutes=5))
        self.assertTrue(later["headline"].startswith("0 applied"))

    def test_retry_requeues_a_skipped_application(self):
        self.assertNotIn("b3", run.ready_to_submit(self.folder))
        run.retry(self.folder, "b3")
        self.assertIn("b3", run.ready_to_submit(self.folder))
        with self.assertRaisesRegex(ValueError, "already on record"):
            run.retry(self.folder, "a1")

    def test_candidate_answers_are_saved_for_every_portal(self):
        screening.remember(self.folder, "Notice period (required)", "One month")
        bank = screening.load_bank(self.folder)
        self.assertEqual({"value": "One month", "source": "candidate", "asked": "Notice period (required)"},
                         bank["notice period"])


if __name__ == "__main__":
    unittest.main()
