"""First-run setup inside the app: a new person reaches a confirmed profile without a terminal,
and a candidate set up earlier is never sent through it again."""

import base64
import json
import os
import smtplib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_autonomy import FIXTURES, FakeHost

from ja import hosts, keystore, onboard, policy
from ja.db import candidate_root, data_root
from ja.inputs import read_object
from ja.web import firstrun, mailer


class Now:
    """Runs a setup thread's work at once."""

    def __init__(self, target, daemon=None):
        self.target = target

    def start(self):
        self.target()


ANSWERS = {"city": "Bristol", "languages": [{"code": "en", "level": "C1"}],
           "target_countries": ["GB", "IE"], "role_families": ["project_delivery"],
           "needs_sponsorship": True, "notice_period": "1 month",
           "salary_floor": {"currency": "GBP", "amount": "40000"}}


class FirstRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="visaly-firstrun-")
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {"JA_DATA_HOME": self.tmp.name, "JA_NO_NOTIFY": "1"})
        env.start()
        self.addCleanup(env.stop)
        writers = mock.patch.object(hosts, "available", return_value={"codex": True, "claude": False})
        writers.start()
        self.addCleanup(writers.stop)
        firstrun._build.update(state="idle", error=None)

    def test_a_new_person_is_walked_through_every_step(self):
        self.assertEqual("start", firstrun.status()["step"])
        with self.assertRaisesRegex(ValueError, "email"):
            firstrun.start("Alex Morán", "not-an-email")
        status = firstrun.start("Alex Morán", "alex@example.com")
        self.assertEqual("alex-moran", status["candidate"])
        self.assertEqual("alex-moran", (data_root() / ".current").read_text("utf-8"))
        # the writer first: the goals step reads the CV with it, and the profile is built by it
        self.assertEqual("writer", status["step"])
        folder = candidate_root("alex-moran")
        settings = policy.load(folder)
        settings["writer"] = "codex"
        policy.save(folder, settings)
        self.assertEqual("documents", firstrun.status()["step"])

        onboard.ingest(folder, FIXTURES / "sources")
        # nothing there reads as a CV: set-up waits for one, and the candidate can say which it is
        self.assertEqual("documents", firstrun.status()["step"])
        from ja.web import vault  # noqa: PLC0415
        vault.set_kind("work-record.txt", "cv")
        self.assertEqual("answers", firstrun.status()["step"])
        with self.assertRaisesRegex(ValueError, "country"):
            firstrun.answers({**ANSWERS, "target_countries": []})
        firstrun.answers({**ANSWERS, "hands_on": False})
        self.assertFalse(policy.load(folder)["dashboard"]["any_role"])  # only their own roles
        settings = policy.load(folder)
        self.assertEqual(["GB", "IE"], settings["targets"]["countries"])
        self.assertEqual({"GBP": 40000}, settings["targets"]["salary_floor"])
        saved = json.loads((onboard.workspace(folder) / onboard.ANSWERS_FILE).read_text("utf-8"))
        self.assertEqual("alex@example.com", saved["email"])  # kept from the first step

        # the questions forms keep asking, checked once
        self.assertEqual("form", firstrun.status()["step"])
        firstrun.form_checked()
        self.assertEqual("profile", firstrun.status()["step"])

        # the first draft is wrong and the writer corrects it: the page hears every stage
        fake = FakeHost({"compile_profile": [{"evidence": "nope"}, read_object(FIXTURES / "profile.json")]})
        seen, real = [], onboard.compile_and_stage

        def spy(*args, progress, **kwargs):
            def hear(stage, detail):
                seen.append((stage, detail, firstrun.status()["build"]["state"]))
                progress(stage, detail)
            return real(*args, progress=hear, **kwargs)

        with mock.patch.object(onboard, "compile_and_stage", spy):
            firstrun.build_profile(runner=Now, invoker=fake)
        self.assertEqual(["reading", "writing", "retrying", "checking"], [s for s, _, _ in seen])
        self.assertEqual({"running"}, {state for _, _, state in seen})
        self.assertIn("1 document", seen[1][1])
        self.assertIn("try 2 of 3", seen[2][1])
        status = firstrun.status()
        self.assertEqual("done", status["build"]["state"])
        self.assertEqual("codex", status["build"]["writer"])
        self.assertIsInstance(status["build"]["elapsed"], int)
        self.assertGreaterEqual(status["build"]["now"], status["build"]["started"])
        self.assertTrue(status["draft"]["roles"])
        with self.assertRaisesRegex(ValueError, "changed"):
            firstrun.confirm("0" * 64)
        firstrun.confirm(status["draft"]["digest"])

        # what Visaly knows: organised from the documents (queued at once), then confirmed;
        # until then nothing is written, and the candidate is told why rather than six failures
        from ja.web import tasks  # noqa: PLC0415
        from ja.writer import kb  # noqa: PLC0415

        status = firstrun.status()
        self.assertEqual("knowledge", status["step"])
        self.assertEqual("missing", status["knowledge"])
        with tasks.state.db() as connection:
            self.assertTrue(connection.execute("SELECT 1 FROM web_tasks WHERE kind='kb'").fetchone())
        path = folder / "writer" / "kb.yaml"
        path.parent.mkdir(exist_ok=True)
        kb.save(path, {"version": 1, "facts": [{"id": "F1", "text": "Led delivery."}],
                       "stories": [], "values": [], "motivation": [], "inferences": []})
        self.assertEqual("unconfirmed", firstrun.status()["knowledge"])
        self.assertTrue(any("what Visaly knows" in gap for gap in firstrun.apply_gap(folder)))
        kb.confirm(path)

        self.assertEqual("sending", firstrun.status()["step"])
        status = firstrun.sending(False)
        self.assertTrue(status["done"])
        self.assertFalse(policy.auto_submit_enabled(folder))
        data = policy.load(folder)  # finished before the form step existed: not asked again
        data["setup"].pop("form_checked")
        policy.save(folder, data)
        self.assertTrue(firstrun.status()["done"])
        with tasks.state.db() as connection:  # set-up done: the first job search started by itself
            self.assertTrue(connection.execute("SELECT 1 FROM web_tasks WHERE kind='daily'").fetchone())

    def test_no_writer_installed_says_what_to_do(self):
        firstrun.start("Sam Lee", "sam@example.com")
        with mock.patch.object(hosts, "available", return_value={"codex": False, "claude": False}):
            self.assertFalse(firstrun.status()["writers"]["codex"])
            with self.assertRaisesRegex(ValueError, "Install Codex or Claude"):
                firstrun.build_profile(runner=Now)

    def test_a_candidate_set_up_earlier_goes_straight_to_the_app(self):
        folder = candidate_root("earlier", create=True)
        onboard.ingest(folder, FIXTURES / "sources")
        path = Path(self.tmp.name) / "answers.json"
        path.write_text(json.dumps({"name": "Earl", "email": "e@example.com", "city": "Leeds",
                                    "languages": {"en": "C2"}, "target_countries": ["GB"],
                                    "role_families": ["project_delivery"]}), "utf-8")
        onboard.record_answers(folder, path)
        fake = FakeHost({"compile_profile": [read_object(FIXTURES / "profile.json")]})
        staged = onboard.compile_and_stage(folder, invoker=fake)
        from ja import workflow
        from ja.db import transaction

        with transaction(folder) as connection:
            workflow.confirm(connection, staged["digest"])
        (data_root() / ".current").write_text("earlier", "utf-8")
        self.assertTrue(firstrun.status()["done"])  # no writer or sending step asked again

    def test_slug(self):
        self.assertEqual("jose-nunez", firstrun.slug("José Núñez"))
        self.assertEqual("candidate", firstrun.slug("李雷"))


class EmailOnWindowsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "applications"
        (self.root / "A1").mkdir(parents=True)
        (self.root / "A1" / "cv.pdf").write_bytes(b"%PDF-1.4")
        self.email = {"to": "jobs@example.ca", "subject": "Application for Coordinator",
                      "body": "Dear team,\n\nPlease find my CV attached.",
                      "attachments": [str(self.root / "A1" / "cv.pdf"), "/etc/passwd"]}

    def test_send_goes_through_the_candidates_mailbox_with_the_stored_app_password(self):
        client = mock.MagicMock()
        client.__enter__.return_value = client
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(mailer, "_sender", return_value="cand@gmail.com"), \
                mock.patch.object(keystore, "_windows_read", return_value="app-pass"), \
                mock.patch.dict(os.environ, {}, clear=False), \
                mock.patch.object(mailer.ssl, "create_default_context"), \
                mock.patch.object(smtplib, "SMTP_SSL", return_value=client) as ssl_client:
            os.environ.pop("ROLECRAFT_IMAP_PASSWORD", None)
            mailer.check()
            mailer.send(self.email, self.root)
        self.assertEqual(("smtp.gmail.com", 465), ssl_client.call_args[0])
        client.login.assert_called_once_with("cand@gmail.com", "app-pass")
        sent = client.send_message.call_args[0][0]
        self.assertEqual("jobs@example.ca", sent["To"])
        names = [part.get_filename() for part in sent.iter_attachments()]
        self.assertEqual(["cv.pdf"], names)  # nothing outside the applications folder

    def test_without_an_app_password_sending_says_what_to_set_up(self):
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(mailer, "_sender", return_value="cand@gmail.com"), \
                mock.patch.object(keystore, "_windows_read", return_value=None), \
                mock.patch.dict(os.environ, {"ROLECRAFT_IMAP_PASSWORD": ""}), \
                self.assertRaisesRegex(RuntimeError, "Credential Manager"):
            mailer.check()

    def test_draft_opens_in_the_computers_mail_program(self):
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(mailer, "_sender", return_value="cand@example.org"), \
                mock.patch.object(mailer, "_show_attachments"), \
                mock.patch.object(mailer, "_open_file") as opened:
            mailer.open_draft(self.email, self.root)
        path = opened.call_args[0][0]
        text = path.read_bytes().decode("utf-8", "replace")
        self.assertIn("X-Unsent: 1", text)
        self.assertIn("cv.pdf", text)
        self.assertEqual("outbox", path.parent.name)

    def mac(self, outbox):
        """Mail on a Mac whose Outbox keeps the email `outbox` times when asked."""
        said = []

        def run(script):
            said.append(script)
            if "email addresses of every account" in script:
                return "cand@gmail.com, other@example.com"
            if "messages of outbox" in script:
                return "1" if sum("messages of outbox" in s for s in said) <= outbox else "0"
            return ""
        return said, run

    def test_mac_keeps_the_mail_app_and_sends_from_the_candidate_s_address(self):
        said, run = self.mac(outbox=1)  # still there at the first look, gone at the next
        with mock.patch.object(sys, "platform", "darwin"), \
                mock.patch.object(mailer, "_sender", return_value="cand@gmail.com"), \
                mock.patch.object(mailer.mail, "imap_for", return_value=None), \
                mock.patch.object(mailer, "_run", side_effect=run), \
                mock.patch("time.sleep"):
            mailer.send(self.email, self.root)
        sent = next(s for s in said if "outgoing message" in s)
        self.assertIn('tell application "Mail"', sent)
        self.assertIn('sender:"cand@gmail.com"', sent)

    def test_an_email_left_in_mail_s_outbox_is_not_sent(self):
        # six applications stayed in Mail's Outbox and were recorded as sent (2026-12-24)
        _said, run = self.mac(outbox=99)
        with mock.patch.object(sys, "platform", "darwin"), \
                mock.patch.object(mailer, "_sender", return_value="nobody@example.org"), \
                mock.patch.object(mailer.mail, "imap_for", return_value=None), \
                mock.patch.object(mailer, "_run", side_effect=run), \
                mock.patch("time.sleep"), \
                self.assertRaisesRegex(RuntimeError, "still waiting in Mail's Outbox"):
            mailer.send(self.email, self.root)


