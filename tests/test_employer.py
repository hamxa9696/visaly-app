"""Finding an employer's own site, this job on it and the address they take applications at,
when a job board lists a job with no way to apply. Pages here are made up; nothing is fetched."""

import unittest

from ja import employer, hosts

PAGES = {
    "https://www.northwindanalytics.com/": (
        "<title>Northwind Analytics - Data</title><a href='/contact-us/'>Contact</a>"
        "<a href='https://northwind-analytics.jobs.personio.com/'>Jobs</a> johndoe@company.com"),
    "https://www.northwindanalytics.com/contact-us/": (
        "<title>Contact | Northwind Analytics</title> Write to info@northwind.ie or "
        "careers@northwind.ie."),
    "https://northwind-analytics.jobs.personio.com/": (
        "<title>Jobs at Northwind Analytics</title><a href='/job/1'>a</a><a href='/job/2'>b</a>"
        " yourmail@domain.com privacy@personio.com"),
    "https://northwind-analytics.jobs.personio.com/job/1": "<title>Sales Director | Jobs at Northwind Analytics</title>",
    "https://northwind-analytics.jobs.personio.com/job/2": "<title>Operations Executive | Jobs at Northwind Analytics</title>",
    "https://www.northwind.com/": "<title>Northwind Shoes</title>",  # another company's name
}
ABOUT = "We are Northwind Analytics. We sell data."


def get(url, limit=0, timeout=0):
    if url not in PAGES:
        raise OSError("not found")
    return url, PAGES[url]


class FinderTests(unittest.TestCase):
    def find(self, title, **kwargs):
        return employer.find("NORTHWIND LIMITED", title, ABOUT, "IE", get=get, pause=0, **kwargs)

    def test_this_job_on_their_hiring_board_is_found_by_its_title(self):
        found = self.find("Operations Executive")
        self.assertEqual("https://northwind-analytics.jobs.personio.com/job/2", found["job"])
        self.assertEqual("https://www.northwindanalytics.com/", found["site"])

    def test_without_the_job_their_application_address_comes_first(self):
        found = self.find("Office Manager")
        self.assertIsNone(found["job"])
        self.assertEqual(["careers@northwind.ie", "info@northwind.ie"], found["emails"])
        # placeholders and the hiring system's own addresses are never offered
        self.assertFalse({"johndoe@company.com", "yourmail@domain.com", "privacy@personio.com"}
                         & set(found["emails"]))

    def test_a_site_in_someone_else_s_name_is_not_theirs(self):
        self.assertFalse(employer._named(PAGES["https://www.northwind.com/"], ["northwind", "analytics"]))

    def test_the_writer_searches_only_when_nothing_is_at_the_likely_addresses(self):
        asked = []
        told = {"website": "https://www.trading-name.com/", "confidence": "high"}
        PAGES["https://www.trading-name.com/"] = "<title>Trading Name</title> jobs@trading-name.com"
        self.addCleanup(PAGES.pop, "https://www.trading-name.com/")
        found = employer.find("Bluestone Personnel Limited", "Consultant", "Recruitment", "IE",
                              get=get, pause=0, ask=lambda p: asked.append(p) or told)
        self.assertEqual(1, len(asked))
        self.assertEqual(["jobs@trading-name.com"], found["emails"])
        self.assertEqual("writer", found["found_by"])
        self.find("Operations Executive", ask=lambda p: asked.append(p) or {})
        self.assertEqual(1, len(asked))  # found by the guesses: the writer was not asked
        # an unsure writer's page that does not carry the name is not used
        found = employer.find("Bluestone Personnel Limited", "Consultant", "Recruitment", "IE",
                              get=get, pause=0, ask=lambda p: {**told, "confidence": "low"})
        self.assertEqual([], found["emails"])


