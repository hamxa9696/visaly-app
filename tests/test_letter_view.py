"""A letter Claude or Codex wrote opens on the application's page and shows as passed."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ja.web import app


def report(drafts):
    return {"provider": "claude", "model": "claude", "seconds": 63.0, "job": {"title": "Analyst"},
            "drafts": drafts}


CLOUD = [{"slot": "cloud:claude", "attempt": "0", "answer": {"letter": ["First try."]},
          "problems": ["letter: name Northwind Ltd at least once"]},
         {"slot": "cloud:claude", "attempt": "1",
          "answer": {"letter": ["I planned routes for 40 drivers. Late deliveries fell by 18%.",
                                "Northwind Ltd is where I want to do that next."]},
          "problems": []}]


class LetterViewTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.out = Path(self.home.name) / "writer" / "out"
        patcher = mock.patch.object(app.state, "folder", return_value=Path(self.home.name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def save(self, name, drafts):
        (self.out / name).mkdir(parents=True)
        (self.out / name / "report.json").write_text(json.dumps(report(drafts)), "utf-8")

    def test_a_letter_written_by_claude_or_codex_passed_and_opens(self):
        # every such letter showed "has problems" and opened as "No finished letter"
        self.save("J-1-claude-claude-20261221-144131", CLOUD)
        self.assertTrue(app._letters("J-1")[0]["passed"])
        with mock.patch.object(app.state, "db") as db:
            db.return_value.__enter__.return_value.execute.return_value = []
            shown = app.letter("J-1", "J-1-claude-claude-20261221-144131")
        words = " ".join(s["text"] for p in shown["paragraphs"] for s in p)
        self.assertIn("Late deliveries fell by 18%.", words)
        self.assertEqual([], shown["problems"])

    def test_a_run_whose_every_try_failed_is_not_a_letter(self):
        self.save("J-2-claude-claude-20261221-150000", CLOUD[:1])
        self.assertFalse(app._letters("J-2")[0]["passed"])


if __name__ == "__main__":
    unittest.main()