class LinuxTests(unittest.TestCase):
    def test_desktop_keyring_through_secret_tool(self):
        def which(name):
            return "/usr/bin/secret-tool" if name == "secret-tool" else None

        done = mock.Mock(returncode=0, stdout="key\n")
        with mock.patch.object(sys, "platform", "linux"), mock.patch("shutil.which", which), \
                mock.patch("subprocess.run", return_value=done) as run:
            self.assertEqual("key", keystore.get("visaly-adzuna", "app_id"))
            self.assertIn("secret-tool store", keystore.store_command("rolecraft-imap", "a@b.c"))
        self.assertEqual(["secret-tool", "lookup", "service", "visaly-adzuna", "account", "app_id"],
                         run.call_args[0][0])

    def test_notification_and_memory(self):
        from ja import desktop

        runner = mock.Mock(return_value=mock.Mock(returncode=0))
        meminfo = "MemTotal:       16000000 kB\nMemAvailable:    4000000 kB\n"
        with mock.patch.object(sys, "platform", "linux"), \
                mock.patch("shutil.which", return_value="/usr/bin/notify-send"), \
                mock.patch.object(desktop, "_meminfo", return_value=meminfo), \
                mock.patch.dict(os.environ, {"JA_NO_NOTIFY": ""}):
            self.assertTrue(desktop.notify("Visaly", "hello", runner=runner))
            self.assertEqual(25, desktop.free_percent())
        self.assertEqual("notify-send", runner.call_args[0][0][0])


if __name__ == "__main__":
    unittest.main()
