"""Finding an employer's site and address with the names, pages and answers real job seekers
meet: legal words only, accents, other scripts, common words, redirects, parked domains, huge
pages, hidden and fake addresses, failing networks and a writer that answers badly. Every page
here is made up; nothing is fetched."""

import ast
import socket
import ssl
import sys
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from ja import employer


def site(pages, calls=None):
    """A getter that answers only for the given pages; (final, page) tuples are redirects."""

    def get(url, limit=0, timeout=0):
        if calls is not None:
            calls.append(url)
        if url not in pages:
            raise OSError("not found")
        value = pages[url]
        return value if isinstance(value, tuple) else (url, value)
    return get


def find(company, title="Clerk", about="", country="CA", pages=None, **kwargs):
    kwargs.setdefault("pause", 0)
    return employer.find(company, title, about, country, get=site(pages or {}), **kwargs)


class NamesTests(unittest.TestCase):
    def test_a_name_made_only_of_legal_words_guesses_nothing_and_asks_the_writer(self):
        calls, asked = [], []
        found = employer.find("The Company Ltd", "Clerk", "", "GB", get=site({}, calls), pause=0,
                              ask=lambda p: asked.append(p) or {})
        self.assertEqual([], calls)
        self.assertEqual(1, len(asked))
        self.assertIsNone(found["site"])
        self.assertEqual(([], []), employer.guesses("Ltd"))

    def test_empty_and_missing_names_titles_and_descriptions_do_not_break_the_finder(self):
        for company, title, about in (("", "", ""), (None, None, None), ("   ", "Cook", None)):
            found = employer.find(company, title, about, None, get=site({}), pause=0, place=None,
                                  ask=lambda p: {})
            self.assertEqual([], found["emails"])
            self.assertIsNone(found["job"])

    def test_accented_names_are_found_at_their_plain_letter_addresses(self):
        self.assertEqual(["cafe", "muller"], employer.tokens("Café Müller GmbH"))
        sites, _ = employer.guesses("Café Müller GmbH", "DE")
        self.assertIn("https://www.cafemuller.de/", sites)
        self.assertIn("https://www.cafemueller.de/", sites)
        self.assertIn("https://www.atkinsrealis.com/", employer.guesses("AtkinsRéalis")[0])
        pages = {"https://www.cafemueller.de/": "<title>Café Müller | Bäckerei</title> "
                                                 "bewerbung@cafemueller.de"}
        found = find("Café Müller GmbH", "Barista", "", "DE", pages)
        self.assertEqual("https://www.cafemueller.de/", found["site"])
        self.assertEqual(["bewerbung@cafemueller.de"], found["emails"])

    def test_names_in_other_scripts_go_to_the_writer_without_guesses(self):
        for company in ("株式会社ノースウィンド", "شركة نورثويند"):
            calls, asked = [], []
            employer.find(company, "Engineer", "", "AE", get=site({}, calls), pause=0,
                          ask=lambda p: asked.append(p) or {})
            self.assertEqual([], calls, company)
            self.assertEqual(company, asked[0]["company"])

    def test_ampersands_and_numbers_stay_in_the_address(self):
        self.assertIn("https://www.att.com/", employer.guesses("AT&T Inc")[0])
        self.assertIn("https://www.3m.com/", employer.guesses("3M Company")[0])

    def test_a_very_long_name_never_makes_an_address_longer_than_the_web_allows(self):
        sites, boards = employer.guesses("Northwind " * 40 + "Ltd", "GB")
        for url in sites + boards:
            host = url.split("/")[2]
            self.assertTrue(all(len(label) <= 63 for label in host.split(".")), url)

    def test_the_trading_name_takes_only_capitalised_words_after_the_first(self):
        self.assertEqual("Northwind Analytics", employer.brand(
            "NORTHWIND LIMITED", "Northwind Analytics is a data company."))
        # "Moving" does not start with the name "Mo"
        self.assertEqual("Mo Charles", employer.brand("Mo & Charles Inc", "Moving fast. More."))
        self.assertEqual("Cafe Muller", employer.brand("Café Müller GmbH",
                                                       "Café Müller ist ein Familienbetrieb."))


