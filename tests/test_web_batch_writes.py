"""The dashboard's queue writes several applications in one cloud call. Fake jobs only."""

import contextlib
import json
import sqlite3
import unittest
from pathlib import Path
from unittest import mock

from ja.web import tasks

SCHEMA = (Path(tasks.__file__).resolve().parents[1] / "migrations" / "0007_web.sql").read_text()


class Queue:
    def __init__(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript(SCHEMA.split("CREATE TABLE sentence_feedback")[0])

    @contextlib.contextmanager
    def db(self):
        yield self.connection
        self.connection.commit()

    def add(self, task_id, ref, payload, kind="write", n=0):
        self.connection.execute(
            "INSERT INTO web_tasks(id, kind, ref, payload_json, status, created_at) "
            "VALUES (?, ?, ?, ?, 'queued', ?)", (task_id, kind, ref, json.dumps(payload),
                                                 f"2026-12-11T10:00:0{n}"))

    def row(self, task_id):
        return dict(self.connection.execute("SELECT * FROM web_tasks WHERE id=?",
                                            (task_id,)).fetchone())


class BatchWritesTest(unittest.TestCase):
    def setUp(self):
        self.queue = Queue()
        patches = [mock.patch.object(tasks.state, "db", self.queue.db),
                   mock.patch.object(tasks.state, "folder", lambda: None),
                   mock.patch.object(tasks.policy, "load", lambda _f: {"writer": "codex"})]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def test_only_packaging_cloud_writes_share_a_call(self):
        q = self.queue
        q.add("W-1", "J-1", {"app_id": "APP-1"})
        q.add("W-2", "J-2", {"app_id": "APP-2", "preview": True}, n=1)  # a preview: alone
        q.add("W-3", "J-3", {"app_id": "APP-3", "writer": "mlx"}, n=2)  # a local model: alone
        q.add("W-4", "J-4", {"app_id": "APP-4"}, n=3)
        q.add("W-5", "J-5", {}, kind="prepare", n=4)
        first = q.row("W-1")
        self.assertEqual(tasks.cloud_writer(first), "codex")
        joined = tasks.claim_more(first, "codex", wait=0)
        self.assertEqual([t["id"] for t in joined], ["W-4"])
        self.assertEqual(q.row("W-4")["status"], "running")
        self.assertEqual(q.row("W-2")["status"], "queued")

    def test_at_most_five_per_call(self):
        for n in range(8):
            self.queue.add(f"W-{n}", f"J-{n}", {"app_id": f"APP-{n}"}, n=n)
        joined = tasks.claim_more(self.queue.row("W-0"), "codex", wait=0)
        self.assertEqual(len(joined), tasks.BATCH_MAX - 1)

    def test_each_task_gets_its_own_result(self):
        q = self.queue
        for n in (1, 2, 3):
            q.add(f"W-{n}", f"J-{n}", {"app_id": f"APP-{n}"}, n=n)
        seen = {}

        def child(ids, args, _progress, every=False):
            seen["ids"], seen["args"] = ids, args
            self.assertTrue(every)
            return [{"job": "J-1", "out": "/x/J-1"}, {"job": "J-2", "error": "failed twice"}]

        with mock.patch.object(tasks, "_child", child):
            tasks.run_writes([q.row("W-1"), q.row("W-2"), q.row("W-3")], "codex")
        self.assertEqual(seen["ids"], ["W-1", "W-2", "W-3"])
        self.assertEqual(seen["args"][:3], ["ja.writer.cli", "--provider", "codex"])
        self.assertIn("APP-3", seen["args"])
        self.assertEqual(q.row("W-1")["status"], "done")
        self.assertEqual((q.row("W-2")["status"], q.row("W-2")["error"]),
                         ("failed", "failed twice"))
        self.assertEqual(q.row("W-3")["status"], "failed")  # nothing came back for it

    def test_whole_call_failure_marks_every_task(self):
        q = self.queue
        q.add("W-1", "J-1", {"app_id": "APP-1"})
        q.add("W-2", "J-2", {"app_id": "APP-2"}, n=1)

        def child(*_a, **_k):
            raise RuntimeError("Codex usage limit")

        with mock.patch.object(tasks, "_child", child):
            tasks.run_writes([q.row("W-1"), q.row("W-2")], "codex")
        self.assertEqual({q.row(i)["error"] for i in ("W-1", "W-2")}, {"Codex usage limit"})


class ChildOutputTests(unittest.TestCase):
    def test_a_child_that_says_a_lot_is_not_stalled_by_a_full_pipe(self):
        """A batch's reports overflowed the 4 KB pipe Windows gives a child: the writer then
        waited on Visaly to read and Visaly on the writer to finish, for ever."""
        import threading  # noqa: PLC0415

        app = str(tasks.ROOT / "src" / "ja" / "web" / "app.py")  # hundreds of KB of tokens
        done = {}
        runner = threading.Thread(target=lambda: done.setdefault(
            "result", tasks._child("T-none", ["tokenize", app], lambda m: None, model=False)),
            daemon=True)
        runner.start()
        runner.join(90)
        self.assertFalse(runner.is_alive(), "the child stalled on its own output")
        self.assertIn("seconds", done["result"])


if __name__ == "__main__":
    unittest.main()
