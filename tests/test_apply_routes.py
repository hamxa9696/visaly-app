"""Where a job is applied for, and what stands in the way of its form."""

import os
import unittest
from unittest import mock

from ja import applylinks

EURES = "https://europa.eu/eures/portal/jv-se/jv-details/{}?lang=en"


def details(instructions, emails=(), website=None):
    contacts = [{"communications": {"emails": [{"uri": e} for e in emails]}}] if emails else []
    return {"jvProfiles": {"xx": {"applicationInstructions": instructions,
                                  "personContacts": contacts, "employer": {"website": website}}}}


class EuresRouteTests(unittest.TestCase):
    """EURES only lists a job: its posting names where to apply."""

    def test_a_link_in_how_to_apply_is_the_route(self):
        found = details(['Pour postuler, utiliser le lien suivant : <a href="https://candidat.'
                         'francetravail.example/offres/detail/123">https://candidat.francetravail.'
                         'example/offres/detail/123</a>'])
        with mock.patch.object(applylinks, "_eures_details", return_value=found):
            self.assertEqual("https://candidat.francetravail.example/offres/detail/123",
                             applylinks.resolve(EURES.format("AAA1")))

    def test_the_job_page_comes_before_the_employers_home_page(self):
        found = details(["Internetadresse: https://www.northwind.example\nDetails: <a href="
                         '"https://www.jobagency.example/jobdetail/10001-S">10001-S</a>'],
                        emails=["jobs@northwind.example"], website="http://www.northwind.example")
        with mock.patch.object(applylinks, "_eures_details", return_value=found):
            self.assertEqual("https://www.jobagency.example/jobdetail/10001-S",
                             applylinks.resolve(EURES.format("AAA2")))

    def test_an_email_route_keeps_the_posting_and_says_where_to_send(self):
        from ja.web import handoff  # noqa: PLC0415

        found = details(["CV with attached letter"], emails=["Jobs@Northwind.example"])
        with mock.patch.object(applylinks, "_eures_details", return_value=found):
            url = EURES.format("AAA3")
            self.assertEqual(url, applylinks.resolve(url))
            how = applylinks.eures_how(url)
        self.assertEqual(["jobs@northwind.example"], how["emails"])
        message = handoff.eures_message(how)
        self.assertIn("by email", message)
        self.assertIn("jobs@northwind.example", message)

    def test_a_named_portal_with_no_link_is_explained(self):
        from ja.web import handoff  # noqa: PLC0415

        found = details(["Application Method: Via the JobsIreland portal"])
        with mock.patch.object(applylinks, "_eures_details", return_value=found):
            how = applylinks.eures_how(EURES.format("AAA4"))
        self.assertIsNone(how["link"])
        self.assertIn("JobsIreland portal", handoff.eures_message(how))

    def test_other_links_are_not_eures(self):
        self.assertIsNone(applylinks.eures_how("https://jobs.example.com/apply"))

    def test_eures_unreachable_leaves_the_link_as_it_was(self):
        with mock.patch.object(applylinks, "_get", side_effect=OSError("offline")):
            applylinks._eures_details.cache_clear()
            url = EURES.format("AAA5")
            self.assertEqual(url, applylinks.resolve(url))


@unittest.skipUnless(os.environ.get("JA_TEST_RENDER"), "Set JA_TEST_RENDER for browser tests")
class CookieBannerTests(unittest.TestCase):
    """The automatic sender's answer to a cookie banner (forms.decline_cookies)."""

    def answer(self, body):
        from playwright.sync_api import sync_playwright  # noqa: PLC0415

        from ja import forms  # noqa: PLC0415
        from ja.render import chromium_override  # noqa: PLC0415

        with sync_playwright() as driver:
            browser = driver.chromium.launch(executable_path=chromium_override())
            page = browser.new_page()
            page.set_content("<title>Job</title><button>Apply now</button>" + body)
            pressed = forms.decline_cookies(page)
            seen = page.evaluate("document.body.dataset.said || ''")
            browser.close()
        return pressed, seen

    def test_declining_is_chosen_when_the_banner_offers_it(self):
        pressed, seen = self.answer(
            "<div id=cookie-banner>We use cookies. <button onclick=\"document.body.dataset.said='yes'\">"
            "Accept all cookies</button><button onclick=\"document.body.dataset.said='no'\">"
            "Accept only essential cookies</button></div>")
        self.assertEqual(("Accept only essential cookies", "no"), (pressed, seen))

    def test_a_banner_with_only_ok_is_accepted(self):
        pressed, seen = self.answer(
            "<div class=notice>This website uses cookies. <button onclick=\"document.body.dataset."
            "said='ok'; this.parentNode.remove()\">OK</button></div>")
        self.assertEqual(("OK", "ok"), (pressed, seen))

    def test_an_i_agree_that_is_not_about_cookies_is_left_alone(self):
        pressed, seen = self.answer(
            "<div>Please read our privacy notice before you apply. <button onclick=\"document.body."
            "dataset.said='agreed'\">I agree</button></div>")
        self.assertEqual((None, ""), (pressed, seen))


if __name__ == "__main__":
    unittest.main()