class RobustFinderTests(unittest.TestCase):
    """What real employer sites do that the finder missed."""

    def test_addresses_hidden_from_spam_robots_are_read(self):
        # Cloudflare's protection: the address XOR-ed with the first byte, in hex
        key, plain = 0x2A, "jobs@northwind.example"
        code = f"{key:02x}" + "".join(f"{ord(c) ^ key:02x}" for c in plain)
        page = (f'<a href="/cdn-cgi/l/email-protection" data-cfemail="{code}">[email protected]</a>'
                " Write to hr [at] northwind [dot] example or "
                '<a href="mailto:careers%40northwind.example?subject=CV">us</a>')
        self.assertEqual({"jobs@northwind.example", "hr@northwind.example", "careers@northwind.example"},
                         set(employer.addresses(page)))

    def test_a_site_that_answers_only_over_plain_http_is_read(self):
        from unittest import mock  # noqa: PLC0415

        asked = []

        class Page:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def geturl(self):
                return asked[-1]

            def read(self, limit):
                return b"<title>Northwind</title>"

        def opener(request, timeout):
            asked.append(request.full_url)
            if request.full_url.startswith("https://"):
                raise OSError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed")
            return Page()
        public = [(2, 1, 6, "", ("93.184.216.34", 0))]
        with mock.patch.object(employer, "_open", side_effect=opener), \
                mock.patch.object(employer.socket, "getaddrinfo", return_value=public):
            final, page = employer._get("https://www.northwind.example/")  # noqa: SLF001
        self.assertEqual(["https://www.northwind.example/", "http://www.northwind.example/"], asked)
        self.assertIn("Northwind", page)

    def test_a_site_with_no_address_still_gets_the_writer_s_search(self):
        pages = {"https://www.fallowtransit.com/": "<title>Fallow Transit</title> Buses.",
                 "https://www.fallowtransit.com/team": "<title>Team - Fallow Transit</title> careers@fallowtransit.com"}

        def look(url, limit=0, timeout=0):
            if url not in pages:
                raise OSError("not found")
            return url, pages[url]
        asked = []
        found = employer.find("Fallow Transit Ltd", "Coordinator", "", "GB", get=look, pause=0,
                              ask=lambda p: asked.append(p) or {
                                  "emails": [{"address": "careers@fallowtransit.com",
                                              "found_on": "https://www.fallowtransit.com/team"}]})
        self.assertEqual("https://www.fallowtransit.com/", asked[0]["website"])
        self.assertEqual(["careers@fallowtransit.com"], found["emails"])

    def test_a_one_word_name_must_also_fit_the_job_s_place(self):
        pages = {"https://www.signal.com/": "<title>Signal</title> Offices in Lisbon and Porto.",
                 "https://www.signal.ca/": "<title>Signal</title> Our Calgary team. info@signal.ca"}

        def look(url, limit=0, timeout=0):
            if url not in pages:
                raise OSError("not found")
            return url, pages[url]
        found = employer.find("Signal Inc.", "Manager", "", "CA", get=look, pause=0,
                              place=("Calgary", "AB"))
        self.assertEqual("https://www.signal.ca/", found["site"])
        self.assertEqual(["info@signal.ca"], found["emails"])


class WholeNameTests(unittest.TestCase):
    def test_a_site_with_only_part_of_the_name_is_not_theirs(self):
        # "Mo & Charles" is not charles.eu; "Unit 11" is not unit.com.au
        pages = {"https://www.charles.eu/": "<title>Charles</title> info@charles.eu",
                 "https://www.unit.com.au/": "<title>Unit</title> support@unit.com.au",
                 "https://www.mocharles.com/": "<title>Mo & Charles</title> info@mocharles.com"}

        def look(url, limit=0, timeout=0):
            if url not in pages:
                raise OSError("not found")
            return url, pages[url]
        self.assertEqual(["info@mocharles.com"], employer.find(
            "Mo & Charles Inc", "Clerk", "", "CA", get=look, pause=0)["emails"])
        self.assertEqual([], employer.find("Unit 11 Inc", "Cook", "", "AU", get=look, pause=0)["emails"])

    def test_a_longer_name_may_go_by_its_first_two_words(self):
        pages = {"https://greengrassinc.com/": "<title>GREEN GRASS INC.</title> Email: info@greengrassinc.comWorking hours"}

        def look(url, limit=0, timeout=0):
            if url not in pages:
                raise OSError("not found")
            return url, pages[url]
        found = employer.find("Green Grass Productions Inc.", "Producer", "", "CA", get=look, pause=0)
        self.assertEqual(["info@greengrassinc.com"], found["emails"])


class WebSearchTests(unittest.TestCase):
    def test_only_finding_an_employer_may_search_the_web(self):
        config = hosts.routing()
        for host in ("claude", "codex"):
            find = hosts.command(host, "standard", "TASK: find_employer\n...", config, "out.txt")
            other = hosts.command(host, "standard", "TASK: write_letter\n...", config, "out.txt")
            self.assertTrue({"WebSearch", 'web_search="live"'} & set(find), host)
            self.assertFalse({"WebSearch", 'web_search="live"'} & set(other), host)


if __name__ == "__main__":
    unittest.main()
