"""Two writers: hands-on jobs are written by the blue-collar HR director (shorter letter,
practical words), every other job by the white-collar one; both guides in every call's fixed part."""
import unittest

from ja.writer import cloud, roles

BLUE = ["Warehouse Operative", "Forklift Driver", "HGV Driver", "Care Assistant", "Chef",
        "Electrician", "Production Operative", "Security Officer", "Shift Manager",
        "Warehouse Manager", "Kitchen Porter", "Maintenance Technician"]
WHITE = ["Project Coordinator", "Logistics Coordinator", "Operations Manager", "Delivery Manager",
         "Service Delivery Manager", "Customer Success Manager", "Production Planner",
         "Business Development Representative", "Software Engineer", "Account Executive"]


class WriterRoleTests(unittest.TestCase):
    def test_each_job_gets_its_writer(self):
        for title in BLUE:
            self.assertEqual(roles.of({"title": title}), "blue", title)
        for title in WHITE:
            self.assertEqual(roles.of({"title": title}), "white", title)
        self.assertEqual(roles.of({}), "white")

    def test_both_writers_keep_the_candidates_length(self):
        style = {"words": [340, 410], "paragraphs": [4, 6]}
        self.assertEqual(roles.words("white", style), [340, 410])
        self.assertEqual(roles.words("blue", style), [340, 410])
        self.assertEqual(roles.words("blue", {"words": [250, 320]}), [250, 320])

    def test_the_standard_letter_is_about_375_words(self):
        from ja.writer import tailor  # noqa: PLC0415

        tailor.ACTIVE_FOLDER = None
        low, high = tailor.style()["words"]
        self.assertTrue(low < 375 < high and high - low <= 80)

    def test_the_length_picked_in_settings_is_kept_with_the_other_preferences(self):
        import tempfile  # noqa: PLC0415
        from pathlib import Path  # noqa: PLC0415

        import yaml  # noqa: PLC0415

        from ja.writer import tailor  # noqa: PLC0415

        folder = Path(tempfile.mkdtemp())
        self.assertEqual(tailor.letter_length(folder), "standard")
        own = folder / "writer" / "letter-style.yaml"
        own.parent.mkdir()
        own.write_text("words: [540, 640]\nparagraphs: [5, 8]\nthesis: a delivery lead\n",
                       encoding="utf-8")
        self.assertEqual(tailor.letter_length(folder), "long")
        tailor.set_letter_length(folder, "standard")
        kept = yaml.safe_load(own.read_text("utf-8"))
        self.assertEqual(kept, {"words": [340, 410], "paragraphs": [4, 6],
                                "thesis": "a delivery lead"})
        self.assertEqual(tailor.letter_length(folder), "standard")
        with self.assertRaises(ValueError):
            tailor.set_letter_length(folder, "huge")

    def test_both_guides_are_in_the_fixed_part_and_name_no_candidate(self):
        text = roles.guide({"words": [300, 440], "paragraphs": [4, 6]})
        self.assertIn("BLUE-COLLAR HR DIRECTOR", text)
        self.assertIn("WHITE-COLLAR HR DIRECTOR", text)
        self.assertNotIn("AI-enabled systems themselves", text)

    def test_jargon_in_a_blue_collar_letter_is_sent_back(self):
        problems = cloud.jargon(["I led stakeholder alignment on the strategic roadmap."],
                                {"title": "Warehouse Operative"}, "Pick and pack orders.")
        self.assertTrue(problems and "stakeholder" in problems[0])
        self.assertEqual(cloud.jargon(["I aligned stakeholders."], {"title": "Project Coordinator"},
                                      ""), [])
        self.assertEqual(cloud.jargon(["Your strategic site."], {"title": "Warehouse Operative"},
                                      "our strategic distribution site"), [])


if __name__ == "__main__":
    unittest.main()


