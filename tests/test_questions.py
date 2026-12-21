import json
import tempfile
import unittest
from pathlib import Path

from ja import formtypes, questions, screening

LETTER = "\n\n".join([
    "Dear Hiring Manager,",
    "I first saw how much a clear onboarding plan matters while delivering software projects for "
    "North American clients, and that is the work I want to do every day.",
    "At Northwind I led client projects from discovery to acceptance, coordinating scope, milestones "
    "and stakeholder updates, and I built an internal CRM that centralised customer records.",
    "Acme's focus on small business customers matters to me because I have sold to and supported "
    "exactly those teams for six years.",
    "Willing to relocate to Toronto, Canada; will need an employer-sponsored work permit.",
    "I would welcome a conversation about how I could contribute to the team.",
    "Yours faithfully,", "A Candidate",
])
PROFILE = {
    "name": "A Candidate", "city": "Lahore, Pakistan", "languages": {"en": "C1", "ur": "C2", "fr": "A1"},
    "evidence": {
        "R1": {"type": "role", "title": "Delivery Manager", "company": "Northwind Tech", "start": "2023-10"},
        "R0": {"type": "role", "title": "BD Executive", "company": "Northwind Tech", "start": "2020-06", "end": "2024-05"},
        "E1": {"type": "education", "display": "BBA (Hons.) Marketing – University of Education, Lahore, 2014–2018"},
    },
}


