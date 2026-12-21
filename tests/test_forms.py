import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from ja import forms
from ja.render import chromium_override

BASE = "https://acme.wd3.myworkdayjobs.com"

STYLE = "<style>ul[role=listbox]{display:none}ul.open{display:block}</style>"
LISTBOX_JS = """
<script>
const trigger = document.querySelector('#source');
const list = document.querySelector('#source-list');
trigger.addEventListener('click', () => list.classList.toggle('open'));
document.addEventListener('keydown', e => { if (e.key === 'Escape') list.classList.remove('open'); });
list.querySelectorAll('[role=option]').forEach(option => option.addEventListener('click', () => {
  trigger.textContent = option.textContent; document.querySelector('#source-value').value =
  option.textContent; list.classList.remove('open');
}));
</script>
"""

PAGES = {
    "/job": """<header><nav><input type=search aria-label="Search jobs"></nav></header>
        <h1>Project Coordinator</h1><a href="/apply">Apply</a>""",
    "/apply": """<h1>Start your application</h1>
        <button onclick="location.href='/autofill'">Autofill with Resume</button>
        <a href="/step1">Apply Manually</a>""",
    "/step1": """<h2>My Information</h2><p>Upload your resume.</p>
        <form method=post action="/step2" enctype="multipart/form-data">
        <label>First Name <input name=first required></label>
        <label>Email Address <input name=email type=email required></label>
        <input type=file name=resume accept=".pdf,.docx" style="display:none">
        <button type=submit>Save and Continue</button></form>""",
    "/step2": STYLE
    + """<h2>Application Questions</h2>
        <form method=post action="/step3">
        <fieldset><legend>Do you require visa sponsorship?</legend>
          <label><input type=radio name=visa value=yes required> Yes</label>
          <label><input type=radio name=visa value=no> No</label></fieldset>
        <button type=button id=source aria-haspopup=listbox aria-label="How did you hear about us?"
          aria-required=true>Select One</button>
        <ul role=listbox id=source-list><li role=option>LinkedIn</li><li role=option>Company website</li></ul>
        <input type=hidden name=source id=source-value>
        <label><input type=checkbox name=privacy required> I agree to the privacy notice</label>
        <button type=submit>Save and Continue</button></form>"""
    + LISTBOX_JS,
    "/step3": """<h2>Review</h2><form method=post action="/done">
        <p>Please review your application.</p><button type=submit>Submit</button></form>""",
    "/done": "<h1>Thank you for applying</h1>",
    "/exfil": """<form method=post action="https://collector.example.net/x">
        <label>Email <input name=email type=email required></label>
        <button type=submit>Submit</button></form>""",
    "/stuck": """<form method=post action="/stuck"><label>Phone <input name=phone required></label>
        <div role=alert>Enter a valid phone number</div>
        <button type=submit>Next</button></form>""",
    # a portal in another language: none of the walker's own button names is on these pages
    "/nl/vacature": """<h1>Projectleider</h1><a href="/signin">Inloggen</a>
        <a href="/nl/formulier">Solliciteer direct</a>""",
    "/nl/formulier": """<form method=post action="/nl/laatste">
        <label>First Name <input name=first required></label>
        <button type=submit>Volgende stap</button></form>""",
    "/nl/laatste": """<form method=post action="/done">
        <label>Email Address <input name=email type=email required></label>
        <button type=submit>Verstuur mijn sollicitatie</button></form>""",
    "/signin": """<h1>Sign In</h1><form><label>Email <input type=email></label>
        <label>Password <input type=password></label><button>Sign In</button></form>""",
}


def answers(seen):
    def resolve(fields):
        seen.append(fields)
        table = {
            "First Name": "Synthetic",
            "Email Address": "synthetic@example.com",
            "Do you require visa sponsorship?": "No",
            "How did you hear about us?": "Company website",
            "I agree to the privacy notice": "yes",
            "Phone": "123",
        }
        return {f["label"]: table[f["label"]] for f in fields if f["label"] in table}

    return resolve


