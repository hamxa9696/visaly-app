import hashlib
import os
import tempfile
import unittest
from pathlib import Path

from ja.portal import RECEIPT, apply_approved_values, portal_vendor, prepare_review, proposed_fields
from ja.render import chromium_override


class PortalTests(unittest.TestCase):
    def test_vendor_requires_an_exact_supported_host(self):
        self.assertEqual("lever", portal_vendor("https://jobs.lever.co/example/vacancy"))
        for url in (
            "https://jobs.lever.co.example.com/vacancy",
            "https://jobs.lever.co@other.com/vacancy",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                portal_vendor(url)

    def test_pdf_mime_and_explicit_profile_answers(self):
        fields = [
            {"label": "Resume", "type": "file", "accepts": "application/pdf", "required": True},
            {"label": "Email *", "type": "email", "required": True},
            {"label": "Accept Terms", "type": "checkbox", "required": True},
        ]
        documents = {"cv.pdf": {"file": "/tmp/test/cv.pdf", "sha256": "placeholder"}}
        proposed = proposed_fields(
            fields, {"Email": "synthetic@example.com", "Accept Terms": "yes"}, documents
        )
        self.assertEqual(["upload", "answer", "answer"], [field["status"] for field in proposed])
        declined = proposed_fields(fields, {"Accept Terms": "no"}, documents)
        self.assertEqual("unanswered", declined[2]["status"])

    @unittest.skipUnless(os.environ.get("JA_TEST_RENDER"), "Set JA_TEST_RENDER for browser tests")
    def test_form_is_inspected_without_filling_or_clicking(self):
        from playwright.sync_api import sync_playwright

        with (
            sync_playwright() as driver,
            driver.chromium.launch(
                executable_path=chromium_override(),
                chromium_sandbox=True,
            ) as browser,
        ):
            page = browser.new_page(offline=True)
            page.set_content("""
                <form>
                  <label>Email <input required type=email name=email></label>
                  <label>Résumé <input required type=file accept=application/pdf></label>
                  <label>Work authorization <input required></label>
                  <button>Submit</button>
                </form>
            """)
            package = {
                "application_id": "synthetic",
                "documents": [{"file": "/tmp/synthetic/cv.pdf", "sha256": "placeholder"}],
            }
            _, result = prepare_review(page, package, {"Email": "synthetic@example.com"})
            self.assertEqual(["Work authorization"], result["missing_required_fields"])
            self.assertEqual("", page.locator('input[name="email"]').input_value())
            self.assertEqual("", page.locator('input[type="file"]').input_value())

    @unittest.skipUnless(os.environ.get("JA_TEST_RENDER"), "Set JA_TEST_RENDER for browser tests")
    def test_reviewed_values_and_attachment_advance_only_when_clicked(self):
        from playwright.sync_api import sync_playwright

        with (
            tempfile.TemporaryDirectory(prefix="rolecraft-portal-fixture-") as temporary,
            sync_playwright() as driver,
            driver.chromium.launch(
                executable_path=chromium_override(), chromium_sandbox=True
            ) as browser,
        ):
            cv = Path(temporary) / "cv.pdf"
            cv.write_bytes(b"Synthetic document fixture")
            page = browser.new_page(offline=True)
            page.set_content("""
                <form>
                  <label>Email <input required type=email name=email></label>
                  <label>Resume <input required type=file accept=application/pdf></label>
                  <button>Submit application</button>
                </form>
                <p id="receipt"></p>
                <script>document.querySelector("form").addEventListener("submit", event => {
                  event.preventDefault(); document.querySelector("#receipt").textContent = "Application submitted";
                });</script>
            """)
            package = {
                "application_id": "synthetic",
                "documents": [
                    {"file": str(cv), "sha256": hashlib.sha256(cv.read_bytes()).hexdigest()}
                ],
            }
            form, review = prepare_review(page, package, {"Email": "synthetic@example.com"})
            button = apply_approved_values(form, review)
            self.assertEqual([], review["missing_required_fields"])
            self.assertEqual("", page.locator("#receipt").inner_text())
            self.assertTrue(page.locator('input[type="file"]').input_value().endswith("cv.pdf"))
            button.click()
            self.assertTrue(page.get_by_text(RECEIPT).first.is_visible())

    @unittest.skipUnless(os.environ.get("JA_TEST_RENDER"), "Set JA_TEST_RENDER for browser tests")
    def test_live_form_options_reach_the_answer_resolver(self):
        from playwright.sync_api import sync_playwright

        seen = {}

        def resolver(fields):
            seen.update({field["label"]: field["options"] for field in fields})
            return {
                "Email": "synthetic@example.com",
                "Visa sponsorship": "No",
                "Privacy notice": "yes",
            }

        with (
            sync_playwright() as driver,
            driver.chromium.launch(
                executable_path=chromium_override(), chromium_sandbox=True
            ) as browser,
        ):
            page = browser.new_page(offline=True)
            page.set_content("""
                <form>
                  <label>Email <input required type=email name=email></label>
                  <label>Visa sponsorship <select required>
                    <option value="">Select...</option><option>Yes</option><option>No</option>
                  </select></label>
                  <label>Privacy notice <input required type=checkbox></label>
                  <button>Submit</button>
                </form>
            """)
            package = {"application_id": "synthetic", "documents": []}
            form, review = prepare_review(page, package, resolver)
            self.assertEqual(["Yes", "No"], seen["Visa sponsorship"])
            self.assertEqual([], review["missing_required_fields"])
            apply_approved_values(form, review)
            self.assertEqual(
                "No", page.locator("select").evaluate("e => e.selectedOptions[0].text")
            )
            self.assertTrue(page.locator("input[type=checkbox]").is_checked())