class SitesTests(unittest.TestCase):
    def test_a_company_named_like_a_famous_site_does_not_get_that_site(self):
        pages = {"https://www.apple.com/": "<title>Apple</title> Apple Ireland. Choose Ireland."}
        found = find("Apple Ltd", "Picker", "", "IE", pages, place=("Cork",))
        self.assertIsNone(found["site"])

    def test_sites_are_told_apart_by_whole_labels_not_letters(self):
        self.assertTrue(employer._theirs("https://careers.fedex.com/", ["fedex"]))  # not x.com
        self.assertTrue(employer._theirs("https://www.freedom.co.uk/", ["freedom"]))  # not reed.co
        self.assertFalse(employer._theirs("https://x.com/northwind", ["northwind"]))
        self.assertFalse(employer._theirs("https://ie.linkedin.com/company/northwind", ["northwind"]))
        self.assertFalse(employer._theirs("https://www.reed.co.uk/jobs/northwind", ["northwind"]))

    def test_a_guess_sent_on_to_a_social_page_or_a_job_board_is_not_their_site(self):
        pages = {"https://www.northwindanalytics.com/": (
            "https://www.linkedin.com/company/northwind-analytics",
            "<title>Northwind Analytics | LinkedIn</title> jobs@northwindanalytics.com")}
        found = find("Northwind Analytics Ltd", pages=pages)
        self.assertIsNone(found["site"])
        self.assertEqual([], found["emails"])

    def test_a_domain_for_sale_in_their_name_is_not_their_site(self):
        pages = {"https://www.northwindanalytics.com/": (
            "<title>northwindanalytics.com</title> This domain is for sale! "
            "sales@northwindanalytics.com")}
        self.assertIsNone(find("Northwind Analytics Ltd", pages=pages)["site"])

    def test_their_own_page_that_sends_the_reader_to_a_job_board_is_not_this_job(self):
        pages = {"https://www.northwindanalytics.com/": "<title>Northwind Analytics</title>"
                                                       "<a href='/jobs/clerk'>Clerk</a>",
                 "https://www.northwindanalytics.com/jobs/clerk": (
                     "https://ca.indeed.com/viewjob?jk=1", "<title>Clerk - Northwind | Indeed</title>"
                                                         " jobs@indeed.com")}
        found = find("Northwind Analytics Ltd", "Office Clerk", pages=pages)
        self.assertIsNone(found["job"])
        self.assertNotIn("https://ca.indeed.com/viewjob?jk=1", found["pages"])

    def test_a_page_with_no_title_is_not_taken_for_theirs_and_does_not_break_the_crawl(self):
        pages = {"https://www.northwindanalytics.com/": "<html><body>Hello</body></html>"}
        self.assertIsNone(find("Northwind Analytics Ltd", pages=pages)["site"])
        found = find("Northwind Analytics Ltd", pages=pages,
                     website="https://www.northwindanalytics.com/")
        self.assertEqual("https://www.northwindanalytics.com/", found["site"])
        self.assertIsNone(found["job"])

    def test_a_page_of_thousands_of_links_is_read_in_good_time(self):
        links = "".join(f"<a href='/about/team-{i}'>{i}</a>" for i in range(20_000))
        pages = {"https://www.northwindanalytics.com/": "<title>Northwind Analytics</title>" + links}
        calls = []
        start = time.monotonic()
        employer.find("Northwind Analytics Ltd", "Clerk", "", "CA", get=site(pages, calls),
                      pause=0)
        self.assertLess(time.monotonic() - start, 3)

    def test_an_address_at_the_end_of_a_huge_page_is_found(self):
        page = "<title>Northwind Analytics</title>" + "<p>lorem ipsum</p>" * 30_000 + \
            " careers@northwindanalytics.com"
        found = find("Northwind Analytics Ltd", pages={"https://www.northwindanalytics.com/": page})
        self.assertEqual(["careers@northwindanalytics.com"], found["emails"])

    def test_a_one_word_title_is_found_beside_the_company_s_name_not_in_it(self):
        pages = {"https://www.northwindanalytics.com/": "<title>Northwind Analytics</title>"
                                                       "<a href='/careers/'>Careers</a>",
                 "https://www.northwindanalytics.com/careers/": (
                     "<title>Careers | Northwind Analytics</title><a href='/careers/cook-12'>x</a>"),
                 "https://www.northwindanalytics.com/careers/cook-12": "<title>Cook | Northwind Analytics</title>"}
        found = find("Northwind Analytics Ltd", "Cook", pages=pages)
        self.assertEqual("https://www.northwindanalytics.com/careers/cook-12", found["job"])
        # at Cook Ltd every page carries "Cook": that is the company, not the job
        pages = {"https://www.cookcatering.com/": "<title>Cook Catering</title>"
                                                 "<a href='/careers/'>Careers</a>",
                 "https://www.cookcatering.com/careers/": "<title>Careers | Cook Catering</title>"}
        self.assertIsNone(find("Cook Catering Ltd", "Cook", pages=pages)["job"])

    def test_a_one_word_name_fits_its_place_with_or_without_accents(self):
        pages = {"https://www.signal.ca/": "<title>Signal</title> Bureaux a Montreal. info@signal.ca"}
        found = find("Signal Inc.", "Manager", "", "CA", pages, place=("Montréal", "QC"))
        self.assertEqual(["info@signal.ca"], found["emails"])
        found = find("Signal Inc.", "Manager", "", "CA", pages, place=(None, 12, "Montréal"))
        self.assertEqual(["info@signal.ca"], found["emails"])


