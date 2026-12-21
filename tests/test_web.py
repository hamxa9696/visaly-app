import unittest

from ja.web import extract, sources

PAGE = """<html><head><script type="application/ld+json">
{"@context":"https://schema.org","@graph":[{"@type":"Organization","name":"Northwind Labs"},
{"@type":"JobPosting","title":"Delivery Manager","identifier":{"value":"DM-7"},
"hiringOrganization":{"@type":"Organization","name":"Northwind Labs"},
"jobLocation":{"@type":"Place","address":{"addressLocality":"Halifax","addressRegion":"NS",
"addressCountry":"CA"}},"description":"&lt;p&gt;Lead delivery.&lt;/p&gt;","url":"https://northwind.example/jobs/dm-7"}]}
</script></head></html>"""


class CareersPageTests(unittest.TestCase):
    def test_finds_postings_in_graph(self):
        found = sources.postings_in(PAGE)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["title"], "Delivery Manager")
        self.assertEqual(sources._location(found[0]), "Halifax, NS, CA")

    def test_bad_json_is_skipped(self):
        self.assertEqual(sources.postings_in('<script type="application/ld+json">{oops</script>'), [])

    def test_remote_location(self):
        self.assertEqual(sources._location({"jobLocationType": "TELECOMMUTE"}), "Remote")


class ExtractionTests(unittest.TestCase):
    AD = ("Lakeside is a privacy-first analytics company. We need a project manager with "
          "stakeholder management, Jira and SaaS implementation experience. Reference PM-22.")

    def test_keeps_only_what_the_ad_says(self):
        raw = {"requirements": ["stakeholder management", "Jira", "Kubernetes expertise",
                                "SaaS implementation"],
               "company_fact": "Lakeside is a privacy-first analytics company.",
               "reference": "PM-22", "recipient": "Jane Doe", "client_facing": True}
        out = extract.checked(raw, self.AD, "https://lakeside.example/jobs/1")
        self.assertEqual(out["requirements"], ["stakeholder management", "Jira",
                                               "SaaS implementation"])
        self.assertEqual(out["company_fact"]["source"], "https://lakeside.example/jobs/1")
        self.assertEqual(out["reference"], "PM-22")
        self.assertNotIn("recipient", out)  # not in the ad: invented

    def test_invented_fact_is_dropped(self):
        out = extract.checked({"company_fact": "Lakeside won a national award in 2024."},
                              self.AD, "https://lakeside.example/jobs/1")
        self.assertNotIn("company_fact", out)
