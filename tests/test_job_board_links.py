"""A posting on a job board (s1jobs) leads to the employer's own system: Visaly knows the
board's button and the buttons of the system it leads to."""

import unittest

from ja import formcheck, formtypes


class JobBoardLinkTests(unittest.TestCase):
    def test_the_board_s_button_opens_the_form(self):
        self.assertIn("Apply on company website",
                      formtypes.starts("https://www.s1jobs.com/job/senior-delivery-manager-1"))

    def test_the_employer_s_system_keeps_its_own_buttons(self):
        sites = formtypes.starts_by_site()
        smart = next(s for s in sites if "jobs.smartrecruiters.com" in s["hosts"])
        self.assertIn("I'm interested", smart["start"])

    def test_a_site_that_refuses_the_browser_is_counted_as_such(self):
        self.assertEqual("blocked", formcheck.verdict({"result": {"ok": False, "blocked": True}}))


if __name__ == "__main__":
    unittest.main()