class QuestionTypes(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "answers.json").write_text(json.dumps({
            "needs_sponsorship": {"default": True}, "background_check_ok": True,
            "accept_privacy_notices": True, "sponsorship_support": "I will support the process."}), "utf-8")
        self.facts = screening.Facts(folder, PROFILE, {"country": "CA", "company": "Acme Ltd"}, LETTER)
        self.facts.cv_summary = "Delivery manager with six years in B2B technology."

    def ask(self, label, kind="text", options=(), **more):
        category = screening.rule_category(screening.input_key(label))
        if not category:
            return None
        return screening.rule_answer(category, {"label": label, "type": kind,
                                                "options": list(options), **more}, self.facts)

    def test_motivation_is_written_from_the_letter(self):
        answer = self.ask("Why are you interested in this role?", "textarea")
        self.assertTrue(answer.startswith("I first saw how much"))
        self.assertIn("Acme's focus", answer)
        self.assertNotIn("Dear", answer)
        self.assertNotIn("relocate", answer)
        self.assertNotIn("Yours", answer)

    def test_the_country_lived_in_when_set_up_saved_the_city_alone(self):
        # set-up saves "Manchester", not "Manchester, United Kingdom": every Country box was
        # left empty
        self.facts.profile = {**PROFILE, "city": "Manchester"}
        self.assertEqual("United Kingdom", self.ask("Country"))
        self.assertEqual("United Kingdom", self.ask("Current Country", "select",
                                                    ["Pakistan", "United Kingdom", "United States"]))
        # a typed list that drew only its first 200 choices: typed in, then picked
        self.assertEqual("United Kingdom", self.ask("Country", "combobox", ["Afghanistan +93", "Canada +1"]))
        self.assertEqual("United Kingdom", self.ask("Country", "text", ["Afghanistan +93", "Canada +1"]))
        self.assertIsNone(self.ask("Country", "select", ["Afghanistan", "Canada"]))  # a fixed list: never
        self.facts.profile = {**PROFILE, "city": "Lahore"}
        self.assertIsNone(self.ask("Country"))  # a city Visaly does not know: never guessed
        self.facts.standing["country"] = "Pakistan"  # their own answer (Form answers)
        self.assertEqual("Pakistan", self.ask("Country of residence"))

    def test_a_title_with_mr_and_ms_choices_is_a_form_of_address_not_a_job_title(self):
        choices = ["Please select", "Mr", "Mrs", "Ms", "Dr"]
        self.assertIsNone(self.ask("Title:", "select", choices))  # no gender given: the AI or you
        self.facts.standing["sensitive_answers"] = {"gender": "Man"}
        self.assertEqual("Mr", self.ask("Title:", "select", choices))
        self.assertNotIn(self.ask("Title:", "select", choices), ("", None, "Please select"))

    def test_a_phone_country_code_comes_from_the_candidates_own_number(self):
        self.facts.standing["phone"] = "+92 303 0000000"
        choices = ["Pakistan (+92)", "Peru (+51)", "United Kingdom (+44)", "Canada (+1)", "United States (+1)"]
        self.assertEqual("Pakistan (+92)", self.ask("Country Phone Code*", "select", choices))
        self.assertEqual("+92", self.ask("Country calling code", "text"))
        self.facts.standing["phone"] = "+44 20 7946 0123"
        self.assertEqual("United Kingdom (+44)", self.ask("Country Phone Code*", "select", choices))

    def test_an_initial_a_notice_in_weeks_and_a_national_identity_are_answered_in_their_own_terms(self):
        name = str(self.facts.profile.get("name") or "")
        self.assertEqual(name.split()[0][0].upper(),
                         screening.rule_answer("first_name", {"label": "First Initial (Required)",
                                                              "type": "text"}, self.facts))
        self.assertEqual(name.split()[0],
                         screening.rule_answer("first_name", {"label": "First name", "type": "text"}, self.facts))
        self.facts.standing["notice_period"] = "30 days"
        self.assertEqual("4", self.ask("Current Notice Period (In Weeks)"))
        self.assertEqual("30 days", self.ask("Notice period"))
        self.facts.standing["nationality"] = "Pakistani"
        identity = ["Please select", "Scottish", "English", "British", "Other", "Prefer not to say"]
        self.assertEqual("Other", screening.sensitive_answer(
            screening.sensitive_category("what is your national identity"), {"options": identity}, self.facts))

    def test_a_council_forms_support_training_and_phone_boxes(self):
        self.assertTrue(self.ask("SUPPORT INFORMATION (Please provide any other details you feel supports "
                                 "your application.)", "textarea"))
        self.assertIsNone(screening.rule_category(screening.input_key(
            "SUPPORT INFORMATION (continued) (If required, please use this section to expand)")))
        self.facts.standing["phone"] = "+92 303 0000000"
        self.assertEqual("+92 303 0000000", self.ask("Phone (Mobile)"))
        self.assertIsNone(self.ask("Phone (Home)"))
        self.assertEqual("+92 303 0000000", self.ask("Phone (Work)", required=True))
        self.assertIsNone(screening.rule_category(screening.input_key("Training provider")))
        asked = "TRAINING Please let us know of any relevant Training/Development"
        self.facts.profile = {**self.facts.profile, "evidence": {
            k: v for k, v in (self.facts.profile.get("evidence") or {}).items() if v.get("type") != "certification"}}
        self.assertIsNone(self.ask(asked, "textarea"))  # nothing confirmed: nothing invented
        self.facts.profile["evidence"]["C9"] = {"type": "certification", "name": "PRINCE2 Foundation"}
        self.assertEqual("- PRINCE2 Foundation", self.ask(asked, "textarea"))

    def test_a_street_box_gets_only_a_street_address_the_candidate_gave(self):
        self.facts.standing["address"] = "Lahore, Pakistan"  # a city and country, as once saved
        self.assertIsNone(self.ask("Address Line 1 (Required)"))
        self.assertIsNone(self.ask("Street address"))
        self.assertTrue(self.ask("Address"))  # a general question may still get the city
        self.assertIsNone(self.ask("Postcode"))
        self.facts.standing.update(address="12 Park Road, Model Town", postcode="54000")
        self.assertEqual("12 Park Road, Model Town", self.ask("Address Line 1 (Required)"))
        self.assertEqual("54000", self.ask("Postcode (Required)"))

    def test_a_short_box_gets_whole_sentences(self):
        answer = self.ask("Why Acme?", "text")
        self.assertLessEqual(len(answer), 240)
        self.assertTrue(answer.endswith("."))

    def test_the_forms_own_limit_is_kept(self):
        self.assertLessEqual(len(self.ask("Why are you interested? (max 30 words)", "textarea")), 180)
        self.assertLessEqual(len(self.ask("Why this role?", "textarea", maxlength=200)), 200)
        # too little room for even one sentence: left for the AI rather than cut mid-sentence
        self.assertIsNone(self.ask("Why this role?", "textarea", maxlength=60))

    def test_fit_about_and_additional(self):
        self.assertIn("led client projects", self.ask("What makes you a good fit?", "textarea"))
        self.assertEqual(self.ask("Tell us about yourself", "textarea"),
                         "Delivery manager with six years in B2B technology.")
        extra = self.ask("Is there anything else you would like us to know?", "textarea")
        self.assertIn("visa sponsorship", extra)
        self.assertIn("I will support the process.", extra)

    def test_profile_facts(self):
        self.assertEqual(self.ask("Current company"), "Northwind Tech")
        self.assertEqual(self.ask("Current job title"), "Delivery Manager")
        self.assertEqual(self.ask("Highest level of education", "select",
                                  ["High school", "Bachelor's degree", "Master's degree"]), "Bachelor's degree")
        self.assertEqual(self.ask("University"), "University of Education")
        self.assertEqual(self.ask("Field of study"), "Marketing")
        self.assertEqual(self.ask("Graduation year"), "2018")
        self.assertEqual(self.ask("Country of residence"), "Pakistan")
        self.assertEqual(self.ask("Are you currently employed?", "radio", ["Yes", "No"]), "Yes")
        self.assertEqual(self.ask("Are you at least 18 years old?", "radio", ["Yes", "No"]), "Yes")

    def test_languages_are_answered_honestly(self):
        self.assertEqual(self.ask("English proficiency", "select",
                                  ["Basic", "Intermediate", "Fluent", "Native"]), "Fluent")
        self.assertEqual(self.ask("Do you speak Dutch?", "radio", ["Yes", "No"]), "No")
        self.assertEqual(self.ask("Are you fluent in French?", "radio", ["Yes", "No"]), "No")
        self.assertEqual(self.ask("Languages spoken"), "Urdu (C2), English (C1), French (A1)")

    def test_standing_answers_only_when_given(self):
        self.assertEqual(self.ask("Are you willing to undergo a background check?", "radio", ["Yes", "No"]), "Yes")
        # what the job asks of whoever takes it: Yes by applying, unless the candidate said No
        self.assertEqual(self.ask("Are you willing to travel up to 25% of the time?", "radio", ["Yes", "No"]), "Yes")
        # what a person holds is never assumed
        self.assertIsNone(self.ask("Do you have a full UK driving licence?", "radio", ["Yes", "No"]))
        self.assertEqual(self.ask("Please inform us of any reasonable adjustments that you need "
                                  "throughout the interview process", "textarea"),
                         questions.NO_ADJUSTMENTS)
        self.assertEqual(self.ask("Were you referred by a current employee?", "radio", ["Yes", "No"]), "No")
        self.assertEqual(self.ask("May we keep your details for future opportunities?", "checkbox"), "yes")

    def test_every_catalogue_example_is_recognised(self):
        for item in questions.catalogue():
            for example in item.get("examples", []):
                found = screening.rule_category(screening.input_key(example))
                self.assertIsNotNone(found, example)

    def test_lookalike_questions_are_left_alone(self):
        for label in ("Describe your experience with Salesforce", "Why did you leave your last job?",
                      "Why are you looking to leave your current role?", "What is your greatest weakness?",
                      "Do you have a degree in computer science?", "What languages do you program in?",
                      "GitHub profile", "Employment status of your spouse", "Tell us about a time you failed",
                      "Company website"):
            self.assertIsNone(screening.rule_category(screening.input_key(label)), label)

    def test_core_rules_still_win(self):
        for label, category in (("Email", "email"), ("Will you require visa sponsorship?", "sponsorship"),
                                ("Cover letter", "cover_letter"), ("Salary expectations", "salary"),
                                ("How did you hear about us?", "source")):
            self.assertEqual(screening.rule_category(screening.input_key(label)), category)


class FormTypes(unittest.TestCase):
    def test_links_are_recognised(self):
        kind = lambda url: (formtypes.of(url)["id"], formtypes.of(url)["handling"])  # noqa: E731
        self.assertEqual(kind("https://acme.wd12.myworkdayjobs.com/Careers/job/1"), ("workday", "account"))
        self.assertEqual(kind("https://jobs.ashbyhq.com/acme/1/application"), ("ashby", "automatic"))
        self.assertEqual(kind("https://acme.com/careers?gh_jid=42"), ("greenhouse", "automatic"))
        self.assertEqual(kind("https://acme.teamtailor.com/jobs/1"), ("teamtailor", "tab"))
        self.assertEqual(kind("https://acme.com/apply"), ("generic", "automatic"))
        self.assertEqual(kind(None), ("generic", "automatic"))

    def test_every_type_is_complete(self):
        for item in formtypes.catalogue():
            self.assertIn(item["handling"], ("automatic", "tab", "account", "email"), item["id"])
            self.assertTrue(item["name"] and item["shape"], item["id"])


if __name__ == "__main__":
    unittest.main()
