import json
import os
import tempfile
import unittest
from datetime import date, datetime, time
from pathlib import Path
from unittest.mock import patch

from ja import discovery, hosts, onboard, policy, schedule
from ja import run as runner
from ja.db import candidate_root, transaction
from ja.inputs import read_object

FIXTURES = Path(__file__).parent / "fixtures"
TODAY = date.today()  # events are stamped with the real clock


def fake_publish(folder, application, models):
    destination = folder / "applications" / application
    destination.mkdir(parents=True, exist_ok=True)
    for name in ("cv.pdf", "cv.docx", "letter.pdf", "letter.docx"):
        (destination / name).write_bytes(b"synthetic")
    return destination


class FakeHost:
    """Scripted host: maps task kind -> list of answers (consumed in order)."""

    def __init__(self, answers):
        self.answers = {kind: list(values) for kind, values in answers.items()}
        self.calls = []

    def __call__(self, host, tier, prompt, config):
        kind = prompt.split("\n", 1)[0].removeprefix("TASK: ")
        self.calls.append((kind, tier))
        value = self.answers[kind].pop(0)
        if isinstance(value, Exception):
            raise value
        return value if isinstance(value, str) else json.dumps(value)


class EscalationTests(unittest.TestCase):
    def config(self):
        config = hosts.routing()
        config["tasks"]["demo"] = "small"
        return config

    def test_escalates_one_tier_after_two_invalid_answers(self):
        seen = []

        def invoker(host, tier, prompt, config):
            seen.append(tier)
            return '{"ok": true}' if tier == "standard" else "not json"

        with patch.object(hosts, "build_prompt", lambda kind, payload, errors=None: "p"):
            value, tier = hosts.ask(
                "demo", {}, lambda r: r, host="claude", invoker=invoker, config=self.config()
            )
        self.assertEqual(["small", "small", "standard"], seen)
        self.assertEqual("standard", tier)
        self.assertTrue(value["ok"])

    def test_fails_after_escalation_and_reports_limits(self):
        with patch.object(hosts, "build_prompt", lambda kind, payload, errors=None: "p"):
            with self.assertRaises(hosts.TaskFailed):
                hosts.ask(
                    "demo",
                    {},
                    lambda r: r,
                    host="claude",
                    invoker=lambda *a: "nope",
                    config=self.config(),
                )

            def limited(*args):
                raise hosts.HostLimit("usage limit reached")

            with self.assertRaises(hosts.HostLimit):
                hosts.ask(
                    "demo", {}, lambda r: r, host="codex", invoker=limited, config=self.config()
                )

    def test_host_commands_use_tier_settings_and_no_permissions(self):
        config = hosts.routing()
        claude = hosts.command("claude", "small", "PROMPT", config, Path("/tmp/x"))
        self.assertEqual(["--model", "haiku"], claude[-2:])
        self.assertIn("dontAsk", claude)
        codex = hosts.command("codex", "top", "PROMPT", config, Path("/tmp/x"))
        self.assertIn('model_reasoning_effort="high"', codex)
        self.assertIn("read-only", codex)
        self.assertEqual("PROMPT", codex[-1])

    def test_json_answers_tolerate_fences(self):
        self.assertEqual({"a": 1}, hosts.parse_json('```json\n{"a": 1}\n```'))
        with self.assertRaises(ValueError):
            hosts.parse_json("no object here")


