"""s1jobs, Scotland's own job site: search pages read from their JSON, ads from their job page."""

import json
import unittest

from ja.web import sources

RESULTS = [
    {"_id": "101", "JobTitle": "Project Manager", "url": "/job/project-manager-101",
     "CompanyName": "NORTHWIND LTD", "_search_location_label": "Glasgow",
     "JobLocationCountry": "Scotland", "JobDescription": "We are hiring a project manager",
     "AgencyOrEmployer": "Employer", "first_live": "2026-12-15T03:07:03Z",
     "ExpiryDate": "2027-01-12T03:07:02Z"},
    {"_id": "102", "JobTitle": "Senior Software Engineer", "url": "/job/engineer-102",
     "CompanyName": "Contoso", "_search_location_label": "Edinburgh",
     "JobLocationCountry": "Scotland", "AgencyOrEmployer": "Employer"},
]
SEARCH = ('<html><script type="application/json" id="initial-data">'
          + json.dumps({"results": RESULTS}) + "</script></html>")
JOB = ('<script type="application/ld+json">' + json.dumps({
    "@type": "JobPosting", "title": "Project Manager",
    "description": "<p>Lead delivery for our Glasgow office. Visa sponsorship is available.</p>",
    "hiringOrganization": {"name": "Northwind Ltd"}}) + "</script>")


class S1Tests(unittest.TestCase):
    def setUp(self):
        sources._robots.clear()
        self.asked = []

    def get(self, url, accept):
        self.asked.append(url)
        if url.endswith("robots.txt"):
            return "User-agent: *\nAllow: /\nDisallow: /api\n"
        return JOB if "/job/" in url else SEARCH

    def test_reads_relevant_titles_with_their_whole_ad(self):
        rows, report = sources.s1_search(("project-manager",), get=self.get, wait=lambda s: None)
        self.assertEqual(1, len(rows))
        row = rows[0]
        self.assertEqual(("Project Manager", "Northwind Ltd", "GB"),
                         (row["title"], row["company"], row["structured_location"]["country"]))
        self.assertEqual("https://www.s1jobs.com/job/project-manager-101", row["apply_url"])
        self.assertIn("Visa sponsorship is available", row["description"])
        self.assertEqual("A", row["sponsorship"]["category"])
        self.assertEqual((1, 2, 1), (report["pages"], report["seen"], report["read"]))

    def test_jobs_kept_whole_are_not_read_again(self):
        rows, report = sources.s1_search(("project-manager",), get=self.get, wait=lambda s: None,
                                         seen={"101"})
        self.assertEqual(([], 0), (rows, report["read"]))
        self.assertFalse(any("/job/" in url for url in self.asked))

    def test_stops_where_robots_says_no(self):
        get = lambda url, accept: "User-agent: *\nDisallow: /\n"  # noqa: E731
        rows, report = sources.s1_search(("sales",), get=get, wait=lambda s: None)
        self.assertEqual([], rows)
        self.assertIn("robots", report["stopped"])


if __name__ == "__main__":
    unittest.main()