class AddressTests(unittest.TestCase):
    def test_addresses_in_image_text_are_read_but_picture_names_are_not(self):
        page = ('<img alt="Write to jobs@northwind.com" src="/logo@2x.png">'
                '<img srcset="/icon@3x.webp 3x"> sprite@2x.jpg')
        self.assertEqual(["jobs@northwind.com"], employer.addresses(page))

    def test_words_written_like_hidden_addresses_are_not_taken_for_addresses(self):
        page = ("Visit us at www.northwind.com. Find us at northwind.ie. Meet at the office at "
                "9 dot 30. Look at that dot thing. Write to sales at northwind dot com. Thanks.")
        self.assertEqual(["sales@northwind.com"], employer.addresses(page))
        # a full stop with a space after it ends the address
        self.assertEqual(["hr@northwind.co.uk"],
                         employer.addresses("hr [at] northwind [dot] co [dot] uk. Find us"))

    def test_placeholders_no_reply_and_hiring_system_addresses_are_never_offered(self):
        page = ("<title>Northwind Analytics</title> noreply@northwindanalytics.com "
                "no-reply@northwindanalytics.com firstname.lastname@northwindanalytics.com "
                "your.email@northwindanalytics.com us@northwindanalytics.com "
                "privacy@personio.de 0a1b2c@sentry.wixpress.com jobs@northwindanalytics.com")
        found = find("Northwind Analytics Ltd", pages={"https://www.northwindanalytics.com/": page})
        self.assertEqual(["jobs@northwindanalytics.com"], found["emails"])

    def test_tags_and_capitals_are_kept_and_lowered(self):
        self.assertEqual(["jobs+sales@northwind.co.uk"],
                         employer.addresses("JOBS+Sales@Northwind.CO.UK"))

    def test_real_long_endings_are_kept_and_run_on_words_are_cut(self):
        for kept in ("info@northwind.community", "jobs@northwind.consulting", "hr@northwind.company",
                     "hi@northwind.design", "jobs@northwind.com.au", "jobs@northwind.co.uk",
                     "jobs@northwind.careers"):
            self.assertEqual([kept], employer.addresses(f"Email {kept} today"), kept)
        for page, address in (("info@northwind.co.ukContact us", "info@northwind.co.uk"),
                              ("careers@northwind.comtel 555", "careers@northwind.com"),
                              ("info@northwind.consultingOpening hours", "info@northwind.consulting"),
                              ("jobs@northwind.com.auPhone", "jobs@northwind.com.au")):
            self.assertEqual([address], employer.addresses(page), page)

    def test_addresses_written_inside_page_scripts_are_read(self):
        page = r'<script>{"contact":"careers@northwind.com"}</script>'
        self.assertEqual(["careers@northwind.com"], employer.addresses(page))


