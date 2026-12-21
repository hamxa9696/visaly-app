"""A newer Visaly reaches people who installed once: the app sees an update in the repository
it was installed from and puts it in place with one button, never cutting a running task and
never touching a copy changed by hand."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ja.web import update


def git(folder, *args):
    subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True,
                   env={"GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com",
                        "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@example.com",
                        "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "HOME": str(folder)})


@unittest.skipUnless(shutil.which("git"), "needs git")
class UpdateCheckTests(unittest.TestCase):
    def setUp(self):
        self.top = Path(tempfile.mkdtemp(prefix="visaly-update-"))
        self.addCleanup(shutil.rmtree, self.top, ignore_errors=True)
        origin, self.mine, self.theirs = self.top / "origin.git", self.top / "mine", self.top / "theirs"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
        subprocess.run(["git", "clone", "-q", str(origin), str(self.theirs)], check=True, capture_output=True)
        git(self.theirs, "checkout", "-q", "-b", "main")
        (self.theirs / "app.txt").write_text("one\n", encoding="utf-8")
        git(self.theirs, "add", "-A")
        git(self.theirs, "commit", "-q", "-m", "one")
        git(self.theirs, "push", "-q", "origin", "main")
        subprocess.run(["git", "clone", "-q", str(origin), str(self.mine)], check=True, capture_output=True)
        patch = mock.patch.object(update, "ROOT", self.mine)
        patch.start()
        self.addCleanup(patch.stop)

    def publish(self, text="two\n"):
        (self.theirs / "app.txt").write_text(text, encoding="utf-8")
        git(self.theirs, "commit", "-q", "-am", "newer")
        git(self.theirs, "push", "-q", "origin", "main")

    def test_nothing_new_offers_nothing(self):
        self.assertEqual({"available": False, "behind": 0, "can_update": False, "why": None}, update.check())

    def test_a_newer_version_is_offered(self):
        self.publish()
        self.assertEqual({"available": True, "behind": 1, "can_update": True, "why": None}, update.check())

    def test_a_copy_changed_by_hand_is_never_updated_by_itself(self):
        self.publish()
        (self.mine / "app.txt").write_text("my own change\n", encoding="utf-8")
        found = update.check()
        self.assertEqual((True, False, "own_changes"), (found["available"], found["can_update"], found["why"]))

    def test_a_copy_with_its_own_commits_is_never_updated_by_itself(self):
        self.publish()
        (self.mine / "mine.txt").write_text("x\n", encoding="utf-8")
        git(self.mine, "add", "-A")
        git(self.mine, "commit", "-q", "-m", "mine")
        self.assertEqual("diverged", update.check()["why"])

    def test_a_folder_not_installed_from_git_is_left_alone(self):
        with mock.patch.object(update, "ROOT", self.top):
            self.assertEqual("not_git", update.check()["why"])

    def test_the_repository_is_asked_at_most_every_few_hours(self):
        with mock.patch.object(update, "check", return_value={"available": False, "behind": 0,
                                                              "can_update": False, "why": None}) as asked:
            update._last.update(at=0.0, status=None)
            update.status()
            update.status()
            self.assertEqual(1, asked.call_count)
            update.status(force=True)
            self.assertEqual(2, asked.call_count)
        update._last.update(at=0.0, status=None)


class UpdateStartTests(unittest.TestCase):
    def tearDown(self):
        update._updating.clear()
        update._last.update(at=0.0, status=None)

    def test_a_running_task_is_never_cut(self):
        with mock.patch.object(update, "busy", return_value=True), \
                mock.patch.object(update, "_apply") as applied:
            began, why = update.start(8765)
        self.assertFalse(began)
        self.assertIn("working on something", why)
        applied.assert_not_called()

    def test_an_update_that_cannot_be_put_in_place_says_why(self):
        found = {"available": True, "behind": 2, "can_update": False, "why": "own_changes"}
        with mock.patch.object(update, "busy", return_value=False), \
                mock.patch.object(update, "check", return_value=found), mock.patch.object(update, "_apply") as applied:
            self.assertEqual((False, "This copy of Visaly has changes of its own, so it is not updated by itself."),
                             update.start(8765))
        applied.assert_not_called()

    def test_an_update_pulls_installs_and_restarts_on_the_same_port(self):
        found = {"available": True, "behind": 1, "can_update": True, "why": None}
        calls = []
        with mock.patch.object(update, "busy", return_value=False), \
                mock.patch.object(update, "check", return_value=found), \
                mock.patch.object(update, "_git", side_effect=lambda *a, **k: calls.append(a) or (0, "")), \
                mock.patch.object(update.subprocess, "run", side_effect=lambda cmd, **k: calls.append(tuple(cmd[1:4]))), \
                mock.patch.object(update, "restart") as restarted, \
                mock.patch.object(update.threading, "Thread", side_effect=lambda target, args, **k: mock.Mock(
                    start=lambda: target(*args))):
            self.assertEqual((True, None), update.start(8790))
        self.assertEqual(("pull", "--ff-only", "--quiet"), calls[0])
        self.assertEqual(("-m", "pip", "install"), calls[1])
        restarted.assert_called_once_with(8790)

    def test_a_failed_pull_keeps_the_running_visaly(self):
        found = {"available": True, "behind": 1, "can_update": True, "why": None}
        with mock.patch.object(update, "busy", return_value=False), \
                mock.patch.object(update, "check", return_value=found), \
                mock.patch.object(update, "_git", return_value=(1, "")), \
                mock.patch.object(update, "restart") as restarted, \
                mock.patch.object(update.threading, "Thread", side_effect=lambda target, args, **k: mock.Mock(
                    start=lambda: target(*args))):
            update.start(8790)
        restarted.assert_not_called()
        self.assertFalse(update._updating.is_set())


if __name__ == "__main__":
    unittest.main()
