"""An open form waiting for the AI: it is told what the AI is doing and for how long, and the
next call of a batch lets the form's questions go first."""

import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from ja import hosts


class AiTurnTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {"JA_DATA_HOME": self.tmp.name,
                                           "VISALY_AI_KIND": "write",
                                           "VISALY_AI_LABEL": "writing CVs and cover letters for your batch"})
        env.start()
        self.addCleanup(env.stop)

    def test_a_running_call_says_what_it_does_and_how_long_is_left(self):
        self.assertEqual([], hosts.ai_calls())
        with hosts.calling():
            calls = hosts.ai_calls()
        self.assertEqual(1, len(calls))
        self.assertEqual("writing CVs and cover letters for your batch", calls[0]["label"])
        self.assertGreaterEqual(calls[0]["left"], 15)
        self.assertEqual([], hosts.ai_calls())  # gone once done
        self.assertEqual([0], hosts._times()["write"])

    def test_the_forms_own_call_is_marked_as_the_form(self):
        with hosts.purpose("answering questions on your open form", hosts.FORM), hosts.calling():
            self.assertEqual(hosts.FORM, hosts.ai_calls()[0]["kind"])

    def test_a_batch_call_waits_while_a_form_waits_and_goes_once_it_is_answered(self):
        hosts.form_waiting()
        started = []
        def batch_call():
            with hosts.calling():
                started.append(1)

        worker = threading.Thread(target=batch_call)
        real_sleep = time.sleep
        with mock.patch.object(hosts.time, "sleep", side_effect=lambda _s: real_sleep(0.05)):
            worker.start()
            real_sleep(0.3)
            self.assertEqual([], started)  # held back for the form
            hosts.form_waiting(False)
            worker.join(2)
        self.assertEqual([1], started)

    def test_a_form_note_left_over_does_not_hold_calls_back(self):
        hosts.form_waiting()
        path = hosts._calls() / "form-waiting"
        old = time.time() - hosts.FORM_FRESH - 5
        os.utime(path, (old, old))
        began = time.time()
        with hosts.calling():
            pass
        self.assertLess(time.time() - began, 1)


    def test_notes_left_by_a_killed_run_are_cleared_when_visaly_starts(self):
        with hosts.calling():
            hosts.form_waiting()
            hosts.forget_calls()  # a killed run's notes are on the disk as Visaly starts
            self.assertEqual([], hosts.ai_calls())
        self.assertFalse((hosts._calls() / "form-waiting").exists())


class FormWaitsTests(unittest.TestCase):
    def test_the_open_form_does_not_wait_for_a_background_call(self):
        from ja.web import extract, handoff, state  # noqa: PLC0415

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        busy = [{"label": "writing CVs and cover letters for your batch", "kind": "write",
                 "seconds": 40, "left": 80}]
        with mock.patch.dict(os.environ, {"JA_DATA_HOME": tmp.name}), \
                mock.patch.object(extract, "cloud_host", return_value="codex"), \
                mock.patch.object(hosts, "ai_calls", return_value=busy), \
                mock.patch.object(state, "folder", return_value=tmp.name), \
                mock.patch.object(handoff.screening, "resolver_for", return_value=lambda asked: {}) as made:
            answer = handoff._resolver("APP-abcdef")
            # the candidate is waiting at the form: its call runs beside the batch's
            self.assertEqual("codex", made.call_args.kwargs["host"])
            self.assertIsNone(answer.busy)
            # and the batch's next call waits for the form's
            self.assertTrue((hosts._calls() / "form-waiting").is_file())


class FormAiReliabilityTests(unittest.TestCase):
    """The AI for an open form: tried again, then the other writer; its questions run as jobs
    the form collects; each call's time is kept."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {"JA_DATA_HOME": self.tmp.name})
        env.start()
        self.addCleanup(env.stop)
        sleep = mock.patch.object(hosts.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def ask(self, script, fallback="claude", purpose=hosts.FORM):
        calls = []

        def invoker(host, tier, prompt, config):
            calls.append(host)
            step = script.pop(0)
            if isinstance(step, Exception):
                raise step
            return step

        with mock.patch.object(hosts, "fallback", return_value=fallback), \
                hosts.purpose("answering questions on your open form", purpose):
            value, _tier = hosts.ask("choose_option", {"fields": []}, lambda r: r["ok"], host="codex",
                                     invoker=invoker)
        return value, calls

    def test_a_failed_call_is_made_again_then_the_other_writer_answers(self):
        value, calls = self.ask([hosts.HostError("timed out"), hosts.HostError("crashed"), '{"ok": 1}'])
        self.assertEqual((1, ["codex", "codex", "claude"]), (value, calls))

    def test_a_usage_limit_goes_straight_to_the_other_writer_and_is_remembered(self):
        value, calls = self.ask([hosts.HostLimit("usage limit reached"), '{"ok": 2}'])
        self.assertEqual((2, ["codex", "claude"]), (value, calls))
        self.assertTrue(hosts.limited("codex"))
        _, calls = self.ask(['{"ok": 3}'])
        self.assertEqual(["claude"], calls)  # the used-up writer is passed over for an hour

    def test_batch_work_keeps_its_single_call(self):
        with self.assertRaises(hosts.HostLimit):
            self.ask([hosts.HostLimit("usage limit reached"), '{"ok": 4}'], purpose="write")

    def test_the_form_is_told_when_no_writer_can_answer(self):
        with mock.patch.object(hosts, "binary", return_value=None):
            self.assertEqual(False, hosts.ready()["ready"])
        with mock.patch.object(hosts, "binary", return_value="/bin/codex"), \
                mock.patch.object(hosts, "signed_in", return_value=False):
            self.assertIn("signed out", hosts.ready()["say"])
        with mock.patch.object(hosts, "binary", return_value="/bin/codex"), \
                mock.patch.object(hosts, "signed_in", return_value=True):
            self.assertEqual({"ready": True}, hosts.ready())

    def test_a_form_s_questions_run_once_as_a_job_it_collects(self):
        from ja.web import handoff  # noqa: PLC0415

        ran, gate = [], threading.Event()

        def work():
            ran.append(1)
            gate.wait(5)
            return {"answers": {"Notice period": "30 days"}}

        with mock.patch.object(handoff, "JOB_INLINE", 0.2):
            first = handoff._job("k1", work, typical=40)
            again = handoff._job("k1", work, typical=40)  # asked again: the same job
            self.assertTrue(first["pending"] and again["pending"])
            gate.set()
            time.sleep(0.1)
            done = handoff._job("k1", work, typical=40)
        self.assertEqual({"answers": {"Notice period": "30 days"}}, done)
        self.assertEqual(1, len(ran))

    def test_each_call_keeps_how_long_it_waited_and_took(self):
        from ja import db  # noqa: PLC0415

        folder = os.path.join(self.tmp.name, "c")
        os.makedirs(folder)
        with hosts.purpose("answering questions on your open form", hosts.FORM), hosts.calling():
            pass
        with db.transaction(Path(folder), create=True) as connection:
            hosts.record(connection, "choose_option", "APP-x", "codex", "standard", 10, 5, "ok")
            row = connection.execute("SELECT seconds, waited FROM agent_calls").fetchone()
        self.assertEqual((0, 0), (row["seconds"], row["waited"]))


if __name__ == "__main__":
    unittest.main()
