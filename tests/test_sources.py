"""New job sources: Teamtailor and Personio feeds, Workable's country search, hosted boards
found from a careers page or an official list. Recorded fixtures only; no network."""

import copy
import json
import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from ja import boards, discovery, screening, sponsors
from ja.db import transaction
from ja.web import places, sources

FIXTURES = Path(__file__).parent / "fixtures" / "sources"
TEAMTAILOR = (FIXTURES / "teamtailor.rss").read_text("utf-8")
PERSONIO = (FIXTURES / "personio.xml").read_text("utf-8")
DUTCH_TEAMTAILOR = TEAMTAILOR.replace("Chicago", "Amsterdam").replace(
    "United States", "Netherlands")
WORKABLE = (FIXTURES / "workable-search.html").read_text("utf-8")
WORKABLE_ROBOTS = """User-agent: *
Content-Signal: search=yes, ai-input=yes, ai-train=no
Allow: /search/*
Disallow: /search*?*
Disallow: /search
Disallow: */search/$
Disallow: /profile*
"""
PAGE_URL = "https://jobs.workable.com/search/united-kingdom/project-manager-jobs"


class Home(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        env = patch.dict(os.environ, {"JA_DATA_HOME": self.home.name})
        env.start()
        self.addCleanup(env.stop)
        discovery.employer_signals.cache_clear()
        self.addCleanup(discovery.employer_signals.cache_clear)
        sources._robots.clear()  # noqa: SLF001
        self.addCleanup(sources._robots.clear)  # noqa: SLF001
        self.folder = Path(self.home.name) / "candidates" / "test"
        self.folder.mkdir(parents=True)
        with transaction(self.folder, create=True):
            pass

    def db(self):
        return transaction(self.folder)

    def stored(self):
        with self.db() as connection:
            return [(row["board"], json.loads(row["vacancy_json"]), row["missed_runs"])
                    for row in connection.execute("SELECT * FROM vacancies ORDER BY id")]


class FeedTests(Home):
    def test_teamtailor_feed_becomes_vacancies(self):
        seed = discovery.read_seed(
            {"adapter": "teamtailor", "board": "career", "company": "Teamtailor", "auto": True})
        self.assertEqual("https://career.teamtailor.com/jobs.rss", seed.url)
        rows = discovery.board_rows("teamtailor", TEAMTAILOR)
        self.assertEqual(3, len(rows))
        first = discovery.normalize(seed, rows[0])
        self.assertEqual("Web Content Lead, SEO and AEO", first["title"])
        self.assertEqual("Stockholm, Sweden", first["location"])
        self.assertEqual("SE", first["structured_location"]["country"])
        dutch = discovery.board_rows("teamtailor", DUTCH_TEAMTAILOR)[2]
        self.assertEqual("NL", discovery.normalize(seed, dutch)["structured_location"]["country"])
        self.assertTrue(first["apply_url"].startswith("https://career.teamtailor.com/jobs/"))
        self.assertIn("Teamtailor is a global", first["description"])

    def test_personio_feed_becomes_vacancies(self):
        seed = discovery.read_seed(
            {"adapter": "personio", "board": "personio", "company": "Personio", "auto": True})
        self.assertEqual("https://personio.jobs.personio.de/xml?language=en", seed.url)
        rows = discovery.board_rows("personio", PERSONIO)
        self.assertEqual(2, len(rows))
        first = discovery.normalize(seed, rows[0])
        self.assertEqual("(Associate) Account Manager - Medium Business DACH (d/f/m)", first["title"])
        self.assertEqual("https://personio.jobs.personio.de/job/2919711", first["apply_url"])
        self.assertEqual("Berlin", first["location"])
        self.assertIn("Role Requirements", first["description"])

    def test_a_web_page_or_a_bad_slug_is_not_a_feed(self):
        with self.assertRaises(TypeError):
            discovery.board_rows("teamtailor", "<!DOCTYPE html><html><body>Not found</body></html>")
        with self.assertRaises(TypeError):
            discovery.board_rows("personio", TEAMTAILOR)
        with self.assertRaises(ValueError):
            discovery.board_rows("personio", "<workzag-jobs><position>")
        with self.assertRaises(ValueError):
            discovery.read_seed({"adapter": "teamtailor", "board": "a_b", "company": "A"})

    def test_feeds_run_through_the_engine(self):
        def read(url, etag):
            self.assertEqual("https://acme.teamtailor.com/jobs.rss", url)
            return 200, {}, TEAMTAILOR

        state = {"etags": {}, "limits": {}, "known": {}}
        seed = {"adapter": "teamtailor", "board": "acme", "company": "Acme", "auto": True}
        [(_seed, batch)] = list(discovery.fetch_batches([seed], state, fetch=read))
        self.assertEqual(3, len(batch["vacancies"]))
        self.assertTrue(batch["complete"])


class RobotsTests(Home):
    def test_workable_rules_allow_search_pages_only(self):
        rules = sources.robots_rules(WORKABLE_ROBOTS)
        self.assertTrue(sources.robots_match(rules, "/search/united-kingdom/sales-jobs"))
        self.assertFalse(sources.robots_match(rules, "/search/united-kingdom/sales-jobs?page=2"))
        self.assertFalse(sources.robots_match(rules, "/search"))
        self.assertFalse(sources.robots_match(rules, "/profile/me"))
        self.assertTrue(sources.robots_match(rules, "/view/abc/a-job"))

    def test_a_host_that_disallows_everyone_is_not_read(self):
        text = "User-agent: LinkedInBot\nAllow: /v1/companies/\nUser-agent: *\nDisallow: /\n"
        self.assertFalse(sources.allowed(
            "https://api.smartrecruiters.com/v1/companies/acme/postings", lambda u, a: text))

    def test_missing_robots_allows_and_unreachable_robots_denies(self):
        def missing(url, accept):
            raise HTTPError(url, 404, "Not Found", {}, None)

        def down(url, accept):
            raise HTTPError(url, 503, "Unavailable", {}, None)

        self.assertTrue(sources.allowed("https://a.example/jobs", missing))
        self.assertFalse(sources.allowed("https://b.example/jobs", down))


class WorkableTests(Home):
    def test_page_gives_relevant_postings_with_register_evidence(self):
        sponsors.store("GB", "https://www.gov.uk/register.csv",
                       [sponsors.entry("Vitabiotics Ltd", route="Skilled Worker", rating="A")])
        jobs = sources.workable_page(WORKABLE)
        self.assertEqual(4, len(jobs))
        rows = [sources.workable_vacancy(job, "GB") for job in jobs]
        self.assertTrue(all(rows))
        first = rows[0]
        self.assertEqual(("Project Manager", "Vitabiotics", "workable-gb"),
                         (first["title"], first["company"], first["board"]))
        self.assertEqual("GB", first["structured_location"]["country"])
        self.assertEqual("employer_register", first["sponsorship"]["kind"])
        self.assertEqual("Vitabiotics Ltd", first["sponsorship"]["evidence"]["employer"])
        self.assertTrue(first["apply_url"].startswith("https://jobs.workable.com/view/"))
        self.assertEqual("C", rows[1]["sponsorship"]["category"])  # not on the register

    def test_other_professions_and_other_countries_are_dropped_by_title_and_place(self):
        job = sources.workable_page(WORKABLE)[0]
        engineer = {**copy.deepcopy(job), "title": "Senior Software Engineer"}
        self.assertIsNone(sources.workable_vacancy(engineer, "GB"))
        self.assertIsNone(sources.workable_vacancy(job, "IE"))
        self.assertEqual([], sources.workable_page("<html>no data</html>"))

    def test_search_is_slow_obeys_robots_and_stops_when_refused(self):
        asked, waits = [], []

        def get(url, accept):
            asked.append(url)
            if url.endswith("/robots.txt"):
                return WORKABLE_ROBOTS
            if "sales-jobs" in url:
                raise HTTPError(url, 429, "Too Many Requests", {}, None)
            return WORKABLE

        rows, report = sources.workable_search(
            "GB", ("project-manager", "account-manager", "sales", "warehouse"), get=get,
            wait=waits.append)
        self.assertEqual(4, len(rows))  # the same four postings on both pages, kept once
        self.assertEqual(2, report["pages"])
        self.assertIn("429", report["stopped"])
        self.assertEqual([sources.WORKABLE_DELAY] * 2, waits)
        self.assertFalse(any("warehouse" in url for url in asked))

    def test_search_reads_nothing_when_robots_says_no(self):
        asked = []

        def get(url, accept):
            asked.append(url)
            return "User-agent: *\nDisallow: /\n"

        rows, report = sources.workable_search("GB", ("sales",), get=get, wait=lambda s: None)
        self.assertEqual(([], ["https://jobs.workable.com/robots.txt"]), (rows, asked))
        self.assertIn("robots", report["stopped"])

    def test_run_stores_new_postings_once(self):
        get = lambda url, accept: WORKABLE_ROBOTS if url.endswith("robots.txt") else WORKABLE  # noqa: E731
        options = {"keywords": ("project-manager",), "get": get, "wait": lambda s: None}
        first = sources.workable_run(self.db, ["GB", "ES"], **options)
        self.assertEqual({"GB"}, set(first))
        self.assertEqual((4, 4), (first["GB"]["new"], first["GB"]["employers"]))
        again = sources.workable_run(self.db, ["GB"], **options)
        self.assertEqual((0, 4), (again["GB"]["new"], again["GB"]["unchanged"]))
        self.assertEqual({"workable-gb"}, {board for board, _data, _missed in self.stored()})


class HostedBoardTests(Home):
    def test_careers_pages_name_their_hosted_board(self):
        cases = {
            "https://acme.teamtailor.com/jobs": ("teamtailor", "acme"),
            "https://acme.jobs.personio.de/": ("personio", "acme"),
            "https://acme.jobs.personio.com/?language=en": ("personio-com", "acme"),
            "https://acme.recruitee.com/": ("recruitee", "acme"),
            "https://apply.workable.com/acme/": ("workable", "acme"),
            "https://job-boards.greenhouse.io/acme": ("greenhouse", "acme"),
            "https://jobs.lever.co/acme": ("lever", "acme"),
            "https://jobs.ashbyhq.com/acme": ("ashby", "acme"),
        }
        for url, expected in cases.items():
            self.assertEqual(expected, sources.hosted_board(url), url)
        page = '<script src="https://boards.greenhouse.io/embed/job_board/js?for=acme"></script>'
        self.assertEqual(("greenhouse", "acme"), sources.hosted_board("https://acme.example/careers", page))
        self.assertIsNone(sources.hosted_board(
            "https://acme.example/careers", '<a href="https://www.teamtailor.com">ATS</a>'))

    def test_careers_page_reads_the_linked_board_and_keeps_relevant_titles(self):
        page = ('<meta property="og:site_name" content="Acme B.V.">'
                '<a href="https://acme.teamtailor.com/jobs">Jobs</a>')

        def read(url, etag):
            return 200, {"ETag": "x"}, TEAMTAILOR

        with patch.object(sources, "fetch", lambda url, accept="": page), \
                patch.object(sources.discovery, "read_url", read):
            rows = sources.careers_page("https://acme.example/careers")
        # three open postings; only the sales one is the candidate's kind of role
        self.assertEqual(["Sales Development Representative - North America"],
                         [row["title"] for row in rows])
        self.assertEqual(("Acme B.V.", "teamtailor:acme", 3),
                         (rows[0]["company"], rows[0]["board"], rows[0]["board_size"]))

    def test_store_board_expires_postings_that_left_the_whole_board(self):
        def read(url, etag):
            return 200, {}, TEAMTAILOR

        rows, live, result = sources.read_board("teamtailor", "acme", "Acme", read=read)
        self.assertEqual((1, 3), (len(rows), len(live)))
        with self.db() as connection:
            stored = sources.store_board(connection, result["board"], rows, live)
        self.assertEqual((1, 0), (stored["new"], stored["expired"]))
        with self.db() as connection:  # the posting is gone from the board
            stored = sources.store_board(connection, result["board"], [], live - {rows[0]["external_id"]})
        self.assertEqual(1, stored["expired"])
        self.assertEqual([1], [missed for _board, _data, missed in self.stored()])


class ListedEmployerTests(Home):
    def test_guessing_skips_workable_and_smartrecruiters(self):
        self.assertNotIn("workable", boards.ADAPTERS)
        self.assertNotIn("smartrecruiters", boards.ADAPTERS)
        self.assertIn("teamtailor", boards.ADAPTERS)
        self.assertIn("personio", boards.ADAPTERS)

    def test_probe_finds_a_teamtailor_board_and_leaves_a_refusing_system_alone(self):
        asked, waits = [], []

        def fetch(url, etag):
            asked.append(url)
            if "greenhouse" in url:
                return 429, {}, None
            if url == "https://acme-works.teamtailor.com/jobs.rss":
                return 200, {}, DUTCH_TEAMTAILOR
            return 404, {}, None

        refused = set()
        found = boards.probe({"name": "Acme Works B.V.", "country": "NL"}, fetch=fetch,
                             wait=waits.append, refused=refused)
        self.assertEqual({"adapter": "teamtailor", "board": "acme-works", "jobs": 1}, found)
        self.assertEqual({"boards-api.greenhouse.io"}, refused)
        self.assertEqual(1, sum("greenhouse" in url for url in asked))  # not asked again
        # two slugs on the same system are one host for the one-a-second limit
        self.assertEqual("teamtailor.com", boards.vendor_of(
            "teamtailor", "https://acme-works.teamtailor.com/jobs.rss"))
        self.assertTrue(waits)

    def test_dutch_recognised_sponsors_are_checked(self):
        sponsors.store("NL", "https://ind.nl/register",
                       [sponsors.entry("Acme B.V."), sponsors.entry("Pizza Place B.V.")])
        with closing(sponsors.connect()) as connection:
            names = [row["name"] for row in boards.targets(connection, ["NL"], 10)]
        self.assertEqual(["Acme B.V."], names)

    def test_boards_run_reads_found_boards_smallest_first_with_title_filter(self):
        sponsors.store("NL", "https://ind.nl/register", [sponsors.entry("Acme B.V.")])

        def read(url, etag):
            if url == "https://acme.teamtailor.com/jobs.rss":
                return 200, {"ETag": "v1"}, DUTCH_TEAMTAILOR
            return 404, {}, None

        result = sources.boards_run(self.db, ["NL"], limit=5, read=read, wait=lambda s: None)
        self.assertEqual((1, 1, 1), (result["checked"], result["boards"], result["new"]))
        [(board, data, _missed)] = self.stored()
        self.assertEqual(("teamtailor:acme", "Acme B.V.", 3),
                         (board, data["company"], data["board_size"]))


class FormEvidenceTests(Home):
    def test_a_form_question_about_sponsorship_is_kept_for_the_employer(self):
        sponsors.note_form("Acme Ltd", "gb", "Will you now or in the future require sponsorship?",
                           "https://acme.example/apply")
        found = sponsors.form_evidence("ACME Limited", "GB")
        self.assertEqual("Acme Ltd", found["employer"])
        self.assertIn("require sponsorship", found["question"])
        self.assertIsNone(sponsors.form_evidence("Acme Ltd", "IE"))
        self.assertIsNone(sponsors.form_evidence("Other Ltd", "GB"))

    def test_screening_records_it_only_for_a_real_candidate_folder(self):
        field = {"label": "Do you require visa sponsorship?", "type": "select"}
        job = {"company": "Acme Ltd", "country": "GB", "apply_url": "https://acme.example/apply"}
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        facts = screening.Facts(Path(outside.name), {}, job)
        screening.note_sponsorship_question(field, facts)
        self.assertEqual({}, sponsors.forms())
        screening.note_sponsorship_question(field, screening.Facts(self.folder, {}, job))
        self.assertEqual("Do you require visa sponsorship?",
                         sponsors.form_evidence("Acme Ltd", "GB")["question"])

    def test_form_evidence_counts_towards_the_chance(self):
        card = {"category": "sales", "collar": "white", "route_kind": "form", "title": "Sales"}
        none = {**card, "route_kind": "none"}
        self.assertGreater(places.chance(card, 3, {"sales"}), places.chance(none, 3, {"sales"}))


if __name__ == "__main__":
    unittest.main()
