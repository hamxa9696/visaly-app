"""The Application desk's Working on now band: each job of a running batch, once, with its step."""

import contextlib
import json
import sqlite3
import unittest
from unittest import mock

from ja.web import desk


def tasks_db(rows):
    connection = sqlite3.connect(":memory:", check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("CREATE TABLE web_tasks (id TEXT, kind TEXT, ref TEXT, payload_json TEXT, "
                       "status TEXT, progress TEXT, result_json TEXT, error TEXT, created_at TEXT, "
                       "started_at TEXT, finished_at TEXT)")
    connection.executemany("INSERT INTO web_tasks (id, kind, ref, payload_json, status, progress, "
                           "created_at, started_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)

    @contextlib.contextmanager
    def db():
        yield connection
    return db


def item(n, stage="writing"):
    return {"vacancy_id": f"V-{n}", "job_id": f"J-{n}", "app_id": None, "task_id": f"W-{n}",
            "stage": stage, "country": "GB", "title": f"Role {n}", "company": f"Northwind {n}",
            "url": "https://example.com", "documents": [], "at": "2026-12-14T16:04:54+00:00"}


class WorkingNowTests(unittest.TestCase):
    def view(self, items, rows, countries=None, existing=None):
        run = {"status": "running", "batch": 2, "items": items, "countries": countries or []}
        with mock.patch.object(desk.campaign, "status", return_value={"run": run}), \
                mock.patch.object(desk.campaign, "_existing",
                                  side_effect=lambda c, v: (existing or {}).get(v)), \
                mock.patch.object(desk.autopilot, "status",
                                  return_value={"retry_next_run": [], "needs_you": []}), \
                mock.patch.object(desk.state, "db", tasks_db(rows)), \
                mock.patch.object(desk, "_sent", return_value=[]), \
                mock.patch.object(desk.autopilot, "_who", return_value={}):
            return desk.view()

    def test_a_write_is_shown_once_with_its_job(self):
        # a write task names its job (J-...), not its vacancy, and has no application yet: it
        # was shown nameless as "Reading a job ad", and its job a second time as Next in line
        items = [item(1), item(2)]
        rows = [(f"W-{n}", "write", f"J-{n}", json.dumps({}), "running", f"Writing the CV {n}",
                 "2026-12-14T16:04:54+00:00", "2026-12-14T16:04:54+00:00") for n in (1, 2)]
        now = self.view(items, rows)["now"]
        self.assertEqual(["Northwind 1", "Northwind 2"], [row["company"] for row in now])
        self.assertEqual(["Role 1", "Role 2"], [row["title"] for row in now])
        self.assertEqual({"working"}, {row["code"] for row in now})
        self.assertEqual({"write"}, {row["step"] for row in now})

    def test_a_job_between_two_steps_is_next_in_line(self):
        now = self.view([item(3)], [])["now"]
        self.assertEqual([("Northwind 3", "queued")], [(row["company"], row["code"]) for row in now])

    def test_jobs_waiting_their_turn_stay_in_the_list_until_they_are_sent(self):
        # the batch picked four jobs and wrote their CVs together; one is being sent. The other
        # three left the list once their writing was done, as if the batch had lost them
        card = lambda n: {"id": f"V-{n}", "title": f"Role {n}", "company": f"Northwind {n}", "country": "GB"}
        countries = [{"country": "GB", "state": "now", "shortlist": [card(n) for n in (1, 2, 3, 4)]},
                     {"country": "IE", "state": "next", "shortlist": [card(5)]}]
        rows = [("W-1", "submit", "APP-1", json.dumps({}), "running", "Filling the form",
                 "2026-12-14T16:04:54+00:00", "2026-12-14T16:04:54+00:00")]
        sending = {**item(1, "sending"), "app_id": "APP-1"}
        existing = {"V-2": {"app_id": "APP-2", "state": "docs_ready"}, "V-3": {"app_id": "APP-3", "state": "docs_ready"}}
        now = self.view([sending], rows, countries, existing)["now"]
        self.assertEqual([("Northwind 1", "working", "send"), ("Northwind 2", "queued", "send"),
                          ("Northwind 3", "queued", "send"), ("Northwind 4", "queued", "write"),
                          ("Northwind 5", "queued", "write")],
                         [(row["company"], row["code"], row["step"]) for row in now])





class PlainReasonTests(unittest.TestCase):
    def test_too_few_achievements_is_said_in_plain_words(self):
        from ja.web import desk as plain_desk  # noqa: PLC0415

        said = plain_desk._plain("CV_FIRST_LOOK: 3 relevant, approved harvard achievements are required.")
        self.assertIn("too few achievements", said)
        self.assertNotIn("CV_FIRST_LOOK", said)



class FailedJobTests(unittest.TestCase):
    """A step of Visaly's own that fails (an error, not a judgement on the job) shows as Failed,
    with its reason and Try again: a batch never ends with its jobs quietly set aside."""

    ERROR = "cannot use 'list' as a dict key (unhashable type: 'list')"

    def run_data(self, items):
        return {"status": "running", "batch": 18, "items": items, "countries": [{"country": "GB"}],
                "current": 0, "log": [], "per_country": 10}

    def test_a_failed_read_is_marked_failed_with_its_step_and_logged_as_an_error(self):
        from ja.web import campaign
        data = self.run_data([{**item(1, "reading"), "task_id": "T-1"}])
        with mock.patch.object(campaign, "_task", return_value={"status": "failed", "error": self.ERROR}):
            self.assertTrue(campaign._step_item(data, data["items"][0]))
        got = data["items"][0]
        self.assertEqual(("skipped", True, "read"), (got["stage"], got["failed"], got["failed_step"]))
        self.assertEqual("error", data["log"][-1]["level"])
        self.assertTrue(data["log"][-1]["text"].startswith("Failed Northwind 1"))
        self.assertIn("1 failed", campaign.finished_line(data))

    def test_the_desk_shows_failed_jobs_apart_from_skipped_ones(self):
        failed = {**item(1, "skipped"), "detail": self.ERROR, "failed": True, "failed_step": "read"}
        before = {**item(2, "skipped"), "detail": self.ERROR}  # saved before failures were marked
        judged = {**item(3, "skipped"), "detail": "Not a match: rejected"}
        run = {"status": "done", "batch": 18, "items": [failed, before, judged], "countries": []}
        with mock.patch.object(desk.campaign, "status", return_value={"run": run}), \
                mock.patch.object(desk.autopilot, "status", return_value={"retry_next_run": [], "needs_you": []}), \
                mock.patch.object(desk.state, "db", tasks_db([])), \
                mock.patch.object(desk, "_sent", return_value=[]):
            view = desk.view()
        self.assertEqual(["Northwind 2", "Northwind 1"], [r["company"] for r in view["failed"]])
        self.assertEqual({"failed"}, {r["code"] for r in view["failed"]})
        self.assertEqual(self.ERROR, view["failed"][1]["reason"])
        self.assertEqual(["Northwind 3"], [r["company"] for r in view["skipped"]])
        self.assertEqual((2, 1), (view["counts"]["failed"], view["counts"]["skipped"]))
        self.assertEqual("red", view["codes"]["failed"]["tone"])

    def test_try_again_starts_each_failed_job_from_its_next_step(self):
        from ja.web import campaign
        failed = {**item(1, "skipped"), "detail": self.ERROR, "failed": True, "task_id": None}
        judged = {**item(2, "skipped"), "detail": "Not a match: rejected", "task_id": None}
        data = {**self.run_data([failed, judged]), "status": "done"}
        saved = []
        with mock.patch.object(campaign, "load", return_value=data), \
                mock.patch.object(campaign, "_save", side_effect=saved.append), \
                mock.patch.object(campaign.tasks, "add", return_value="T-new") as add, \
                mock.patch.object(campaign.tasks, "wake"):
            self.assertEqual(1, campaign.retry_failed())
        add.assert_called_once_with("prepare", "V-1")  # no application yet: the ad is read again
        self.assertEqual(("reading", "T-new", False), (failed["stage"], failed["task_id"], failed["failed"]))
        self.assertEqual("skipped", judged["stage"])  # a judgement on the job stays as it was
        self.assertEqual("running", saved[-1]["status"])
        with mock.patch.object(campaign, "load", return_value=data), self.assertRaises(ValueError):
            campaign.retry_failed()


if __name__ == "__main__":
    unittest.main()
