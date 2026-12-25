"""The Windows branches, run on any computer with sys.platform patched to "win32" and the
Windows-only parts (msvcrt, Credential Manager, schtasks, PowerShell) replaced by mocks."""

import os
import subprocess
import sys
import tempfile
import textwrap
import types
import unittest
from pathlib import Path
from unittest import mock

from ja import db, desktop, digest, hosts, keystore, mail, render, schedule

WIN = mock.patch.object(sys, "platform", "win32")
SRC = Path(__file__).resolve().parents[1] / "src"


def done(code=0, out="", err=""):
    return subprocess.CompletedProcess([], code, out, err)


class ImportsTests(unittest.TestCase):
    def test_no_module_needs_a_unix_only_module_to_import(self):
        script = textwrap.dedent("""
            import importlib, pkgutil, sys
            for name in ("fcntl", "termios", "pwd", "grp", "resource", "tty", "pty", "syslog"):
                sys.modules[name] = None  # import of these now fails, as on Windows
            import ja
            bad = []
            for info in pkgutil.walk_packages(ja.__path__, "ja."):
                if info.name == "ja.__main__":
                    continue
                try:
                    importlib.import_module(info.name)
                except ImportError as error:
                    bad.append(f"{info.name}: {error}")
            print("\\n".join(bad))
            sys.exit(1 if bad else 0)
        """)
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                                env={**os.environ, "PYTHONPATH": str(SRC)}, timeout=300)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr[-2000:])


class LockTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {"JA_DATA_HOME": self.tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def fake_msvcrt(self, fails):
        calls = []

        def locking(fileno, mode, size):
            calls.append((mode, size))
            if fails:
                raise PermissionError(13, "Permission denied")

        return types.SimpleNamespace(LK_NBLCK=2, locking=locking), calls

    def test_windows_lock_is_taken_without_waiting(self):
        fake, calls = self.fake_msvcrt(fails=False)
        with WIN, mock.patch.dict(sys.modules, {"msvcrt": fake}), db.exclusive():
            pass
        self.assertEqual([(2, 1)], calls)

    def test_windows_lock_held_elsewhere_is_busy(self):
        fake, _ = self.fake_msvcrt(fails=True)
        with WIN, mock.patch.dict(sys.modules, {"msvcrt": fake}), \
                self.assertRaises(db.Busy):
            with db.exclusive():
                self.fail("the lock was held by another process")

    def test_unix_lock_still_uses_flock(self):
        if sys.platform == "win32":
            self.skipTest("flock exists only on macOS and Linux")
        with db.exclusive():
            pid = os.fork() if hasattr(os, "fork") else None
            if pid == 0:  # a second process cannot take it
                try:
                    with db.exclusive():
                        os._exit(0)
                except db.Busy:
                    os._exit(7)
            if pid:
                _, status = os.waitpid(pid, 0)
                self.assertEqual(7, os.waitstatus_to_exitcode(status))


class KeystoreTests(unittest.TestCase):
    def test_windows_reads_credential_manager_by_service_and_account(self):
        with WIN, mock.patch.object(keystore, "_windows_read", return_value="app-pass") as read:
            self.assertEqual("app-pass", keystore.get("rolecraft-imap", "c@example.com"))
            self.assertTrue(keystore.has("rolecraft-imap", "c@example.com"))
        read.assert_called_with("rolecraft-imap:c@example.com")

    def test_windows_missing_credential(self):
        with WIN, mock.patch.object(keystore, "_windows_read", side_effect=OSError("no")):
            self.assertIsNone(keystore.get("rolecraft-openai"))
            self.assertFalse(keystore.has("rolecraft-openai"))

    def test_windows_store_command_is_cmdkey_and_asks_for_the_password_itself(self):
        with WIN:
            command = keystore.store_command("rolecraft-imap", "c@example.com")
            self.assertEqual("Windows Credential Manager", keystore.store_name())
        self.assertEqual('cmdkey /generic:"rolecraft-imap:c@example.com" /user:"c@example.com" /pass',
                         command)
        self.assertNotIn("/pass:", command)  # the password is never on the command line

    def test_mac_keeps_the_keychain(self):
        with mock.patch.object(sys, "platform", "darwin"), \
                mock.patch("shutil.which", return_value="/usr/bin/security"), \
                mock.patch("subprocess.run", return_value=done(0, "secret\n")) as run:
            self.assertEqual("secret", keystore.get("visaly-adzuna", "app_id", timeout=5))
            self.assertEqual('security add-generic-password -U -s rolecraft-imap -a "a@b.c" -w',
                             keystore.store_command("rolecraft-imap", "a@b.c"))
        self.assertEqual(["security", "find-generic-password", "-s", "visaly-adzuna", "-a",
                          "app_id", "-w"], run.call_args[0][0])


class MailTests(unittest.TestCase):
    def test_imap_password_comes_from_credential_manager_on_windows(self):
        with WIN, mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(keystore, "_windows_read", return_value="app-pass"):
            self.assertTrue(mail.has_secret("c@gmail.com"))
            self.assertEqual("app-pass", mail.secret("c@gmail.com"))
            self.assertEqual("imap.gmail.com", mail.imap_for("c@gmail.com")["host"])

    def test_no_password_on_windows_names_credential_manager(self):
        with WIN, mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(keystore, "_windows_read", return_value=None), \
                self.assertRaisesRegex(ValueError, "MAIL_NO_PASSWORD.*Credential Manager"):
            mail.secret("c@gmail.com")

    def test_mail_app_is_not_read_on_windows(self):
        runner = mock.Mock()
        with WIN, self.assertRaisesRegex(ValueError, "MAIL_APP: .*only on a Mac"):
            mail.fetch_mailapp(None, runner=runner)
        runner.assert_not_called()

    def test_mail_app_is_not_driven_on_windows(self):
        from ja.web import mailer

