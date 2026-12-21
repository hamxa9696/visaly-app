import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ja import fit


def cv(roles=3, bullets=4):
    blocks = [
        {"type": "name", "text": "Synthetic"},
        {"type": "title_line", "text": "Analyst"},
        {"type": "heading", "text": "Profile"},
        {"type": "paragraph", "text": "Summary"},
        {"type": "heading", "text": "Selected Achievements"},
        {"type": "bullet", "text": "Kept 1"},
        {"type": "skills", "text": " | ".join(f"S{i}" for i in range(12))},
    ]
    for role in range(roles):
        blocks.append({"type": "role", "text": f"Role {role}", "title": "T", "dates": "x"})
        blocks += [
            {"type": "bullet", "text": f"R{role}B{rank}", "fit": {"role": role, "rank": rank}}
            for rank in range(bullets)
        ]
    for kind in ("certification", "project", "tool"):
        blocks.append({"type": "heading", "text": kind, "section": kind})
        blocks += [{"type": "paragraph", "text": f"{kind}{i}", "section": kind} for i in range(4)]
    return {"kind": "cv", "max_pages": 2, "blocks": blocks}


def pages_by_size(limit):
    """Fake measurement: one page per `limit` weighted blocks; 10 pt text packs 20% tighter."""

    def measure(path, model):
        weight = len(model["blocks"]) * (model.get("body_pt", 11) / 11)
        pages = int(-(-weight // limit))
        fill = (weight - (pages - 1) * limit) / limit
        return {"pages": pages, "last_page_fill": round(fill, 3), "stranded": []}

    return measure


class FitTests(unittest.TestCase):
    def run_fit(self, model, limit):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(fit, "measure", pages_by_size(limit)),
        ):
            return fit.fit(model, lambda m, p: Path(p).write_bytes(b"%PDF"), Path(directory))

    def test_fitting_document_is_untouched(self):
        model = cv(roles=1, bullets=2)
        fitted, _, report = self.run_fit(model, 100)
        self.assertEqual([], report["trims"])
        self.assertEqual(len(model["blocks"]), len(fitted["blocks"]))

    def test_trims_in_order_and_never_touch_first_look(self):
        model = cv()
        fitted, _, report = self.run_fit(model, 15)
        self.assertEqual(["drop_tools", "drop_projects"], report["trims"])
        texts = [block["text"] for block in fitted["blocks"]]
        for kept in ("Summary", "Kept 1", "Role 0", "R0B0", "R0B1"):
            self.assertIn(kept, texts)
        self.assertNotIn("tool0", texts)
        self.assertLessEqual(report["pages"], 2)
        self.assertTrue(report["tidy"])

    def test_oldest_role_loses_bullets_first(self):
        model = cv()
        fitted, _, report = self.run_fit(model, 12)
        self.assertIn("older_roles_2", report["trims"])
        remaining = {
            role: sum(1 for b in fitted["blocks"] if b.get("fit", {}).get("role") == role)
            for role in range(3)
        }
        self.assertGreaterEqual(remaining[0], remaining[2])
        self.assertGreaterEqual(remaining[0], 2)

    def test_impossible_fit_raises(self):
        with self.assertRaisesRegex(ValueError, "page budget"):
            self.run_fit(cv(roles=6), 3)

    def test_letter_only_shrinks_text(self):
        letter = {"kind": "letter", "blocks": [{"type": "paragraph", "text": "x"}] * 30}
        fitted, _, report = self.run_fit(letter, 29)
        self.assertEqual(["body_10.5"], report["trims"])
        self.assertEqual(30, len(fitted["blocks"]))


if __name__ == "__main__":
    unittest.main()


class RealRenderFitTests(unittest.TestCase):
    @unittest.skipUnless(__import__("os").environ.get("JA_TEST_RENDER"), "Set JA_TEST_RENDER")
    def test_overlong_cv_is_trimmed_to_budget_in_chromium(self):
        from ja import render
        from ja.inputs import compile_profile, read_job, read_object
        from ja.models import build_models

        fixtures = Path(__file__).parent / "fixtures"
        profile, _ = compile_profile(
            read_object(fixtures / "profile.json"), (fixtures / "sources").resolve()
        )
        model, _ = build_models(profile, read_job(read_object(fixtures / "job-uk.json")))
        cv_model = model["cv"]
        filler = (
            "Coordinated weekly reporting with delivery teams and documented each "
            "reconciliation rule so that service records stayed consistent across sites."
        )
        extra = []
        for role in range(1, 13):
            extra.append(
                {
                    "type": "role",
                    "text": f"Analyst, Example {role}, Bristol",
                    "title": "Analyst",
                    "dates": f"01/201{role} – 12/201{role}",
                }
            )
            extra += [
                {"type": "bullet", "text": filler, "fit": {"role": role, "rank": rank}}
                for rank in range(4)
            ]
        cv_model["blocks"] += extra
        with tempfile.TemporaryDirectory() as directory:
            fitted, pdf, report = fit.fit(
                cv_model, lambda m, p: render.render_pdf(render.html(m), p), Path(directory)
            )
            self.assertLessEqual(report["pages"], 2)
            self.assertTrue(report["trims"])
            self.assertEqual(report["pages"], fit.measure(pdf, fitted)["pages"])
            first = [b["text"] for b in cv_model["blocks"][:8]]
            self.assertEqual(first, [b["text"] for b in fitted["blocks"][:8]])


class PrintTimeoutTests(unittest.TestCase):
    def test_hung_printer_is_killed_and_retried(self):
        import sys
        import time

        from ja import render

        with tempfile.TemporaryDirectory() as directory:
            worker = Path(directory) / "sleepy_worker.py"
            worker.write_text("import time\ntime.sleep(30)\n")
            sys.path.insert(0, directory)
            self.addCleanup(sys.path.remove, directory)
            with (
                patch.object(render, "PDF_WORKER", "sleepy_worker"),
                patch.object(render, "PDF_TIMEOUT_SECONDS", 1),
                patch.object(render.importlib.util, "find_spec", lambda name: object()),
            ):
                started = time.monotonic()
                with self.assertRaisesRegex(ValueError, "timed out"):
                    render.render_pdf("<p>x</p>", Path(directory) / "out.pdf")
                self.assertLess(time.monotonic() - started, 10)
