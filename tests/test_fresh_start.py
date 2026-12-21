"""What a brand-new user hit on a new computer: work cut off by a restart, jobs that failed for
a set-up reason dropped for good, and an ad that does not say why the employer hires."""

import unittest
from unittest import mock

from ja import inputs
from ja.web import campaign, tasks


class RestartTests(unittest.TestCase):
    def test_finding_jobs_starts_again_after_a_restart_twice_at_most_and_sending_never(self):
        rows = [{"kind": "daily", "ref": None, "payload_json": "{}"},
                {"kind": "kb", "ref": "knowledge-base", "payload_json": '{"resumed": 1}'},
                {"kind": "jobbank", "ref": "daily", "payload_json": '{"resumed": 2}'},
                {"kind": "submit", "ref": "APP-1", "payload_json": "{}"}]
        with mock.patch.object(tasks, "add") as add:
            tasks.resume(rows)
        self.assertEqual([mock.call("daily", None, {"resumed": 1}),
                          mock.call("kb", "knowledge-base", {"resumed": 2})], add.call_args_list)


class SetupFailuresTests(unittest.TestCase):
    def test_a_job_that_failed_on_set_up_stays_available(self):
        error = "The model step stopped: ValueError: KB_UNCONFIRMED: the candidate has not confirmed the knowledge base yet."
        self.assertTrue(campaign.transient(error))
        self.assertIn("Documents page", campaign.skip_reason(error))
        self.assertFalse(campaign.transient("the job title is unlike any role on your CV"))


class HiringProblemTests(unittest.TestCase):
    def test_an_ad_that_does_not_say_why_they_hire_still_makes_a_job(self):
        from pathlib import Path  # noqa: PLC0415

        from ja.inputs import read_object  # noqa: PLC0415

        raw = read_object(Path(__file__).parent / "fixtures" / "job-uk.json")
        for empty in (None, "", "  "):
            job = inputs.read_job({**raw, "hiring_problem": empty})
            self.assertEqual(f"{job['company']} is hiring a {job['title']}.", job["hiring_problem"])


if __name__ == "__main__":
    unittest.main()
