import unittest

from ja.writer import tailor

PROFILE = {
    "evidence": {
        "r1": {"type": "role", "title": "Account Executive", "start": "2019-03", "end": "2022-01"},
        "r2": {"type": "role", "title": "Delivery & Success Lead", "start": "2022-02"},
        "c1": {"type": "certification", "title": "Data Analytics Certificate (Northwind Academy)"},
        "c2": {"type": "certification", "title": "Cloud Architect Specialization (Lakeside University)"},
    }
}
SOURCE = "Account Executive 2019-2022. Delivery & Success Lead 2022. Rollouts took one week to two months."


class LockTests(unittest.TestCase):
    def setUp(self):
        self.locks = tailor.fact_locks(PROFILE)

    def check(self, text):
        return tailor.lock_problems(text, SOURCE, self.locks)

    def test_role_years(self):
        self.assertTrue(self.check("I have been Delivery and Success Lead since 2019."))
        self.assertFalse(self.check("I have been Delivery & Success Lead since 2022."))
        self.assertFalse(self.check("As Account Executive in 2020 I closed deals."))

    def test_certificate_issuer(self):
        self.assertTrue(self.check("I hold Lakeside's Data Analytics certificate."))
        self.assertFalse(self.check("I hold Lakeside's Cloud Architect specialization."))

    def test_durations(self):
        self.assertTrue(self.check("Rollouts took one to two weeks."))
        self.assertTrue(self.check("I would plan the first 30 days."))
        self.assertFalse(self.check("Rollouts took one week to two months."))

    def test_paragraph_jobs(self):
        ctx = {"map": {"gaps": ["run hardware programmes"]}, "role": "Technical Program Manager",
               "company": "Northwind Labs"}
        deny = "I am not yet a Technical Program Manager."
        self.assertTrue(tailor.paragraph_problems("honest", deny, ctx))
        ok = "I have yet to run hardware programmes, so I studied them."
        self.assertFalse(tailor.paragraph_problems("honest", ok, ctx))
        self.assertTrue(tailor.paragraph_problems("value", "I would plan early.", ctx))
        self.assertFalse(tailor.paragraph_problems("value", "Northwind Labs builds tools.", ctx))


if __name__ == "__main__":
    unittest.main()
