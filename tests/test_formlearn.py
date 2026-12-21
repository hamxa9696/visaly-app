"""What filling forms teaches Visaly (ja.formlearn): the step-by-step record, the operator's
plans, recipes kept by control kit, the compiler and the report."""

import json
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from ja import cli, formlearn, screening
from ja.db import transaction
from ja.web import handoff

FILL = Path(__file__).resolve().parents[1] / "src" / "ja" / "web" / "fill.js"


def pills(texts=("Engineering", "Design", "Sales")):
    """A snapshot as fill.js takes it: a label, a read-only box, a row of pills, a hidden box."""
    nodes = [{"tag": "div", "cls": ["field"], "parent": -1},
             {"tag": "label", "text": "Preferred team *", "parent": 0},
             {"tag": "input", "type": "text", "parent": 0, "target": True, "readonly": True},
             {"tag": "div", "role": "none", "cls": ["pills-x1"], "parent": 0}]
    for text in texts:
        nodes.append({"tag": "span", "text": text, "cls": ["pill-a9"], "parent": 3})
    nodes.append({"tag": "button", "type": "submit", "text": "Submit application", "parent": 0})
    nodes.append({"tag": "input", "type": "hidden", "parent": 0, "hidden": True})
    return formlearn.clean_nodes(nodes)


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.nodes = pills()

    def check(self, steps, **more):
        return formlearn.validate_plan({"steps": steps}, self.nodes, **more)

    def test_a_plan_of_fixed_verbs_on_the_snapshot_is_accepted(self):
        steps = [{"do": "select_option", "index": 3, "option": "Engineering"},
                 {"do": "verify_value", "index": 2}]
        self.assertEqual(steps, self.check(steps, answer="Engineering"))
        self.assertIsNone(formlearn.validate_plan({"steps": None}, self.nodes))

    def test_unknown_verbs_and_indices_outside_the_snapshot_are_refused(self):
        for steps in ([{"do": "eval", "index": 3}], [{"do": "click", "index": 99}],
                      [{"do": "click", "index": -1}], [{"do": "click", "index": "3"}],
                      [{"do": "click", "index": True}], [{"do": "click", "index": 4}] * 7):
            with self.assertRaises(ValueError):
                self.check(steps)

    def test_a_submit_control_is_never_pressed(self):
        submit = next(n["i"] for n in self.nodes if n["text"] == "Submit application")
        for verb in ("click", "toggle"):
            with self.assertRaisesRegex(ValueError, "never presses"):
                self.check([{"do": verb, "index": submit}])
        with self.assertRaises(ValueError):  # nor chosen as an "option"
            self.check([{"do": "select_option", "index": 0, "option": "Submit application"}])

    def test_the_ai_never_writes_text_of_its_own(self):
        box = formlearn.clean_nodes([{"tag": "div", "parent": -1},
                                     {"tag": "input", "type": "text", "parent": 0, "target": True}])
        ok = [{"do": "type", "index": 1, "text": "ANSWER"}]
        self.assertEqual(ok, formlearn.validate_plan({"steps": ok}, box))
        with self.assertRaisesRegex(ValueError, "ANSWER"):
            formlearn.validate_plan({"steps": [{"do": "type", "index": 1, "text": "Engineering"}]}, box)
        with self.assertRaisesRegex(ValueError, "never typed"):  # the read-only box of a picker
            self.check([{"do": "type", "index": 2, "text": "ANSWER"}])
        with self.assertRaisesRegex(ValueError, "not a visible text"):  # an option of its own
            self.check([{"do": "select_option", "index": 3, "option": "Marketing"}])
        with self.assertRaisesRegex(ValueError, "does something"):
            self.check([{"do": "verify_value", "index": 2}])

    def test_a_sensitive_question_is_chosen_only_as_answer(self):
        pick = [{"do": "select_option", "index": 3, "option": "ANSWER"}]
        self.assertEqual(pick, self.check(pick, private=True))
        with self.assertRaises(ValueError):
            self.check([{"do": "select_option", "index": 3, "option": "Engineering"}], private=True)
        with self.assertRaises(ValueError):
            self.check([{"do": "click", "index": 4}], private=True)
        self.assertTrue(formlearn.sensitive("Do you require visa sponsorship?"))
        self.assertTrue(formlearn.sensitive("Expected salary"))
        self.assertTrue(formlearn.sensitive("Gender"))
        self.assertFalse(formlearn.sensitive("Preferred team"))

    def test_the_kit_is_the_structure_not_the_words_and_plans_generalise(self):
        other = pills(("Finance", "People", "Legal team"))
        self.assertEqual(formlearn.kit_of(self.nodes), formlearn.kit_of(other))
        self.assertNotEqual(formlearn.kit_of(self.nodes), formlearn.kit_of(pills(("A", "B"))))
        self.assertRegex(formlearn.kit_of(self.nodes), r"^[0-9a-f]{16}$")
        steps = [{"do": "select_option", "index": 3, "option": "Design"}, {"do": "verify_value", "index": 2}]
        self.assertEqual("ANSWER", formlearn.generalise(steps, self.nodes, "Design")[0]["option"])
        # a step tied to this answer alone (a click on its pill) makes no recipe
        self.assertIsNone(formlearn.generalise([{"do": "click", "index": 5}], self.nodes, "Design"))

    def test_fill_js_works_out_the_same_kit(self):
        if not shutil.which("node"):
            self.skipTest("node is not installed")
        source = FILL.read_text("utf-8")
        parts = [re.search(r"  var %s = function[\s\S]*?\n  };\n" % name, source).group(0)
                 for name in ("opPrefix", "opKit")]
        raw = [{k: v for k, v in n.items() if k != "i"} for n in self.nodes]
        script = "".join(parts) + f"process.stdout.write(opKit({json.dumps(raw)}));"
        found = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout
        self.assertEqual(formlearn.kit_of(self.nodes), found)


class RecordTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        with transaction(self.folder, create=True):
            pass

    def rows(self, sql, *args):
        with transaction(self.folder) as connection:
            return [dict(row) for row in connection.execute(sql, args).fetchall()]

    def test_the_migration_adds_the_record(self):
        with transaction(self.folder) as connection:
            self.assertEqual(10, connection.execute("PRAGMA user_version").fetchone()[0])
            names = {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}
        self.assertTrue({"form_runs", "field_events"} <= names)

    def test_each_question_is_kept_with_its_source_and_outcome_never_its_answer(self):
        screening.remember(self.folder, "LinkedIn profile", "https://linkedin.example/in/ada")
        url = "https://jobs.example.com/apply/1"
        formlearn.record_fields(self.folder, "APP-1", url, [
            {"label": "LinkedIn profile", "type": "url", "outcome": "filled", "source": "saved",
             "value": "https://linkedin.example/in/ada"},
            {"label": "Why us?", "type": "textarea", "outcome": "filled", "source": "asked"},
            {"label": "Phone", "type": "tel", "left": True, "reason": "no_answer"},
            {"label": "Team", "type": "select", "outcome": "filled", "source": "learned", "kit": "0123456789abcdef"},
            {"label": "Password", "type": "password", "outcome": "filled"},
            {"label": "Nickname", "type": "text", "outcome": "skip"}])
        formlearn.finish(self.folder, "APP-1", "jobs.example.com", "needs_cv")
        events = self.rows("SELECT * FROM field_events ORDER BY id")
        self.assertEqual([("LinkedIn profile", "candidate", "filled"), ("Why us?", "model", "filled"),
                          ("Phone", "none", "left"), ("Team", "learned", "filled"), ("CV", "none", "left")],
                         [(e["label"], e["source"], e["outcome"]) for e in events])
        self.assertEqual(formlearn.field_key("LinkedIn profile", "url"), events[0]["field_key"])
        self.assertNotIn("linkedin.example", json.dumps(events))  # no answer is ever stored
        runs = self.rows("SELECT * FROM form_runs")
        self.assertEqual([("APP-1", "jobs.example.com", "needs_cv")],
                         [(r["app_id"], r["host"], r["outcome"]) for r in runs])
        formlearn.sent(self.folder, "APP-1")
        self.assertEqual("sent", self.rows("SELECT outcome FROM form_runs")[0]["outcome"])

    def test_a_recipe_is_kept_by_kit_and_quarantined_after_two_failures_in_a_row(self):
        kit, steps = "0123456789abcdef", [{"do": "select_option", "index": 3, "option": "ANSWER"}]
        self.assertIsNone(formlearn.recipe_result(self.folder, kit, False))  # nothing kept yet
        formlearn.recipe_result(self.folder, kit, True, steps=steps, host="jobs.example.com", kind="choice")
        self.assertEqual({kit: {"steps": steps}}, formlearn.usable_recipes(self.folder))
        entry = formlearn.recipes(self.folder)[kit]
        self.assertEqual((1, 0, "ai", "jobs.example.com"), (entry["ok"], entry["failed"],
                                                            entry["provenance"], entry["host"]))
        formlearn.recipe_result(self.folder, kit, False)
        formlearn.recipe_result(self.folder, kit, True)  # a success between: the count starts again
        formlearn.recipe_result(self.folder, kit, False)
        self.assertIn(kit, formlearn.usable_recipes(self.folder))
        formlearn.recipe_result(self.folder, kit, False)
        self.assertEqual({}, formlearn.usable_recipes(self.folder))
        self.assertTrue(formlearn.recipes(self.folder)[kit]["quarantined"])
        # the AI's new plan that worked takes its place
        formlearn.recipe_result(self.folder, kit, True, steps=steps)
        self.assertIn(kit, formlearn.usable_recipes(self.folder))
        self.assertIsNone(formlearn.recipe_result(self.folder, "../../etc", True, steps=steps))

    def fixture(self):
        """Three forms on two sites, the AI's choices, and the candidate's own answers."""
        for label, value in (("LinkedIn profile", "https://linkedin.example/in/ada"),
                             ("LinkedIn URL", "https://linkedin.example/in/ada"),
                             ("Website", "https://ada.example"), ("Are you over 18?", "Yes"),
                             ("Do you have a degree?", "Yes")):
            screening.remember(self.folder, label, value)
        for app, host, left in (("APP-1", "a.example.com", True), ("APP-2", "a.example.com", False),
                                ("APP-3", "b.example.com", False)):
            fields = [{"label": "Degree", "type": "select", "outcome": "filled", "source": "asked"},
                      {"label": "Phone", "type": "tel", "outcome": "left" if left else "filled",
                       "reason": "no_answer" if left else ""}]
            formlearn.record_fields(self.folder, app, f"https://{host}/apply", fields)
            formlearn.finish(self.folder, app, host, "needs_cv" if host == "a.example.com" else "filled")
            formlearn.note_choices(self.folder, app, host, [("Degree", "Bachelor's", "Bachelor of Science (BSc)"),
                                                            ("Visa sponsorship?", "No", "No, I do not")])
        formlearn.sent(self.folder, "APP-1")
        formlearn.sent(self.folder, "APP-2")
        formlearn.note_choices(self.folder, "APP-3", "b.example.com", [("Level", "Master's", "MSc")])
        formlearn.record_fields(self.folder, "APP-3", "https://b.example.com/apply",
                                [{"label": "Level", "type": "select", "outcome": "changed"}])
        with transaction(self.folder) as connection:
            connection.execute("INSERT INTO agent_calls(at, kind, ref, host, tier, est_in, est_out, outcome) "
                               "VALUES (?, 'choose_option', 'APP-1', 'codex', 'small', 10, 10, 'ok')",
                               (int(time.time()),))

    def test_ja_forms_learn_writes_aliases_synonyms_and_site_traits(self):
        self.fixture()
        made = formlearn.learn(self.folder)
        self.assertEqual((1, 1, 1, 1), (made["aliases"], made["synonyms"], made["traits"], made["quarantined"]))
        learned = json.loads((self.folder / "learned.json").read_text("utf-8"))
        self.assertEqual([["linkedin profile", "linkedin url"]], [r["labels"] for r in learned["aliases"]])
        good = [r for r in learned["synonyms"] if not r["quarantined"]]
        self.assertEqual([("bachelor s", "Bachelor of Science (BSc)", 2, "ai")],
                         [(r["answer"], r["option"], r["ok"], r["provenance"]) for r in good])
        self.assertEqual([("master s", 1)], [(r["answer"], r["failed"]) for r in learned["synonyms"]
                                            if r["quarantined"]])
        self.assertNotIn("No, I do not", json.dumps(learned))  # never a sensitive question
        self.assertEqual([("a.example.com", "upload_wait", "host")],
                         [(r["host"], r["trait"], r["scope"]) for r in learned["traits"]])
        for rule in learned["aliases"] + learned["synonyms"] + learned["traits"]:
            self.assertTrue({"scope", "ok", "failed", "last_verified", "provenance", "quarantined"} <= set(rule))
        # and they are used: a choice with no AI, the other wording's answer, the site's wait
        self.assertEqual("Bachelor of Science (BSc)", formlearn.synonym_for(
            self.folder, "Bachelor's", ["Master of Science", "Bachelor of Science (BSc)"]))
        self.assertIsNone(formlearn.synonym_for(self.folder, "Master's", ["MSc"]))
        self.assertEqual("https://linkedin.example/in/ada", formlearn.alias_answer(self.folder, "LinkedIn URL"))
        self.assertEqual(["upload_wait"], formlearn.traits_for(self.folder, "a.example.com"))

    def test_ja_forms_report_sums_up_the_record(self):
        self.fixture()
        found = formlearn.report(self.folder, days=7)
        self.assertEqual((3, 8), (found["forms"], found["fields"]))  # the changed one is not counted
        self.assertEqual(0.625, found["fill_rate"])
        self.assertEqual([{"reason": "cv_not_attached", "count": 2}, {"reason": "no_answer", "count": 1}],
                         found["left_reasons"])
        self.assertEqual(0.33, found["ai_calls_per_form"])
        self.assertEqual({"forms": 1, "nothing_left": 0, "success": 0.0}, found["repeat_sites"])
        self.assertTrue(found["summary"][0].startswith("Forms in the last 7 days: 3 ("))

    def test_the_commands_run_through_ja(self):
        self.fixture()
        with mock.patch.object(cli, "candidate_root", return_value=self.folder), \
                mock.patch.dict("os.environ", {"JA_DATA_HOME": str(self.folder / "home")}), \
                mock.patch("builtins.print") as shown:
            self.assertEqual(0, cli.main(["forms", "learn", "--candidate", "ada"]))
            self.assertEqual(0, cli.main(["forms", "report", "--days", "30", "--candidate", "ada"]))
        said = json.loads(shown.call_args_list[-1].args[0])
        self.assertEqual(30, said["days"])
        self.assertTrue((self.folder / "learned.json").is_file())


class OperatorRouteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        for target, value in ((handoff.state, "folder"),):
            patch = mock.patch.object(target, value, return_value=self.folder)
            patch.start()
            self.addCleanup(patch.stop)
        handoff._slots["APP-abc123"] = {"data": {"url": "https://jobs.example.com/a"}, "at": time.time(),
                                   "result": None, "home": "window"}
        self.addCleanup(handoff._slots.clear)
        self.addCleanup(handoff._plans.clear)
        self.given = handoff.token()
        self.asked = []
        for name, value in (("_ai_host", mock.Mock(return_value=("codex", None))),
                            ("JOB_INLINE", 30)):
            patch = mock.patch.object(handoff, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def body(self, label="Preferred team", answer="Design"):
        raw = [{k: v for k, v in n.items() if k != "i"} for n in pills()]
        return {"label": label, "kind": "choice", "answer": answer, "nodes": raw,
                "kit": formlearn.kit_of(pills()), "host": "jobs.example.com"}

    def ai(self, steps):
        def ask(kind, payload, validate, **_):
            self.asked.append((kind, payload))
            try:
                return validate({"steps": steps}), "standard"
            except ValueError as error:  # as hosts.ask does once every tier was refused
                raise handoff.hosts.TaskFailed(str(error)) from error
        return mock.patch.object(handoff.hosts, "ask", side_effect=ask)

    def test_a_checked_plan_comes_back_and_becomes_a_recipe_once_it_worked(self):
        steps = [{"do": "select_option", "index": 3, "option": "Design"}, {"do": "verify_value", "index": 2}]
        with self.ai(steps):
            self.assertEqual({"steps": steps}, handoff.operate("APP-abc123", self.body(), self.given))
        kind, payload = self.asked[0]
        self.assertEqual(("operate_control", "Design", False), (kind, payload["answer"], payload["answer_withheld"]))
        self.assertEqual({"kept": True, "quarantined": False},
                         handoff.operated("APP-abc123", {"kit": self.body()["kit"], "ok": True, "used": "ai"}, self.given))
        kept = formlearn.usable_recipes(self.folder)[self.body()["kit"]]["steps"]
        self.assertEqual("ANSWER", kept[0]["option"])  # kept for any answer
        self.assertIn("recipes", handoff.learned_parts("https://jobs.example.com/b"))

    def test_the_operator_refuses_what_it_must_not_touch(self):
        with self.ai([{"do": "click", "index": 7}]):  # Submit: refused at every try
            self.assertEqual({"steps": None}, handoff.operate("APP-abc123", self.body(), self.given))
        for label in ("Password", "Enter the verification code", "Upload your CV", "Are you a robot?"):
            with self.ai([]):
                self.assertEqual({"steps": None}, handoff.operate("APP-abc123", self.body(label), self.given))
        bad = {**self.body(), "kit": "0000000000000000"}  # a kit that is not this snapshot's
        self.assertEqual({"steps": None}, handoff.operate("APP-abc123", bad, self.given))
        self.assertIsNone(handoff.operate("APP-abc123", self.body(), "guess"))
        self.assertIsNone(handoff.operate("APP-abc999", self.body(), self.given))

    def test_a_sensitive_answer_never_reaches_the_ai(self):
        with self.ai([{"do": "select_option", "index": 3, "option": "ANSWER"}]):
            handoff.operate("APP-abc123", self.body("Do you require visa sponsorship?", "No"), self.given)
        payload = self.asked[0][1]
        self.assertEqual((None, True), (payload["answer"], payload["answer_withheld"]))
        self.assertNotIn('"No"', json.dumps(payload))


if __name__ == "__main__":
    unittest.main()
