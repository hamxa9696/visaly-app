import json
import sys
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ja import hosts


class SessionHostTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        env = patch.dict(os.environ, {"JA_DATA_HOME": self.directory.name})
        env.start()
        self.addCleanup(env.stop)

    def test_detects_session_inside_claude_code(self):
        with patch.dict(os.environ, {"CLAUDECODE": "1", "ROLECRAFT_HOST": ""}):
            self.assertEqual(hosts.detect_host("auto"), hosts.SESSION)
        with patch.dict(os.environ, {"ROLECRAFT_HOST": "session"}, clear=False):
            self.assertEqual(hosts.detect_host("claude"), hosts.SESSION)

    def test_prompt_then_answer_round_trip(self):
        prompt = "TASK: compile_profile\n\nDo the thing."
        with self.assertRaises(hosts.HostPending) as caught:
            hosts.invoke(hosts.SESSION, "top", prompt)
        task = caught.exception.tasks[0]
        self.assertEqual(task["task"], "compile_profile")
        prompt_file, answer_file = Path(task["prompt"]), Path(task["answer"])
        self.assertEqual(prompt_file.read_text("utf-8"), prompt)
        if sys.platform != "win32":  # Windows has no owner-only file modes
            self.assertEqual(prompt_file.stat().st_mode & 0o777, 0o600)
        answer_file.write_text(json.dumps({"ok": True}), "utf-8")
        self.assertEqual(json.loads(hosts.invoke(hosts.SESSION, "top", prompt)), {"ok": True})
        self.assertFalse(answer_file.exists())
        self.assertTrue((prompt_file.parent / "done" / answer_file.name).exists())


if __name__ == "__main__":
    unittest.main()