        with WIN:
            self.assertFalse(mailer.mail_app())

    def test_the_email_s_pdfs_are_shown_in_file_explorer(self):
        # the new Outlook opens a saved email as a received message: the PDFs are one drag away
        from ja import desktop
        from ja.web import mailer

        root = Path(tempfile.mkdtemp())
        cv = root / "APP-1" / "named" / "CV.pdf"
        cv.parent.mkdir(parents=True)
        cv.write_bytes(b"%PDF")
        with WIN, mock.patch.object(desktop, "reveal") as reveal:
            mailer._show_attachments({"attachments": [str(cv)]}, root.resolve())  # noqa: SLF001
        reveal.assert_called_once_with(cv.resolve())

    def test_with_an_app_password_the_email_goes_to_the_mailbox_s_drafts_attached(self):
        # no dragging: the draft in the mailbox already carries the CV and cover letter
        from email import message_from_bytes
        from email.policy import default

        from ja.web import mailer

        root = Path(tempfile.mkdtemp())
        cv = root / "APP-1" / "named" / "CV.pdf"
        cv.parent.mkdir(parents=True)
        cv.write_bytes(b"%PDF")
        client = mock.Mock()
        client.list.return_value = ("OK", [b'(\\HasNoChildren) "/" "INBOX"',
                                           b'(\\HasNoChildren \\Drafts) "/" "[Gmail]/Drafts"'])
        client.append.return_value = ("OK", [b""])
        settings = {"host": "imap.gmail.com", "port": 993, "user": "a@example.com", "folder": "INBOX"}
        email = {"to": "hr@example.com", "subject": "Application", "body": "Hello",
                 "attachments": [str(cv)]}
        with WIN, mock.patch.object(mailer, "_sender", return_value="a@example.com"), \
                mock.patch.object(mail, "imap_for", return_value=settings), \
                mock.patch.object(mail, "connect", return_value=client), \
                mock.patch("ja.desktop.browse") as browser, \
                mock.patch.object(mailer, "_open_file") as eml:
            self.assertEqual("drafts", mailer.open_draft(email, root))
        folder, flags, _, raw = client.append.call_args.args
        self.assertEqual('"[Gmail]/Drafts"', folder)
        self.assertIn("\\Draft", flags)
        sent = message_from_bytes(raw, policy=default)
        self.assertEqual(["CV.pdf"], [p.get_filename() for p in sent.iter_attachments()])
        self.assertIn("mail.google.com", browser.call_args.args[0])
        eml.assert_not_called()

    def test_a_mac_without_an_app_password_or_gmail_opens_the_email_in_mail(self):
        from ja.web import mailer

