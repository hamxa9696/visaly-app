"""The candidate's readable Documents folder, and documents given as whole folders."""

import base64
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ja import library
from ja.web import vault
from tests.test_mail import seed


def data(text):
    return "data:text/plain;base64," + base64.b64encode(text.encode()).decode()


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        seed(self.folder, [("a1", "Fallow Transit Ltd", "Project Coordinator")])
        patch = mock.patch.object(vault.state, "folder", return_value=self.folder)
        patch.start()
        self.addCleanup(patch.stop)

    def test_documents_from_folders_are_sorted_by_the_folder_and_never_added_twice(self):
        out = vault.upload("Coursera ABC.txt", data("This certifies that Alex Morgan completed a course."), "Docs/Certificates")
        self.assertEqual("Coursera ABC.txt", out["name"])
        again = vault.upload("Coursera ABC.txt", data("This certifies that Alex Morgan completed a course."), "Docs/Certificates")
        self.assertTrue(again["same"])
        other = vault.upload("notes.txt", data("Led the move of 40 clients to the new platform in 2023."), "Docs/Proof")
        self.assertEqual("notes.txt", other["name"])
        clash = vault.upload("notes.txt", data("A different text about a different project, delivered early."), "Docs/Projects")
        self.assertEqual("notes (Projects).txt", clash["name"])
        degree = vault.upload("scan2024.txt", data("Bachelor of Business Administration awarded to Alex Morgan."), "Docs/Certificates")
        kinds = {d["name"]: d["kind"] for d in vault.documents()["documents"]}
        self.assertEqual("degree", kinds[degree["name"]])  # a degree is known as one, wherever it was kept
        # the candidate's own choice wins: this scan is a certificate after all
        vault.set_kind(degree["name"], "certificate")
        self.assertEqual("certificate", {d["name"]: d["kind"] for d in vault.documents()["documents"]}[degree["name"]])

    def test_each_application_is_filed_under_where_it_stands_and_old_places_are_cleared(self):
        vault.upload("Alex CV.txt", data("Alex Morgan, project coordinator. Delivered 30 projects on time."))
        app = self.folder / "applications" / "a1"
        app.mkdir(parents=True)
        (app / "cv.pdf").write_bytes(b"%PDF-1.4 test")
        (app / "answers.json").write_text('{"answers": {"Notice period": "1 month"}}', "utf-8")
        root = library.build(self.folder)
        home = root / "Applications" / "Sent - waiting for a reply"
        jobs = list(home.iterdir())
        self.assertEqual(["Fallow Transit Ltd - Project Coordinator"], [p.name for p in jobs])
        self.assertIn("Notice period", (jobs[0] / "Answers given.txt").read_text("utf-8"))
        self.assertTrue((root / "Your documents" / "CVs" / "Alex CV.txt").is_file())
        mine = root / "Applications" / "my own note.txt"
        mine.write_text("kept", "utf-8")
        (app / "cv.pdf").unlink()
        library.build(self.folder)
        self.assertFalse(home.exists())  # nothing left there: the empty folder goes too
        self.assertTrue(mine.is_file())  # what the candidate put there is never removed


    def test_the_folder_view_lists_folders_and_never_leaves_the_documents_folder(self):
        vault.upload("Alex CV.txt", data("Alex Morgan, project coordinator. Delivered 30 projects on time."))
        top = library.listing(self.folder)
        self.assertIn("Your documents", {f["name"] for f in top["folders"]})
        cvs = library.listing(self.folder, "Your documents/CVs")
        self.assertEqual(["Alex CV.txt"], [f["name"] for f in cvs["files"]])
        self.assertTrue(library.file_path(self.folder, "Your documents/CVs/Alex CV.txt").is_file())
        for bad in ("../onboarding", "Your documents/../../profile.db", ".visaly-made.json"):
            with self.assertRaises(ValueError):
                library.file_path(self.folder, bad)