class CycleTests(unittest.TestCase):
    def setUp(self):
        registers = patch("ja.sponsors.refresh", return_value=[])
        registers.start()
        self.addCleanup(registers.stop)
        employer_boards = patch("ja.boards.build", return_value={"checked": 0, "found": []})
        employer_boards.start()
        self.addCleanup(employer_boards.stop)
        shipped = patch("ja.boards.known", return_value=[])  # no real boards over the network
        shipped.start()
        self.addCleanup(shipped.stop)
        self.directory = tempfile.TemporaryDirectory(prefix="rolecraft-autonomy-")
        self.addCleanup(self.directory.cleanup)
        env = patch.dict(os.environ, {"JA_DATA_HOME": self.directory.name, "JA_NO_NOTIFY": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.folder = candidate_root("synthetic", create=True)
        # The synthetic candidate is an operations analyst, outside the default role families.
        settings = policy.load(self.folder)
        settings.setdefault("discovery", {})["roles_only"] = False
        policy.save(self.folder, settings)
        publish = patch("ja.workflow.publish", fake_publish)
        publish.start()
        self.addCleanup(publish.stop)
        from ja import workflow

        with transaction(self.folder, create=True) as db:
            staged = workflow.stage(
                db, self.folder, FIXTURES / "profile.json", FIXTURES / "sources"
            )
            workflow.confirm(db, staged["digest"])
            seeds = [
                {
                    "adapter": "greenhouse",
                    "board": "synthetic",
                    "company": "Fallow Transit",
                    "locations": {
                        "Manchester": {"country": "GB", "city": "Manchester", "language": "en"}
                    },
                }
            ]
            postings = [
                {
                    "id": number,
                    "internal_job_id": 10 + number,
                    "title": "Operations Analyst",
                    "location": {"name": "Manchester"},
                    "absolute_url": f"https://job-boards.greenhouse.io/synthetic/jobs/{number}",
                    "content": "<p>We offer visa sponsorship.</p><p>SQL and reporting.</p>",
                }
                for number in (1, 2, 3)
            ]

            def fetch(url, etag):
                return 200, {}, {"jobs": postings}

            batches = list(discovery.fetch_batches(seeds, discovery.states(db), fetch=fetch))
            discovery.persist(db, batches)

    def extraction(self, ids):
        job = read_object(FIXTURES / "job-uk.json")
        return {
            "jobs": [
                {
                    "vacancy_id": vacancy_id,
                    "requirements": job["requirements"],
                    "hiring_problem": job["hiring_problem"],
                    "languages_required": {},
                }
                for vacancy_id in ids
            ]
        }

    def vacancy_ids(self):
        with transaction(self.folder) as db:
            return discovery.shortlist(db, roles_only=False)["vacancies"]

    def test_daily_then_slot_submits_within_quota_without_approval(self):
        ids = sorted(item["vacancy_id"] for item in self.vacancy_ids())
        letter = read_object(FIXTURES / "letter-uk.json")
        fake = FakeHost({"extract_job": [self.extraction(ids)], "write_letter": [letter] * 3})
        settings = policy.load(self.folder)
        settings["schedule"] = {"per_slot": 2, "max_per_day": 30}
        policy.save(self.folder, settings)

        summary = runner.daily(
            self.folder, host="claude", settings=settings, invoker=fake, today=TODAY
        )
        self.assertEqual(3, summary["prepared"], summary)
        self.assertEqual([("extract_job", "small")], fake.calls)

        submitted = []

        def submitter(package, answers, approved, begin, finish):
            self.assertIsNone(approved)
            begin("a" * 64)
            submitted.append(package["application_id"])
            return finish("Thank you for applying")

        # Review mode: letters are written, nothing is submitted.
        first = runner.slot(
            self.folder,
            host="claude",
            settings=settings,
            invoker=fake,
            submitter=submitter,
            today=TODAY,
        )
        self.assertEqual((2, 0), (first["letters"], first["submitted"]))
        self.assertEqual([], submitted)
        # Auto mode after one-time consent: ready applications go out, capped per slot.
        policy.set_submission(self.folder, "auto", consent=True)
        second = runner.slot(
            self.folder,
            host="claude",
            settings=policy.load(self.folder),
            invoker=fake,
            submitter=submitter,
            today=TODAY,
        )
        self.assertEqual((0, 2), (second["letters"], second["submitted"]), second)
        self.assertTrue(
            all(tier == "standard" for kind, tier in fake.calls if kind == "write_letter")
        )
        with transaction(self.folder) as db:
            outcomes = db.execute("SELECT COUNT(*) FROM application_outcomes").fetchone()[0]
            calls = db.execute("SELECT COUNT(*) FROM agent_calls").fetchone()[0]
        self.assertEqual(2, outcomes)
        self.assertEqual(len(fake.calls), calls)

    def test_limit_ends_slot_and_halves_next_slot(self):
        ids = sorted(item["vacancy_id"] for item in self.vacancy_ids())
        fake = FakeHost(
            {
                "extract_job": [self.extraction(ids)],
                "write_letter": [hosts.HostLimit("usage limit reached")],
            }
        )
        settings = policy.load(self.folder)
        runner.daily(self.folder, host="claude", settings=settings, invoker=fake, today=TODAY)
        result = runner.slot(
            self.folder, host="claude", settings=settings, invoker=fake, today=TODAY
        )
        self.assertTrue(result["limit"])
        self.assertEqual(5, policy.load(self.folder)["_adaptive"]["per_slot"])

    def test_pause_blocks_runs_and_auto_phase_runs_what_is_due(self):
        runner.set_paused(self.folder, True)
        self.assertEqual({"status": "paused"}, runner.run(self.folder, invoker=lambda *a: "{}"))
        runner.set_paused(self.folder, False)
        ids = sorted(item["vacancy_id"] for item in self.vacancy_ids())
        fake = FakeHost({"extract_job": [self.extraction(ids)], "write_letter": []})
        early = runner.run(self.folder, invoker=fake, now=datetime.combine(TODAY, time(6, 0)))
        self.assertIsNone(early["daily"])
        later = runner.run(self.folder, invoker=fake, now=datetime.combine(TODAY, time(7, 30)))
        self.assertEqual(3, later["daily"]["prepared"])
        self.assertIsNone(later["slot"])
        again = runner.run(self.folder, invoker=fake, now=datetime.combine(TODAY, time(7, 45)))
        self.assertIsNone(again["daily"])

    def test_host_error_stops_daily_without_marking_vacancies(self):
        fake = FakeHost({"extract_job": [hosts.HostError("Not logged in"), self.extraction([])]})
        settings = policy.load(self.folder)
        summary = runner.daily(
            self.folder, host="claude", settings=settings, invoker=fake, today=TODAY
        )
        self.assertEqual("Not logged in", summary["host_error"])
        self.assertEqual([], summary["skipped"])

    def test_failed_extraction_is_skipped_for_the_day(self):
        fake = FakeHost({"extract_job": ["bad", "bad", "bad"]})
        settings = policy.load(self.folder)
        summary = runner.daily(
            self.folder, host="claude", settings=settings, invoker=fake, today=TODAY
        )
        self.assertEqual(3, len(summary["skipped"]))
        retry = runner.daily(
            self.folder, host="claude", settings=settings, invoker=fake, today=TODAY
        )
        self.assertEqual(0, retry["extracted"])
        self.assertEqual(3, len(fake.calls))


class OnboardingTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="rolecraft-onboard-")
        self.addCleanup(self.directory.cleanup)
        env = patch.dict(os.environ, {"JA_DATA_HOME": self.directory.name, "JA_NO_NOTIFY": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.folder = candidate_root("synthetic", create=True)

    def answers(self, **extra):
        path = Path(self.directory.name) / "answers.json"
        data = {
            "name": "Alex Morán",
            "email": "alex@example.com",
            "city": "Bristol",
            "languages": {"en": "C1"},
            "target_countries": ["GB"],
            "role_families": ["project_delivery"],
            "schedule": {"max_per_day": 20},
            **extra,
        }
        path.write_text(json.dumps(data), "utf-8")
        return path

    def test_ingest_answers_compile_and_readiness(self):
        self.assertEqual(
            "work-record.txt", onboard.ingest(self.folder, FIXTURES / "sources")["added"][0]["file"]
        )
        onboard.record_answers(self.folder, self.answers())
        self.assertEqual(20, policy.load(self.folder)["schedule"]["max_per_day"])
        draft = read_object(FIXTURES / "profile.json")
        fake = FakeHost({"compile_profile": ["{}", draft]})
        staged = onboard.compile_and_stage(self.folder, invoker=fake)
        self.assertEqual([("compile_profile", "top"), ("compile_profile", "top")], fake.calls)
        self.assertTrue(Path(staged["review_file"]).is_file())
        report = onboard.readiness(self.folder)
        self.assertFalse(report["ready"])
        self.assertIn("profile_confirmed", report["missing"])

    def test_answers_reject_missing_and_unknown_fields(self):
        path = self.answers(role_families=["astronaut"])
        with self.assertRaisesRegex(ValueError, "Unknown role families"):
            onboard.record_answers(self.folder, path)
        path.write_text(json.dumps({"name": "X"}), "utf-8")
        with self.assertRaisesRegex(ValueError, "missing"):
            onboard.record_answers(self.folder, path)


class ScheduleTests(unittest.TestCase):
    def test_dry_run_lists_daily_and_slot_times(self):
        with tempfile.TemporaryDirectory() as directory:
            plan = schedule.install("synthetic", Path(directory), {}, dry_run=True)
        self.assertEqual([(7, 0), (8, 0), (13, 0), (18, 0)], plan["times"])


if __name__ == "__main__":
    unittest.main()
