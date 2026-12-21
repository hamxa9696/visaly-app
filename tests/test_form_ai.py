"""The AI in Visaly's browser: it picks the button that opens a form when no known name is on
the page, and matches an answer to a list's own choices when none is written the same way.
Both only for a form Visaly opened, never offering a control that sends, signs in or applies
elsewhere, and only an option the page itself showed."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from ja import forms, hosts
from ja.web import handoff

APP = "APP-0123456789abcdef"


class FormAiTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.folder = Path(self.root.name)
        patch = mock.patch.object(handoff.state, "folder", return_value=self.folder)
        patch.start()
        self.addCleanup(patch.stop)
        self.good = handoff.token()
        handoff._slots[APP] = {"data": {}, "at": time.time(), "result": None, "home": "window"}
        self.addCleanup(handoff._slots.pop, APP, None)

    def test_the_ai_picks_the_opening_button_from_safe_controls_only(self):
        offered = []

        def advisor(host, log=None):
            def advise(looking_for, controls, page):
                offered.append((looking_for, controls, page))
                return {"label": "Start your journey", "kind": "start"}
            return advise

        body = {"controls": ["Sign in", "Apply with LinkedIn", "Accept cookies", "Start your journey",
                             "Start your journey", "Learn more"], "title": "Analyst", "site": "careers.example.com"}
        with mock.patch.object(handoff, "_ai_host", return_value=("codex", None)), \
                mock.patch("ja.guide.advisor", side_effect=advisor):
            self.assertIsNone(handoff.guide(APP, body, "guess"))  # not Visaly's helper
            self.assertIsNone(handoff.guide("APP-ffffff", body, self.good))  # no form open for it
            found = handoff.guide(APP, body, self.good)
        self.assertEqual({"label": "Start your journey"}, found)
        self.assertEqual([("start", ["Start your journey", "Learn more"],
                           {"title": "Analyst", "site": "careers.example.com"})], offered)

    def test_a_pick_that_would_send_or_is_not_offered_is_refused(self):
        for pick in ({"label": "Learn more", "kind": "submit"}, {"label": "Submit", "kind": "start"}, {}):
            with mock.patch.object(handoff, "_ai_host", return_value=("codex", None)), \
                    mock.patch("ja.guide.advisor", return_value=lambda *a: pick):
                self.assertEqual({"label": None}, handoff.guide(APP, {"controls": ["Learn more"]}, self.good))

    def test_no_ai_while_another_task_uses_it(self):
        busy = {"doing": "writing letters", "seconds": 10, "left": 30}
        with mock.patch.object(handoff, "_ai_host", return_value=(None, busy)), \
                mock.patch("ja.guide.advisor") as advisor:
            self.assertEqual({"label": None, "busy": busy}, handoff.guide(APP, {"controls": ["Go"]}, self.good))
            self.assertEqual({"choices": {}, "busy": busy}, handoff.choose(
                APP, [{"label": "City", "answer": "Munich", "options": ["München"]}], self.good))
        advisor.assert_not_called()

    def test_the_ai_matches_an_answer_to_one_of_the_choices_the_page_showed(self):
        replies = iter([
            {"choices": {"Current location": "Munich"}},  # not one of the options: asked again
            {"choices": {"Current location": "München, Bayern, Deutschland", "Degree": None}},
        ])
        prompts = []

        def invoker(host, tier, prompt, config):
            prompts.append(prompt)
            return json.dumps(next(replies))

        real = hosts.ask
        fields = [{"label": "Current location", "answer": "Munich", "kind": "suggest",
                   "options": ["München, Bayern, Deutschland", "Münchenbernsdorf, Thüringen"]},
                  {"label": "Degree", "answer": "Bachelor's", "options": ["PhD", "MBA"]},
                  {"label": "Password", "answer": "x", "options": ["x"]},   # never sent to the AI
                  {"label": "Empty", "answer": "x", "options": []}]
        (self.folder / "applications" / APP).mkdir(parents=True)
        with mock.patch.object(handoff, "_ai_host", return_value=("codex", None)), \
                mock.patch.object(handoff.hosts, "ask",
                                  side_effect=lambda *a, **k: real(*a, **{**k, "invoker": invoker})), \
                mock.patch.object(handoff, "_ai_log"):
            found = handoff.choose(APP, fields, self.good)
        self.assertEqual({"choices": {"Current location": "München, Bayern, Deutschland"}}, found)
        self.assertEqual(2, len(prompts))
        self.assertIn("is not one of the options", prompts[1])
        self.assertNotIn("Password", prompts[0])
        kept = json.loads((self.folder / "applications" / APP / "answers.json").read_text("utf-8"))
        self.assertEqual("München, Bayern, Deutschland", kept["answers"]["Current location"])

    def test_the_button_that_opened_a_form_is_tried_first_there_next_time(self):
        forms.remember_start(self.folder, "careers.example.com", "Start your journey", taught=True)
        forms.remember_start(self.folder, "careers.example.com", "Apply")
        _portal, _host, recipe = forms.recipe_for(self.folder, "https://careers.example.com/jobs/1")
        self.assertEqual(["Apply", "Start your journey"], recipe["start"][:2])
        kept = forms.load_learned(self.folder, "careers.example.com")
        self.assertEqual((2, "Start your journey"), (kept["opened"], kept["taught"]["start"]))
        # an AI pick that worked is tried on every other site too, after the built-in names
        other = forms.recipe_for(self.folder, "https://jobs.example.org/1")[2]["start"]
        self.assertIn("Start your journey", other)


if __name__ == "__main__":
    unittest.main()
