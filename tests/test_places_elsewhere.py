"""A posting in a country outside the markets is not read as a market city of the same name."""

import unittest

from ja import places


class ElsewhereTests(unittest.TestCase):
    def test_sydney_australia_is_not_sydney_nova_scotia(self):
        self.assertIsNone(places.resolve("Sydney, Australia", ""))
        self.assertEqual("CA", places.resolve("Sydney, Nova Scotia", "")["country"])

    def test_market_cities_still_resolve(self):
        self.assertEqual("CA", places.resolve("Toronto", "")["country"])
        self.assertEqual("GB", places.resolve("London, UK", "")["country"])


if __name__ == "__main__":
    unittest.main()


class InternalOnlyTests(unittest.TestCase):
    def test_a_job_only_for_the_company_own_staff_is_never_picked(self):
        from ja.web.places import collar_of

        self.assertIsNone(collar_of("Account Executive - Life Sciences (Internal)"))
        self.assertIsNone(collar_of("Project Manager (Internal Candidates Only)"))
        self.assertEqual("white", collar_of("Internal Sales Executive"))  # a job like any other

