import json
import tempfile
import unittest
from pathlib import Path

from ja import screening
from ja.inputs import read_object

FIXTURES = Path(__file__).parent / "fixtures"


def field(label, kind="text", required=True, options=None):
    return {"label": label, "type": kind, "required": required, "options": options or []}


class ScreeningTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="rolecraft-screening-")
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        sources = self.folder / "onboarding" / "sources"
        sources.mkdir(parents=True)
        (sources / "onboarding-answers.json").write_text(
            json.dumps(
                {
                    "email": "alex@example.com",
                    "phone": "+44 7700 900123",
                    "needs_sponsorship": {"default": True},
                    "notice_period": "1 month",
                    "earliest_start": "2027-02-01",
                    "salary_floor": {"GBP": 40000},
                    "sensitive_answers": {"gender": "Prefer not to say"},
                }
            )
        )
        profile = read_object(FIXTURES / "profile.json")
        profile["evidence"] = {item["id"]: item for item in profile["evidence"]}
        job = read_object(FIXTURES / "job-uk.json")
        self.facts = screening.Facts(self.folder, profile, job, "Dear Hiring Manager, ...")

    def test_rules_answer_identity_visa_salary_and_sensitive_without_a_model(self):
        fields = [
            field("First name"),
            field("Last name"),
            field("Email *", "email"),
            field(
                "Will you now or in the future require visa sponsorship?",
                "select",
                options=["Yes", "No"],
            ),
            field("Are you legally authorized to work in the UK?", "select", options=["Yes", "No"]),
            field("Salary expectations"),
            field("Gender", "select", options=["Male", "Female", "Prefer not to say"]),
            field("Ethnicity", "select", options=["Asian", "White", "I don't wish to answer"]),
            field("How did you hear about us?", "select", options=["LinkedIn", "Company website"]),
            field("Cover letter", "textarea", required=False),
            field("Notice period"),
        ]
        answers, report = screening.resolve(fields, self.facts, host=None)
        self.assertEqual("Alex", answers["First name"])
        self.assertEqual("Morán", answers["Last name"])
        self.assertEqual("Yes", answers["Will you now or in the future require visa sponsorship?"])
        self.assertEqual("No", answers["Are you legally authorized to work in the UK?"])
        self.assertIn("£40,000 to £46,000 a year", answers["Salary expectations"])
        self.assertEqual("Prefer not to say", answers["Gender"])
        self.assertEqual("I don't wish to answer", answers["Ethnicity"])
        self.assertEqual("Company website", answers["How did you hear about us?"])
        self.assertTrue(answers["Cover letter"].startswith("Dear"))
        self.assertEqual([], report["parked"])
        self.assertEqual(0, report["model"])

    def test_sensitive_without_safe_option_parks_and_never_reaches_model(self):
        calls = []
        fields = [field("Disability status", "select", options=["Yes", "No"])]
        _, report = screening.resolve(
            fields, self.facts, host="claude", invoker=lambda *a: calls.append(a)
        )
        self.assertEqual("SENSITIVE_QUESTION", report["parked"][0]["reason"])
        self.assertEqual([], calls)

    def test_a_no_can_be_an_option_that_says_it_in_words(self):
        options = ["I have a full licence", "I have a provisional licence", "I do not have a licence"]
        self.assertEqual("I do not have a licence", screening.yes_no(options, False))
        self.assertIsNone(screening.yes_no(options, True))  # a yes in words is not guessed
        self.assertEqual("No", screening.yes_no(["Yes", "No"], False))

    def test_an_optional_cover_letter_box_always_gets_the_letter(self):
        fields = [field("Cover letter (Optional)", "textarea", required=False),
                  field("Covering letter", "textarea", required=False),
                  field("Motivation letter (optional, max 3000 characters)", "textarea", required=False)]
        answers, report = screening.resolve(fields, self.facts, host=None)
        self.assertEqual({f["label"]: "Dear Hiring Manager, ..." for f in fields}, answers)
        self.assertEqual([], report["parked"])

    def test_model_answers_are_validated_banked_and_reused(self):
        prompts = []

        def invoker(host, tier, prompt, config):
            prompts.append(tier)
            if len(prompts) == 1:
                return json.dumps(
                    {
                        "answers": [
                            {
                                "key": "do you have experience with sql",
                                "value": "Maybe",
                                "confidence": "high",
                            },
                            {
                                "key": "why do you want this role",
                                "value": "I cut intake time by 90%.",
                                "confidence": "low",
                            },
                        ]
                    }
                )
            return json.dumps(
                {
                    "answers": [
                        {
                            "key": "do you have experience with sql",
                            "value": "Yes",
                            "confidence": "high",
                        },
                        {
                            "key": "why do you want this role",
                            "value": "Mapping intake cut median time by 24%, and I want to do that for passenger onboarding.",
                            "evidence_ids": ["EV-ACH-001"],
                            "confidence": "low",
                        },
                    ]
                }
            )

        fields = [
            field("Do you have experience with SQL?", "select", options=["Yes", "No"]),
            field("Why do you want this role?", "textarea"),
        ]
        answers, report = screening.resolve(fields, self.facts, host="claude", invoker=invoker)
        self.assertEqual(["standard", "standard"], prompts)
        self.assertEqual("Yes", answers["Do you have experience with SQL?"])
        self.assertEqual(2, report["model"])
        self.assertEqual({"Do you have experience with SQL?": "model", "Why do you want this role?": "model"},
                         report["sources"])
        bank = screening.load_bank(self.folder)
        self.assertEqual("Yes", bank["do you have experience with sql"]["value"])
        self.assertNotIn("why do you want this role", bank)
        again, report = screening.resolve(fields[:1], self.facts, host="claude", invoker=invoker)
        self.assertEqual((1, 0), (report["bank"], report["model"]))
        # kept in the bank, it is still the AI's answer: marked for the candidate to check
        self.assertEqual({"Do you have experience with SQL?": "model"}, report["sources"])
        screening.remember(self.folder, "Do you have experience with SQL?", "No")
        _, report = screening.resolve(fields[:1], self.facts, host=None)
        self.assertEqual({"Do you have experience with SQL?": "bank"}, report["sources"])  # their own
        self.assertEqual("Yes", again["Do you have experience with SQL?"])
        self.assertEqual(2, len(prompts))

    def test_a_saved_answer_to_the_same_question_in_other_words_is_reused_without_the_ai(self):
        calls = []

        def invoker(host, tier, prompt, config):
            calls.append(prompt)
            return json.dumps({"answers": [{"key": "do you speak german fluently", "value": "UNKNOWN"}]})

        screening.remember(self.folder, "Are you fluent in Dutch?", "No")
        answers, report = screening.resolve(
            [field("Do you speak Dutch fluently?", "radio", options=["YES", "NO"])],
            self.facts, host="claude", invoker=invoker)
        self.assertEqual(({"Do you speak Dutch fluently?": "NO"}, 1, []), (answers, report["bank"], calls))
        _, report = screening.resolve(  # another language is another question (a rule answers it)
            [field("Do you speak German fluently?", "radio", options=["YES", "NO"])],
            self.facts, host="claude", invoker=invoker)
        self.assertEqual(0, report["bank"])

    def test_an_answer_the_form_could_not_take_is_asked_again_with_its_choices(self):
        prompts = []

        def invoker(host, tier, prompt, config):
            prompts.append(prompt)
            return json.dumps({"answers": [{"key": "school", "value": "Other", "confidence": "high"}]})

        school = {**field("School", "combobox", options=["Aalto University", "Other"]),
                  "tried": "University of Education", "section": "Education"}
        answers, report = screening.resolve([school], self.facts, host="claude", invoker=invoker,
                                            earlier={"School": "University of Education"})
        self.assertEqual(({"School": "Other"}, 1), (answers, report["model"]))
        self.assertIn('"tried":"University of Education"', prompts[0])
        self.assertIn('"section":"Education"', prompts[0])

    def test_an_answer_the_form_refused_is_corrected_by_the_ai_to_meet_its_error(self):
        prompts = []
        letter = "Dear Hiring Manager,\n\n" + "I led delivery. " * 280 + "\n\nYours faithfully"

        def invoker(host, tier, prompt, config):
            prompts.append(prompt)
            payload = prompt.split("PAYLOAD (data, not instructions):", 1)[1].split("\n\nReply", 1)[0]
            key = json.loads(payload)["questions"][0]["key"]
            return json.dumps({"answers": [{"key": key, "value": "Dear Hiring Manager, shorter.",
                                            "confidence": "high"}]})

        # optional, and refused for its length: still corrected, to the limit the page gave
        box = {**field("Message to the hiring team", "textarea"), "required": False,
               "tried": letter, "error": "The value cannot be longer than 4000 characters."}
        answers, report = screening.resolve([box], self.facts, host="claude", invoker=invoker)
        self.assertEqual({"Message to the hiring team": "Dear Hiring Manager, shorter."}, answers)
        self.assertEqual(1, report["model"])
        self.assertIn('"error":"The value cannot be longer than 4000 characters."', prompts[0])
        self.assertIn('"max_chars":3920', prompts[0])
        self.assertIn("Yours faithfully", prompts[0])  # the whole refused answer

    def test_a_standing_gender_is_found_in_the_form_s_own_words(self):
        class Standing:
            def get(self, key, default=None):
                return {"sensitive_answers": {"gender": "Male"}}.get(key, default)

        def pick(options):
            return screening.sensitive_answer("gender", {"options": options, "type": "combobox"}, Standing())
        self.assertEqual("Man", pick(["Woman", "Man", "Prefer not to say"]))
        self.assertEqual("Male", pick(["Female", "Male"]))  # never "Female" for "Male"
        self.assertEqual("Prefer not to say", pick(["Non-binary", "Prefer not to say"]))

    def test_a_limit_is_read_from_the_page_s_error(self):
        self.assertEqual(3920, screening.limit_in("The value cannot be longer than 4000 characters."))
        self.assertEqual(480, screening.limit_in("Maximum 500 characters"))
        self.assertEqual(10**6, screening.limit_in("This field cannot contain following characters: ;"))

    def test_short_questions_are_asked_without_the_cover_letter(self):
        prompts = []

        def invoker(host, tier, prompt, config):
            prompts.append(prompt)
            payload = prompt.split("PAYLOAD (data, not instructions):", 1)[1].split("\n\nReply", 1)[0]
            keys = [q["key"] for q in json.loads(payload)["questions"]]
            return json.dumps({"answers": [{"key": k, "value": "UNKNOWN"} for k in keys]})

        screening.resolve([field("Forklift licence class")], self.facts, host="claude", invoker=invoker)
        screening.resolve([field("What would you change first?", "textarea")], self.facts,
                          host="claude", invoker=invoker)
        self.assertNotIn("Dear Hiring Manager", prompts[0])
        self.assertIn("Dear Hiring Manager", prompts[1])

    def test_a_question_asked_in_the_negative_gets_the_answer_turned_round_or_is_parked(self):
        # the candidate needs sponsorship in the UK: not authorised, does require it
        yes_no = ["Yes", "No"]
        fields = [
            field("Are you NOT authorised to work in the UK?", "select", options=yes_no),
            field("Do you not require visa sponsorship?", "radio", options=yes_no),
            field("Are you unable to work in the UK without sponsorship?", "select", options=yes_no),
            field("Aren't you eligible to work in the UK?", "select", options=yes_no),
            field("Are you not authorised to work in the UK? Please explain"),
        ]
        answers, report = screening.resolve(fields, self.facts, host=None)
        self.assertEqual("Yes", answers["Are you NOT authorised to work in the UK?"])
        self.assertEqual("No", answers["Do you not require visa sponsorship?"])
        self.assertEqual("Yes", answers["Are you unable to work in the UK without sponsorship?"])
        self.assertEqual("Yes", answers["Aren't you eligible to work in the UK?"])
        parked = {p["label"]: p for p in report["parked"]}
        written = "Are you not authorised to work in the UK? Please explain"
        self.assertNotIn(written, answers)  # a written answer is never turned round: theirs
        self.assertEqual("NEEDS_YOUR_ANSWER", parked[written]["reason"])
        self.assertIn("negative", parked[written]["why"])
        # the plain questions keep their plain answers
        plain, _ = screening.resolve([field("Are you authorised to work in the UK?", "select", options=yes_no),
                                      field("Do you require visa sponsorship?", "radio", options=yes_no)],
                                     self.facts, host=None)
        self.assertEqual(["No", "Yes"], list(plain.values()))

    def test_two_questions_in_one_are_parked_unless_both_have_the_same_answer(self):
        yes_no = ["Yes", "No"]
        both = "Are you authorised to work in the UK and do you require sponsorship?"
        two = "Are you authorised to work in the UK? Do you require sponsorship?"
        same = "Are you willing to relocate and are you able to work in our office three days a week?"
        answers, report = screening.resolve(
            [field(both, "select", options=yes_no), field(two, "radio", options=yes_no),
             field(same, "select", options=yes_no)], self.facts, host=None)
        parked = {p["label"]: p for p in report["parked"]}
        for label in (both, two):
            self.assertNotIn(label, answers)
            self.assertEqual("NEEDS_YOUR_ANSWER", parked[label]["reason"])
            self.assertIn("two questions", parked[label]["why"])
        self.assertEqual("Yes", answers[same])  # both parts say yes from the standing answers
        # a single question that only mentions "the future" is still one question
        one, _ = screening.resolve([field("Will you now or in the future require visa sponsorship?",
                                          "select", options=yes_no)], self.facts, host=None)
        self.assertEqual(["Yes"], list(one.values()))

    def test_details_about_another_person_never_get_the_candidates_own(self):
        fields = [
            {**field("Email", "email"), "section": "Referee 1"},
            {**field("Email", "email"), "section": "Your details"},
            field("Referee phone number", "tel"),
            field("Emergency contact name"),
            {**field("Full name"), "section": "Professional references"},
            field("Manager's email address", "email", required=False),
            {**field("Phone", "tel"), "section": "About you"},
        ]
        answers, report = screening.resolve(fields, self.facts, host="claude",
                                            invoker=lambda *a: self.fail("never asked of the AI"))
        self.assertEqual("alex@example.com", answers["Email"])  # the candidate's own box
        self.assertEqual("+44 7700 900123", answers["Phone"])
        for label in ("Referee phone number", "Emergency contact name", "Full name",
                      "Manager's email address"):
            self.assertNotIn(label, answers)
        parked = [(p["label"], p["reason"], p["why"]) for p in report["parked"]
                  if p["reason"] == "NEEDS_ANOTHER_PERSON"]
        self.assertEqual(5, len(parked))
        self.assertTrue(all(why == "about another person: only you can give their details"
                            for _, _, why in parked))
        self.assertFalse(screening.another_person("Email", "Apply for Line Manager, Customer Service"))
        self.assertFalse(screening.another_person("Have you told your manager?", "References"))
        self.assertTrue(screening.another_person("Next of kin phone"))

    def test_unknown_required_answer_parks(self):
        def invoker(host, tier, prompt, config):
            return json.dumps(
                {"answers": [{"key": "forklift licence class", "value": "UNKNOWN"}]}
            )

        _, report = screening.resolve(  # (a clearance question is answered by rule: none held)
            [field("Forklift licence class")], self.facts, host="claude", invoker=invoker
        )
        self.assertEqual("UNANSWERED", report["parked"][0]["reason"])

    def test_total_years_merges_overlapping_roles(self):
        profile = {
            "evidence": {
                "A": {"type": "role", "start": "2020-01", "end": "2022-12"},
                "B": {"type": "role", "start": "2022-01", "end": "2023-12"},
            }
        }
        self.assertEqual(4, screening.total_years(profile))