class KnowledgeEditTests(unittest.TestCase):
    def test_changes_removals_and_own_facts_are_kept_after_an_update(self):
        from ja.writer import kb as kbmod  # noqa: PLC0415

        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            built = {"facts": [{"id": "F-1", "type": "achievement", "text": "Ran 30 projects.", "description": "Ran 30 projects.", "source": "cv.pdf"},
                               {"id": "F-2", "type": "tool", "text": "Jira.", "description": "Jira.", "source": "cv.pdf"}],
                     "stories": [{"id": "S-1", "situation": "A late launch.", "action": "planned it again", "result": "shipped on time", "confirmed": False}],
                     "values": [], "motivation": [], "inferences": [], "gaps": ["Why abroad?"], "confirmed": {"at": "x"}}
            path = folder / "writer" / "kb.yaml"
            with mock.patch.object(vault.state, "folder", return_value=folder):
                kbmod.save(path, built)
                view = vault.knowledge()
                first = view["facts"]["achievement"][0]
                vault.edit("facts", first["key"], {"text": "Ran 32 projects on time."})
                vault.edit("facts", view["facts"]["tool"][0]["key"], delete=True)
                story = vault.knowledge()["stories"][0]
                vault.edit("stories", story["key"], {"result": "shipped two weeks early"})
                vault.add_fact("award", "Named employee of the quarter in 2023.")
                again = vault.knowledge()
                self.assertEqual("Ran 32 projects on time.", again["facts"]["achievement"][0]["text"])
                self.assertTrue(again["facts"]["achievement"][0]["edited"])
                self.assertNotIn("tool", again["facts"])
                self.assertFalse(again["facts"]["achievement"][0]["new"])
                kbmod.save(path, built)  # an update writes the knowledge base afresh
                vault.reapply_edits()
                after = vault.knowledge()
                self.assertEqual("Ran 32 projects on time.", after["facts"]["achievement"][0]["text"])
                self.assertNotIn("tool", after["facts"])
                self.assertEqual("shipped two weeks early", after["stories"][0]["result"])
                self.assertEqual("your own words", after["facts"]["award"][0]["source"])
                with self.assertRaises(ValueError):
                    vault.edit("facts", "no such item", {"text": "x"})


class SetupGateTests(unittest.TestCase):
    def test_applying_waits_for_set_up_but_searching_does_not(self):
        from ja.web import tasks  # noqa: PLC0415

        with mock.patch.object(tasks, "ready_to_apply", return_value=["your documents"]), \
                mock.patch.object(tasks.state, "db") as db:
            with self.assertRaises(tasks.SetupNeeded):
                tasks.add("write", "job-1")
            db.return_value.__enter__.return_value.execute.return_value.fetchone.return_value = {"id": "W-1"}
            self.assertEqual("W-1", tasks.add("search", "x"))


class TidyTests(unittest.TestCase):
    def test_documents_become_plain_text_a_model_reads_easily(self):
        from ja.onboard import tidy  # noqa: PLC0415

        out = tidy("Project manage-\nment\n\n\n\n\u2022 Led 4 teams\n\u25aa Cut costs\nPage 2 of 3\n12")
        self.assertEqual("Project management\n\n- Led 4 teams\n- Cut costs", out)


class LocalFactsTests(unittest.TestCase):
    def test_the_local_model_keeps_only_facts_whose_words_are_in_the_document(self):
        from ja.writer import build  # noqa: PLC0415

        answers = {"facts": [
            {"type": "volunteer", "text": "Volunteered at a food bank.", "quote": "volunteered every Saturday at the food bank"},
            {"type": "award", "text": "Won a national prize.", "quote": "won the national prize"},
            {"type": "hobby", "text": "Likes chess.", "quote": "chess"}]}
        result = build.local_result({"cv.txt": "I volunteered every Saturday at the food bank in 2022. I play chess."},
                                    ask=lambda text: answers)
        self.assertEqual(["Volunteered at a food bank."], [f["text"] for f in result["extra_facts"]])
        self.assertTrue(result["gaps"])

    def test_the_writer_chosen_in_set_up_builds_the_facts(self):
        from ja.writer import build  # noqa: PLC0415

        with mock.patch("ja.policy.load", return_value={"writer": "claude"}), \
                mock.patch.object(build.hosts, "available", return_value={"claude": True, "codex": True}), \
                mock.patch.dict("os.environ", {"ROLECRAFT_HOST": ""}):
            self.assertEqual("claude", build.choose_host(Path(".")))
        with mock.patch("ja.policy.load", return_value={}), \
                mock.patch.object(build.hosts, "detect_host", side_effect=build.hosts.HostError("none")), \
                mock.patch.dict("os.environ", {"ROLECRAFT_HOST": ""}):
            self.assertIsNone(build.choose_host(Path(".")))


class StrategyCheckTests(unittest.TestCase):
    def test_a_strategy_must_rest_on_known_facts(self):
        from ja.writer import strategy  # noqa: PLC0415

        role = {"title": "Project Coordinator", "fit": "strong", "why": "Ran 30 projects.", "evidence": ["F-1"]}
        good = {"summary": "Aim at delivery roles.", "roles": [role] * 3,
                "industries": [{"name": "Logistics", "fit": "good", "why": "x", "evidence": ["F-1"]}] * 3,
                "countries": [{"code": "IE", "why": "x"}], "emphasise": ["x"], "next_steps": ["x"]}
        self.assertIs(good, strategy.check(good, {"F-1"}, {"IE"}))
        bad = {**good, "roles": [{**role, "evidence": ["F-9"]}] * 3, "countries": [{"code": "US", "why": "x"}]}
        with self.assertRaises(ValueError) as caught:
            strategy.check(bad, {"F-1"}, {"IE"})
        self.assertIn("F-9", str(caught.exception))
        self.assertIn("US", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
