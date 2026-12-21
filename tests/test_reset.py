"""Starting the job search over keeps the candidate's set-up and what Visaly learned."""

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from ja.web import reset


class ResetTests(unittest.TestCase):
    def test_jobs_and_applications_go_the_set_up_stays_and_a_copy_is_kept(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "candidates" / "alex-example"
            (folder / "applications" / "APP-1").mkdir(parents=True)
            (folder / "applications" / "APP-1" / "cv.pdf").write_bytes(b"%PDF")
            (folder / "answer_bank.json").write_text('{"notice period": {"value": "1 month"}}', "utf-8")
            (folder / "dashboard-run.json").write_text("{}", "utf-8")
            with closing(sqlite3.connect(folder / "profile.db")) as db, db:
                for table in ("vacancies", "applications", "web_tasks", "profile_revisions",
                              "form_questions"):
                    db.execute(f"CREATE TABLE {table} (id TEXT)")
                    db.execute(f"INSERT INTO {table} VALUES ('x')")
            policy = {"dashboard": {"jobs_since": "t", "activity_since": "t", "daily_search": {"on": True}}}
            with mock.patch.object(reset.policy, "load", return_value=policy), \
                    mock.patch.object(reset.policy, "save") as saved, \
                    mock.patch.object(reset, "data_root", return_value=Path(root)):
                result = reset.reset(folder)
            with closing(sqlite3.connect(folder / "profile.db")) as db:
                count = {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]  # noqa: S608
                         for t in ("vacancies", "applications", "web_tasks", "profile_revisions",
                                   "form_questions")}
            self.assertEqual({"vacancies": 0, "applications": 0, "web_tasks": 0,
                              "profile_revisions": 1, "form_questions": 1}, count)
            self.assertEqual([], list((folder / "applications").iterdir()))
            self.assertFalse((folder / "dashboard-run.json").exists())
            self.assertTrue((folder / "answer_bank.json").exists())
            self.assertEqual({"daily_search": {"on": True}}, saved.call_args[0][1]["dashboard"])
            backup = Path(result["backup"])
            self.assertTrue((backup / "applications" / "APP-1" / "cv.pdf").exists())
            with closing(sqlite3.connect(backup / "profile.db")) as db:
                self.assertEqual(1, db.execute("SELECT COUNT(*) FROM vacancies").fetchone()[0])
            self.assertIn("jobs_since", json.loads((backup / "policy.json").read_text("utf-8"))["dashboard"])

    def test_nothing_is_deleted_while_visaly_runs_or_without_yes(self):
        with mock.patch.object(reset, "running", return_value=True), \
                mock.patch.object(reset, "reset") as wiped:
            self.assertEqual(2, reset.main(["--yes"]))
        with mock.patch.object(reset, "running", return_value=False), \
                mock.patch.object(reset.state, "folder", return_value=Path("alex-example")), \
                mock.patch.object(reset, "reset") as wiped:
            self.assertEqual(1, reset.main([]))
        wiped.assert_not_called()


if __name__ == "__main__":
    unittest.main()