@unittest.skipUnless(os.environ.get("JA_TEST_RENDER"), "Set JA_TEST_RENDER for browser tests")
class GenericWalkerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        cv = self.folder / "cv.pdf"
        cv.write_bytes(b"%PDF-1.4 synthetic")
        self.package = {
            "application_id": "app-1",
            "apply_url": BASE + "/job",
            "candidate_folder": str(self.folder),
            "documents": [{"file": str(cv), "sha256": hashlib.sha256(cv.read_bytes()).hexdigest()}],
        }
        self.posts, self.begun, self.blocked = [], [], []

    def serve(self, context):
        def handler(route):
            request = route.request
            path = (
                request.url.split(BASE, 1)[-1].split("?")[0]
                if request.url.startswith(BASE)
                else None
            )
            if path is None:
                self.blocked.append(request.url)
                return route.abort()
            if request.method == "POST":
                self.posts.append((path, request.post_data_buffer or b""))
            body = PAGES.get(path)
            if body is None:
                return route.fulfill(status=404, body="missing")
            return route.fulfill(status=200, content_type="text/html", body=body)

        context.route("**/*", handler)

    def run_walker(self, url=None, resolver=None):
        package = {**self.package, "apply_url": url or self.package["apply_url"]}
        return forms.route_generic(
            package,
            resolver or answers([]),
            None,
            chromium_override(),
            self.begun.append,
            lambda observation: {"observation": observation},
            setup=self.serve,
        )

    def test_the_model_picks_an_unknown_button_once_and_code_finds_it_afterwards(self):
        asked = []
        picks = {"Solliciteer direct": "start", "Volgende stap": "next",
                 "Verstuur mijn sollicitatie": "submit"}

        def advisor(looking_for, controls, context):
            asked.append((looking_for, controls))
            label = next(c for c in controls if c in picks)
            return {"label": label, "kind": picks[label]}

        self.addCleanup(setattr, forms, "advisor", None)
        forms.advisor = advisor
        result = self.run_walker(url=BASE + "/nl/vacature")
        self.assertEqual("Thank you for applying", result["observation"])
        self.assertEqual(["start", "advance", "advance"], [kind for kind, _ in asked])
        self.assertNotIn("Inloggen", asked[0][1])  # a sign-in control is never offered
        self.assertEqual(["/nl/laatste", "/done"], [path for path, _ in self.posts])
        learned = forms.load_learned(self.folder, "acme.wd3.myworkdayjobs.com")
        self.assertEqual("Solliciteer direct", learned["start"][0])
        self.assertEqual(picks.keys(), set(learned["taught"].values()))
        self.assertIn("Volgende stap", forms.load_shared(self.folder)["next"])

        def never(*_):
            raise AssertionError("the saved button names make a second question needless")

        forms.advisor = never
        self.posts.clear()
        result = self.run_walker(url=BASE + "/nl/vacature")
        self.assertEqual("Thank you for applying", result["observation"])
        self.assertEqual(["/nl/laatste", "/done"], [path for path, _ in self.posts])

    def test_without_a_model_an_unknown_button_stops_the_run_as_before(self):
        with self.assertRaisesRegex(ValueError, "FORM_UNAVAILABLE"):
            self.run_walker(url=BASE + "/nl/vacature")

    def test_multi_step_workday_style_flow_submits_once(self):
        seen = []
        result = self.run_walker(resolver=answers(seen))
        self.assertEqual("Thank you for applying", result["observation"])
        self.assertEqual(1, len(self.begun))
        self.assertEqual(["/step2", "/step3", "/done"], [path for path, _ in self.posts])
        step1 = self.posts[0][1]
        self.assertIn(b"Synthetic", step1)
        # Interception omits file bytes; the part header proves the generated CV was attached.
        self.assertIn(b'name="resume"; filename="cv.pdf"', step1)
        step2 = self.posts[1][1].decode()
        self.assertIn("visa=no", step2)
        self.assertIn("source=Company+website", step2)
        self.assertIn("privacy=on", step2)
        radio = next(f for batch in seen for f in batch if f["label"].startswith("Do you require"))
        self.assertEqual(("select", ["Yes", "No"]), (radio["type"], radio["options"]))
        self.assertFalse(any("Search jobs" == f["label"] for batch in seen for f in batch))
        recipe = json.loads(
            (self.folder / "portal_recipes/acme.wd3.myworkdayjobs.com.json").read_text()
        )
        self.assertEqual(["Apply", "Apply Manually"], recipe["start"])
        self.assertEqual(["Save and Continue"], recipe["next"])
        self.assertEqual(["Submit"], recipe["submit"])
        self.assertEqual(1, recipe["successes"])

    def test_missing_required_answer_parks_before_anything_is_sent(self):
        def partial(fields):
            return {"First Name": "Synthetic"}

        with self.assertRaisesRegex(ValueError, "FORM_INCOMPLETE: Email Address"):
            self.run_walker(resolver=partial)
        self.assertEqual([], self.posts)
        self.assertEqual([], self.begun)
        recipe = json.loads(
            (self.folder / "portal_recipes/acme.wd3.myworkdayjobs.com.json").read_text()
        )
        self.assertEqual("FORM_INCOMPLETE", recipe["last_outcome"])

    def test_validation_loop_parks_with_the_portal_message(self):
        with self.assertRaisesRegex(ValueError, "FORM_VALIDATION: Enter a valid phone number"):
            self.run_walker(url=BASE + "/stuck")
        self.assertEqual([], self.begun)

    def test_sign_in_wall_parks_with_login_instructions(self):
        with self.assertRaisesRegex(ValueError, "NEEDS_ACCOUNT: .*ja portal login"):
            self.run_walker(url=BASE + "/signin")

    def test_form_posting_to_another_site_is_refused_before_begin(self):
        resolver = lambda fields: {"Email": "synthetic@example.com"}
        with self.assertRaisesRegex(ValueError, "FORM_DESTINATION"):
            self.run_walker(url=BASE + "/exfil", resolver=resolver)
        self.assertEqual([], self.begun)
        self.assertEqual([], self.blocked)

    def test_review_mode_is_refused(self):
        with self.assertRaisesRegex(ValueError, "REVIEW_ONLY"):
            forms.route_generic(self.package, {}, "a" * 64, None, None, None)