class NetworkTests(unittest.TestCase):
    PUBLIC = [(2, 1, 6, "", ("93.184.216.34", 0))]

    def get_with(self, failure):
        asked = []

        def opener(request, timeout):
            asked.append(request.full_url)
            raise failure
        with mock.patch.object(employer, "_open", side_effect=opener), \
                mock.patch.object(employer.socket, "getaddrinfo", return_value=self.PUBLIC), \
                self.assertRaises(Exception):
            employer._get("https://www.northwind.example/")
        return asked

    def test_a_name_that_does_not_exist_is_not_tried_again_over_http(self):
        for error in (urllib.error.URLError(socket.gaierror(8, "nodename nor servname provided")),
                      urllib.error.URLError(socket.gaierror(11001, "getaddrinfo failed"))):  # Windows
            self.assertEqual(1, len(self.get_with(error)), error)

    def test_a_site_that_does_not_answer_in_time_is_not_tried_again(self):
        for error in (TimeoutError("The handshake operation timed out"),
                      urllib.error.URLError(TimeoutError("_ssl.c:989: The handshake operation timed out")),
                      urllib.error.URLError("timed out")):
            self.assertEqual(1, len(self.get_with(error)), error)

    def test_a_certificate_or_refused_https_is_tried_once_over_http(self):
        for error in (urllib.error.URLError(ssl.SSLError(1, "[SSL: WRONG_VERSION_NUMBER]")),
                      urllib.error.URLError(ConnectionRefusedError(61, "Connection refused")),
                      urllib.error.URLError(ConnectionRefusedError(
                          10061, "No connection could be made because the target machine "
                                 "actively refused it"))):  # Windows
            self.assertEqual(["https://www.northwind.example/", "http://www.northwind.example/"],
                             self.get_with(error), error)

    def test_pages_on_this_computer_or_its_network_are_never_read(self):
        with mock.patch.object(employer, "_open") as opened:
            for url in ("http://127.0.0.1:8765/api/tasks", "http://localhost:8765/",
                        "http://[::1]:8765/", "http://192.168.1.1/", "http://10.0.0.5/",
                        "http://printer.local/", "http://127.1/", "http://intranet/",
                        "file:///etc/passwd"):
                with self.assertRaises(ValueError, msg=url):
                    employer._get(url)
            # a public-looking name that points to this computer
            with mock.patch.object(employer.socket, "getaddrinfo",
                                   return_value=[(2, 1, 6, "", ("127.0.0.1", 0))]), \
                    self.assertRaises(ValueError):
                employer._get("https://localtest.example/")
        opened.assert_not_called()

    def test_a_proxy_s_fake_addresses_still_count_as_the_web(self):
        with mock.patch.object(employer.socket, "getaddrinfo",
                               return_value=[(2, 1, 6, "", ("198.18.0.7", 0))]):
            self.assertTrue(employer._resolves_public("https://www.northwind.example/"))

    def test_a_public_page_that_redirects_to_this_computer_is_not_followed(self):
        handler = employer._Redirects()
        with self.assertRaises(urllib.error.URLError):
            handler.redirect_request(None, None, 302, "Found", {}, "http://127.0.0.1:8765/api")

    def test_a_page_in_windows_1252_keeps_its_accents(self):
        self.assertIn("Café Müller", employer._text(
            b"<meta charset='windows-1252'><title>Caf\xe9 M\xfcller</title>"))
        self.assertIn("Café Müller", employer._text(b"<title>Caf\xe9 M\xfcller</title>"))
        self.assertIn("Café", employer._text("<title>Café</title>".encode("latin-1"), "iso-8859-1"))
        # a UTF-8 page cut in the middle of a letter is still read as UTF-8
        cut = "<title>Café Müller</title> é".encode()[:-1]
        self.assertIn("Café Müller", employer._text(cut))

    def test_the_finder_imports_nothing_only_unix_has(self):
        tree = ast.parse(Path(employer.__file__).read_text(encoding="utf-8"))
        names = {alias.name.split(".")[0] for node in ast.walk(tree)
                 if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names}
        names |= {node.module.split(".")[0] for node in ast.walk(tree)
                  if isinstance(node, ast.ImportFrom) and node.module}
        self.assertFalse(names & {"fcntl", "termios", "pwd", "grp", "resource", "posix"})

    def test_finding_works_the_same_on_windows(self):
        pages = {"https://www.northwindanalytics.com/": "<title>Northwind Analytics</title> "
                                                       "careers@northwindanalytics.com"}
        with mock.patch.object(sys, "platform", "win32"):
            found = find("Northwind Analytics Ltd", pages=pages)
        self.assertEqual(["careers@northwindanalytics.com"], found["emails"])