        root = Path(tempfile.mkdtemp())
        with mock.patch.object(sys, "platform", "darwin"), \
                mock.patch.object(mailer, "_sender", return_value="a@example.org"), \
                mock.patch.object(mail, "imap_for", return_value=None), \
                mock.patch.object(mailer, "_run", return_value="") as run, \
                mock.patch.object(mail, "connect") as connect:
            self.assertEqual("mail", mailer.open_draft(
                {"to": "hr@example.com", "subject": "S", "body": "B", "attachments": []}, root))
        self.assertIn('tell application "Mail"', run.call_args.args[0])
        connect.assert_not_called()


class GmailTests(unittest.TestCase):
    """The email opens in Gmail itself for a Gmail address, on a Mac as on Windows (it opened
    in the Mail app on a Mac, whose Outbox kept six applications)."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        cv = self.root / "APP-1" / "named" / "CV.pdf"
        cv.parent.mkdir(parents=True)
        cv.write_bytes(b"%PDF")
        self.email = {"to": "hr@example.com", "subject": "Application – Coordinator",
                      "body": "Dear team,\nHello", "attachments": [str(cv)]}

    def test_with_an_app_password_a_mac_saves_it_in_the_mailbox_s_drafts_too(self):
        from ja.web import mailer

        client = mock.Mock()
        client.list.return_value = ("OK", [b'(\\HasNoChildren \\Drafts) "/" "[Gmail]/Drafts"'])
        client.append.return_value = ("OK", [b""])
        settings = {"host": "imap.gmail.com", "port": 993, "user": "a@gmail.com", "folder": "INBOX"}
        with mock.patch.object(sys, "platform", "darwin"), \
                mock.patch.object(mailer, "_sender", return_value="a@gmail.com"), \
                mock.patch.object(mail, "imap_for", return_value=settings), \
                mock.patch.object(mail, "connect", return_value=client), \
                mock.patch("ja.desktop.browse") as browser, \
                mock.patch.object(mailer, "_run") as mail_app:
            self.assertEqual("drafts", mailer.open_draft(self.email, self.root))
        self.assertIn("mail.google.com", browser.call_args.args[0])
        mail_app.assert_not_called()

    def test_gmail_without_an_app_password_opens_gmail_written_with_the_pdfs_shown(self):
        from urllib.parse import parse_qs, urlsplit

        from ja import desktop
        from ja.web import mailer

        for system in ("darwin", "win32"):
            with self.subTest(system), mock.patch.object(sys, "platform", system), \
                    mock.patch.object(mailer, "_sender", return_value="a@gmail.com"), \
                    mock.patch.object(mail, "imap_for", return_value=None), \
                    mock.patch("ja.desktop.browse") as browser, \
                    mock.patch.object(desktop, "reveal") as reveal, \
                    mock.patch.object(mailer, "_run") as mail_app:
                self.assertEqual("compose", mailer.open_draft(self.email, self.root))
                url = urlsplit(browser.call_args.args[0])
                fields = parse_qs(url.query)
                self.assertEqual("mail.google.com", url.netloc)
                self.assertEqual((["hr@example.com"], ["Application – Coordinator"],
                                  ["Dear team,\nHello"], ["a@gmail.com"]),
                                 (fields["to"], fields["su"], fields["body"], fields["authuser"]))
                reveal.assert_called_once()
                mail_app.assert_not_called()

    def test_automatic_sends_go_from_the_mailbox_itself_on_a_mac(self):
        from ja.web import mailer

        with mock.patch.object(sys, "platform", "darwin"), \
                mock.patch.object(mailer, "_sender", return_value="a@gmail.com"), \
                mock.patch.object(mail, "imap_for", return_value={"host": "imap.gmail.com"}), \
                mock.patch.object(mailer, "_smtp_send") as smtp, \
                mock.patch.object(mailer, "_run") as mail_app:
            mailer.send(self.email, self.root)
        self.assertEqual("a@gmail.com", smtp.call_args.args[1])
        mail_app.assert_not_called()


class ChromeTests(unittest.TestCase):
    """The mailbox opens in Chrome, where the candidate is signed in, not in Safari."""

    def test_a_mac_with_chrome_opens_it_there(self):
        from ja import desktop

        runner = mock.Mock(return_value=mock.Mock(returncode=0))
        with mock.patch.object(sys, "platform", "darwin"), \
                mock.patch.object(os.path, "isdir", return_value=True):
            self.assertEqual("chrome", desktop.browse("https://mail.google.com/", runner=runner))
        self.assertEqual(["/usr/bin/open", "-a", "Google Chrome", "https://mail.google.com/"],
                         runner.call_args.args[0])

    def test_windows_with_chrome_opens_it_there(self):
        from ja import desktop

        with WIN, mock.patch.object(desktop, "_chrome_windows", return_value=r"C:\Chrome\chrome.exe"), \
                mock.patch.object(desktop.subprocess, "Popen") as popen:
            self.assertEqual("chrome", desktop.browse("https://mail.google.com/"))
        self.assertEqual([r"C:\Chrome\chrome.exe", "https://mail.google.com/"], popen.call_args.args[0])

    def test_without_chrome_the_default_browser(self):
        from ja import desktop

        opener = mock.Mock()
        with WIN, mock.patch.object(desktop, "_chrome_windows", return_value=None):
            self.assertEqual("default", desktop.browse("https://x.example/", opener=opener))
        opener.assert_called_once_with("https://x.example/")


class EmailConnectTests(unittest.TestCase):
    """Settings > Your email: the steps for the candidate's provider and computer, and a check
    that says in plain words what went wrong."""

    def status(self, system, address="cand@gmail.com", stored=False):
        from ja.web import emailsetup, inbox

        platform = mock.patch.object(sys, "platform", "win32") if system == "windows" else \
            mock.patch.object(sys, "platform", "darwin")
        with platform, mock.patch.object(inbox, "_address", return_value=address), \
                mock.patch.object(emailsetup.state, "folder", return_value=Path(tempfile.mkdtemp())), \
                mock.patch.object(mail, "has_secret", return_value=stored), \
                mock.patch.object(mail, "mailapp_available", return_value=system == "mac"):
            return emailsetup.status()

    def test_each_computer_gets_its_own_line_and_the_provider_s_pages(self):
        mac, win = self.status("mac"), self.status("windows")
        self.assertIn("security add-generic-password", mac["command"])
        self.assertIn("cmdkey", win["command"])
        for info in (mac, win):
            self.assertIn("cand@gmail.com", info["command"])
            self.assertEqual("https://myaccount.google.com/apppasswords",
                             info["provider_info"]["app_passwords"])
        self.assertEqual(("mac", "windows"), (mac["system"], win["system"]))
        self.assertEqual("outlook", self.status("mac", "a@hotmail.com")["provider"])
        self.assertIsNone(self.status("mac", "a@northwind.example")["provider"])

    def test_the_check_says_what_went_wrong(self):
        import imaplib

        from ja.web import emailsetup

        def refused(message):
            def connect(settings):
                raise imaplib.IMAP4.error(message)
            return connect
        base = {"address": "cand@gmail.com", "provider": "gmail"}
        with mock.patch.object(emailsetup, "status", return_value=base), \
                mock.patch.object(mail, "imap_for", return_value={"host": "imap.gmail.com"}):
            wrong = emailsetup.test(connect=refused("[AUTHENTICATIONFAILED] Invalid credentials"))
            normal = emailsetup.test(connect=refused("Application-specific password required"))
            client = mock.Mock()
            client.list.return_value = ("OK", [b'(\\Drafts) "/" "[Gmail]/Drafts"'])
            good = emailsetup.test(connect=lambda settings: client)
        self.assertIn("offline", emailsetup.explain(OSError(51, "Network is unreachable")))
        self.assertIn("missing letter", wrong["error"])
        self.assertIn("normal password", normal["error"])
        self.assertEqual({"ok": True, "drafts": "[Gmail]/Drafts"}, good)
        client.logout.assert_called_once()
        with mock.patch.object(emailsetup, "status", return_value=base), \
                mock.patch.object(mail, "imap_for", return_value=None):
            self.assertIn("step 3", emailsetup.test()["error"])


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {"JA_DATA_HOME": self.tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.folder = Path(self.tmp.name) / "candidates" / "synthetic"
        self.folder.mkdir(parents=True)

    def test_dry_run_describes_one_daily_trigger_per_time(self):
        with WIN:
            plan = schedule.install("synthetic", self.folder, {}, dry_run=True)
        self.assertEqual("taskschd", plan["scheduler"])
        self.assertEqual("Rolecraft\\synthetic", plan["task"])
        self.assertEqual(4, plan["xml"].count("<CalendarTrigger>"))
        self.assertIn("T07:00:00", plan["xml"])
        self.assertIn("<LogonType>InteractiveToken</LogonType>", plan["xml"])
        self.assertIn("-X utf8", plan["xml"])
        self.assertFalse((Path(self.tmp.name) / "schedule").exists())

    def test_install_status_and_remove_use_schtasks(self):
        calls = []

        def fake(args, **kwargs):
            calls.append(args)
            if args[1] == "/Create":
                definition = Path(args[args.index("/XML") + 1])
                self.assertTrue(definition.read_text("utf-16").startswith("<?xml"))
            return done()

        with WIN, mock.patch("subprocess.run", side_effect=fake):
            result = schedule.install("synthetic", self.folder, {"schedule": {"slots": ["09:30"]}})
            launcher = Path(self.tmp.name) / "schedule" / "synthetic.py"
            text = launcher.read_text("utf-8")
            self.assertIn("'run', '--candidate', 'synthetic'", text)
            self.assertIn(self.tmp.name.replace("\\", "\\\\"), text)
            self.assertFalse(launcher.with_suffix(".xml").exists())  # the definition is tidied
            compile(text, str(launcher), "exec")
            self.assertEqual("taskschd", result["scheduler"])
            self.assertTrue(schedule.status("synthetic", {})["installed"])
            schedule.uninstall("synthetic")
            self.assertFalse(launcher.exists())
        self.assertEqual(["schtasks", "/Create", "/TN", "Rolecraft\\synthetic", "/XML"],
                         calls[0][:5])
        self.assertEqual(["schtasks", "/Query", "/TN", "Rolecraft\\synthetic"], calls[1])
        self.assertEqual(["schtasks", "/Delete", "/TN", "Rolecraft\\synthetic", "/F"], calls[2])

    def test_a_refused_schedule_is_reported(self):
        with WIN, mock.patch("subprocess.run", return_value=done(1, "", "Access is denied.")), \
                self.assertRaisesRegex(ValueError, "Access is denied"):
            schedule.install("synthetic", self.folder, {})


class DesktopTests(unittest.TestCase):
    def test_visaly_restarted_after_an_update_outlives_the_old_one_on_windows(self):
        # its own process group and no console: closing the old Visaly's window keeps it running
        with WIN:
            self.assertEqual({"creationflags": 0x00000008 | 0x00000200}, desktop.detached())
        with mock.patch.object(sys, "platform", "darwin"):
            self.assertEqual({"start_new_session": True}, desktop.detached())

    def test_windows_notification_is_a_powershell_toast_with_text_as_data(self):
        runner = mock.Mock(return_value=done())
        with WIN, mock.patch.dict(os.environ, {}, clear=False), \
                mock.patch("shutil.which", return_value=r"C:\Windows\powershell.exe"):
            os.environ.pop("JA_NO_NOTIFY", None)
            self.assertTrue(desktop.notify("Rolecraft", "3 replies'; rm -rf", runner=runner))
        args, kwargs = runner.call_args
        self.assertNotIn("rm -rf", " ".join(args[0]))  # never inside the script
        self.assertEqual("3 replies'; rm -rf", kwargs["env"]["VISALY_TEXT"])
        self.assertEqual(desktop.NO_WINDOW, kwargs["creationflags"])

    def test_no_notification_without_powershell(self):
        with WIN, mock.patch("shutil.which", return_value=None), \
                mock.patch("os.path.isfile", return_value=False), \
                mock.patch.dict(os.environ, {"JA_NO_NOTIFY": ""}):
            self.assertFalse(desktop.notify("Rolecraft", "hello"))

    def test_powershell_found_in_its_fixed_home_when_path_lacks_it(self):
        # on a real PC its folder was missing from PATH: the form window was never brought to
        # the front and notifications never showed
        home = os.path.join(r"D:\Win", "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
        with WIN, mock.patch("shutil.which", return_value=None), \
                mock.patch.dict(os.environ, {"SystemRoot": r"D:\Win"}), \
                mock.patch("os.path.isfile", side_effect=lambda p: p == home):
            self.assertEqual(home, desktop.powershell())

    def test_certificates_are_checked_by_windows_itself(self):
        # Python alone cannot fetch a chain's missing middle certificate, which ind.nl leaves out
        fake = types.SimpleNamespace(inject_into_ssl=mock.Mock())
        with WIN, mock.patch.dict(sys.modules, {"truststore": fake}):
            self.assertTrue(desktop.trust_windows())
        fake.inject_into_ssl.assert_called_once()
        with mock.patch.object(sys, "platform", "darwin"), mock.patch.dict(sys.modules, {"truststore": fake}):
            self.assertFalse(desktop.trust_windows())
        fake.inject_into_ssl.assert_called_once()
        with WIN, mock.patch.dict(sys.modules, {"truststore": None}):
            self.assertFalse(desktop.trust_windows())  # an older install without it still runs

    def test_a_saved_answer_waits_while_the_old_file_is_open(self):
        # Windows refuses to swap a file another thread is reading: the answer bank, while a
        # form's next question saves to it. Tried again there; never waits on a Mac.
        refused = PermissionError(13, "The process cannot access the file")
        swap = mock.Mock(side_effect=[refused, refused, None])
        with WIN, mock.patch.object(os, "replace", swap), mock.patch.object(desktop.time, "sleep"):
            desktop.replace("bank.tmp", "bank.json")
        self.assertEqual(3, swap.call_count)
        swap = mock.Mock(side_effect=refused)
        with mock.patch.object(sys, "platform", "darwin"), mock.patch.object(os, "replace", swap):
            with self.assertRaises(PermissionError):
                desktop.replace("bank.tmp", "bank.json")
        self.assertEqual(1, swap.call_count)

    def test_visalys_browser_is_looked_for_in_its_own_folder_first(self):
        # in %LOCALAPPDATA% an install by a Microsoft Store app (Codex, Claude) landed in that
        # app's private copy: Visaly could not find the browser, or Windows would not start it
        with tempfile.TemporaryDirectory() as prefix:
            os.mkdir(os.path.join(prefix, "ms-playwright"))
            with WIN, mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("PLAYWRIGHT_BROWSERS_PATH", None)
                self.assertEqual(os.path.join(prefix, "ms-playwright"), desktop.browsers_here(prefix))
                self.assertEqual(os.path.join(prefix, "ms-playwright"),
                                 os.environ["PLAYWRIGHT_BROWSERS_PATH"])

    def test_a_chosen_browser_folder_and_other_systems_are_left_alone(self):
        with tempfile.TemporaryDirectory() as prefix:
            os.mkdir(os.path.join(prefix, "ms-playwright"))
            with WIN, mock.patch.dict(os.environ, {"PLAYWRIGHT_BROWSERS_PATH": r"D:\mine"}):
                self.assertIsNone(desktop.browsers_here(prefix))
                self.assertEqual(r"D:\mine", os.environ["PLAYWRIGHT_BROWSERS_PATH"])
            with mock.patch.object(sys, "platform", "darwin"), mock.patch.dict(os.environ, {}):
                os.environ.pop("PLAYWRIGHT_BROWSERS_PATH", None)
                self.assertIsNone(desktop.browsers_here(prefix))
                self.assertNotIn("PLAYWRIGHT_BROWSERS_PATH", os.environ)

    def test_browser_processes_are_listed_through_powershell_by_full_path(self):
        from ja.web import handoff  # noqa: PLC0415

        shell = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        with WIN, mock.patch.object(desktop, "powershell", return_value=shell), \
                mock.patch("subprocess.run", return_value=done(0, "42 chrome.exe --x\n")) as run:
            self.assertEqual([(42, "chrome.exe --x")], handoff._processes())
        self.assertEqual(shell, run.call_args[0][0][0])
        self.assertEqual("utf-8", run.call_args[1]["encoding"])

    def test_digest_notify_goes_through_desktop(self):
        with mock.patch.object(desktop, "notify", return_value=True) as notify:
            self.assertTrue(digest.notify("hello"))
        notify.assert_called_once_with("Rolecraft", "hello")

    def test_reveal_opens_file_explorer_on_windows(self):
        runner = mock.Mock()
        with WIN:
            desktop.reveal(r"C:\My files\cv.pdf", runner=runner)
        # explorer reads the quotes itself: /select,"path", not "/select,path" (Documents opened)
        self.assertEqual(r'explorer /select,"C:\My files\cv.pdf"', runner.call_args[0][0])

    def test_memory_on_windows(self):
        gib = 2**30
        with WIN, mock.patch.object(desktop, "_windows_memory", return_value=(8 * gib, 2 * gib)):
            self.assertEqual(8, desktop.total_gb())
            self.assertEqual(25, desktop.free_percent())
        with WIN, mock.patch.object(desktop, "_windows_memory", side_effect=OSError):
            self.assertEqual(0, desktop.total_gb())
            self.assertIsNone(desktop.free_percent())

    def test_utf8_rerun_only_on_windows_outside_utf8_mode(self):
        runner = mock.Mock(return_value=3)
        with mock.patch.object(sys, "platform", "darwin"):
            self.assertIsNone(desktop.utf8_rerun("ja", ["status"], runner=runner))
        flags = types.SimpleNamespace(utf8_mode=0)
        with WIN, mock.patch.object(sys, "flags", flags), \
                mock.patch.dict(os.environ, {"JA_UTF8_RERUN": ""}):
            self.assertEqual(3, desktop.utf8_rerun("ja", ["status"], runner=runner))
        args, kwargs = runner.call_args
        self.assertEqual([sys.executable, "-X", "utf8", "-m", "ja", "status"], args[0])
        self.assertEqual("1", kwargs["env"]["JA_UTF8_RERUN"])
        with WIN, mock.patch.object(sys, "flags", types.SimpleNamespace(utf8_mode=1)):
            self.assertIsNone(desktop.utf8_rerun("ja", [], runner=runner))


class BrowserTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_windows_chrome_locations_are_found(self):
        env = {"PROGRAMFILES": r"C:\Program Files", "PROGRAMFILES(X86)": r"C:\Program Files (x86)",
               "LOCALAPPDATA": str(self.root)}
        with WIN, mock.patch.dict(os.environ, env):
            places = render.installed_chrome()
        self.assertIn(str(Path(r"C:\Program Files (x86)") / "Google" / "Chrome" / "Application"
                          / "chrome.exe"), places)
        self.assertIn(str(self.root / "Google" / "Chrome" / "Application" / "chrome.exe"), places)
        with mock.patch.object(sys, "platform", "darwin"):
            self.assertEqual(render.INSTALLED_CHROME, render.installed_chrome())

    def test_a_hung_print_is_stopped_with_taskkill_on_windows(self):
        process = mock.Mock(pid=4321)
        with WIN, mock.patch("subprocess.run") as run:
            render.kill_tree(process)
        self.assertEqual(["taskkill", "/T", "/F", "/PID", "4321"], run.call_args[0][0])
        process.kill.assert_called_once()

    def test_visaly_browser_is_playwrights_chromium_under_localappdata(self):
        from ja.web import handoff

        chrome = self.root / "ms-playwright" / "chromium-1254" / "chrome-win64" / "chrome.exe"
        chrome.parent.mkdir(parents=True)
        chrome.write_bytes(b"")
        with WIN, mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.root),
                                               "PLAYWRIGHT_BROWSERS_PATH": ""}):
            self.assertEqual(chrome, handoff.browser_binary())

    def test_running_browser_is_found_through_quoted_windows_command_lines(self):
        from ja.web import handoff

        binary = r"C:\Users\A B\AppData\Local\ms-playwright\chromium-1\chrome-win64\chrome.exe"
        profile = r"C:\Users\A B\job-apply-data\candidates\x\browser\visaly-browser"
        listing = [(11, f'"{binary}" --type=renderer "--user-data-dir={profile}"'),
                   (12, f'"{binary.upper()}" "--user-data-dir={profile}" --no-first-run'),
                   (13, f'"{binary}" "--user-data-dir={profile}-other"')]
        with WIN, mock.patch.object(handoff, "_processes", return_value=listing):
            self.assertEqual(12, handoff._main_pid(binary, profile))
            self.assertIsNone(handoff._main_pid(binary, profile + "2"))

    def test_launch_starts_the_browser_detached_with_the_helper(self):
        from ja.web import handoff

        binary = self.root / "chrome.exe"
        with WIN, mock.patch.object(handoff, "browser_binary", return_value=binary), \
                mock.patch.object(handoff, "profile", return_value=self.root / "profile"), \
                mock.patch.object(handoff, "_front"), mock.patch.object(handoff.time, "sleep"), \
                mock.patch("subprocess.Popen") as popen, mock.patch("subprocess.run") as run:
            handoff.launch("window", "https://jobs.example/apply", self.root / "helper")
            hint = handoff.close_hint()
        run.assert_not_called()  # no /usr/bin/open
        args, kwargs = popen.call_args
        self.assertEqual(str(binary), args[0][0])
        self.assertIn(f"--load-extension={self.root / 'helper'}", args[0])
        self.assertEqual("https://jobs.example/apply", args[0][-1])
        self.assertEqual(0x00000008 | 0x00000200, kwargs["creationflags"])
        self.assertNotIn("⌘", hint)
        # a window the candidate is not looking at keeps filling at full pace
        for switch in ("--disable-backgrounding-occluded-windows", "--disable-background-timer-throttling",
                       "--disable-renderer-backgrounding"):
            self.assertIn(switch, args[0])


class HostTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def npm_shim(self, name, script):
        shim = self.root / f"{name}.cmd"
        shim.write_text(
            "@ECHO off\r\nGOTO start\r\n:find_dp0\r\nSET dp0=%~dp0\r\nEXIT /b\r\n:start\r\n"
            "SETLOCAL\r\nCALL :find_dp0\r\n"
            f'endLocal & goto #_undefined_# 2>NUL || title %COMSPEC% & "%_prog%"  '
            f'"%dp0%\\{script}" %*\r\n', "utf-8")
        target = self.root / script.replace("\\", "/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("", "utf-8")
        (self.root / "node.exe").write_bytes(b"")
        return shim

    def test_npm_cmd_shim_is_started_with_node_not_cmd_exe(self):
        shim = self.npm_shim("claude", r"node_modules\@anthropic-ai\claude-code\cli.js")
        with WIN:
            self.assertEqual([str(self.root / "node.exe"),
                              str(self.root / "node_modules/@anthropic-ai/claude-code/cli.js")],
                             hosts.launcher(shim))
        with mock.patch.object(sys, "platform", "darwin"):
            self.assertEqual([str(shim)], hosts.launcher(shim))

    def test_an_unknown_cmd_file_is_left_as_it_is(self):
        odd = self.root / "codex.cmd"
        odd.write_text("@echo off\r\nsomething.exe %*\r\n", "utf-8")
        with WIN:
            self.assertEqual([str(odd)], hosts.launcher(odd))

    def test_prompts_go_in_on_stdin_on_windows(self):
        prompt, system = "Write the letter.\n& | \" %PATH%" + "x" * 40_000, "Be brief."
        claude = ["C:/bin/claude.exe", "-p", prompt, "--system-prompt", system, "--tools", ""]
        with WIN:
            args, stdin = hosts.by_stdin(claude, prompt, system, self.root)
            self.assertEqual(["C:/bin/claude.exe", "-p", "--system-prompt-file",
                              str(self.root / "system.txt"), "--tools", ""], args)
            self.assertEqual(prompt, stdin)
            self.assertEqual(system, (self.root / "system.txt").read_text("utf-8"))
            args, stdin = hosts.by_stdin(["C:/bin/codex.exe", "exec", "-o", "a.txt", prompt],
                                         prompt)
            self.assertEqual(["C:/bin/codex.exe", "exec", "-o", "a.txt", "-"], args)
            self.assertEqual(prompt, stdin)
        unchanged = hosts.by_stdin(claude, prompt, system, self.root)
        if sys.platform != "win32":
            self.assertEqual((claude, None), unchanged)

    def test_invoke_sends_the_prompt_on_stdin_on_windows(self):
        config = {"limits": {"limit_markers": [], "timeout_seconds": 5},
                  "hosts": {"claude": {"small": {}}}}
        reply = done(0, '{"result": "ok", "is_error": false}')
        with WIN, mock.patch.object(hosts, "binary", return_value="C:/bin/claude.exe"), \
                mock.patch.object(hosts.subprocess, "run", return_value=reply) as run:
            self.assertEqual("ok", hosts.invoke("claude", "small", "PROMPT", config))
        args, kwargs = run.call_args
        self.assertNotIn("PROMPT", args[0])
        self.assertEqual("PROMPT", kwargs["input"])
        self.assertEqual("utf-8", kwargs["encoding"])
        self.assertNotIn("stdin", kwargs)

    def test_windows_install_places_are_searched(self):
        appdata = self.root / "Roaming"
        (appdata / "npm").mkdir(parents=True)
        (appdata / "npm" / "codex.cmd").write_text("", "utf-8")
        with WIN, mock.patch("shutil.which", return_value=None), \
                mock.patch.dict(hosts.KNOWN_PATHS, clear=True), \
                mock.patch.dict(os.environ, {"APPDATA": str(appdata)}), \
                mock.patch.object(Path, "home", return_value=self.root):
            self.assertEqual(str(appdata / "npm" / "codex.cmd"), hosts.binary("codex"))


class WriterFindingTests(unittest.TestCase):
    """Claude and Codex found wherever Windows puts them, and whether they are signed in."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"APPDATA": str(self.root / "Roaming"),
                                                "LOCALAPPDATA": str(self.root / "Local")})

    def test_the_claude_apps_own_copy_and_the_store_app_are_found(self):
        store = self.root / "Local/Packages/Claude_pzs8sxrjxfjjc/LocalCache/Roaming/Claude/claude-code"
        exe = store / "1.2.3" / "abc" / "claude.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"")
        with WIN, self.env, mock.patch("shutil.which", return_value=None), \
                mock.patch.dict(hosts.KNOWN_PATHS, clear=True), \
                mock.patch.object(hosts, "store_app", return_value=None), \
                mock.patch.object(Path, "home", return_value=self.root):
            self.assertEqual(str(exe), hosts.binary("claude"))
            self.assertTrue(hosts.writer_status()["claude"]["bundled"])
            self.assertIsNone(hosts.binary("codex"))

    def test_the_claude_apps_newer_claude_data_folder_is_found(self):
        exe = self.root / "Local/Claude-Data/claude_pzs8sxrjxfjjc/claude-code/2.1.345/a9306/claude.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"")
        with WIN, self.env, mock.patch("shutil.which", return_value=None), \
                mock.patch.dict(hosts.KNOWN_PATHS, clear=True), \
                mock.patch.object(Path, "home", return_value=self.root):
            self.assertEqual(str(exe), hosts.binary("claude"))

    def test_the_store_codex_app_is_found_through_the_package_list(self):
        root = self.root / "WindowsApps/OpenAI.Codex_26.1120.6357.0_x64__2p2nqsd0c76g0"
        exe = root / "app/resources/codex.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"")
        names = ["Claude_19.9903.1.0_x64__pzs8sxrjxfjjc", root.name]

        class Key:
            def __init__(self, name=""):
                self.name = name

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        winreg = types.SimpleNamespace(
            HKEY_CURRENT_USER=object(),
            OpenKey=lambda parent, name: Key(name),
            QueryInfoKey=lambda key: (len(names), 0, 0),
            EnumKey=lambda key, index: names[index],
            QueryValueEx=lambda key, value: (str(self.root / "WindowsApps" / key.name), 1))
        with WIN, self.env, mock.patch("shutil.which", return_value=None), \
                mock.patch.dict(hosts.KNOWN_PATHS, clear=True), \
                mock.patch.dict(sys.modules, {"winreg": winreg}), \
                mock.patch.object(Path, "home", return_value=self.root):
            self.assertEqual(str(exe), hosts.binary("codex"))
            self.assertTrue(hosts.writer_status()["codex"]["bundled"])

    def test_no_store_lookup_off_windows(self):
        with mock.patch.object(sys, "platform", "darwin"):
            self.assertIsNone(hosts.store_app("codex"))

    def test_winget_links_are_searched(self):
        link = self.root / "Local/Microsoft/WinGet/Links/codex.exe"
        link.parent.mkdir(parents=True)
        link.write_bytes(b"")
        with WIN, self.env, mock.patch("shutil.which", return_value=None), \
                mock.patch.dict(hosts.KNOWN_PATHS, clear=True), \
                mock.patch.object(Path, "home", return_value=self.root):
            self.assertEqual(str(link), hosts.binary("codex"))

    def test_signed_in_from_the_files_the_clis_keep(self):
        with WIN, mock.patch.object(Path, "home", return_value=self.root), \
                mock.patch.dict(os.environ, {}, clear=False) as env:
            env.pop("CODEX_HOME", None)
            env.pop("CLAUDE_CONFIG_DIR", None)
            self.assertFalse(hosts.signed_in("codex"))
            self.assertFalse(hosts.signed_in("claude"))
            (self.root / ".codex").mkdir()
            (self.root / ".codex/auth.json").write_text("{}", "utf-8")
            (self.root / ".claude").mkdir()
            (self.root / ".claude/.credentials.json").write_text("{}", "utf-8")
            self.assertTrue(hosts.signed_in("codex"))
            self.assertTrue(hosts.signed_in("claude"))

    def test_the_check_names_the_windows_install_line_when_none_is_ready(self):
        from ja import writer_check

        none = {"claude": {"found": False, "path": None, "signed_in": False, "bundled": False},
                "codex": {"found": False, "path": None, "signed_in": False, "bundled": False}}
        with mock.patch.object(writer_check.hosts, "writer_status", return_value=none), \
                mock.patch.object(writer_check, "INSTALL", {"claude": "irm https://claude.ai/install.ps1 | iex",
                                                            "codex": "npm install -g @openai/codex"}):
            _, ready, lines = writer_check.report()
        self.assertEqual([], ready)
        self.assertIn("irm https://claude.ai/install.ps1 | iex", "\n".join(lines))

    def test_the_local_writer_asks_for_ollama_on_windows(self):
        from ja.web import localmodel

        # the answer is kept for five minutes per system: on a real Windows PC an earlier
        # test's answer would still be kept (on the Mac the patched platform misses it)
        localmodel._known["value"] = None
        with WIN, self.env, mock.patch.object(localmodel, "apple_silicon", return_value=False), \
                mock.patch.object(localmodel, "_ollama_models", return_value=None), \
                mock.patch("shutil.which", return_value=None):
            self.assertEqual("needs_app", localmodel.status()["state"])
            with self.assertRaises(ValueError):
                localmodel.setup(lambda _: None)