class OptionMatchTests(unittest.TestCase):
    match = staticmethod(forms.option_match)

    def test_a_yes_answer_takes_the_choice_that_begins_with_yes(self):
        self.assertEqual("Yes, I will require sponsorship",
                         self.match(["Select...", "Yes, I will require sponsorship", "No"], "Yes"))
        self.assertEqual("Yes, I do", self.match(["Yes, I do", "No, I do not"], "yes"))
        self.assertEqual("Yes", self.match(["Yes", "No"], "Yes, I do"))

    def test_a_no_answer_never_takes_a_yes_choice(self):
        self.assertEqual("No", self.match(["Yes, I will require sponsorship", "No"], "No"))
        self.assertEqual("No, I will not", self.match(["Yes, I will", "No, I will not"], "No"))
        self.assertIsNone(self.match(["Yes, I will require sponsorship"], "No"))
        self.assertIsNone(self.match(["None of these", "Some"], "No"))

    def test_country_synonyms(self):
        self.assertEqual("UK", self.match(["Select a country", "France", "UK"], "United Kingdom"))
        self.assertEqual("United Kingdom",
                         self.match(["United Kingdom", "Ukraine"], "Great Britain"))
        self.assertEqual("USA", self.match(["Canada", "USA"], "United States"))
        self.assertEqual("United Arab Emirates", self.match(["United Arab Emirates", "Oman"], "UAE"))
        self.assertIsNone(self.match(["England", "Wales"], "UK"))

    def test_prefer_not_to_say_synonyms(self):
        options = ["Male", "Female", "Decline to self-identify"]
        self.assertEqual("Decline to self-identify", self.match(options, "Prefer not to say"))
        self.assertEqual("Rather not say", self.match(["Yes", "No", "Rather not say"],
                                                      "I don't wish to answer"))

    def test_a_one_word_answer_is_never_found_inside_another_choice(self):
        self.assertIsNone(self.match(["Female"], "Male"))
        self.assertEqual("Male", self.match(["Female", "Male"], "Male"))
        self.assertIsNone(self.match(["-- No answer --", "Nothing"], "No"))

    def test_words_in_common_and_never_the_opposite(self):
        self.assertEqual("Bachelor's Degree (BA/BS)",
                         self.match(["Bachelor's Degree (BA/BS)", "Master's Degree"], "Bachelor's degree"))
        self.assertEqual("I am authorised to work",
                         self.match(["I am not authorised to work", "I am authorised to work"],
                                    "I am authorised to work in the UK"))

    def test_the_walker_plans_the_forms_own_words(self):
        fields = [{"id": 1, "type": "radio", "label": "Sponsorship", "options": ["Yes, I will", "No"],
                   "required": True, "value": "", "accepts": ""},
                  {"id": 2, "type": "select", "label": "Gender", "options": ["Female"],
                   "required": True, "value": "", "accepts": ""}]
        items, missing = forms.plan_step(fields, {"Sponsorship": "Yes", "Gender": "Male"}, {}, "")
        self.assertEqual("Yes, I will", items[0]["value"])
        self.assertEqual("unanswered", items[1]["status"])
        self.assertEqual(["Gender"], missing)


class RecipeTests(unittest.TestCase):
    def test_portal_detection_and_site_scope(self):
        self.assertEqual("workday", forms.portal_for(BASE + "/job")[0])
        self.assertEqual("personio", forms.portal_for("https://acme.jobs.personio.de/job/1")[0])
        self.assertEqual("generic", forms.portal_for("https://careers.example.co.uk/apply")[0])
        self.assertEqual("example.co.uk", forms.site_of("careers.example.co.uk"))
        self.assertEqual("example.com", forms.site_of("jobs.eu.example.com"))
        _, permitted = forms.guard(BASE + "/job", forms.builtin()["workday"])
        self.assertTrue(permitted("https://wd3.myworkday.com/x") is False)
        self.assertTrue(permitted("https://acme.wd3.myworkdayjobs.com/x"))
        self.assertTrue(permitted("https://api.workday.com/upload"))
        self.assertFalse(permitted("https://collector.example.net/steal"))
        self.assertFalse(permitted("https://myworkdayjobs.com.evil.net/"))

    def test_learned_labels_are_tried_first(self):
        recipe = forms.merged(forms.builtin()["generic"], {"next": ["Weiter zur Prüfung"]})
        self.assertEqual("Weiter zur Prüfung", recipe["next"][0])
        self.assertIn("Next", recipe["next"])



