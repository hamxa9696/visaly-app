import os
import tempfile
import unittest
from unittest.mock import patch

from ja import boards, discovery, workday

ROBOTS = """Sitemap: https://acme.wd3.myworkdayjobs.com/AcmeCareers/siteMap.xml
Sitemap: https://acme.wd3.myworkdayjobs.com/Acme_Internships/siteMap.xml

User-agent: *
Allow: /AcmeCareers/
Disallow: /AcmeSecret/
"""
BASE = "https://acme.wd3.myworkdayjobs.com/wday/cxs/acme/AcmeCareers"


def posting(path, where):
    return {"title": "Business Development Manager", "externalPath": path, "locationsText": where}


class FakeWorkday:
    """Scripted Workday host: robots, search and detail endpoints."""

    def __init__(self, blocked=False):
        self.calls = []
        self.blocked = blocked

    def __call__(self, url, payload=None, opener=None, accept="application/json"):
        self.calls.append((url, payload))
        if self.blocked:
            raise workday.Blocked("acme.wd3.myworkdayjobs.com")
        if url == "https://acme.wd3.myworkdayjobs.com/robots.txt":
            return 200, ROBOTS
        if url.endswith("robots.txt"):
            return 422, {"errorCode": "HTTP_422"}
        if url == f"{BASE}/jobs":
            if payload["searchText"] == "Ireland":
                return 200, {
                    "total": 1,
                    "jobPostings": [posting("/job/Dublin/BDM_R1", "Dublin, Ireland")],
                }
            if payload["searchText"] in {"", "business development"}:
                return 200, {
                    "total": 3,
                    "jobPostings": [
                        posting("/job/Dublin/BDM_R1", "Dublin, Ireland"),
                        posting("/job/Austin/BDM_R2", "Austin"),  # outside the markets: no detail
                        posting("/job/Cork/BDM_R3", "2 Locations"),
                    ],
                }
            return 200, {"total": 0, "jobPostings": []}
        if url.startswith(f"{BASE}/job/"):
            external = url.rsplit("/", 1)[-1]
            return 200, {
                "jobPostingInfo": {
                    "title": "Business Development Manager",
                    "jobDescription": "<p>Grow accounts across Ireland.</p>",
                    "location": "Dublin" if external.endswith("R1") else "Cork",
                    "jobRequisitionLocation": {"country": {"alpha2Code": "IE"}},
                    "externalUrl": f"https://acme.wd3.myworkdayjobs.com/AcmeCareers{url.split('/AcmeCareers', 1)[1]}",
                    "canApply": True,
                }
            }
        return 404, {}


def no_wait(seconds):
    return None


class WorkdayTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        env = patch.dict(os.environ, {"JA_DATA_HOME": home.name})
        env.start()
        self.addCleanup(env.stop)
        discovery.employer_signals.cache_clear()

    def test_sites_follow_robots_and_skip_intern_sites(self):
        self.assertEqual(["AcmeCareers"], workday.sites("acme", "wd3", FakeWorkday()))

    def test_find_tries_data_centres_and_names(self):
        fake = FakeWorkday()
        self.assertEqual(
            ("acme/wd3/AcmeCareers", 3), workday.find(["acme-corp", "acme"], fake, no_wait)
        )
        self.assertIsNone(workday.find(["acme"], FakeWorkday(blocked=True), no_wait))

    def test_urls_and_seeds(self):
        self.assertEqual(
            "acme/wd3/AcmeCareers",
            workday.from_url("https://acme.wd3.myworkdayjobs.com/en-US/AcmeCareers/job/x"),
        )
        with self.assertRaises(ValueError):
            workday.from_url("https://example.org/careers")
        seed = discovery.read_seed(
            {"adapter": "workday", "board": "acme/wd3/AcmeCareers", "company": "Acme"}
        )
        self.assertEqual(f"{BASE}/jobs", seed.url)
        with self.assertRaises(ValueError):
            discovery.read_seed(
                {"adapter": "workday", "board": "acme/AcmeCareers", "company": "Acme"}
            )

    def test_collect_reads_details_only_for_new_postings_in_markets(self):
        fake = FakeWorkday()
        rows, complete = workday.collect("acme/wd3/AcmeCareers", request=fake, wait=no_wait)
        self.assertTrue(complete)
        self.assertEqual({"BDM_R1", "BDM_R3"}, {row["id"] for row in rows})
        self.assertEqual(
            "Dublin, Ireland", next(r for r in rows if r["id"] == "BDM_R1")["location"]
        )
        details = [url for url, _ in fake.calls if "/job/" in url]
        self.assertEqual(2, len(details))  # Austin skipped
        known = {row["id"]: row for row in rows}
        again = FakeWorkday()
        workday.collect("acme/wd3/AcmeCareers", known, request=again, wait=no_wait)
        self.assertFalse([url for url, _ in again.calls if "/job/" in url])  # nothing re-fetched

    def test_batch_normalises_and_backs_off_on_a_security_check(self):
        seed = discovery.read_seed(
            {"adapter": "workday", "board": "acme/wd3/AcmeCareers", "company": "Acme", "auto": True}
        )
        with patch("ja.workday.time.sleep", no_wait):
            batch = discovery.workday_batch(
                seed, {"known": {}}, {}, "acme.wd3.myworkdayjobs.com", FakeWorkday()
            )
        located = [v["structured_location"]["country"] for v in batch["vacancies"]]
        self.assertEqual(["IE", "IE"], located)
        self.assertTrue(
            all(v["apply_url"].startswith("https://acme.wd3.") for v in batch["vacancies"])
        )
        limits = {}
        blocked = discovery.workday_batch(
            seed, {"known": {}}, limits, "acme.wd3.myworkdayjobs.com", FakeWorkday(blocked=True)
        )
        self.assertEqual("Workday security check", blocked["error"])
        self.assertIn("acme.wd3.myworkdayjobs.com", limits)

    @patch("ja.boards.known", return_value=[])  # only the boards this test finds
    def test_board_probe_and_manual_add(self, _known):
        found = boards.probe_workday(
            {"name": "Acme Limited", "country": "IE"}, request=FakeWorkday(), wait=no_wait
        )
        self.assertEqual({"adapter": "workday", "board": "acme/wd3/AcmeCareers", "jobs": 1}, found)
        self.assertIsNone(
            boards.probe_workday(
                {"name": "Acme Limited", "country": "CA"}, request=FakeWorkday(), wait=no_wait
            )
        )
        boards.add("https://globex.wd5.myworkdayjobs.com/External", "Globex Ireland Limited", "IE")
        self.assertEqual(
            [
                {
                    "adapter": "workday",
                    "board": "globex/wd5/External",
                    "company": "Globex Ireland Limited",
                    "auto": True,
                }
            ],
            boards.seeds(["IE"]),
        )


if __name__ == "__main__":
    unittest.main()
