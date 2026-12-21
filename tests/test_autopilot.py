"""Automatic applying from the dashboard: plain steps for each stop, and the queue's gates."""

import unittest
from pathlib import Path
from unittest import mock

from ja.web import autopilot


class HelpTest(unittest.TestCase):
    def test_each_stop_gets_plain_steps_and_actions(self):
        kind, title, steps, actions = autopilot._help("submit_blocked", "ANTI_BOT: hCaptcha")
        self.assertEqual((kind, actions), ("robot", ["own", "sent"]))
        self.assertIn("yourself", " ".join(steps))
        self.assertEqual(autopilot._help("submit_blocked", "ACCOUNT_GATE: Workday")[0], "signin")
        kind, _, _, actions = autopilot._help("submit_blocked", "NEEDS_SALARY: Expected salary")
        self.assertEqual((kind, actions[0]), ("question", "answer"))
        self.assertEqual(autopilot.questions_of("NEEDS_SALARY: Expected salary"), ["Expected salary"])
        self.assertEqual(autopilot._help("submit_blocked", "A verified application URL is required.")[0], "link")
        self.assertEqual(autopilot._help("submit_blocked", "FORM_INCOMPLETE: 2 fields")[0], "form")
        self.assertEqual(autopilot._help("submit_uncertain", "{}")[0], "check")
        self.assertEqual(autopilot._help("submit_blocked", "boom")[3], ["retry", "own"])


class TickTest(unittest.TestCase):
    def test_nothing_is_queued_without_consent_or_while_paused(self):
        folder = Path("/nonexistent/candidate")
        with mock.patch.object(autopilot.state, "folder", return_value=folder), \
             mock.patch.object(autopilot.tasks, "add") as add:
            with mock.patch.object(autopilot.policy, "auto_submit_enabled", return_value=False):
                self.assertIsNone(autopilot.tick())
            with mock.patch.object(autopilot.policy, "auto_submit_enabled", return_value=True), \
                 mock.patch.object(autopilot.run, "paused", return_value=True):
                self.assertIsNone(autopilot.tick())
            add.assert_not_called()

    def test_no_candidate_means_no_queue(self):
        with mock.patch.object(autopilot.state, "folder", side_effect=ValueError):
            self.assertIsNone(autopilot.tick())


class CampaignTest(unittest.TestCase):
    def test_forms_visaly_can_send(self):
        from ja.web import campaign

        self.assertTrue(campaign.sendable("https://jobs.ashbyhq.com/acme/1/application"))
        self.assertTrue(campaign.sendable("https://job-boards.greenhouse.io/acme/jobs/1"))
        self.assertTrue(campaign.sendable("https://acme.example/careers/job?gh_jid=123"))
        self.assertFalse(campaign.sendable("https://acme.wd3.myworkdayjobs.com/x"))
        self.assertFalse(campaign.sendable(None))

    def test_a_run_needs_consent(self):
        from ja.web import campaign

        with mock.patch.object(campaign.state, "folder", return_value=Path("/nonexistent")), \
             mock.patch.object(campaign.policy, "auto_submit_enabled", return_value=False):
            with self.assertRaises(PermissionError):
                campaign.start(10, ["CA"])

    def test_questions_are_kept_whole(self):
        detail = 'UNANSWERED: Salary\nQUESTIONS ["Expected salary?*", "Notice period?*"]'
        self.assertEqual(autopilot.questions_of(detail), ["Expected salary?*", "Notice period?*"])
        self.assertEqual(autopilot._help("submit_blocked", detail)[0], "question")


class LinksTest(unittest.TestCase):
    def test_careers_page_links_become_the_form_only_when_confirmed(self):
        from ja import applylinks

        url = "https://acme.example/careers/job?gh_jid=42"
        with mock.patch.object(applylinks, "_boards", return_value=["acme"]):
            self.assertEqual(applylinks.resolve(url, "Acme", check=lambda b, j: True),
                             "https://job-boards.greenhouse.io/embed/job_app?for=acme&token=42")
            self.assertEqual(applylinks.resolve(url, "Acme", check=lambda b, j: False), url)
        self.assertEqual(applylinks.resolve("https://jobs.ashbyhq.com/acme/abc"),
                         "https://jobs.ashbyhq.com/acme/abc/application")
        self.assertEqual(applylinks.resolve("http://jobs.ashbyhq.com/acme/abc"), "http://jobs.ashbyhq.com/acme/abc")
        self.assertEqual(applylinks.resolve("https://northwind.recruitee.com/o/project-manager"),
                         "https://northwind.recruitee.com/o/project-manager/c/new")
        self.assertEqual(applylinks.resolve("https://northwind.recruitee.com/o/project-manager/c/new"),
                         "https://northwind.recruitee.com/o/project-manager/c/new")




class FormRulesTest(unittest.TestCase):
    def test_the_questions_that_blocked_cohere_and_anthropic_have_rules(self):
        from ja.screening import input_key, rule_category

        cases = {
            "Are you open to working in-person in one of our offices 25% of the time?*": "office",
            "AI Policy for Application*": "acknowledge",
            "Have you ever interviewed at Anthropic before?*": "previous",
            "Do you hold an active security clearance?": "clearance",
            "Do you now or will you in the future need visa sponsorship?*": "sponsorship",
        }
        for question, category in cases.items():
            self.assertEqual(rule_category(input_key(question)), category, question)

    def test_plain_reasons(self):
        self.assertIn("didn't load", autopilot.plain_reason("FORM_UNAVAILABLE: open the vacancy's application form manually."))
        self.assertIn("which button", autopilot.plain_reason("FORM_AMBIGUOUS: a single final submission control is required."))
        self.assertIn("robot check", autopilot.plain_reason("CAPTCHA: verify"))


if __name__ == "__main__":
    unittest.main()