class FormLearningTests(unittest.TestCase):
    """The form filler's recipes on Windows: a file the server or `ja forms learn` has open
    for a moment does not lose a recipe (the swap is tried again), and the file is UTF-8."""

    def test_a_recipe_is_kept_when_the_file_is_locked_for_a_moment(self):
        from ja import formlearn  # noqa: PLC0415

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder, real, refused = Path(tmp.name), os.replace, []

        def locked_once(source, target):
            if not refused:
                refused.append(target)
                raise PermissionError(32, "The process cannot access the file")
            return real(source, target)

        steps = [{"verb": "click", "index": 2}, {"verb": "type", "index": 3, "text": "ANSWER"}]
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(desktop.os, "replace", side_effect=locked_once), \
                mock.patch.object(desktop.time, "sleep"):
            entry = formlearn.recipe_result(folder, "0123456789abcdef", True, steps=steps,
                                            host="jobs.example.com", kind="choice")
        self.assertEqual(1, len(refused))
        self.assertEqual(1, entry["ok"])
        self.assertEqual(steps, formlearn.recipes(folder)["0123456789abcdef"]["steps"])
        self.assertFalse(list(folder.rglob("*.tmp")))


class LocalModelTests(unittest.TestCase):
    def test_no_ollama_falls_through_to_the_dictionary(self):
        from ja.web import extract

        with mock.patch.object(extract, "cloud_host", return_value=None), \
                mock.patch.object(extract, "provider", return_value=("ollama", "qwen3:4b")), \
                mock.patch.object(extract.llm, "complete",
                                  side_effect=ConnectionRefusedError("[WinError 10061]")), \
                mock.patch.object(extract.llm, "unload") as unload:
            self.assertEqual({}, extract.read_ad("an ad"))
        unload.assert_called_once()