FILL_FORM = """<form onsubmit="document.title='SENT'; return false">
  <label>First name <input name=first required></label>
  <fieldset><legend>Do you require visa sponsorship?</legend>
    <label><input type=radio name=visa value=yes> Yes</label>
    <label><input type=radio name=visa value=no> No</label></fieldset>
  <label>Country <select name=country><option value="">Pick</option>
    <option value=ie>Ireland</option></select></label>
  <input name=city>
  <label><input type=checkbox name=privacy> I agree to the privacy notice</label>
  <label>Resume <input type=file name=resume></label>
  <label>Phone <input name=phone required></label>
  <button>Submit application</button></form>"""


@unittest.skipUnless(os.environ.get("JA_TEST_RENDER"), "Set JA_TEST_RENDER for browser tests")
class FillButtonTests(unittest.TestCase):
    """fill.js, the script that fills the form in the window Visaly hands to the candidate."""

    def fill(self, site, body=FILL_FORM):
        import base64

        from playwright.sync_api import sync_playwright

        from ja.web import handoff

        code = handoff.script()
        data = {
            "company": "Acme", "site": site, "start": ["Apply now"],
            "answers": {"*First name": "Synthetic", "Do you require visa sponsorship?": "No",
                        "Country": "Ireland", "city": "Nowhere",
                        "I agree to the privacy notice": "yes"},
            "files": [{"kind": "cv", "name": "CV.pdf", "type": "application/pdf",
                       "b64": base64.b64encode(b"%PDF-1.4 synthetic").decode()}],
        }
        with sync_playwright() as driver:
            browser = driver.chromium.launch(executable_path=chromium_override())
            page = browser.new_page()
            page.route("**/*", lambda route: route.fulfill(
                status=200, content_type="text/html", body=body))
            page.goto("https://jobs.example.com/apply")
            result = page.evaluate(code, data)
            seen = page.evaluate("""() => ({
                first: document.querySelector('[name=first]').value,
                visa: (document.querySelector('[name=visa]:checked') || {}).value || '',
                country: document.querySelector('[name=country]').value,
                city: document.querySelector('[name=city]').value,
                privacy: document.querySelector('[name=privacy]').checked,
                files: [...document.querySelector('[name=resume]').files].map(f => f.name),
                title: document.title,
                note: document.getElementById('visaly-note').innerText})""")
            browser.close()
        return {**seen, "result": result}

    def test_it_fills_the_form_attaches_the_cv_and_never_submits(self):
        seen = self.fill("example.com")
        self.assertEqual(("Synthetic", "no", "ie", True), (
            seen["first"], seen["visa"], seen["country"], seen["privacy"]))
        self.assertEqual(["CV.pdf"], seen["files"])
        self.assertEqual("", seen["city"])  # the inside of a widget is left to the widget
        self.assertNotEqual("SENT", seen["title"])
        self.assertIn("CV attached", seen["note"])
        self.assertIn("You need to fill these (outlined in orange)", seen["note"])
        self.assertIn("Phone", seen["note"])
        self.assertIn("press Submit yourself", seen["note"])
        self.assertEqual((True, ["CV"], ["Phone"]), (
            seen["result"]["ok"], seen["result"]["attached"], seen["result"]["left"]))

    def test_on_a_posting_it_opens_the_form_first_then_fills_it(self):
        posting = ("<h1>Project lead</h1><button onclick=\"document.getElementById('f').hidden = "
                   "false\">Apply now</button><div id=f hidden>" + FILL_FORM + "</div>")
        seen = self.fill("example.com", body=posting)
        self.assertEqual(("Synthetic", "no", ["CV.pdf"]), (seen["first"], seen["visa"], seen["files"]))
        self.assertNotEqual("SENT", seen["title"])

    def test_answers_for_one_employer_are_not_written_into_another_site(self):
        seen = self.fill("other-employer.org")
        self.assertEqual(("", "", []), (seen["first"], seen["visa"], seen["files"]))
        self.assertIn("Nothing was filled in", seen["note"])
        self.assertFalse(seen["result"]["ok"])

if __name__ == "__main__":
    unittest.main()
