import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ja import workflow
from ja.db import candidate_root, transaction
from ja.inputs import compile_profile, read_job, read_object
from ja.market import resolve_market
from ja.models import build_letter, build_models

FIXTURES = Path(__file__).parent / "fixtures"
RENDER_MARKETS = (
    ("uk", "A4", "uk", "Yours faithfully,"),
    ("canada", "Letter", "canada_en", "Sincerely,"),
    ("scotland", "A4", "scotland", "Yours faithfully,"),
    ("ireland", "A4", "ireland", "Yours faithfully,"),
    ("netherlands", "A4", "netherlands", "Kind regards,"),
    ("finland", "A4", "finland", "Kind regards,"),
    ("finland-sv", "A4", "finland_sv", "Kind regards,"),
)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="rolecraft-test-")
        self.addCleanup(self.directory.cleanup)
        env = patch.dict(os.environ, {"JA_DATA_HOME": self.directory.name})
        env.start()
        self.addCleanup(env.stop)
        self.folder = candidate_root("synthetic", create=True)

    def stage(self, connection, confirm=True):
        staged = workflow.stage(
            connection, self.folder, FIXTURES / "profile.json", FIXTURES / "sources"
        )
        if confirm:
            workflow.confirm(connection, staged["digest"])
        return staged

    def test_confirmation_gate_and_idempotent_prepare(self):
        with transaction(self.folder, create=True) as db:
            staged = self.stage(db, confirm=False)
            first = workflow.import_job(db, FIXTURES / "job-uk.json")
            self.assertTrue(workflow.import_job(db, FIXTURES / "job-uk.json")["existing"])
            with self.assertRaisesRegex(ValueError, "confirm"):
                workflow.prepare(db, first["job_id"])
            with self.assertRaisesRegex(ValueError, "Unknown profile digest"):
                workflow.confirm(db, "unreviewed")
            workflow.confirm(db, staged["digest"])
            self.assertEqual(
                workflow.prepare(db, first["job_id"]), workflow.prepare(db, first["job_id"])
            )

    def test_expired_lease_is_reissued_then_parks_after_three_leases(self):
        with transaction(self.folder, create=True) as db:
            self.stage(db)
            job = workflow.import_job(db, FIXTURES / "job-uk.json")
            workflow.prepare(db, job["job_id"])
            _, first = workflow.lease(db)
            self.assertEqual(3, workflow.lease(db)[0])
            db.execute("UPDATE tasks SET leased_until = 0")
            _, second = workflow.lease(db)
            self.assertNotEqual(first["lease_id"], second["lease_id"])
            with self.assertRaisesRegex(ValueError, "stale"):
                workflow.checked_lease(db, first["task_id"], first["lease_id"])
            db.execute("UPDATE tasks SET leased_until = 0")
            self.assertEqual(0, workflow.lease(db)[0])
            db.execute("UPDATE tasks SET leased_until = 0")
            self.assertEqual(3, workflow.lease(db)[0])
            self.assertEqual("parked", workflow.status(db)["applications"][0]["state"])

    def test_application_budget_parks_one_and_leases_the_next(self):
        with transaction(self.folder, create=True) as db:
            self.stage(db)
            uk = workflow.import_job(db, FIXTURES / "job-uk.json")
            ca = workflow.import_job(db, FIXTURES / "job-canada.json")
            first = workflow.prepare(db, uk["job_id"])
            second = workflow.prepare(db, ca["job_id"])
            db.execute(
                "INSERT INTO token_ledger(task_id, at, est_in, est_out) VALUES (?,0,9000,0)",
                (first["task_id"],),
            )
            self.assertEqual(second["task_id"], workflow.lease(db)[1]["task_id"])
            self.assertEqual("BUDGET_APP", workflow.status(db)["applications"][0]["park_reason"])

    def test_unsupported_numeric_claim_remains_unpublished(self):
        with transaction(self.folder, create=True) as db:
            self.stage(db)
            job = workflow.import_job(db, FIXTURES / "job-uk.json")
            workflow.prepare(db, job["job_id"])
            _, task = workflow.lease(db)
            result = read_object(FIXTURES / "letter-uk.json")
            result["slots"]["evidence"]["text"] = result["slots"]["evidence"]["text"].replace(
                "separate reports",
                "45 separate reports",
            )
            code, reply = workflow.complete(
                db, self.folder, task["task_id"], task["lease_id"], result
            )
            self.assertEqual(2, code)
            self.assertIn("LT_CLAIMS", reply["error"])
            self.assertGreater(workflow.ledger(db)["est_out"], 0)
            self.assertFalse((self.folder / "applications").exists())

    def test_long_or_missing_source_span_is_tidied_not_fatal(self):
        raw = read_object(FIXTURES / "profile.json")
        items = raw["evidence"] if isinstance(raw["evidence"], list) else list(raw["evidence"].values())
        long_item, empty_item = items[0], items[1]
        long_item["source_span"] = "word " * 80 + "\n  end"
        empty_item["source_span"] = ""
        candidate, _ = compile_profile(raw, (FIXTURES / "sources").resolve())
        spans = {entry["id"]: entry["source_span"] for entry in candidate["evidence"]} if isinstance(
            candidate["evidence"], list) else {k: v["source_span"] for k, v in candidate["evidence"].items()}
        long_span = spans[long_item["id"]]
        self.assertLessEqual(len(long_span), 160)
        self.assertTrue(long_span.endswith("…"))
        self.assertNotIn("\n", long_span)
        empty_span = spans[empty_item["id"]].rstrip("…")
        self.assertTrue(empty_span)
        self.assertTrue(" ".join(empty_item["description"].split()).startswith(empty_span))

    def test_draft_provenance_and_market_models(self):
        candidate, _ = compile_profile(
            read_object(FIXTURES / "profile.json"), (FIXTURES / "sources").resolve()
        )
        for fixture, paper, market, closing in RENDER_MARKETS:
            with self.subTest(market=market):
                job = read_job(read_object(FIXTURES / f"job-{fixture}.json"))
                model, brief = build_models(candidate, job)
                self.assertNotIn(candidate["contact"][2], json.dumps(brief))
                self.assertEqual(paper, model["cv"]["paper"])
                self.assertEqual(market, model["cv"]["market"])
                result = read_object(FIXTURES / f"letter-{fixture}.json")
                letter = build_letter(model, job, candidate, brief, result)
                self.assertEqual(
                    closing,
                    next(block["text"] for block in letter["blocks"] if block["type"] == "signoff"),
                )
        french_job = read_job(read_object(FIXTURES / "job-canada.json"))
        french_job["language"] = "fr-CA"
        resolved = resolve_market(french_job)
        self.assertEqual("quebec", resolved.id)
        self.assertTrue(resolved.documents_available)
        with self.assertRaisesRegex(ValueError, "LANGUAGE_BELOW_LEVEL"):
            resolve_market(french_job, {})

    @unittest.skipUnless(os.environ.get("JA_TEST_RENDER"), "Set JA_TEST_RENDER for PDF/DOCX tests")
    def test_render_supported_profiles_and_complete_idempotently(self):
        with transaction(self.folder, create=True) as db:
            self.stage(db)
            for fixture, _, _, _ in RENDER_MARKETS:
                with self.subTest(fixture=fixture):
                    job = workflow.import_job(db, FIXTURES / f"job-{fixture}.json")
                    workflow.prepare(db, job["job_id"])
                    _, task = workflow.lease(db)
                    result = read_object(FIXTURES / f"letter-{fixture}.json")
                    args = db, self.folder, task["task_id"], task["lease_id"], result
                    code, reply = workflow.complete(*args)
                    self.assertEqual(0, code, reply)
                    self.assertEqual("docs_ready", reply["state"])
                    path = Path(reply["documents"])
                    self.assertEqual(
                        {
                            "cv.pdf",
                            "cv.docx",
                            "letter.pdf",
                            "letter.docx",
                            "doc-model.json",
                            "doc-source.sha256",
                        },
                        {item.name for item in path.iterdir()},
                    )
                    entries = workflow.ledger(db, task["task_id"])
                    self.assertLessEqual(sum(entries.values()), 6000)
                    self.assertEqual((code, reply), workflow.complete(*args))
                    self.assertEqual(entries, workflow.ledger(db, task["task_id"]))


if __name__ == "__main__":
    unittest.main()
