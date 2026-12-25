"""What sent applications got back: counted in code, reviewed by the best model, and the
changes the candidate applies reaching the writer, the batches and the strategy."""

import calendar
import json
import os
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
    "score": 4,
    "score_why": "Senior roles are beyond the facts.",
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
        self.assertEqual(("standard", "Claude Sonnet"), (jobs["write_letter"]["tier"], jobs["write_letter"]["model"]))



HANDS_ON = [(f"b{n}", "Warehouse Operative", "CA", 20 + n, "rejected" if n < 4 else None, "Not selected.")
            for n in range(10)]


class CollarTests(unittest.TestCase):
    """White-collar and blue-collar applications are analysed apart, every analysis is kept,
    and each change is applied for the writer the candidate picks."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        seed(self.folder, SENT + HANDS_ON)
        goals = mock.patch("ja.writer.strategy.goals", return_value={"target_countries": ["GB", "IE", "NL", "CA"]})
        kb = mock.patch("ja.writer.strategy.payload", side_effect=ValueError("no kb"))
        for patch in (goals, kb):
            patch.start()
            self.addCleanup(patch.stop)

    def analyse(self, collar, answer):
        seen = []

        def invoker(host, tier, prompt, config):
            seen.append(prompt)
            return json.dumps(answer)
        return results.analyse(self.folder, "claude", invoker=invoker, collar=collar), seen[0]

    def test_each_kind_of_work_is_analysed_on_its_own_applications(self):
        self.assertEqual({"b0"}, {r["id"] for r in results.gather(self.folder, "blue")} & {"b0", "a1"})
        self.assertNotIn("b0", {r["id"] for r in results.gather(self.folder, "white")})
        blue = {**ANSWER, "findings": [{**f, "evidence": ["b1", "b2"]} for f in ANSWER["findings"][:2]]}
        entry, prompt = self.analyse("blue", blue)
        self.assertEqual("blue", entry["collar"])
        self.assertIn("hands-on jobs", prompt)
        self.assertNotIn("Senior Project Manager", prompt.split("applications", 1)[-1].split("goals")[0])
        self.assertEqual(4, entry["score"])
        self.assertEqual([], results.reviews(self.folder, "white"))  # the white list has none yet

    def test_analyses_are_kept_newest_first_and_an_old_one_counts_as_white_collar(self):
        saved = {"reviews": [{"at": "2026-12-01T10:00:00", "verdict": "old"}], "applied": {}}
        results._save(self.folder, saved)
        self.analyse("white", ANSWER)
        self.assertEqual([ANSWER["verdict"], "old"], [r["verdict"] for r in results.reviews(self.folder, "white")])

    def test_another_analysis_waits_for_enough_new_answers(self):
        entry, _ = self.analyse("white", ANSWER)
        rows = results.gather(self.folder, "white")
        why = results.ready(rows, entry)
        self.assertIn("5 more employers", why)
        self.assertIn("Send more applications", why)  # only 3 are waiting: no date to give
        # two more silences: a8 (sent 10 days ago) and then a6 (3 days ago), in 11 days: the
        # day a6's own stamp (UTC) turns 14 days old, on the candidate's own calendar
        sent = calendar.timegm(time.strptime(ago(3)[:19], "%Y-%m-%dT%H:%M:%S"))
        day = time.localtime(sent + 14 * 86400)
        self.assertEqual(f"about {day.tm_mday} {time.strftime('%B', day)}", results.ready_on(rows, 2))
        self.assertIsNone(results.ready(rows, {**entry, "counts": {"answered": 0}}))

    def test_a_score_out_of_ten_is_required(self):
        with self.assertRaisesRegex(ValueError, "score"):
            results.check({k: v for k, v in ANSWER.items() if k != "score"}, results.gather(self.folder), {"GB"})

    def test_a_change_reaches_only_the_writer_it_was_applied_for(self):
        entry, _ = self.analyse("white", ANSWER)
        lead = next(s["id"] for s in entry["suggestions"] if s["change"]["type"] == "lead_with")
        stop = next(s["id"] for s in entry["suggestions"] if s["change"]["type"] == "stop_role")
        results.apply(self.folder, [lead], "white", "blue")
        results.apply(self.folder, [stop], "white", "both")
        self.assertIn("Projects delivered", feedback.guidance(self.folder, "blue"))
        self.assertNotIn("Projects delivered", feedback.guidance(self.folder, "white"))
        self.assertEqual(["Senior Project Manager"], results.active(self.folder, "white")["stop_role"])
        self.assertEqual(["Senior Project Manager"], results.active(self.folder, "blue")["stop_role"])
        saved = results.load(self.folder)  # a change applied before the split: both writers
        saved["applied"]["old"] = {"title": "t", "why": "w", "type": "writing_rule", "value": "Keep it short"}
        results._save(self.folder, saved)
        self.assertIn("Keep it short", results.active(self.folder, "blue")["writing_rule"])
        self.assertIn("Keep it short", results.active(self.folder, "white")["writing_rule"])


    def test_a_new_analysis_awaits_a_decision_until_implemented_or_kept(self):
        results._save(self.folder, {"reviews": [{"at": "2026-12-01T10:00:00", "verdict": "old"}], "applied": {}})
        self.assertIsNone(results.pending(self.folder, "white"))  # one from before: already decided
        entry, _ = self.analyse("white", ANSWER)
        self.assertEqual(entry["at"], results.pending(self.folder, "white")["at"])
        results.apply(self.folder, [entry["suggestions"][0]["id"]], "white", "white")
        self.assertIsNone(results.pending(self.folder, "white"))
        self.assertTrue(results.reviews(self.folder, "white")[0]["decided"])
        with mock.patch("time.strftime", return_value="2026-12-30T10:00:00"), mock.patch.object(results, "ready", return_value=None):
            self.analyse("white", ANSWER)
        self.assertIsNotNone(results.pending(self.folder, "white"))
        results.keep(self.folder, "white")  # keep the current strategy: decided, nothing applied
        self.assertIsNone(results.pending(self.folder, "white"))
        self.assertEqual(1, len(results.active_list(self.folder)))
        with self.assertRaises(ValueError):
            results.keep(self.folder, "white")


class ClockTests(unittest.TestCase):
    """Outcomes are stamped in UTC: the days since one, and the day a silence counts, are the
    same at any hour and in any time zone (they changed just after midnight)."""

    def at(self, zone, hour, minute, check):
        if not hasattr(time, "tzset"):
            self.skipTest("time zones are set this way only on Mac and Linux")
        before = os.environ.get("TZ")
        os.environ["TZ"] = zone
        time.tzset()
        try:
            now = calendar.timegm((2026, 12, 25, hour, minute, 0, 0, 0, 0))
            with mock.patch.object(results.time, "time", return_value=now):
                check(now)
        finally:
            if before is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = before
            time.tzset()

    def test_days_and_dates_do_not_move_with_the_hour_or_the_zone(self):
        for zone in ("Pacific/Kiritimati", "America/Los_Angeles", "Asia/Karachi", "UTC"):
            for hour, minute in ((23, 59), (0, 1), (12, 0)):
                def check(now):
                    stamp = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(now - 3 * 86400 - 60))
                    self.assertEqual(3, results._days(stamp))  # noqa: SLF001
                    self.assertEqual(0, results._days(time.strftime(  # noqa: SLF001
                        "%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 60))))
                    rows = [{"sent": stamp, "status": "waiting"}]
                    day = time.localtime(now - 3 * 86400 - 60 + 14 * 86400)
                    self.assertEqual(f"about {day.tm_mday} {time.strftime('%B', day)}",
                                     results.ready_on(rows, 1))
                with self.subTest(zone=zone, at=f"{hour:02}:{minute:02}"):
                    self.at(zone, hour, minute, check)

    def test_a_stamp_with_no_zone_is_local_and_a_bad_one_counts_nothing(self):
        self.assertEqual(0, results._days("not a date"))  # noqa: SLF001
        self.assertEqual(0, results._days(None))  # noqa: SLF001
        self.assertIsNone(results.ready_on([{"sent": "garbage", "status": "waiting"}], 1))
        self.assertGreaterEqual(results._days("2026-01-01"), 0)  # noqa: SLF001


if __name__ == "__main__":
    unittest.main()
