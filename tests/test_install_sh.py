"""install.sh (Mac and Linux): what a new user meets before anything is downloaded."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "install.sh"


@unittest.skipIf(sys.platform == "win32" or not shutil.which("bash"), "install.sh is for Mac and Linux")
class InstallShTests(unittest.TestCase):
    def run_script(self, **env):
        folder = Path(tempfile.mkdtemp(prefix="visaly-install-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        shutil.copy(SCRIPT, folder / "install.sh")
        home = folder / "home"
        home.mkdir()
        done = subprocess.run(
            ["bash", str(folder / "install.sh"), "--no-start"], capture_output=True, text=True, timeout=60,
            env={"PATH": os.environ.get("PATH", ""), "HOME": str(home), "JA_BIN_DIR": str(home / "bin"),
                 "CLAUDE_CONFIG_DIR": str(home / ".claude"), "CODEX_HOME": str(home / ".codex"),
                 "JA_DATA_HOME": str(home / "data"), **env})
        return done, folder

    def test_a_disk_without_room_stops_before_anything_is_installed(self):
        done, folder = self.run_script(JA_MIN_FREE_MB="999999999")
        self.assertEqual(2, done.returncode, done.stderr)
        self.assertIn("Visaly needs about 999999999 MB", done.stderr)
        self.assertIn("Free some space", done.stderr)
        self.assertFalse((folder / ".venv").exists())  # nothing half-installed

    def test_an_unknown_option_is_refused(self):
        done = subprocess.run(["bash", str(SCRIPT), "--start-later"], capture_output=True, text=True, timeout=30)
        self.assertEqual(2, done.returncode)
        self.assertIn("Unknown option", done.stderr)

    def test_the_address_visaly_says_it_uses_is_the_one_checked_and_shown(self):
        # another program on 8765 moves Visaly to the next port: the installer follows it
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertIn("grep -oE 'http://127\\.0\\.0\\.1:[0-9]+' \"$log\"", text)
        self.assertIn('Visaly is running: %s', text)


if __name__ == "__main__":
    unittest.main()