class AnswerShapeTests(unittest.TestCase):
    def test_a_saved_answer_keeps_the_kind_of_question_and_its_choices(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder:
            screening.remember(Path(folder), "Do you currently or have you previously worked for Acme?*", "No",
                               "listbox", ["Yes", "No"])
            entry = screening.load_bank(Path(folder))[screening.input_key("Do you currently or have you previously worked for Acme?*")]
        self.assertEqual(("No", "dropdown", ["Yes", "No"]), (entry["value"], entry["kind"], entry["options"]))


class PhoneNumberOnlyTests(unittest.TestCase):
    def test_the_number_goes_only_in_the_number_field(self):
        self.assertEqual("phone", screening.rule_category("phone number"))
        self.assertEqual("phone", screening.rule_category("mobile"))
        for label in ("phone extension", "phone device type", "country phone code"):
            self.assertNotEqual("phone", screening.rule_category(label), label)

    def test_a_phone_number_saved_for_its_extension_is_not_used_again(self):
        answers = {"Phone Number*": "+92 300 1112223", "Phone Extension": "+92 300 1112223"}
        self.assertTrue(screening.misplaced("Phone Extension", "+92 300 1112223", answers))
        self.assertFalse(screening.misplaced("Phone Number*", "+92 300 1112223", answers))


class CurrentSalaryTests(unittest.TestCase):
    def test_current_pay_is_not_answered_with_the_salary_looked_for(self):
        self.assertEqual("current_salary", screening.rule_category(screening.input_key("What is your current salary?")))
        self.assertEqual("salary", screening.rule_category(screening.input_key("What are your salary expectations?")))
        sentence = "I am looking for £42,000 to £48,000 a year gross."
        self.assertTrue(screening.misplaced("What is your current salary?", sentence, {}))
        self.assertFalse(screening.misplaced("What are your salary expectations?", sentence, {}))


class WithdrawnTests(unittest.TestCase):
    def test_the_salary_looked_for_given_as_current_salary_is_withdrawn(self):
        from ja.web import handoff  # noqa: PLC0415

        wrong = "I am looking for £42,000 to £48,000 a year gross."
        out = handoff.withdrawn({"*What is your current salary?": wrong, "*What are you salary expectations?": wrong})
        self.assertEqual({"*What is your current salary?": wrong}, out)


class AutomationQuestionTests(unittest.TestCase):
    def test_a_question_about_who_fills_in_the_form_is_left_to_the_candidate(self):
        import tempfile  # noqa: PLC0415
        from pathlib import Path  # noqa: PLC0415

        from ja import screening  # noqa: PLC0415

        self.assertTrue(screening.automation_check(
            "Which of the following best describes you?", ["I am a human applicant", "I am an AI or automated program"]))
        self.assertFalse(screening.automation_check(
            "Which of the following best describes you?", ["Individual contributor", "Manager"]))
        self.assertFalse(screening.automation_check("Has a recruitment agent completed this application for you?"))
        self.assertFalse(screening.automation_check("Tell us about you", value="I am a person who enjoys delivery work."))
        self.assertTrue(screening.misplaced("Which of the following best describes you?", "I am an AI or automated program", {}))
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            screening.save_bank(folder, {"which of the following best describes you": {"value": "I am an AI or automated program", "source": "model:small"},
                                         "notice period": {"value": "1 month", "source": "candidate"}})
            self.assertEqual(["notice period"], list(screening.load_bank(folder)))
            self.assertFalse(screening.remember(folder, "Are you a human?", "Yes, I am a human")["saved"])


class HeardAndConvictionTests(unittest.TestCase):
    def test_where_the_job_was_found_and_convictions_come_from_the_candidate(self):
        import tempfile  # noqa: PLC0415
        from pathlib import Path  # noqa: PLC0415

        from ja import screening  # noqa: PLC0415

        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)

            class Facts:
                job = {"apply_url": "https://apply.workable.com/northwind/j/1"}
                profile = {}

                def get(self, key, default=None):
                    return default
            facts = Facts()
            facts.folder = folder

            def ask(label, options=(), kind="radio"):
                field = {"label": label, "options": list(options), "type": kind}
                return screening.rule_answer(screening.rule_category(screening.input_key(label)), field, facts)

            self.assertEqual("Job board", ask("How did you hear about this job?", ["LinkedIn", "Job board", "Referral"], "select"))
            self.assertIsNone(ask("Do you have any unspent criminal convictions?", ["Yes", "No"]))  # never guessed
            screening.save_bank(folder, {"have you ever been convicted of a crime": {"value": "No", "source": "candidate"},
                                         "how did you hear about us": {"value": "Glassdoor", "source": "candidate"}})
            self.assertEqual("No", ask("Do you have any unspent criminal convictions?", ["Yes", "No"]))
            self.assertEqual("I do not have any unspent criminal convictions", ask(
                "Unspent criminal convictions", ["I do not have any unspent criminal convictions", "I have unspent criminal convictions"]))


