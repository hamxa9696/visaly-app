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



@unittest.skipIf(sys.platform == "win32" or not shutil.which("bash") or not shutil.which("git"), "needs bash and git")
class DownloadedZipTests(unittest.TestCase):
    """A copy downloaded as a ZIP (no .git) is connected to the repository, so it can update."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="visaly-zip-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.git = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
                    "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_CONFIG_NOSYSTEM": "1"}

    def repo(self, installer):
        """The public repository, as a local stand-in: main holds this installer and a newer file."""
        origin = self.tmp / "origin"
        origin.mkdir()
        (origin / "install.sh").write_text(installer, encoding="utf-8")
        (origin / "README.md").write_text("newer\n", encoding="utf-8")
        for args in (["init", "-q"], ["checkout", "-q", "-b", "main"], ["add", "."], ["commit", "-q", "-m", "c"]):
            subprocess.run(["git", "-C", str(origin), *args], check=True, env={**os.environ, **self.git})
        return f"file://{origin}"

    def run_zip_copy(self, repo_url):
        folder = self.tmp / "visaly-app-main"  # as unpacked from the ZIP: no .git, an older README
        folder.mkdir()
        shutil.copy(SCRIPT, folder / "install.sh")
        (folder / "README.md").write_text("older\n", encoding="utf-8")
        home = self.tmp / "home"
        home.mkdir()
        done = subprocess.run(  # stops at the disk check, right after connecting the copy
            ["bash", str(folder / "install.sh"), "--no-start"], capture_output=True, text=True, timeout=60,
            env={"PATH": os.environ.get("PATH", ""), "HOME": str(home), "VISALY_REPO": repo_url,
                 "JA_MIN_FREE_MB": "999999999", **self.git})
        return done, folder

    def test_a_downloaded_copy_is_connected_to_the_repository_and_tracks_main(self):
        done, folder = self.run_zip_copy(self.repo(SCRIPT.read_text(encoding="utf-8")))
        self.assertEqual(2, done.returncode, done.stderr)  # the disk check, after connecting
        self.assertIn("Connected: Visaly can now update itself", done.stdout)
        self.assertTrue((folder / ".git").is_dir())
        self.assertEqual("newer\n", (folder / "README.md").read_text(encoding="utf-8"))
        upstream = subprocess.run(["git", "-C", str(folder), "rev-parse", "--abbrev-ref", "@{u}"],
                                  capture_output=True, text=True, env={**os.environ, **self.git})
        self.assertEqual("origin/main", upstream.stdout.strip())  # what the update button asks

    def test_an_older_download_runs_the_newer_installer(self):
        newer = SCRIPT.read_text(encoding="utf-8").replace(
            "set -euo pipefail\n", "set -euo pipefail\necho NEWER-INSTALLER-RAN\n", 1)
        done, _ = self.run_zip_copy(self.repo(newer))
        self.assertIn("NEWER-INSTALLER-RAN", done.stdout)

    def test_offline_the_copy_installs_as_it_is_and_tries_again_next_time(self):
        done, folder = self.run_zip_copy(f"file://{self.tmp / 'nowhere'}")
        self.assertEqual(2, done.returncode, done.stderr)
        self.assertIn("installing this copy as it is", done.stdout)
        self.assertFalse((folder / ".git").exists())
        self.assertEqual("older\n", (folder / "README.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
