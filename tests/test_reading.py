"""Pages that only show data read the database without waiting for a task that is saving."""

import tempfile
import threading
import time
import unittest
from pathlib import Path

from ja import db
from ja.writer import kb


class ReadingTests(unittest.TestCase):
    def test_a_reader_is_not_held_up_while_a_task_is_writing(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "folder with spaces"
            folder.mkdir()
            with db.transaction(folder, create=True) as connection:
                connection.execute("INSERT INTO saved_jobs (vacancy_id, state, at) VALUES ('V-1', 'saved', 'now')")
            writing, done = threading.Event(), threading.Event()

            def writer():
                with db.transaction(folder) as connection:  # holds the writer's lock
                    connection.execute("UPDATE saved_jobs SET state='hidden'")
                    writing.set()
                    done.wait(10)
            thread = threading.Thread(target=writer)
            thread.start()
            writing.wait(10)
            began = time.time()
            with db.reading(folder) as connection:
                state = connection.execute("SELECT state FROM saved_jobs").fetchone()["state"]
            waited = time.time() - began
            done.set()
            thread.join()
            self.assertLess(waited, 2)
            self.assertEqual("saved", state)  # the last saved state, not the unsaved change

    def test_a_reader_cannot_write(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            with db.transaction(folder, create=True):
                pass
            with db.reading(folder) as connection, self.assertRaises(Exception):
                connection.execute("INSERT INTO saved_jobs (vacancy_id, state, at) VALUES ('V-1', 'saved', 'now')")


class TagTests(unittest.TestCase):
    def test_tags_are_worked_out_once_and_each_caller_gets_its_own_list(self):
        first = kb.tag("Negotiated commercial agreements with key accounts")
        first.append("changed by a caller")
        again = kb.tag("Negotiated commercial agreements with key accounts")
        self.assertNotIn("changed by a caller", again)
        self.assertGreaterEqual(kb._tag.cache_info().hits, 1)




class CardMemoryTests(unittest.TestCase):
    """Built job cards are remembered, but never outlive a change to what they show."""

    def test_a_card_follows_its_job_and_the_candidates_choice(self):
        import json  # noqa: PLC0415
        from unittest import mock  # noqa: PLC0415

        from ja.web import app  # noqa: PLC0415

        job = {"title": "Project Coordinator", "company": "Northwind", "location": "Toronto",
               "sponsorship": {"category": "B", "evidence": []}, "description": "Coordinate."}
        row = {"id": "V-card", "board": "greenhouse:northwind", "first_seen": "2026-12-01",
               "last_seen": "2026-12-14", "vacancy_json": json.dumps(job)}
        built = mock.Mock(side_effect=lambda row, data, saved, *a: {"title": data["title"],
                                                                     "saved": saved.get(row["id"])})
        with mock.patch.object(app, "_build_card", built):
            first = app._vacancy_card(row, app._parsed(row), {})
            again = app._vacancy_card(row, app._parsed(row), {})
            saved = app._vacancy_card(row, app._parsed(row), {"V-card": "saved"})
            changed = {**row, "vacancy_json": json.dumps({**job, "title": "Project Manager"})}
            renamed = app._vacancy_card(changed, app._parsed(changed), {})
        self.assertEqual(first, again)
        self.assertEqual(3, built.call_count)  # the repeat was remembered
        self.assertEqual("saved", saved["saved"])
        self.assertEqual("Project Manager", renamed["title"])
        first["title"] = "changed by a caller"
        self.assertNotEqual("changed by a caller", app._vacancy_card(row, app._parsed(row), {})["title"])


if __name__ == "__main__":
    unittest.main()