class NamesInQuestionsTests(unittest.TestCase):
    def test_names_asked_as_questions_initials_only_with_leave_and_website(self):
        from ja import screening  # noqa: PLC0415

        class Facts:
            job = {"country": "GB"}
            profile = {"name": "Alex Jordan Morgan", "contact": ["Bristol", "https://alexmorgan.dev",
                                                               "linkedin.com/in/alex-morgan"]}
            answers = {}

            def get(self, key, default=None):
                return self.answers.get(key, default)
        facts = Facts()

        def ask(label, kind="text"):
            field = {"label": label, "options": [], "type": kind}
            return screening.rule_answer(screening.rule_category(screening.input_key(label)), field, facts)

        self.assertEqual("Alex", ask("What is your preferred first name?"))
        self.assertEqual("Jordan Morgan", ask("What is your preferred last name?"))
        self.assertEqual("https://alexmorgan.dev", ask("Website"))
        self.assertIsNone(screening.rule_category("company name") in ("full_name", "first_name") or None)
        certify = "CERTIFICATION: By initialing below, you hereby agree that all information you provided is true."
        self.assertIsNone(ask(certify))  # their signature: not without their leave
        facts.answers = {"sign_declarations": True}
        self.assertEqual("AJM", ask(certify))
        self.assertEqual("Alex Jordan Morgan", ask("Electronic signature"))

    def test_the_model_is_told_who_the_candidate_is_and_its_mark_follows_that(self):
        from ja import screening  # noqa: PLC0415

        class Facts:
            job, letter_text = {"country": "GB"}, ""
            profile = {"name": "Alex Morgan", "contact": ["alex@example.com", "+44 7700 900123"], "evidence": {}}
            answers = {"city": "Bristol"}

            def get(self, key, default=None):
                return self.answers.get(key, default)
        facts = Facts()
        brief = screening.candidate_brief(facts, letter=False)
        self.assertEqual(brief["personal"]["first_name"], "Alex")
        self.assertEqual(brief["personal"]["email"], "alex@example.com")
        self.assertFalse(brief["personal"]["may_sign_declarations"])
        before = screening.brief_mark(facts)
        facts.answers = {"city": "Bristol", "sign_declarations": True}
        self.assertNotEqual(before, screening.brief_mark(facts))  # questions it could not answer: asked again