class ChecksBeforeWritingTests(unittest.TestCase):
    def test_the_checks_are_said_in_the_fixed_part(self):
        text = "\n".join(cloud.checks_part())
        for rule in ("name the employer", "passionate", "apologise", "each figure appears once",
                     "two exact figures"):
            self.assertIn(rule, text)

    def test_the_jobs_own_town_is_not_an_unknown_name(self):
        import inspect  # noqa: PLC0415

        source = inspect.getsource(cloud.check)
        self.assertIn('("city", "region", "country")', source)
        from ja.writer import tailor  # noqa: PLC0415

        found = tailor.truth_problems("I would gladly work at the Beith site.", "",
                                      "Warehouse Manager\nBeith\nRun the site.", "Contoso")
        self.assertFalse([p for p in found if "names not in" in p])


class HandsOnAngleTests(unittest.TestCase):
    def test_a_hands_on_job_gets_the_hands_on_angle_and_no_other_job_does(self):
        from ja.writer import plan  # noqa: PLC0415

        self.assertEqual(plan.pick_angle({"title": "Warehouse Operative"}, "team shifts")[0],
                         "hands_on")
        for title in ("Project Coordinator", "Account Executive", "Customer Success Manager"):
            key = plan.pick_angle({"title": title}, "team shifts schedule safety daily staff")[0]
            self.assertNotEqual(key, "hands_on", title)


class YearsWhereTests(unittest.TestCase):
    PROFILE = {"evidence": {
        "R1": {"type": "role", "company": "Northwind Tech Inc.", "start": "2019-01", "end": "2025-06"},
        "R2": {"type": "role", "company": "Contoso Ltd", "start": "2023-01", "end": "2025-01"}}}

    def problems(self, text):
        from ja.writer import tailor  # noqa: PLC0415

        return tailor.years_where_problems(text, self.PROFILE)

    def test_an_employer_ending_in_inc_still_says_where(self):
        self.assertEqual(self.problems(
            "Brings 6+ years at Northwind Tech Inc. organising client work. Then more."), [])
        self.assertEqual(self.problems("At Northwind Tech Inc. I spent 6+ years on delivery."), [])
        self.assertEqual(self.problems("Spent 6 years at Northwind Tech Inc."), [])

    def test_years_without_an_employer_or_beyond_the_dates_are_still_refused(self):
        self.assertTrue(self.problems("Brings 6+ years in operations. Works at Contoso Ltd."))
        self.assertTrue(self.problems("Brings 5+ years at Contoso Ltd. in delivery."))


class LengthTests(unittest.TestCase):
    def test_the_length_is_asked_in_paragraphs_and_sentences(self):
        text = roles.shape(340, 410, 4, 6)
        self.assertIn("About 375 words", text)
        self.assertIn("5 paragraphs", text)
        self.assertIn("3-5 full sentences", text)

    def test_a_letter_a_little_short_is_kept_not_written_again(self):
        self.assertTrue(roles.keeps(300, 340, 410))
        self.assertTrue(roles.keeps(450, 340, 410))
        self.assertFalse(roles.keeps(281, 340, 410))
        self.assertFalse(roles.keeps(460, 340, 410))


class BorrowedDetailTests(unittest.TestCase):
    def found(self, text):
        from ja.writer import tailor  # noqa: PLC0415

        return tailor.borrowed_details(text, "I ran client delivery.", ["Central Region",
                                                                          "PortsLink"], "Contoso")

    def test_speaking_of_the_employers_place_or_product_is_allowed(self):
        for text in ("What interests me about Contoso is how the teams across Central Region "
                     "work together.",
                     "Where price was the objection, I'd compare the costs, including PortsLink fees.",
                     "Why would a customer with a PortsLink agreement still go elsewhere?"):
            self.assertEqual(self.found(text), [], text)

    def test_claiming_it_as_ones_own_past_work_is_still_refused(self):
        self.assertTrue(self.found("I ran PortsLink sales for two years."))
        self.assertTrue(self.found("My work across Central Region taught me patience."))


