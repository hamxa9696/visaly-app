"""Changing a CV or letter in the browser: the AI rewrites only the selected words, under the same
facts check as every letter; an accepted change makes the files again and is kept as feedback the
writer reads; a sent application's documents never change."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ja import hosts
from ja.db import transaction
from ja.web import editor
from ja.writer import feedback

APP = "APP-0123456789abcdef"
PROFILE = {"name": "Alex Example", "evidence": {
    "EV-ACH-001": {"type": "achievement",
                   "bullet": "Cut order errors by 30% across 4 warehouses at Northwind Ltd"},
    "EV-ROLE-001": {"type": "role", "title": "Operations Lead", "company": "Northwind Ltd",
                    "start": "2019-01"}}}
MODEL = {
    "cv": {"kind": "cv", "blocks": [
        {"type": "name", "text": "Alex Example"},
        {"type": "heading", "text": "Professional Profile"},
        {"type": "paragraph", "text": "Operations lead who is a passionate team player."},
        {"type": "bullet", "text": "Cut order errors by 30% across 4 warehouses."},
    ]},
    "letter": {"kind": "letter", "blocks": [
        {"type": "paragraph", "text": "I run warehouses."},
        {"type": "signature", "text": "Alex Example"},
    ]},
}


def answer_with(text):
    def invoke(host, tier, prompt, config=None):
        return json.dumps({"text": text})
    return invoke


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        with transaction(self.folder, create=True) as connection:
            connection.execute("INSERT INTO profile_revisions VALUES ('p', ?, '2026-12-01')",
                               (json.dumps(PROFILE),))
            job = {"company": "Contoso", "title": "Warehouse Manager", "country": "GB"}
            connection.execute("INSERT INTO jobs(id, source, external_id, content_hash, job_json) "
                               "VALUES ('j1','test','x','h',?)", (json.dumps(job),))
            connection.execute("INSERT INTO applications(id, job_id, profile_digest, state, "
                               "model_json) VALUES (?, 'j1', 'p', 'docs_ready', '{}')", (APP,))
        self.docs = self.folder / "applications" / APP
        self.docs.mkdir(parents=True)
        (self.docs / "doc-model.json").write_text(json.dumps(MODEL), encoding="utf-8")
        for patch in (mock.patch("ja.web.state.folder", return_value=self.folder),
                      mock.patch("ja.web.extract.cloud_host", return_value="claude"),
                      mock.patch.object(hosts, "limited", return_value=False),
                      mock.patch.object(hosts, "form_waiting", create=True)):
            patch.start()
            self.addCleanup(patch.stop)
        self.rendered = []

        def republish(folder, app_id, models, kinds=("cv", "letter")):
            self.rendered.append(kinds)
            (self.docs / "doc-model.json").write_text(json.dumps(models), encoding="utf-8")
            return models
        patch = mock.patch("ja.render.republish", side_effect=republish)
        patch.start()
        self.addCleanup(patch.stop)

class AddedFactTests(Base):
    """The candidate says what to change in their own words. When that tells Visaly something
    new about them, the same AI call returns it as a fact with its kind, and keeping the change
    adds it to what Visaly knows, for every later CV and letter."""

    def setUp(self):
        super().setUp()
        from ja.writer import kb as kbmod
        kbmod.save(self.folder / "writer" / "kb.yaml", {
            "version": 1, "facts": [{"id": "F1", "type": "achievement", "text": "Ran 4 warehouses.",
                                     "description": "Ran 4 warehouses.", "confirmed": True}],
            "stories": [], "values": [], "motivation": [], "inferences": [],
            "confirmed": {"at": "2026-12-01"}})
        self.text = MODEL["letter"]["blocks"][0]["text"]

    def ask(self, instruction, answer):
        def invoke(host, tier, prompt, config=None):
            return json.dumps(answer)
        return editor.rewrite(APP, "letter", 0, 0, len(self.text), instruction, invoker=invoke)

    def facts(self):
        from ja.web import vault
        return {kind: [f["text"] for f in items] for kind, items in vault.knowledge()["facts"].items()}

    def test_a_new_figure_in_the_request_is_sorted_into_the_facts_when_kept(self):
        got = self.ask("say I cut picking time by 41% in 2024", {
            "text": "I run warehouses and cut picking time by 41%.",
            "new_fact": {"type": "achievement", "text": "Cut picking time by 41% in 2024."}})
        self.assertEqual({"type": "achievement", "text": "Cut picking time by 41% in 2024."}, got["fact"])
        self.assertNotIn("Cut picking time by 41% in 2024.", self.facts()["achievement"])  # not before Keep
        editor.apply(APP, "letter", 0, got["text"], instruction="say I cut picking time by 41% in 2024",
                     fact=got["fact"])
        self.assertIn("Cut picking time by 41% in 2024.", self.facts()["achievement"])
        # a later rewrite may use it with no mention of it in the request
        later = self.ask("add a result", {"text": "I cut picking time by 41%.", "new_fact": None})
        self.assertIn("41%", later["text"])

    def test_the_kind_is_the_one_picked_and_a_wording_change_adds_nothing(self):
        got = self.ask("add that I hold a PMP", {
            "text": "I run warehouses and hold a PMP.",
            "new_fact": {"type": "certification", "text": "Holds the PMP certification."}})
        self.assertEqual("certification", got["fact"]["type"])
        plain = self.ask("plainer words", {"text": "I manage warehouses."})
        self.assertIsNone(plain["fact"])

    def test_a_fact_saying_more_than_the_request_is_never_returned(self):
        with self.assertRaises(editor.Refused):
            self.ask("say I cut picking time", {
                "text": "I run warehouses and cut picking time.",
                "new_fact": {"type": "achievement", "text": "Cut picking time by 75%."}})


class EditorTests(Base):
    def test_the_document_comes_as_parts_only_some_of_them_editable(self):
        doc = editor.document(APP)
        self.assertTrue(doc["editable"])
        self.assertEqual([b["editable"] for b in doc["cv"]], [False, True, True, True])
        self.assertEqual([b["editable"] for b in doc["letter"]], [True, False])

    def test_only_the_selected_words_are_rewritten(self):
        text = MODEL["cv"]["blocks"][2]["text"]
        start = text.index("is a passionate team player")
        got = editor.rewrite(APP, "cv", 2, start, len(text) - 1, "less cliché",
                             invoker=answer_with("cut order errors across warehouses"))
        self.assertEqual(got["text"], "Operations lead who cut order errors across warehouses.")
        self.assertEqual(got["selected"], "is a passionate team player")
        self.assertEqual(json.loads((self.docs / "doc-model.json").read_text("utf-8")), MODEL)

    def test_an_invented_figure_is_never_shown(self):
        text = MODEL["cv"]["blocks"][3]["text"]
        with self.assertRaises(editor.Refused) as caught:
            editor.rewrite(APP, "cv", 3, 0, len(text), "sound bigger",
                           invoker=answer_with("Cut order errors by 75% across 12 warehouses."))
        self.assertIn("facts check", str(caught.exception))

    def test_a_figure_the_candidate_gives_is_theirs(self):
        text = MODEL["letter"]["blocks"][0]["text"]
        got = editor.rewrite(APP, "letter", 0, 0, len(text), "say I led 12 people",
                             invoker=answer_with("I run warehouses and led 12 people."))
        self.assertIn("12 people", got["text"])

    def test_name_and_contact_come_from_the_profile(self):
        with self.assertRaises(editor.Refused):
            editor.rewrite(APP, "cv", 0, 0, 4, "shorter", invoker=answer_with("Al"))

    def test_an_accepted_change_makes_the_files_again_and_teaches_the_writer(self):
        doc = editor.apply(APP, "cv", 2, "Operations lead who cut order errors.",
                           instruction="no clichés like passionate",
                           selected="a passionate team player", replacement="cut order errors")
        self.assertEqual(self.rendered, [("cv",)])
        self.assertEqual(doc["cv"][2]["text"], "Operations lead who cut order errors.")
        self.assertTrue(doc["can_undo"])
        self.assertIn("no clichés like passionate", feedback.guidance(self.folder))
        self.assertEqual(doc["learned"][0]["after"], "cut order errors")

    def test_undo_puts_it_back_and_the_writer_forgets_it(self):
        editor.apply(APP, "cv", 2, "Operations lead.", instruction="shorter")
        doc = editor.undo(APP)
        self.assertEqual(doc["cv"][2]["text"], MODEL["cv"]["blocks"][2]["text"])
        self.assertFalse(doc["can_undo"])
        self.assertNotIn("shorter", feedback.guidance(self.folder))
        with self.assertRaises(editor.Refused):
            editor.undo(APP)

    def test_a_sent_application_stays_as_sent(self):
        with transaction(self.folder) as connection:
            connection.execute("INSERT INTO application_outcomes(application_id, status, at, "
                               "evidence_json) VALUES (?, 'submitted', '2026-12-02', '{}')", (APP,))
        self.assertFalse(editor.document(APP)["editable"])
        with self.assertRaises(editor.Refused):
            editor.apply(APP, "cv", 2, "Changed.")
        with self.assertRaises(editor.Refused):
            editor.rewrite(APP, "cv", 2, 0, 5, "x", invoker=answer_with("y"))
        self.assertEqual(self.rendered, [])

    def test_a_failed_render_changes_nothing(self):
        with mock.patch("ja.render.republish", side_effect=ValueError("exceeds the page budget")):
            with self.assertRaises(editor.Refused):
                editor.apply(APP, "cv", 2, "x " * 50)
        self.assertFalse(editor.document(APP)["can_undo"])
        self.assertEqual(feedback.edits(self.folder), [])

    def test_unknown_application_ids_are_refused(self):
        for bad in ("../etc", "APP-zz", ""):
            with self.assertRaises(editor.Refused):
                editor.document(bad)


if __name__ == "__main__":
    unittest.main()


class KeywordTests(Base):
    def setUp(self):
        super().setUp()
        model = json.loads(json.dumps(MODEL))
        model["cv"]["requirements"] = ["order errors", "warehouses"]
        (self.docs / "doc-model.json").write_text(json.dumps(model), encoding="utf-8")

    def test_the_ads_keywords_in_the_selection_are_kept(self):
        text = MODEL["cv"]["blocks"][3]["text"]
        with self.assertRaises(editor.Refused) as caught:
            editor.rewrite(APP, "cv", 3, 0, len(text), "plainer",
                           invoker=answer_with("Made fewer mistakes across 4 sites."))
        self.assertIn("order errors", str(caught.exception))
        got = editor.rewrite(APP, "cv", 3, 0, len(text), "plainer",
                             invoker=answer_with("Cut order errors by 30% in 4 warehouses."))
        self.assertEqual(got["replacement"], "Cut order errors by 30% in 4 warehouses.")

    def test_a_first_look_failure_is_said_plainly(self):
        error = ValueError("CV_FIRST_LOOK: top 35% needs the target title, two numbers and five "
                           "keywords (4 of 5 keywords).")
        with mock.patch("ja.render.republish", side_effect=error):
            with self.assertRaises(editor.Refused) as caught:
                editor.apply(APP, "cv", 3, "Cut mistakes by 30%.")
        said = str(caught.exception)
        self.assertIn("words from the job ad", said)
        self.assertIn("order errors", said)
        self.assertNotIn("CV_FIRST_LOOK", said)
