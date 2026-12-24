"""The job search runs once every 24 hours, whether pressed or scheduled."""

import unittest
from datetime import UTC, datetime
from unittest import mock

from ja.web import daily


class DailyRuleTests(unittest.TestCase):
    cancelled = False

    def wait(self, last, now):
        with mock.patch.object(daily, "settings", return_value={"on": True, "last": last, "next": None}), \
                mock.patch.object(daily, "_cancelled_unstarted", return_value=self.cancelled):
            return daily.wait_until(datetime.fromisoformat(now))

    def test_waits_24_hours_from_the_last_search(self):
        self.assertEqual("2026-12-15T10:54:00+00:00",
                         self.wait("2026-12-14T10:54:00+00:00", "2026-12-15T09:00:00+00:00"))
        self.assertIsNone(self.wait("2026-12-14T10:54:00+00:00", "2026-12-15T10:54:00+00:00"))
        self.assertIsNone(self.wait(None, datetime.now(UTC).isoformat()))

    def test_a_search_cancelled_before_it_began_does_not_hold_the_next_one(self):
        self.cancelled = True
        self.assertIsNone(self.wait("2026-12-14T10:54:00+00:00", "2026-12-14T11:00:00+00:00"))


if __name__ == "__main__":
    unittest.main()
