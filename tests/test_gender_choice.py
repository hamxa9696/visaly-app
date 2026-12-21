"""A candidate who said who they are is never answered "prefer not to say" (#gender)."""
import unittest

from ja import screening


def answer(options, gender="Male", bank=None, label="What is your gender?"):
    field = {"label": label, "type": "select", "options": options, "required": True}
    facts = {"sensitive_answers": {"gender": gender}}
    if bank is None:
        return screening.sensitive_answer("gender", field, facts)
    return screening.sensitive_answer("gender", field, facts, bank)


class GenderWordsTests(unittest.TestCase):
    def test_male_finds_man_in_any_wording(self):
        for options, want in (
            (["Man", "Woman", "Non-binary", "Prefer not to identify"], "Man"),
            (["Woman", "Man", "I don't prefer to identify"], "Man"),
            (["A woman", "A man", "Prefer not to say"], "A man"),
            (["Cisgender woman", "Cisgender man", "Transgender man", "Prefer not to say"],
             "Cisgender man"),
            (["I identify as a woman", "I identify as a man", "Decline to self identify"],
             "I identify as a man"),
            (["Female", "Male", "Decline To Self Identify"], "Male"),
            (["Femme", "Homme", "Je ne souhaite pas répondre"], "Homme"),
            (["Weiblich", "Männlich", "Keine Angabe"], "Männlich"),
            (["Man (including trans man)", "Man", "Woman"], "Man"),
        ):
            with self.subTest(options=options):
                self.assertEqual(answer(options), want)

    def test_woman_and_man_are_never_swapped(self):
        self.assertEqual(answer(["Female", "Male"], "Male"), "Male")
        self.assertEqual(answer(["Male", "Female"], "Female"), "Female")
        self.assertEqual(answer(["Man", "Woman", "Prefer not"], "Woman"), "Woman")

    def test_no_fitting_choice_is_asked_not_declined(self):
        self.assertIsNone(answer(["Transgender man", "Transgender woman", "Prefer not to say"]))

    def test_the_candidates_own_earlier_answer_is_used(self):
        bank = {"what is your gender": {"value": "Man", "source": "candidate"}}
        self.assertEqual(answer(["Transgender man", "Man", "Prefer not"], "", bank), "Man")
        ai = {"what is your gender": {"value": "Man", "source": "model:small"}}
        self.assertEqual(answer(["Man", "Woman", "Prefer not"], "", ai), "Prefer not")

    def test_no_answer_given_still_declines(self):
        self.assertEqual(answer(["Man", "Woman", "Prefer not to say"], ""), "Prefer not to say")

    def test_a_yes_no_question_about_gender_keeps_its_old_answer(self):
        options = ["Yes", "No", "Prefer not to say"]
        self.assertEqual(answer(options, label="Is your gender the same as at birth?"),
                         "Prefer not to say")


class SetUpChoicesTests(unittest.TestCase):
    """Equal-opportunity questions and the notice period are picked from a list (or written in
    the candidate's own words); longer answers keep their lines."""

    def test_kinds_of_question(self):
        from ja.web.formanswers import FIELDS  # noqa: PLC0415

        kinds = {f["key"]: f for f in FIELDS}
        for key in ("sensitive_answers.gender", "sensitive_answers.disability",
                    "sensitive_answers.religion", "sensitive_answers.sexual_orientation",
                    "sensitive_answers.caring", "notice_period"):
            self.assertEqual(kinds[key]["type"], "choice", key)
            self.assertIn("Prefer not to say" if "sensitive" in key else "Immediately",
                          kinds[key]["options"])
        self.assertEqual(kinds["sponsorship_support"]["type"], "longtext")

    def test_saved_as_chosen_or_written(self):
        import json  # noqa: PLC0415
        import tempfile  # noqa: PLC0415
        from pathlib import Path  # noqa: PLC0415
        from unittest import mock  # noqa: PLC0415

        from ja.web import formanswers  # noqa: PLC0415

        folder = Path(tempfile.mkdtemp())
        with mock.patch("ja.web.state.folder", return_value=folder), \
             mock.patch("ja.web.autofill.confirmed"), mock.patch.object(formanswers, "load"):
            formanswers.save({"sensitive_answers.gender": "Man",
                              "sensitive_answers.religion": "  Quaker  ",
                              "interview_adjustments": "A quiet room.\n\nExtra time  for tests."})
        saved = json.loads((folder / "answers.json").read_text("utf-8"))
        self.assertEqual(saved["sensitive_answers"], {"gender": "Man", "religion": "Quaker"})
        self.assertEqual(saved["interview_adjustments"], "A quiet room.\n\nExtra time for tests.")

    def test_a_chosen_prefer_not_is_given_not_asked(self):
        self.assertEqual(answer(["Man", "Woman", "Prefer not to say"], "Prefer not to say"),
                         "Prefer not to say")

    def test_immediately_is_zero_weeks(self):
        field = {"label": "Notice period (in weeks)", "type": "text"}
        self.assertEqual(screening.rule_answer("notice", field, Facts(notice_period="Immediately")),
                         "0")
        self.assertEqual(screening.rule_answer("notice", field, Facts(notice_period="2 weeks")), "2")


class Facts(dict):
    settings: dict = {}
    profile: dict = {}
    job: dict = {}


if __name__ == "__main__":
    unittest.main()