class InstallerTests(unittest.TestCase):
    SCRIPT = Path(__file__).resolve().parents[1] / "install.ps1"

    def test_a_new_computer_gets_everything_in_one_step(self):
        text = self.SCRIPT.read_text(encoding="utf-8")
        root = self.SCRIPT.parent
        # Python, then the writer the candidate picks, without leaving the installer
        self.assertIn("Install-WithWinget 'Python.Python.3.12' @('--scope', 'user')", text)
        self.assertIn("'OpenJS.NodeJS.LTS'", text)
        self.assertIn("npm install -g '@openai/codex'", text)
        self.assertIn("irm https://claude.ai/install.ps1 | iex", text)
        # an agent (no one at the keyboard) names the writer; it is never installed unasked
        self.assertIn("param([string]$Writer = '', [switch]$NoStart)", text)
        self.assertIn("[Console]::IsInputRedirected", text)
        # run by Claude Code or Codex: the writer it runs on, with no question
        self.assertIn("if ($env:CLAUDECODE) { return 'claude' }", text)
        self.assertIn("'CODEX_THREAD_ID'", text)
        # sign-in in a window of its own: the candidate signs in, nothing here sees a password
        self.assertIn("claude = @('auth', 'login'); codex = @('login')", text)
        # Visaly starts at the end, once
        self.assertIn("Get-NetTCPConnection -LocalPort $port -State Listen", text)
        self.assertIn("Start-Process -FilePath $starter", text)
        # double-click, and the one-step start on a computer with nothing yet
        cmd = (root / "Install Visaly.cmd").read_text(encoding="utf-8")
        self.assertIn('-ExecutionPolicy Bypass -File "%~dp0install.ps1"', cmd)
        self.assertIn("WindowsPowerShell", cmd)  # by full path: some PATHs lack its folder
        boot = (root / "bootstrap.ps1").read_text(encoding="utf-8")
        self.assertIn("Git.Git", boot)
        self.assertIn("pull --ff-only", boot)  # an existing copy is updated, not cloned twice

    def test_a_copy_downloaded_as_a_zip_is_connected_to_the_repository(self):
        text = self.SCRIPT.read_text(encoding="utf-8")
        connect = text.index("downloaded without git")
        self.assertLess(connect, text.index("room on the disk first"))  # before anything is installed
        self.assertIn("Install-WithWinget 'Git.Git'", text)  # Git with winget when it is missing
        self.assertIn("@('checkout', '-q', '-f', '-B', 'main', '--track', 'origin/main')", text)  # what updates use
        self.assertIn("Remove-Item -LiteralPath (Join-Path $root '.git')", text)  # offline: tried again next time
        self.assertIn("the download was older: run the newer installer", text)
        self.assertIn("'\\\\(Downloads|Desktop)\\\\'", text)  # a folder that gets tidied away is pointed out

    def test_a_full_disk_and_a_busy_port_are_said_plainly(self):
        text = self.SCRIPT.read_text(encoding="utf-8")
        # the free space is checked before Python or anything else is downloaded
        self.assertLess(text.index("$drive.Free / 1MB"), text.index("Install-WithWinget 'Python.Python.3.12'"))
        self.assertIn("Visaly needs \" +\n        \"about", text)
        # only a Visaly on the port counts as "already running", not another program there
        self.assertIn('Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/setup"', text)

    def test_python_code_given_to_python_has_no_double_quotes(self):
        # Windows PowerShell 5.1 strips double quotes from a program's arguments, so
        # -c '... else ""' reached Python as a syntax error and no Python was ever found
        import re  # noqa: PLC0415

        text = self.SCRIPT.read_text(encoding="utf-8")
        for code in re.findall(r"-c '([^']*)'", text):
            self.assertNotIn('"', code)

    def test_the_browser_is_installed_into_visalys_own_folder(self):
        text = self.SCRIPT.read_text(encoding="utf-8")
        self.assertIn("$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $venv 'ms-playwright'", text)
        self.assertLess(text.index("PLAYWRIGHT_BROWSERS_PATH = Join-Path"),
                        text.index("-m playwright install chromium"))

    def test_every_python_on_path_and_the_usual_folders_are_tried(self):
        text = self.SCRIPT.read_text(encoding="utf-8")
        self.assertIn("Get-Command $name -All", text)
        self.assertIn("Programs\\Python", text)


if __name__ == "__main__":
    unittest.main()