class CvTitleNameTests(unittest.TestCase):
    def test_the_target_title_is_a_known_name_in_the_cv_profile(self):
        from ja.writer import tailor  # noqa: PLC0415

        text = ("Saved 200 a month with a shared tracker. Assigns weekly work to 2 colleagues "
                "and coaches them on procedures, handles daily problems and keeps records "
                "accurate. Ran daily operations for a programme of 30 students. Now seeking to "
                "apply that experience as a Warehouse Manager.")
        _t, _p, _s, problems = tailor.first_look_answer(
            {"title_line": "Delivery Lead · Applying for Warehouse Manager roles", "profile": text,
             "skills": []}, held="Delivery Lead", target="Warehouse Manager", allowed=[],
            source="Saved 200 a month. 2 colleagues. 30 students.", company="Contoso",
            profile={"evidence": {}})
        self.assertFalse([p for p in problems if "names not in" in p], problems)


class TenureSequenceTests(unittest.TestCase):
    PROFILE = {"evidence": {
        "R1": {"type": "role", "company": "Northwind Tech Inc.", "title": "Sales Executive",
               "start": "2019-06", "end": "2024-05"},
        "R2": {"type": "role", "company": "Northwind Tech Inc.", "title": "Delivery Manager",
               "start": "2023-10"}}}

    def problems(self, text):
        from ja.writer import tailor  # noqa: PLC0415

        return tailor.tenure_problems(text, self.PROFILE)

    def test_years_at_the_company_told_as_a_sequence_of_titles_are_true(self):
        self.assertEqual(self.problems("I spent 6+ years at Northwind Tech Inc., first as Sales "
                                       "Executive and now as Delivery Manager."), [])

    def test_years_claimed_in_one_title_or_beyond_the_company_are_refused(self):
        self.assertTrue(self.problems("I have 6+ years as Delivery Manager."))
        self.assertTrue(self.problems("I spent 12 years at Northwind Tech Inc., first as Sales "
                                      "Executive."))


class CareerChangerFirstLookTests(unittest.TestCase):
    CV = {"requirements": ["Large-scale warehousing", "Logistics", "Manufacturing",
                           "Team leadership", "Scheduling", "Health and safety"]}

    def test_a_career_changer_is_asked_only_what_they_can_show_honestly(self):
        self.assertEqual(cloud.reachable(self.CV, ["Scheduling"]), 2)
        self.assertEqual(cloud.reachable(self.CV, []), 2)
        self.assertEqual(cloud.reachable(self.CV, ["Scheduling", "Team leadership",
                                                   "Health and safety"]), 3)
        self.assertEqual(cloud.reachable(self.CV, self.CV["requirements"]), 5)

    def test_render_uses_the_reachable_count_and_defaults_to_five(self):
        from ja import render  # noqa: PLC0415

        self.assertEqual(render.phrases_needed({}), 5)
        self.assertEqual(render.phrases_needed({"first_look_phrases": 3}), 3)
        self.assertEqual(render.phrases_needed({"first_look_phrases": 0}), 5)

    def test_an_ad_phrase_in_the_profile_is_not_an_unknown_name(self):
        from ja.writer import tailor  # noqa: PLC0415

        text = ("Saved 200 a month with a shared tracker. Assigns weekly work to 2 colleagues "
                "and coaches them on procedures, handles daily problems and keeps records "
                "accurate. Ran daily operations for a programme of 30 students. Now aiming to "
                "work as a Warehouse Manager, bringing Excellent problem-solving abilities.")
        _t, _p, skills, problems = tailor.first_look_answer(
            {"title_line": "Delivery Lead · Applying for Warehouse Manager roles", "profile": text,
             "skills": ["Excellent problem-solving abilities"]}, held="Delivery Lead",
            target="Warehouse Manager", allowed=[], ad=["Excellent problem-solving abilities"],
            source="Saved 200 a month. 2 colleagues. 30 students.", company="Contoso",
            profile={"evidence": {}})
        self.assertFalse([p for p in problems if "names not in" in p], problems)
        self.assertEqual(skills, [])  # an ad phrase is never a skill without the facts
