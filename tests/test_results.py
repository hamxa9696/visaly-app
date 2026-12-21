"""What sent applications got back: counted in code, reviewed by the best model, and the
changes the candidate applies reaching the writer, the batches and the strategy."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from ja import hosts
from ja.db import transaction
from ja.writer import feedback, results


def ago(days):
    return time.strftime("%Y-%m-%dT10:00:00+00:00", time.gmtime(time.time() - days * 86400))


SENT = [  # id, title, country, days since sent, later status, what the employer said
    ("a1", "Senior Project Manager", "GB", 20, "rejected", "Hi Alex, ---------- we need 8 years in senior roles."),
    ("a2", "Senior Project Manager", "GB", 18, "rejected", "Thank you; we chose candidates with more senior experience."),
    ("a3", "Project Coordinator", "IE", 16, "interview", "We would like to invite you to an interview."),
    ("a4", "Account Executive", "GB", 30, None, ""),
    ("a5", "Account Executive", "GB", 25, None, ""),
    ("a6", "Project Coordinator", "IE", 3, None, ""),
    ("a7", "Operations Coordinator", "NL", 15, "acknowledged", "We received your application."),
    ("a8", "Project Coordinator", "GB", 10, None, ""),
    ("a9", "Business Development Executive", "GB", 21, "rejected", "Not selected."),
    ("a10", "Project Coordinator", "NL", 2, None, ""),
]


def seed(folder, sent=SENT):
    with transaction(folder, create=True) as connection:
        connection.execute("INSERT INTO profile_revisions VALUES ('p', '{}', '2026-12-01')")
        for app_id, title, country, days, status, said in sent:
            job = {"company": f"Northwind {app_id}", "title": title, "country": country, "source": "workable"}
            connection.execute("INSERT INTO jobs(id, source, external_id, content_hash, job_json) VALUES (?,?,?,?,?)",
                               (f"j-{app_id}", "test", app_id, "h", json.dumps(job)))
            connection.execute("INSERT INTO applications(id, job_id, profile_digest, state, model_json) "
                               "VALUES (?, ?, 'p', 'docs_ready', '{}')", (app_id, f"j-{app_id}"))
            connection.execute("INSERT INTO application_outcomes(application_id, status, at, evidence_json) "
                               "VALUES (?, 'submitted', ?, '{}')", (app_id, ago(days)))
            if status:
                observed = f"Email from jobs@northwind.example: {title} — {said}"
                connection.execute("INSERT INTO application_outcomes(application_id, status, at, evidence_json) "
                                   "VALUES (?, ?, ?, ?)", (app_id, status, ago(days - 2), json.dumps({"observed": observed})))


ANSWER = {
    "verdict": "Senior titles get rejected for years of experience; coordinator roles get answers.",
    "confidence": "low",
    "findings": [
        {"title": "Senior roles are rejected", "detail": "2 of 2 senior PM roles rejected for experience.",
         "kind": "not_working", "evidence": ["a1", "a2"]},
        {"title": "Coordinator roles get answers", "detail": "The one interview is a coordinator role.",
         "kind": "working", "evidence": ["a3", "a404"]},
        {"title": "Made up", "detail": "No application behind it.", "kind": "unclear", "evidence": ["zz"]},
    ],
    "suggestions": [
        {"title": "Stop applying for senior PM roles", "why": "Rejected for years.",
         "change": {"type": "stop_role", "title": "Senior Project Manager"}},
        {"title": "Apply for coordinator roles first", "why": "They answer.",
         "change": {"type": "focus_role", "title": "Project Coordinator"}},
        {"title": "Open with delivery work", "why": "Coordinator ads ask for it.",
         "change": {"type": "lead_with", "text": "Projects delivered on time for clients"}},
        {"title": "Apply in Ireland first", "why": "The interview came from there.",
         "change": {"type": "country_first", "code": "IE"}},
    ],
}


class ResultsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        seed(self.folder)
        goals = mock.patch("ja.writer.strategy.goals", return_value={"target_countries": ["GB", "IE", "NL"]})
        goals.start()
        self.addCleanup(goals.stop)

    def test_each_application_s_result_is_counted(self):
        rows = {r["id"]: r for r in results.gather(self.folder)}
        self.assertEqual(("rejected", "interview", "silent", "waiting", "acknowledged"),
                         tuple(rows[i]["status"] for i in ("a1", "a3", "a4", "a6", "a7")))
        self.assertEqual("waiting", rows["a8"]["status"])  # 10 days: too soon to call it silence
        self.assertTrue(rows["a1"]["said"].startswith("Hi Alex, we need 8 years"))  # the employer's words
        told = results.counts(list(rows.values()))
        self.assertEqual((10, 3, 1, 2), (told["total"]["sent"], told["total"]["rejected"],
                                         told["positive"], told["total"]["silent"]))
        self.assertEqual(2, told["by_title"]["Senior Project Manager"]["rejected"])

    def test_too_few_results_are_not_reviewed(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        seed(Path(tmp.name), SENT[:4])
        self.assertIn("at least 10", results.ready(results.gather(Path(tmp.name))))
        self.assertIsNone(results.ready(results.gather(self.folder)))

    def test_the_review_keeps_findings_with_real_evidence_and_changes_visaly_can_make(self):
        asked = []

        def invoker(host, tier, prompt, config):
            asked.append(tier)
            return json.dumps(ANSWER)

        with mock.patch("ja.writer.strategy.payload", side_effect=ValueError("no kb")):
            entry = results.analyse(self.folder, "claude", invoker=invoker)
        self.assertEqual(["top"], asked)  # the strongest model reads the results
        self.assertEqual(["Senior roles are rejected", "Coordinator roles get answers"],
                         [f["title"] for f in entry["findings"]])
        self.assertEqual(["a3"], entry["findings"][1]["evidence"])  # an unknown ID is dropped
        self.assertEqual(4, len(entry["suggestions"]))
        self.assertTrue((self.folder / "writer" / results.FILE).is_file())

    def test_a_change_visaly_cannot_make_or_a_country_not_targeted_is_refused(self):
        rows = results.gather(self.folder)
        bad = {**ANSWER, "suggestions": [
            {"title": "x", "why": "y", "change": {"type": "rewrite_history", "text": "z"}},
            {"title": "x", "why": "y", "change": {"type": "country_first", "code": "US"}}]}
        with self.assertRaises(ValueError):
            results.check(bad, rows, {"GB", "IE", "NL"})

    def test_applied_changes_reach_the_writer_and_can_be_undone(self):
        with mock.patch("ja.writer.strategy.payload", side_effect=ValueError("no kb")):
            entry = results.analyse(self.folder, "claude", invoker=lambda *a: json.dumps(ANSWER))
        ids = [s["id"] for s in entry["suggestions"]]
        results.apply(self.folder, ids)
        changes = results.active(self.folder)
        self.assertEqual(["Senior Project Manager"], changes["stop_role"])
        self.assertEqual(["IE"], changes["country_first"])
        self.assertIn("Lead with: Projects delivered on time for clients", feedback.guidance(self.folder))
        lead = next(i for i in results.active_list(self.folder) if i["type"] == "lead_with")
        results.undo(self.folder, lead["id"])
        self.assertNotIn("Projects delivered", feedback.guidance(self.folder))

    def test_role_titles_match_by_their_words(self):
        self.assertTrue(results.matches("Senior Project Manager (Remote)", ["Senior Project Manager"]))
        self.assertFalse(results.matches("Project Manager", ["Senior Project Manager"]))
        self.assertFalse(results.matches("Anything", []))

    def test_the_strongest_model_reviews_and_a_lighter_one_writes(self):
        with mock.patch.object(hosts, "available", return_value={"claude": True, "codex": False}):
            told = results.models(self.folder, "claude")
        jobs = {j["kind"]: j for j in told["jobs"]}
        self.assertEqual(("top", "Claude Opus"), (jobs["results_review"]["tier"], jobs["results_review"]["model"]))
        self.assertEqual("top", jobs["career_strategy"]["tier"])
        self.assertEqual(("standard", "Claude Sonnet"), (jobs["write_letter"]["tier"], jobs["write_letter"]["model"]))


if __name__ == "__main__":
    unittest.main()