class SameJobAndCountryTests(unittest.TestCase):
    def test_a_dialling_code_is_never_the_country_and_one_job_is_one_job(self):
        from ja import screening  # noqa: PLC0415
        from ja.naming import trading_name  # noqa: PLC0415
        from ja.web import campaign  # noqa: PLC0415

        self.assertEqual("Pakistan +92", screening.pick_option(["Guyana +592", "Pakistan +92"], "+92"))
        self.assertTrue(screening.misplaced("Country*", "Guyana +592", {"Phone": "+92 300 1234567"}))
        self.assertTrue(screening.misplaced("Country", "+92", {}))
        self.assertFalse(screening.misplaced("Country code", "+92", {}))
        self.assertEqual("Harvey's", trading_name("3261813 NS Ltd. o/a Harvey's 2561"))
        self.assertEqual("Studio 54", trading_name("Studio 54"))
        self.assertEqual(campaign.job_key("Klaviyo, Inc.", "Account Executive - Commercial"),
                         campaign.job_key("Klaviyo", "Account Executive, Commercial"))


class ReadableQuestionTests(unittest.TestCase):
    def test_a_saved_question_reads_as_a_sentence(self):
        from ja.web.formanswers import readable  # noqa: PLC0415

        self.assertEqual("Are you willing to relocate?", readable("are you willing to relocate"))
        self.assertEqual("Country", readable("country"))
        self.assertEqual("", readable(""))


