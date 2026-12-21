import json
import tempfile
import unittest
from pathlib import Path

from ja import discovery, mail, tracking, workflow
from ja.db import transaction


class OperationsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="rolecraft-operations-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_board_revisions_sponsorship_and_enrichment(self):
        seeds = [
            {
                "adapter": "greenhouse",
                "board": "synthetic",
                "company": "Synthetic employer",
                "locations": {"London": {"country": "GB", "city": "London", "language": "en"}},
            }
        ]
        posting = {
            "id": 1,
            "internal_job_id": 10,
            "title": "Implementation Specialist",
            "location": {"name": "London"},
            "absolute_url": "https://job-boards.greenhouse.io/synthetic/jobs/1?utm_source=test",
            "content": "<p>We offer visa sponsorship.</p><p>Coordinate client onboarding.</p>",
        }

        def fetch(url, etag):
            self.assertIn("/v1/boards/synthetic/jobs", url)
            return 200, {"ETag": "one"}, {"jobs": [posting]}

        with transaction(self.root, create=True) as db:
            state = discovery.states(db)
            batches = list(discovery.fetch_batches(seeds, state, fetch=fetch))
            first = discovery.persist(db, batches)
            self.assertEqual(1, first[0]["new"])
            self.assertEqual(1, discovery.persist(db, batches)[0]["unchanged"])
            self.assertEqual("one", discovery.states(db)["etags"]["greenhouse:synthetic"])
            shortlist = discovery.shortlist(db)["vacancies"]
            self.assertEqual("A", shortlist[0]["sponsorship"]["category"])
            prepared = discovery.enrich(
                db,
                shortlist[0]["vacancy_id"],
                {
                    "requirements": ["client onboarding"],
                    "hiring_problem": "Improve onboarding.",
                },
            )
            self.assertEqual(prepared["apply_url"], posting["absolute_url"])
            self.assertFalse(workflow.store_job(db, prepared)["existing"])
            posting["content"] += "<p>We cannot provide visa sponsorship.</p>"
            updates = list(discovery.fetch_batches(seeds, state, fetch=fetch))
            self.assertEqual(1, discovery.persist(db, updates)[0]["changed"])
            self.assertEqual("SPONSOR_D", discovery.shortlist(db)["rejected"][0]["reason"])

    def test_feed_error_does_not_expire_jobs_and_missing_runs_do(self):
        seed = discovery.read_seed({"adapter": "ashby", "board": "synthetic", "company": "Test"})
        item = discovery.normalize(
            seed,
            {
                "title": "Analyst",
                "location": "Dublin",
                "jobUrl": "https://jobs.ashbyhq.com/synthetic/one",
                "descriptionPlain": "Sample job ad.",
            },
        )
        with transaction(self.root, create=True) as db:
            discovery.persist(db, [(seed, {"vacancies": [item], "complete": True, "etag": None})])
            errors = [(seed, {"error": "HTTP 429", "host": "api.ashbyhq.com", "retry_at": 99})]
            discovery.persist(db, errors)
            self.assertEqual(0, db.execute("SELECT missed_runs FROM vacancies").fetchone()[0])
            empty = [(seed, {"vacancies": [], "complete": True, "etag": None})]
            self.assertEqual(0, discovery.persist(db, empty)[0]["expired"])
            self.assertEqual(1, discovery.persist(db, empty)[0]["expired"])

    def test_tracking_state_and_duplicate_application_url(self):
        with transaction(self.root, create=True) as db:
            db.execute("INSERT INTO profile_revisions(digest, profile_json) VALUES ('p', '{}')")
            for app_id, tracking_code in (("A1", "a"), ("A2", "b")):
                job = {
                    "title": "Analyst",
                    "company": "Test",
                    "apply_url": f"https://jobs.lever.co/test/one?utm_source={tracking_code}",
                }
                db.execute(
                    "INSERT INTO jobs(id,source,external_id,content_hash,job_json) VALUES (?, 'test', ?, ?, ?)",
                    (app_id, app_id, app_id, json.dumps(job)),
                )
                db.execute(
                    "INSERT INTO applications(id,job_id,profile_digest,state,model_json) "
                    "VALUES (?,?,'p','docs_ready','{}')",
                    (app_id, app_id),
                )
                docs = self.root / "applications" / app_id
                docs.mkdir(parents=True)
                for file in tracking.ATTACHMENTS:
                    (docs / file).write_text(f"{app_id} {file}")
            with self.assertRaisesRegex(ValueError, "submission"):
                tracking.record_outcome(db, self.root, "A1", "interview", None, "Employer email.")
            first = tracking.record_outcome(
                db, self.root, "A1", "submitted", "REF", "Portal receipt."
            )
            self.assertFalse(first["existing"])
            self.assertTrue(
                tracking.record_outcome(
                    db,
                    self.root,
                    "A1",
                    "submitted",
                    "REF",
                    "Portal receipt.",
                )["existing"]
            )
            with self.assertRaisesRegex(ValueError, "already on record"):
                tracking.record_outcome(db, self.root, "A2", "submitted", None, "Other receipt.")
            unmatched = self.root / "unmatched.eml"
            unmatched.write_text(
                "Subject: Interview invitation\n\nPlease schedule your interview.\n"
            )
            with self.assertRaisesRegex(ValueError, "exact application reference"):
                mail.import_email(db, self.root, "A1", unmatched)
            matched = self.root / "matched.eml"
            matched.write_text(
                "Subject: Interview invitation for REF\nMessage-ID: <test@example.com>\n\n"
                "Please schedule your interview.\n"
            )
            self.assertEqual("interview", mail.import_email(db, self.root, "A1", matched)["status"])
            self.assertEqual({"interview": 1, "docs_ready": 1}, tracking.report(db)["counts"])
            fresh_job = {
                "title": "Analyst",
                "company": "Test",
                "apply_url": "https://jobs.lever.co/test/another-posting",
            }
            db.execute(
                "INSERT INTO jobs(id,source,external_id,content_hash,job_json) VALUES('A3','test','a3','a3',?)",
                (json.dumps(fresh_job),),
            )
            db.execute(
                "INSERT INTO applications(id,job_id,profile_digest,state,model_json) "
                "VALUES('A3','A3','p','docs_ready','{}')"
            )
            tracking.begin_submission(db, "A3", "review-hash")
            self.assertEqual(
                "uncertain", tracking.finish_submission(db, self.root, "A3", None)["state"]
            )
            with self.assertRaisesRegex(ValueError, "requires reconciliation"):
                tracking.begin_submission(db, "A3", "review-hash")