class WriterTests(unittest.TestCase):
    def test_a_writer_that_fails_or_answers_with_the_wrong_kind_of_thing_changes_nothing(self):
        def boom(payload):
            raise RuntimeError("writer crashed")
        for ask in (boom, lambda p: "https://www.northwind.com/", lambda p: ["x"], lambda p: 42,
                    lambda p: None, lambda p: {"emails": "careers@northwind.com"},
                    lambda p: {"website": 123, "job": ["https://x"], "emails": [None, 5, "a"]}):
            found = employer.find("Northwind Analytics Ltd", "Clerk", "", "CA", get=site({}),
                                  pause=0, ask=ask)
            self.assertEqual([], found["emails"])
            self.assertIsNone(found["found_by"])

    def test_the_writer_is_asked_when_the_job_board_gives_no_description(self):
        asked = []
        employer.find("Northwind Analytics Ltd", "Clerk", None, "CA", get=site({}), pause=0,
                      ask=lambda p: asked.append(p) or {})
        self.assertEqual("", asked[0]["about"])

    def test_the_writer_s_garbage_local_and_listing_addresses_are_never_read(self):
        calls = []
        told = {"confidence": "high", "website": "javascript:alert(1)",
                "careers": "http://127.0.0.1:8765/api/settings", "job": "https://www.linkedin.com/jobs/1",
                "emails": [{"address": "a@b.com", "found_on": "ftp://northwind.com/"},
                           {"address": "c@d.com", "found_on": "http://localhost/"},
                           {"address": "e@f.com", "found_on": "https://"},
                           {"address": "g@h.com", "found_on": "  https://www.indeed.com/cmp/x  "}]}
        found = employer.find("Northwind Analytics Ltd", "Clerk", "", "CA", get=site({}, calls),
                              pause=0, ask=lambda p: told)
        guesses = set(employer.guesses("Northwind Analytics", "CA")[0][:48]) | set(
            employer.guesses("Northwind Analytics", "CA")[1])
        self.assertEqual(set(), set(calls) - guesses)
        self.assertEqual([], found["emails"])

    def test_a_writer_named_page_in_another_s_name_is_not_used_unless_the_writer_is_sure(self):
        pages = {"https://www.othername.com/": "<title>Other Name</title> jobs@othername.com"}
        for confidence, expected in (("low", []), ("high", ["jobs@othername.com"])):
            found = find("Northwind Analytics Ltd", pages=pages, ask=lambda p, c=confidence: {
                "website": " https://www.othername.com/ ", "confidence": c})
            self.assertEqual(expected, found["emails"], confidence)


if __name__ == "__main__":
    unittest.main()