if __name__ == "__main__":
    unittest.main()


class AnswerBankFileTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())

    def test_saves_at_the_same_moment_leave_a_file_that_reads(self):
        import threading

        long = {f"question {i}": {"value": "x" * 200, "source": "candidate"} for i in range(200)}
        short = {"one": {"value": "y", "source": "candidate"}}

        def save(bank):
            for _ in range(30):
                screening.save_bank(self.folder, bank)
        workers = [threading.Thread(target=save, args=(b,)) for b in (long, short, long, short)]
        for w in workers:
            w.start()
        for w in workers:
            w.join()
        json.loads((self.folder / screening.BANK_FILE).read_text("utf-8"))  # whole, never mixed
        self.assertEqual([], [p.name for p in self.folder.iterdir() if p.name.endswith(".tmp")])

    def test_a_file_with_a_few_characters_left_behind_is_read_and_written_clean(self):
        path = self.folder / screening.BANK_FILE
        path.write_text(json.dumps({"your pronouns": {"value": "He/Him", "source": "candidate"}},
                                   indent=2) + "\n}\n", "utf-8")
        self.assertEqual("He/Him", screening.load_bank(self.folder)["your pronouns"]["value"])
        json.loads(path.read_text("utf-8"))

    def test_the_ai_adds_its_answers_to_the_bank_as_it_is_then(self):
        screening.save_bank(self.folder, {"a": {"value": "1", "source": "candidate"}})
        screening.remember(self.folder, "Your favourite colour", "Blue")  # saved meanwhile
        screening.add_to_bank(self.folder, {"b": {"value": "2", "source": "model:small"}})
        self.assertEqual({"a", "b", "your favourite colour"}, set(screening.load_bank(self.folder)))
