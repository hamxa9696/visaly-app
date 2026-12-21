import sqlite3
import threading
import time
import unittest
from unittest import mock

from ja.web import tasks


class WorkerTests(unittest.TestCase):
    def test_a_database_that_cannot_be_opened_for_a_moment_does_not_stop_the_worker(self):
        calls = []

        def broken():
            calls.append(1)
            raise sqlite3.OperationalError("unable to open database file")

        stop = threading.Event()
        with mock.patch.object(tasks.state, "db", side_effect=broken):
            thread = threading.Thread(target=tasks.worker, args=(stop,), daemon=True)
            thread.start()
            time.sleep(2.5)
            alive = thread.is_alive()
            stop.set()
            thread.join(5)
        self.assertTrue(alive)  # still taking tasks once the database answers again
        self.assertGreaterEqual(len(calls), 2)  # it kept trying


if __name__ == "__main__":
    unittest.main()
