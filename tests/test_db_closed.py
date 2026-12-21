"""Every database connection is closed after use: Windows keeps an open file locked, so a
connection only committed (`with sqlite3.connect(...)`) stopped the data folder from being
deleted or reset, and failed the Strategy test on Windows."""

import re
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "ja"


class ClosedTests(unittest.TestCase):
    def test_no_connection_is_left_open_by_a_bare_with(self):
        left = [f"{path.relative_to(SRC)}:{n}" for path in SRC.rglob("*.py")
                for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
                if re.match(r"\s*with\s+sqlite3\.connect\(", line)]
        self.assertEqual([], left, "use contextlib.closing(sqlite3.connect(...))")


if __name__ == "__main__":
    unittest.main()
