import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_autonomy import FIXTURES, FakeHost

from ja import hosts, onboard, policy, setup
from ja.db import candidate_root
from ja.inputs import read_object


class SetupWizardTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="rolecraft-setup-")
        self.addCleanup(self.directory.cleanup)
        env = patch.dict(os.environ, {"JA_DATA_HOME": self.directory.name, "JA_NO_NOTIFY": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.folder = candidate_root("synthetic", create=True)

    def script(self, replies):
        queue = list(replies)
        asked = []

        def ask(question):
            asked.append(question)
            return queue.pop(0)

        return ask, asked

    def test_guided_setup_reaches_a_confirmed_profile_and_installs_nothing_unasked(self):
        replies = [
            str(FIXTURES / "sources"),  # documents folder
            "Alex Morán",
            "alex@example.com",
            "",
            "Bristol",
            "",
            "english C1",  # invalid language form, asked again
            "en C1",
            "GB IE",
            "London",
            "1",
            "y",
            "",
            "",
            "",
            "GBP 40000",
            "y",
            "y",  # confirm profile
            "y",  # auto-submit consent
            "",  # seeds later
            "n",  # mailbox
            "n",  # background schedule
        ]
        ask, asked = self.script(replies)
        draft = read_object(FIXTURES / "profile.json")
        fake = FakeHost({"compile_profile": [draft]})
        with patch("ja.schedule.install") as install:
            report = setup.run(self.folder, "synthetic", ask=ask, say=lambda *_: None, invoker=fake)
        install.assert_not_called()
        steps = [step["step"] for step in report["steps"]]
        self.assertEqual(["documents", "answers", "profile", "auto_submit", "schedule"], steps)
        checks = report["ready"]["checks"]
        self.assertTrue(checks["profile_confirmed"] and checks["auto_submit_consented"])
        settings = policy.load(self.folder)
        self.assertEqual(["GB", "IE"], settings["targets"]["countries"])
        self.assertEqual({"GBP": 40000}, settings["targets"]["salary_floor"])
        self.assertFalse(settings["digest"]["notify"])
        self.assertEqual("synthetic", (Path(self.directory.name) / ".current").read_text("utf-8"))
        self.assertEqual(2, sum("Languages" in q for q in asked))

    def test_rerun_skips_finished_steps(self):
        onboard.ingest(self.folder, FIXTURES / "sources")
        ask, asked = self.script(["n"] * 40)
        draft = read_object(FIXTURES / "profile.json")
        with self.assertRaises(IndexError):  # stops asking once the scripted replies run out
            setup.run(
                self.folder,
                "synthetic",
                ask=ask,
                say=lambda *_: None,
                invoker=FakeHost({"compile_profile": [draft]}),
            )
        self.assertFalse(any("Folder with your CVs" in q for q in asked))

    def test_declining_the_profile_stops_before_consent(self):
        ask, _ = self.script(
            [
                str(FIXTURES / "sources"),
                "A",
                "a@example.com",
                "",
                "Bristol",
                "",
                "en C1",
                "GB",
                "",
                "1",
                "y",
                "",
                "",
                "",
                "",
                "n",
                "n",
            ]
        )
        draft = read_object(FIXTURES / "profile.json")
        report = setup.run(
            self.folder,
            "synthetic",
            ask=ask,
            say=lambda *_: None,
            invoker=FakeHost({"compile_profile": [draft]}),
        )
        self.assertEqual({"step": "profile", "confirmed": False}, report["steps"][-1])
        self.assertFalse(policy.auto_submit_enabled(self.folder))


class PlanBillingTests(unittest.TestCase):
    def test_api_keys_are_removed_unless_api_billing_is_chosen(self):
        keys = {"ANTHROPIC_API_KEY": "sk-x", "OPENAI_API_KEY": "sk-y", "HOME": "/tmp"}
        with patch.dict(os.environ, keys):
            environment = hosts.plan_environment({"billing": "plan"})
            self.assertNotIn("ANTHROPIC_API_KEY", environment)
            self.assertNotIn("OPENAI_API_KEY", environment)
            self.assertIn("HOME", environment)
            self.assertIn("ANTHROPIC_API_KEY", hosts.plan_environment({"billing": "api"}))
        self.assertEqual("plan", hosts.routing()["billing"])

    def test_invoke_passes_the_plan_environment_to_the_cli(self):
        seen = {}

        def fake_run(command, **kwargs):
            seen.update(kwargs)

            class Done:
                returncode = 0
                stdout = json.dumps({"result": "{}", "is_error": False})
                stderr = ""

            return Done()

        with (
            patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-x"}),
            patch("subprocess.run", fake_run),
        ):
            hosts.invoke("claude", "small", "TASK: x")
        self.assertNotIn("ANTHROPIC_API_KEY", seen["env"])


if __name__ == "__main__":
    unittest.main()
