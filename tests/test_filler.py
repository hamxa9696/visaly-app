"""The helper that fills a form in the candidate's browser (ja.web.handoff, fill.js).

The first half checks the rules without a browser. The second half is the stress test: the
real helper, loaded into a real browser, against fake employer pages that cover the ways a
posting can behave. Set JA_TEST_RENDER to run it.
"""

import base64
import sys
import json
import os
import re
import shutil
import tempfile
import types
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qsl

from ja import screening
from ja.web import handoff


class HelperRulesTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        patch = mock.patch.object(handoff.state, "folder", return_value=Path(self.root.name))
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(handoff._slots.clear)
        # forms left waiting for a sign-in by the browser tests are not these tests' forms
        for held in (handoff._slots, handoff._signin, handoff._stale, handoff._typed, handoff._kinds):
            held.clear()

    def slot(self, home="window", age=0):
        data = {"app": "APP-1", "url": "https://jobs.example.com/view/1", "answers": {"Email": "a@example.com"}}
        handoff._slots["APP-1"] = {"data": data, "at": time.time() - age, "result": None, "home": home}
        return data

    def test_only_the_helper_with_its_pass_is_answered_and_a_form_is_filled_once(self):
        data, good, build = self.slot(), handoff.token(), handoff.build_of("window")
        self.assertIsNone(handoff.pending("window", "guess", build))
        self.assertIsNone(handoff.pending("window", None, build))
        self.assertIsNone(handoff.pending("elsewhere", good, build))
        # the list carries addresses only: the answers are given for one form at a time
        self.assertEqual([{"app": "APP-1", "url": data["url"]}],
                         [{"app": f["app"], "url": f["url"]} for f in handoff.pending("window", good, build)["forms"]])
        self.assertEqual({"app", "url", "at"}, set(handoff.pending("window", good, build)["forms"][0]))
        # a browser that kept an older loader is given nothing to do
        self.assertEqual([], handoff.pending("window", good, "older")["forms"])
        # and there is no other home to offer it to
        self.assertIsNone(handoff.pending("chrome", good, build))
        self.assertIsNone(handoff.answers("APP-1", "guess"))
        self.assertEqual(data, handoff.answers("APP-1", good))
        self.assertFalse(handoff.done("APP-1", {"ok": True}, "guess"))
        self.assertTrue(handoff.done("APP-1", {"ok": True, "filled": 3}, good))
        self.assertEqual([], handoff.pending("window", good, build)["forms"])
        self.assertIsNone(handoff.answers("APP-1", good))
        self.assertFalse(handoff.done("APP-1", {"ok": True}, good))
        token = Path(self.root.name) / "browser" / "filler.token"
        if sys.platform != "win32":  # Windows has no owner-only file modes
            self.assertEqual(0o600, token.stat().st_mode & 0o777)

    def test_a_browser_running_an_earlier_helper_is_told_to_restart_at_once(self):
        handoff._stale.clear()
        good = handoff.token()
        self.assertEqual([], handoff.pending("window", good, "0ldb0ld")["forms"])
        self.assertIn("window", handoff._stale)
        handoff._stale.clear()
        handoff.pending("window", good, handoff.build_of("window"))
        self.assertEqual({}, handoff._stale)

    def test_each_build_of_the_helper_has_a_folder_of_its_own(self):
        folder, build = handoff.helper("window")
        self.assertEqual(f"helper-{build}", folder.name)
        old = folder.parent / "helper-0123456789ab"
        old.mkdir()
        (folder.parent / "filler").mkdir()
        with mock.patch.object(handoff, "browser_binary", return_value=Path("/nowhere")), \
                mock.patch.object(handoff, "_main_pid", return_value=None):
            handoff.tidy()
        self.assertTrue(folder.is_dir())
        self.assertFalse(old.exists())
        self.assertFalse((folder.parent / "filler").exists())

    def test_an_old_request_is_not_answered(self):
        self.slot(age=handoff.WAIT + 1)
        good = handoff.token()
        self.assertEqual([], handoff.pending("window", good, handoff.build_of("window"))["forms"])
        self.assertIsNone(handoff.answers("APP-1", good))

    def test_the_helper_never_presses_submit_and_its_loader_only_relays(self):
        # a pass may hold "__" (token_urlsafe uses "_"): only a placeholder left unfilled is wrong
        token = Path(self.root.name) / "browser" / "filler.token"
        token.parent.mkdir(parents=True, exist_ok=True)
        token.write_text("pass__with_underscores-0123456789", "utf-8")
        for home in handoff.FOLDERS:
            folder, build = handoff.helper(home)
            loader = (folder / "loader.js").read_text("utf-8")
            agent = (folder / "agent.js").read_text("utf-8")
            fill = (folder / "fill.js").read_text("utf-8")
            self.assertIn(f'BUILD = "{build}"', loader)
            self.assertNotRegex(loader, r"__[A-Z]+__")  # every placeholder filled in
            self.assertIn('"pass__with_underscores-0123456789"', loader)
            self.assertNotIn("reload", loader)  # a helper that reloads itself stays dead
            self.assertTrue(fill.startswith("globalThis.visalyFill = async (data) => {"))
            for code in (loader, agent, fill):
                self.assertNotIn("submit()", code)
                self.assertNotIn("requestSubmit", code)

    def test_a_change_to_the_filling_code_needs_no_restart_and_the_profile_lasts(self):
        folder, build = handoff.helper("window")
        profile = handoff.profile()
        other = Path(self.root.name) / "fill.js"
        other.write_text(handoff.SCRIPT.read_text("utf-8").replace("press Submit yourself", "CHANGED"), "utf-8")
        with mock.patch.object(handoff, "SCRIPT", other):
            self.assertEqual(build, handoff.helper("window")[1])
            self.assertIn("CHANGED", (folder / "fill.js").read_text("utf-8"))
            self.assertEqual(profile, handoff.profile())
        with mock.patch.object(handoff, "LOADER", handoff.LOADER + "\n// changed"):
            self.assertNotEqual(build, handoff.helper("window")[1])
            self.assertEqual(profile, handoff.profile())  # sign-ins are kept across updates

    def test_a_browser_still_running_an_older_helper_is_asked_to_be_closed_once(self):
        launched = []
        data = {"app": "APP-1", "url": "https://jobs.example.com/view/1"}
        with mock.patch.object(handoff, "payload", return_value=data), \
                mock.patch.object(handoff, "tidy"), mock.patch.object(handoff, "_front"), \
                mock.patch.object(handoff, "launch", side_effect=lambda *a: launched.append(a)), \
                mock.patch.object(handoff, "WAIT", 0):
            handoff._started_with().parent.mkdir(parents=True, exist_ok=True)
            handoff._started_with().write_text("older", "utf-8")
            with mock.patch.object(handoff, "_main_pid", return_value=4321):
                with self.assertRaisesRegex(ValueError, "Close Visaly's browser once"):
                    handoff.open_filled("APP-1")
            self.assertEqual([], launched)  # nothing opened in a browser that cannot fill it
            # once it was closed, it starts again with today's helper and the same profile
            with mock.patch.object(handoff, "_main_pid", return_value=None):
                with self.assertRaisesRegex(ValueError, "not filled in within two minutes"):
                    handoff.open_filled("APP-1")
            self.assertEqual(1, len(launched))
            self.assertEqual(handoff.build_of("window"), handoff._started_with().read_text("utf-8"))

    def test_a_confirmation_marks_a_handed_over_form_as_sent_once_and_only_from_its_site(self):
        good, marked = handoff.token(), []
        handoff._handed(lambda kept: kept.update(
            {"APP-1": {"at": time.time(), "hosts": ["jobs.example.com"]}}))
        with mock.patch.object(handoff, "_record", side_effect=lambda app, said: marked.append((app, said))):
            page = "https://jobs.example.com/view/1"
            self.assertFalse(handoff.sent("APP-1", "Thank you for applying", page, "guess"))
            # words that stand in many adverts are not a confirmation
            self.assertFalse(handoff.sent("APP-1", "Thank you for your interest in Acme", page, good))
            self.assertFalse(handoff.sent("APP-1", "Thank you for applying", "https://elsewhere.org/x", good))
            self.assertFalse(handoff.sent("APP-2", "Thank you for applying", page, good))  # never handed over
            self.assertEqual([], marked)
            self.assertTrue(handoff.sent("APP-1", "Thank you  for applying to Acme.", page, good))
            self.assertEqual([("APP-1", "Thank you for applying to Acme.")], marked)
            self.assertFalse(handoff.sent("APP-1", "Thank you for applying", page, good))  # once
        said = lambda text: any(re.search(pattern, text, re.I) for pattern in handoff.RECEIPTS)  # noqa: E731
        self.assertTrue(said("Your application for the Program Delivery Manager job was submitted successfully."))
        self.assertTrue(said("We’ve received your application"))
        self.assertFalse(said("Submit your application. We welcome your interest."))

    def test_only_ordinary_answers_the_candidate_typed_are_kept(self):
        kept = handoff.keep_typed({
            "Phone number": "0300 1234567",
            "Notice period": " 1  month ",
            "Verification code": "482913",          # a code: never
            "Password": "hunter2",                   # never
            "What is your gender?": "Male",          # a protected question: never
            "Tell us about yourself": "x" * 601,     # too long
            "": "nothing",
        })
        self.assertEqual(2, kept)
        bank = screening.load_bank(Path(self.root.name))
        self.assertEqual("1 month", bank[screening.input_key("Notice period")]["value"])
        self.assertEqual({screening.input_key("Phone number"), screening.input_key("Notice period")}, set(bank))
        self.assertEqual(0, handoff.keep_typed("not a dict"))

    def test_typed_answers_are_kept_at_once_for_a_handed_over_form(self):
        good, page = handoff.token(), "https://jobs.example.com/view/1"
        self.assertFalse(handoff.typed("APP-1", {"Phone": "1"}, good))  # never handed over
        handoff._handed(lambda kept: kept.update(
            {"APP-1": {"at": time.time(), "hosts": ["jobs.example.com"]}}))
        self.assertFalse(handoff.typed("APP-1", {"Phone": "1"}, "guess"))
        self.assertEqual({}, screening.load_bank(Path(self.root.name)))
        self.assertTrue(handoff.typed("APP-1", {"Phone": "0300 1234567", "Verification code": "123456"}, good))
        # kept before it is sent (also through a restart), never a code
        bank = screening.load_bank(Path(self.root.name))
        self.assertEqual("0300 1234567", bank[screening.input_key("Phone")]["value"])
        self.assertNotIn(screening.input_key("Verification code"), bank)
        with mock.patch.object(handoff, "_record"):
            self.assertTrue(handoff.sent("APP-1", "Thank you for applying", page, good))
        self.assertEqual("0300 1234567",
                         screening.load_bank(Path(self.root.name))[screening.input_key("Phone")]["value"])
        self.assertEqual({}, handoff._typed)

    def test_typed_salary_and_equal_opportunity_answers_become_standing_answers(self):
        from ja.web import formanswers
        handoff._handed(lambda kept: kept.update(
            {"APP-2": {"at": time.time(), "hosts": ["jobs.example.com"]}}))
        self.assertTrue(handoff.typed("APP-2", {
            "What is your current base salary? *": "1,000 USD a month",
            "Please indicate the religious community to which you belong *": "Muslim",
            "What is your age?": "33"}, handoff.token()))
        values = {f["key"]: f["value"] for f in formanswers.load()["fields"]}
        self.assertEqual("1,000 USD a month", values["current_salary"])
        self.assertEqual("Muslim", values["sensitive_answers.religion"])
        bank = screening.load_bank(Path(self.root.name))
        self.assertFalse(any("religio" in k or "age" in k.split() for k in bank))  # never in the bank

    def test_the_panel_lists_waiting_forms_only_to_the_helper(self):
        view = {"now": [{"app_id": "APP-aa", "step": "send", "company": "A", "title": "T",
                         "progress": "Filling in the form"},
                        {"app_id": "APP-bb", "step": "write", "company": "B", "title": "T"}],
                "needs_you": [{"app_id": "APP-aa", "company": "A", "title": "T", "actions": ["own"]},
                              {"app_id": "APP-cc", "company": "C", "title": "T", "code": "robot",
                               "actions": ["own", "files"],
                               "tab": {"state": "ready", "filled": 5, "missing": ["Phone"]}}],
                "sent": [{"app_id": f"APP-{n}", "company": "S", "title": "T"} for n in range(6)]}
        with mock.patch("ja.web.desk.view", return_value=view):
            self.assertIsNone(handoff.panel("guess"))
            found = handoff.panel(handoff.token())
        self.assertEqual(["APP-aa", "APP-cc"], [f["app_id"] for f in found["forms"]])
        self.assertEqual("filling", found["forms"][0]["state"])  # once, while it fills
        self.assertEqual(("ready", 5, ["Phone"], True, True), tuple(
            found["forms"][1][k] for k in ("state", "filled", "missing", "own", "attach")))
        self.assertEqual(4, len(found["sent"]))

    def test_visaly_answers_missing_questions_only_for_a_live_form_and_keeps_them(self):
        good, app = handoff.token(), "APP-0123456789abcdef"
        fields = [{"label": "Notice period", "type": "text", "required": True},
                  {"label": "Verification code", "type": "text"},   # never asked
                  {"label": "Odd", "type": "weird"}]                # not a question
        seen = []

        def resolver(app_id):
            def answer(asked):
                seen.extend(f["label"] for f in asked)
                return {"Notice period": "1 month"}
            answer.report = {"parked": [], "unknown": []}
            return answer

        with mock.patch.object(handoff, "_resolver", side_effect=resolver):
            self.assertIsNone(handoff.more(app, fields, good))  # no form open for it
            handoff._slots[app] = {"data": {}, "at": time.time(), "result": None, "home": "window"}
            try:
                self.assertIsNone(handoff.more(app, fields, "guess"))
                (Path(self.root.name) / "applications" / app).mkdir(parents=True)
                found = handoff.more(app, fields, good)
            finally:
                handoff._slots.pop(app, None)
        self.assertEqual({"answers": {"Notice period": "1 month"}, "unanswered": [], "busy": False,
                          "sources": {"Notice period": "rules"}, "why": {}}, found)
        self.assertEqual(["Notice period"], seen)
        kept = json.loads((Path(self.root.name) / "applications" / app / "answers.json").read_text("utf-8"))
        self.assertEqual("1 month", kept["answers"]["Notice period"])  # the next opening has it

    def test_the_form_is_told_which_answers_the_ai_wrote_and_they_are_kept(self):
        good, app = handoff.token(), "APP-0123456789abcdea"
        fields = [{"label": "Why this role?", "type": "textarea", "required": True},
                  {"label": "Notice period", "type": "text", "required": True},
                  {"label": "Referee email", "type": "email", "required": True}]

        def resolver(app_id):
            def answer(asked):
                return {"Why this role?": "Because ...", "Notice period": "1 month"}
            answer.report = {"parked": [{"label": "Referee email", "reason": "NEEDS_ANOTHER_PERSON",
                                         "why": screening.ANOTHER_PERSON_WHY}],
                             "sources": {"Why this role?": "model", "Notice period": "bank"}}
            return answer

        folder = Path(self.root.name) / "applications" / app
        folder.mkdir(parents=True)
        handoff._slots[app] = {"data": {}, "at": time.time(), "result": None, "home": "window"}
        try:
            with mock.patch.object(handoff, "_resolver", side_effect=resolver):
                found = handoff.more(app, fields, good)
        finally:
            handoff._slots.pop(app, None)
        self.assertEqual({"Why this role?": "model", "Notice period": "bank"}, found["sources"])
        self.assertEqual({"Referee email": screening.ANOTHER_PERSON_WHY}, found["why"])
        kept = json.loads((folder / "answers.json").read_text("utf-8"))
        self.assertEqual("model", kept["sources"]["Why this role?"])
        # the next opening marks the AI's answer, never one the candidate has since given
        with mock.patch.object(screening, "load_bank", return_value={}):
            self.assertEqual(["Why this role?"], handoff.ai_written(folder, kept))
        mine = {"why this role": {"value": "My own words", "source": "candidate"}}
        with mock.patch.object(screening, "load_bank", return_value=mine):
            self.assertEqual([], handoff.ai_written(folder, kept))

    def test_a_form_opened_after_the_candidate_s_own_step_is_answered_too(self):
        # s1jobs asks for an email, Workday for a sign-in: the form that follows was left
        # empty because answers were refused once the form waited for the candidate
        good, app = handoff.token(), "APP-0123456789abcdee"
        fields = [{"label": "First name", "type": "text", "required": True}]

        def resolver(app_id):
            def answer(asked):
                return {"First name": "Alex"}
            answer.report = {"parked": [], "unknown": []}
            return answer

        (Path(self.root.name) / "applications" / app).mkdir(parents=True)
        with mock.patch.object(handoff, "_resolver", side_effect=resolver):
            handoff._signin[app] = {"at": time.time(), "data": {}}
            try:
                found = handoff.more(app, fields, good)
            finally:
                handoff._signin.pop(app, None)
        self.assertEqual({"First name": "Alex"}, found["answers"])

    def test_fill_with_ai_holds_other_ai_work_or_says_what_to_do(self):
        good, app = handoff.token(), "APP-0123456789abcdef"
        handoff._slots[app] = {"data": {}, "at": time.time(), "result": None, "home": "window"}
        self.addCleanup(handoff._slots.pop, app, None)
        calls = Path(self.root.name) / ".ai-calls"
        calls.mkdir()
        with mock.patch.object(handoff.hosts, "_calls", return_value=calls):
            with mock.patch.object(handoff.hosts, "ready", return_value={
                    "ready": False, "say": "your AI writer is signed out (Settings, Writer)"}):
                said = handoff.priority(app, good)
            self.assertFalse(said["ready"])
            self.assertIn("sign in", said["do"][0])
            self.assertEqual(0, handoff.hosts.held())  # nothing held for a writer that cannot work
            with mock.patch.object(handoff.hosts, "ready", return_value={"ready": True}):
                said = handoff.priority(app, good)
            self.assertTrue(said["ready"])
            self.assertGreater(handoff.hosts.held(), 500)  # other AI work waits for the form
            handoff.priority(app, good, done=True)
            self.assertEqual(0, handoff.hosts.held())
        self.assertIsNone(handoff.priority(app, "guess"))

    def test_suggestions_never_cover_codes_or_sensitive_questions_and_copy_a_choice_exactly(self):
        good, app = handoff.token(), "APP-0123456789abcdef"
        handoff._slots[app] = {"data": {}, "at": time.time(), "result": None, "home": "window"}
        self.addCleanup(handoff._slots.pop, app, None)
        asked = []

        def ai(kind, payload, validate, **_):
            asked.extend(q["label"] for q in payload["questions"])
            with self.assertRaises(ValueError):  # a choice not on the list is refused
                validate({"suggestions": [{"label": "Notice period", "value": "four weeks"}]})
            return validate({"suggestions": [{"label": "Notice period", "value": "1 month", "why": "from your CV"},
                                             {"label": "Start date", "value": "UNKNOWN"}]}), "standard"

        with mock.patch.object(handoff, "_ai_host", return_value=("codex", None)), \
                mock.patch.object(handoff.hosts, "ask", side_effect=ai), \
                mock.patch.object(handoff.screening, "facts_for", return_value=mock.Mock(job={})), \
                mock.patch.object(handoff.screening, "candidate_brief", return_value={}):
            found = handoff.suggest(app, {"fields": [
                {"label": "Notice period", "type": "select", "options": ["1 month", "3 months"]},
                {"label": "Start date", "type": "date"},
                {"label": "Verification code", "type": "text"},
                {"label": "What is your gender?", "type": "text"}]}, good)
        self.assertEqual(["Notice period", "Start date"], asked)
        self.assertEqual({"Notice period": {"value": "1 month", "why": "from your CV"}}, found["suggestions"])

    def test_the_form_is_told_when_the_ai_is_busy_and_gets_each_questions_context(self):
        good, app = handoff.token(), "APP-0123456789abcdef"
        seen = []

        def resolver(app_id):
            def answer(asked):
                seen.extend(asked)
                return {}
            answer.report, answer.busy = {"parked": [], "unknown": []}, True
            return answer

        handoff._slots[app] = {"data": {}, "at": time.time(), "result": None, "home": "window"}
        try:
            with mock.patch.object(handoff, "_resolver", side_effect=resolver):
                found = handoff.more(app, [{"label": "Notice period", "type": "text", "required": True,
                                            "hint": "In weeks", "section": "About you", "max_chars": "40",
                                            "tried": "1 month"}], good)
        finally:
            handoff._slots.pop(app, None)
        self.assertTrue(found["busy"])
        self.assertEqual(("In weeks", "About you", 40, "1 month"),
                         tuple(seen[0][k] for k in ("hint", "section", "max_chars", "tried")))

    def test_a_form_that_was_already_sent_is_not_filled_in_again(self):
        import sqlite3
        from contextlib import contextmanager

        connection = sqlite3.connect(":memory:")
        connection.execute("CREATE TABLE application_outcomes(application_id TEXT)")

        @contextmanager
        def db():
            yield connection

        app, url = "APP-0123456789abcdef", "https://jobs.example.com/view/1"
        with mock.patch.object(handoff.state, "db", db), \
                mock.patch.object(handoff.tracking, "ready_package",
                                  return_value={"apply_url": url, "company": "Acme"}), \
                mock.patch.object(handoff, "resolve", return_value=url):
            self.assertEqual(url, handoff.payload(app)["url"])
            connection.execute("INSERT INTO application_outcomes VALUES (?)", (app,))
            with self.assertRaisesRegex(ValueError, "already on record as sent"):
                handoff.payload(app)

FORM = """<title>Job</title><h1>Apply</h1><form onsubmit="document.title='SENT'; return false">
<label>First name <input name=first required></label>
<label>Email <input type=email name=email></label>
<fieldset><legend>Do you require visa sponsorship?</legend>
<label><input type=radio name=visa value=yes> Yes</label>
<label><input type=radio name=visa value=no> No</label></fieldset>
<label>Phone <input type=tel name=phone required></label>
<label>Resume <input type=file name=cv accept=".pdf,.doc"></label>
<button>Submit application</button></form>"""
PAGES = {
    # a phone box with a country-code menu that wipes the number when it is used, and a
    # Yes/No question only the candidate can answer
    "phone": """<title>Job</title><h1>Apply</h1><form>
<label>Full name <input name=full required></label>
<div><button type=button role=combobox aria-label="Select country calling code: United Kingdom"
  onclick="document.querySelector('[type=tel]').value='+44'">UK</button>
<label>Phone number <input type=tel name=phone value="+44" required></label></div>
<fieldset><legend>Have you made your manager aware of your application? *</legend>
<label><input type=radio name=aware value=yes required> Yes</label>
<label><input type=radio name=aware value=no> No</label></fieldset>
<button>Submit application</button></form>""",
    "salary": """<title>Job</title><h1>Apply</h1><form>
<label>Full name <input name=full required></label>
<label>What is your current salary? * <textarea name=now required>I am looking for £42,000 to £48,000 a year gross.</textarea></label>
<label>What are your salary expectations? * <input name=want required></label>
<button>Submit application</button></form>""",
    "money": """<title>Job</title><h1>Apply</h1><form>
<label>Full name <input name=full required></label>
<label>Salary requirements * <input name=pay required
  oninput="var d=this.value.replace(/[^0-9.]/g,''); this.value=d.replace(/\\B(?=(\\d{3})+(?!\\d))/g, ',')"></label>
<label>Expected salary (number) * <input name=num inputmode=numeric required></label>
<button>Submit application</button></form>""",
    "codes": """<title>Job</title><h1>Apply</h1><form>
<label>Full name <input name=full required></label>
<div class=q><span>Are you willing to work weekends?</span>
  <div><input type=radio name=CA_34934 id=a1 value=y required><label for=a1>Yes</label>
  <input type=radio name=CA_34934 id=a2 value=n><label for=a2>No</label></div></div>
<div class=q><strong class=title>How did you hear about us?</strong><div><input name=QA_12703466 required></div></div>
<div class=q><span>Which statement best describes your sales background?</span>
  <div><div><input name=QA_6579732 placeholder="" required><svg><text>SVGs not supported by this browser.</text></svg></div></div></div>
<button>Submit application</button></form>""",
    "form": FORM,
    "list": FORM,
    "other": FORM,
    "deep": FORM,
    # the Apply button is drawn late, and the form a moment after it is pressed
    "slow": "<title>Job</title><h1>Job</h1><div id=slot></div><template id=f>" + FORM + """</template><script>
setTimeout(() => { const b = document.createElement('button'); b.textContent = 'Apply now';
  b.onclick = () => setTimeout(() => document.getElementById('slot').appendChild(
    document.getElementById('f').content.cloneNode(true)), 1200);
  document.body.appendChild(b); }, 2500);</script>""",
    "nav": "<title>Job</title><h1>Job</h1><a href='/deep/elsewhere/NAME'>Apply now</a>",
    # like Greenhouse's new boards: lists you type into, uploads labelled only "Attach", and
    # tick boxes that answer one question
    "board": """<title>Apply</title><form onsubmit="document.title='SENT'; return false">
<label for=first_name>First Name*</label><input id=first_name aria-label="First Name">
<div class=field><label id=visa-label for=visa>Do you require visa sponsorship?*</label>
<div class=select__container><div class=select__control><div class=select__value></div>
<input id=visa role=combobox aria-autocomplete=list aria-labelledby=visa-label aria-required=true style="width:40px"></div>
<div class=menu></div></div><input required tabindex=-1 aria-hidden=true style="opacity:0;height:2px" class=twin></div>
<div role=group class=file-upload><div>Resume/CV*</div><label for=resume>Attach</label>
<input type=file id=resume accept=".pdf,.doc" style="width:1px;height:1px;position:absolute"></div>
<div role=group class=file-upload><div>Cover Letter</div><label for=cover_letter>Attach</label>
<input type=file id=cover_letter accept=".pdf,.doc" style="width:1px;height:1px;position:absolute"></div>
<fieldset><legend>Please confirm whether any of the below applies to you*</legend>
<label><input type=checkbox name="q1[]" value=1>Citizen of a sanctioned country</label>
<label><input type=checkbox name="q1[]" value=2>None of the above</label></fieldset>
<button>Submit application</button></form>
<script>const box = document.getElementById('visa'), menu = document.querySelector('.menu');
const draw = () => { menu.innerHTML = ''; ['Yes', 'No'].filter(o => o.toLowerCase().startsWith(box.value.toLowerCase()))
  .forEach(o => { const d = document.createElement('div'); d.setAttribute('role', 'option'); d.textContent = o;
    d.onclick = () => { document.querySelector('.select__value').innerHTML = '<div class=select__single-value>' + o + '</div>';
      document.querySelector('.twin').value = o; box.value = ''; menu.innerHTML = ''; open = false; };
    menu.appendChild(d); }); };
// like react-select: it opens only on a press on the box itself; typing narrows an open list
let open = false; box.addEventListener('mousedown', () => { open = true; draw(); });
box.addEventListener('input', () => { if (open) draw(); });</script>""",
    # like Greenhouse's phone box: a "Country" list beside it that the page sets itself from
    # the number typed ("+44")
    "dial": """<title>Apply</title><form onsubmit="document.title='SENT'; return false">
<label for=first_name>First Name*</label><input id=first_name aria-label="First Name">
<label for=email>Email*</label><input id=email type=email aria-label="Email">
<div role=group class=file-upload><div>Resume/CV*</div><label for=resume>Attach</label>
<input type=file id=resume accept=".pdf,.doc" style="width:1px;height:1px;position:absolute"></div>
<div class=field><label id=c-label for=c>Country*</label>
<div class=select__container><div class=select__control><div class=select__value></div>
<input id=c role=combobox aria-autocomplete=list aria-labelledby=c-label aria-required=true style="width:40px"></div>
</div></div>
<label for=phone>Phone*</label><input id=phone type=tel aria-label="Phone">
<button>Submit application</button></form>
<script>document.getElementById('phone').addEventListener('input', e => {
  const code = (e.target.value.match(/^\+(\d{2})/) || [])[1];
  if (code) { document.querySelector('.select__value').innerHTML = '<div class=select__single-value>+' + code + '</div>'; } });</script>""",
    # like Greenhouse's Country list: about 250 choices, the candidate's far down it
    "countries": """<title>Apply</title><form onsubmit="document.title='SENT'; return false">
<label for=first_name>First Name*</label><input id=first_name aria-label="First Name">
<label for=last_name>Last Name*</label><input id=last_name aria-label="Last Name">
<label for=email>Email*</label><input id=email type=email aria-label="Email">
<div role=group class=file-upload><div>Resume/CV*</div><label for=resume>Attach</label>
<input type=file id=resume accept=".pdf,.doc" style="width:1px;height:1px;position:absolute"></div>
<div class=field><label id=c-label for=c>Country*</label>
<div class=select__container><div class=select__control><div class=select__value></div>
<input id=c role=combobox aria-autocomplete=list aria-labelledby=c-label aria-required=true style="width:40px"></div>
<div class=menu></div></div></div>
<label for=r1>Region*</label><input id=r1 required><label for=r2>Region*</label><input id=r2 required>
<button>Submit application</button></form>
<script>const box = document.getElementById('c'), menu = document.querySelector('.menu');
const all = [...Array(240).keys()].map(n => 'Land ' + String(n).padStart(3, '0')).concat(['United Kingdom', 'Zambia']);
const draw = () => { menu.innerHTML = ''; all.filter(o => o.toLowerCase().includes(box.value.toLowerCase()))
  .forEach(o => { const d = document.createElement('div'); d.setAttribute('role', 'option'); d.textContent = o;
    d.onclick = () => { document.querySelector('.select__value').innerHTML = '<div class=select__single-value>' + o + '</div>';
      box.value = ''; menu.innerHTML = ''; open = false; };
    menu.appendChild(d); }); };
let open = false; box.addEventListener('mousedown', () => { open = true; draw(); });
box.addEventListener('input', () => { if (open) draw(); });</script>""",
    # like Workday: a sign-in, then the form drawn in the same page (no new page load)
    "login": """<title>Sign in</title><div id=all><form onsubmit="return false"><label>Email <input type=email name=e></label>
<label>Password <input type=password name=p></label></form></div><template id=f>""" + FORM + "</template>",
    # like Databricks: the address Visaly opens moves on to another as the page loads
    "jump": "<title>Job</title><script>location.replace('/frame/strategic-account-executive-12345678')</script>",
    # like Databricks: the employer's own page shows the job board's form in a frame
    "frame": "<title>Job</title><h1>Job</h1><iframe width=440 height=150 "
             "src='https://job-boards.greenhouse.io/embed/job_app?for=acme&token=NAME'></iframe>",
    "tab": "<title>Job</title><h1>Job</h1><a target=_blank href='http://localhost:PORT/other/NAME'>Apply now</a>",
    "signin": """<title>Sign in</title><form><label>Email <input type=email name=e></label>
<label>Password <input type=password name=p></label><button>Sign in</button></form>""",
    "photo": """<title>Job</title><p>Send your resume.</p><form onsubmit="document.title='SENT'; return false">
<label>First name <input name=first></label>
<label>Upload a file <input type=file name=photo accept=".jpg,.png,image/*"></label>
<label>Upload a file <input type=file name=paper accept=".pdf,.doc,.docx"></label><button>Send</button></form>""",
    # like myjobscotland: a box that reads the CV into the form's own fields, then the form
    "importer": """<title>Job</title><p>Send your resume.</p><form onsubmit="document.title='SENT'; return false">
<label>Import data from my resume <input type=file name=reader accept=".pdf,.doc,.docx"></label>
<label>First name <input name=first></label>
<label>Upload your CV <input type=file name=paper accept=".pdf,.doc,.docx"></label><button>Send</button></form>""",
    # like a UK council form: work history, education and courses, one block each, with an
    # "Add another" button that draws the next block
    "council": """<title>Job</title><form onsubmit="document.title='SENT'; return false">
<label>First name <input name=first></label><label>Email <input name=email></label>
<h3>Employment history</h3><div id=jobs><div class=entry>
<label>Job title <input name=jt></label><label>Employer <input name=emp></label>
<label>Start date <input name=js placeholder="dd/mm/yyyy"></label><label>End date <input name=je placeholder="dd/mm/yyyy"></label>
<label><input type=checkbox name=cur> Currently employed here</label>
<label>Main duties and responsibilities <textarea name=duty></textarea></label></div></div>
<button type=button id=addjob>Add another job</button>
<h3>Education</h3><div id=edu><div class=entry>
<label>Qualification <input name=q></label><label>Subject and Result <input name=sr></label>
<label>School <input name=sch></label><label>Year achieved <input name=yr placeholder="yyyy"></label></div></div>
<button type=button id=addedu>Add another qualification</button>
<h3>Courses</h3><div id=courses><div class=entry>
<label>Course Name <input name=cn></label><label>Result <input name=cr></label>
<label>Date <input name=cd placeholder="dd/mm/yyyy"></label></div></div>
<button type=button id=addcourse>Add another course</button>
<h3>Referees</h3><label>Organisation <input name=refo></label>
<button>Submit</button></form>
<script>
[['addjob','jobs'],['addedu','edu'],['addcourse','courses']].forEach(function (p) {
  document.getElementById(p[0]).onclick = function () {
    var box = document.getElementById(p[1]), copy = box.firstElementChild.cloneNode(true);
    copy.querySelectorAll('input, textarea').forEach(function (x) { x.value = ''; x.checked = false; x.removeAttribute('data-rc'); x.removeAttribute('data-visaly-repeat'); });
    setTimeout(function () { box.appendChild(copy); }, 200);
  };
});
</script>""",
    "empty": "<title>Closed</title><h1>This job is closed.</h1>",
    "blank": "<title>Careers</title><h1>Life at Acme</h1><p>We build things people use every day.</p>",
    # after Submit the employer's page says the application arrived: on the same page...
    "thanks": FORM.replace("document.title='SENT'; return false",
                           "document.body.innerHTML = '<h1>Thank you for applying to Acme.</h1>'; return false"),
    # ...or on the page the form leads to
    "leave": FORM.replace("""<form onsubmit="document.title='SENT'; return false">""", "<form action='/arrived/NAME'>"),
    "arrived": "<title>Done</title><h1>Your application has been submitted.</h1>",
    "alerts": FORM.replace("""<form onsubmit="document.title='SENT'; return false">""", "<form action='/thankyou/NAME'>"),
    "thankyou": """<title>Done</title><h1>Thank you for applying</h1>
<p>Want to hear about new jobs? <label>Email <input type=email name=alerts></label></p>""",
    # questions the saved answers do not cover: Visaly is asked for them
    "extra": FORM.replace("<button>Submit application</button>", """<label>Notice period <input name=notice required></label>
<label>How did you hear about us? <select name=heard required><option value="">Choose</option>
<option value=li>LinkedIn</option><option value=other>Other</option></select></label>
<button>Submit application</button>"""),
    # questions Visaly has no answer for, answered by choosing: a radio group and a list
    "choose": FORM.replace("""<form onsubmit="document.title='SENT'; return false">""",
                           "<form action='/arrived/NAME'>").replace(
        "<button>Submit application</button>", """<fieldset><legend>Preferred contact time</legend>
<label><input type=radio name=when value=m required> Morning</label>
<label><input type=radio name=when value=e> Evening</label></fieldset>
<label>What is your preferred geographic location? <select name=where><option value="">Choose</option>
<option value=t>Toronto</option><option value=v>Vancouver</option></select></label>
<button>Submit application</button>"""),
    # like Workday: the CV upload is drawn again (empty) just after it is attached, and the
    # experience the site read from the CV is in the wrong places
    "workday": """<title>Apply</title><form onsubmit="document.title='SENT'; return false">
<div id=zone><label>Upload your resume <input type=file name=resume></label></div>
<script>let wiped = false; document.querySelector('[name=resume]').addEventListener('change', () => {
  if (wiped) return; wiped = true;
  setTimeout(() => { document.getElementById('zone').innerHTML =
    '<label>Upload your resume <input type=file name=resume></label>'; }, 300); });</script>
""" + "".join(f"""<fieldset><legend>Work Experience {i + 1}</legend>
<label>Job Title <input name=title{i} value="{t}"></label><label>Company <input name=company{i} value="{c}"></label>
<label>Location <input name=place{i} value="{l}"></label><label>Role Description <textarea name=desc{i}>parsed</textarea></label></fieldset>"""
    for i, (t, c, l) in enumerate([("Client Solutions & Delivery Manager", "Northwind Tech Inc", "Lahore"),
                                   ("Business Development Executive", "Northwind Tech Inc", "Lahore"),
                                   ("Co-Founder & Chief Executive Officer", "Northwind Tech Inc.", "Leeds")])) + "".join(
        f"""<fieldset><legend>Education {i + 1}</legend><label>School or University <input name=school{i} value="{s}"></label>
<label>Degree <select name=degree{i}><option value="">Select</option><option value=b>Bachelor's Degree</option>
<option value=m selected>Master's Degree</option><option value=c>Certificate</option></select></label>
<label>Field of Study <input name=field{i} value="Marketing"></label></fieldset>"""
        for i, s in enumerate(["University of Education", "Amal Academy"])) + "<button>Submit</button></form>",
    # an optional letter box with a length limit
    "letter": FORM.replace("<button>Submit application</button>", """<label>Cover letter (Optional)
<textarea name=letter maxlength=120></textarea></label>
<button>Submit application</button>"""),
    # a follow-up question that appears once sponsorship is answered
    "follow": FORM.replace("<button>Submit application</button>", """<div id=more></div>
<button>Submit application</button><script>
document.querySelectorAll('[name=visa]').forEach(r => r.addEventListener('change', () => setTimeout(() => {
  if (!document.querySelector('[name=which]')) document.getElementById('more').innerHTML =
    '<label>Which visa do you need? <input name=which required></label>'; }, 600)));</script>"""),
    # a page that redraws and wipes the first answer written into it, once
    "wipe": FORM + """<script>let wiped = false; document.querySelector('[name=first]').addEventListener('input', e => {
  if (!wiped) { wiped = true; const el = e.target; setTimeout(() => { el.value = ''; }, 150); } });</script>""",
    # a cookie banner: only ever declined
    "cookie": FORM + """<div id=cookie-banner style="position:fixed;bottom:0;left:0;right:0;background:#eee">We use cookies.
<button onclick="document.title='ACCEPTED'">Accept all</button>
<button onclick="this.parentNode.remove(); document.body.dataset.declined='yes'">Reject all</button></div>""",
    # a banner with nothing but "OK": accepted, since it blocks the page until answered
    "okonly": FORM + """<div class=consent-bar style="position:fixed;bottom:0;left:0;right:0;background:#eee">
This website uses cookies to give you the best experience.
<button onclick="this.parentNode.remove(); document.body.dataset.accepted='yes'">OK</button></div>""",
    # EURES' own wording for declining: "Accept only essential cookies"
    "essential": FORM + """<div id=cookie-consent style="position:fixed;bottom:0;left:0;right:0;background:#eee">
This site uses cookies. <button onclick="document.title='ACCEPTED'">Accept all cookies</button>
<button onclick="this.parentNode.remove(); document.body.dataset.declined='yes'">Accept only essential cookies</button></div>""",
    # a banner whose decline is behind its own "Manage preferences"
    "cookieprefs": FORM + """<div id=cookie-banner style="position:fixed;bottom:0;left:0;right:0;background:#eee">
We use cookies to improve your experience. <button onclick="document.title='ACCEPTED'">Accept all cookies</button>
<button onclick="document.getElementById('prefs').hidden = false">Manage preferences</button>
<div id=prefs hidden><label><input type=checkbox checked disabled> Strictly necessary</label>
<button onclick="document.getElementById('cookie-banner').remove(); document.body.dataset.declined='yes'">Reject non-essential cookies</button>
</div></div>""",
    # the posting's own button named only for a screen reader, and another job's "Apply now"
    # in a list of similar jobs beside it
    "semantic": """<title>Data Analyst</title><main><h1>Data Analyst</h1><p>Northwind Ltd</p>
<button aria-label="Apply for the Data Analyst role" style="width:120px;height:36px"
  onclick="document.getElementById('f').hidden = false; this.remove()"><svg width=16 height=16></svg></button></main>
<aside><h2>Similar jobs</h2><div><h3>Marketing Lead</h3>
<button onclick="document.body.dataset.other = 'pressed'; document.title = 'OTHER JOB'">Apply now</button></div></aside>
<div id=f hidden>""" + FORM + "</div>",
    # choices written otherwise than the saved answers: found without the AI
    "fuzzy": FORM.replace("> Yes</label>", "> Yes, I will require sponsorship</label>").replace(
        "> No</label>", "> No, I will not</label>").replace("<button>Submit application</button>",
        """<label>Country of residence <select name=country><option value="">Select...</option>
<option value=fr>France</option><option value=uk>UK</option><option value=ua>Ukraine</option></select></label>
<button>Submit application</button>"""),
    # Apply opens a chooser: read the CV for you, or fill the form yourself
    "chooser": """<title>Job</title><h1>Job</h1><div id=slot><button onclick="document.getElementById('pick').hidden=false">Apply now</button></div>
<div id=pick role=dialog aria-modal=true hidden><h2>Start your application</h2>
<button onclick="document.title='AUTOFILL'">Autofill with Resume</button>
<button onclick="document.title='LAST'">Use My Last Application</button>
<button onclick="document.getElementById('pick').remove(); document.getElementById('slot').innerHTML = document.getElementById('f').innerHTML">Apply Manually</button></div>
<template id=f>""" + FORM + "</template>",
    # a form built of web components: its boxes live in shadow roots (SmartRecruiters)
    "shadow": """<title>Job</title><h1>Apply</h1><div id=app></div><script>
customElements.define('sr-input', class extends HTMLElement { connectedCallback() {
  const root = this.attachShadow({mode: 'open'});
  root.innerHTML = '<label for=i>' + this.getAttribute('label') + '</label><input id=i type=' +
    (this.getAttribute('type') || 'text') + ' name=' + this.getAttribute('name') + '>'; } });
document.getElementById('app').innerHTML = '<sr-input label="First name" name=first></sr-input>' +
  '<sr-input label="Email" type=email name=email></sr-input><sr-input label="Phone" type=tel name=phone></sr-input>' +
  '<label>Resume <input type=file name=cv accept=".pdf"></label><button>Submit application</button>';
</script>""",
    # a location box that only counts a picked suggestion (Lever's "Current location")
    "suggest": FORM.replace("<button>Submit application</button>", """<label>Current location *
<input name=location class=location-input required oninput="
  const r = this.parentNode.querySelector('.dropdown-results'); r.innerHTML = '';
  if (this.value.length > 2) setTimeout(() => ['Manchester, England, United Kingdom', 'Manchester, NH, United States']
    .forEach(t => { const d = document.createElement('div'); d.textContent = t;
      d.onclick = () => { this.value = t; this.parentNode.querySelector('[name=selectedLocation]').value = t; r.innerHTML = ''; };
      r.appendChild(d); }), 300)">
<input type=hidden name=selectedLocation><div class=dropdown-container><div class=dropdown-results></div></div></label>
<button>Submit application</button>"""),
    # a step that asks for an email to make an account before the form (JOIN)
    "gate": """<title>Job</title><h2>Northwind Ltd</h2><h1>Customer Success Manager</h1>
<form onsubmit="document.title='SENT'; return false"><label>E-Mail <input type=email name=email></label>
<button>Continue</button></form>""",
    # a job search page: a keyword box and a place box, and no application form
    "search": """<title>Jobs</title><h1>Find your next job</h1><form onsubmit="document.title='SEARCHED'; return false">
<label>Search jobs <input name=q></label><label>Location <input name=where></label><button>Search</button></form>""",
    # a job page whose button has a name no list knows: the AI picks it from the page's own
    "aiopen": """<title>Job</title><h1>Data Analyst</h1><p>Northwind Ltd</p>
<button>Join our talent pool</button>
<button onclick="document.getElementById('f').hidden = false; this.remove()">Start your journey</button>
<div id=f hidden>""" + FORM + "</div>",
    # a place box whose suggestions are in the local language: no rule matches "Munich"
    "aisuggest": FORM.replace("<button>Submit application</button>", """<label>Current location *
<input name=location class=location-input required oninput="
  const r = this.parentNode.querySelector('.dropdown-results'); r.innerHTML = '';
  if (this.value.length > 2) setTimeout(() => ['M\u00fcnchen, Bayern, Deutschland', 'M\u00fcnchenbernsdorf, Th\u00fcringen']
    .forEach(t => { const d = document.createElement('div'); d.textContent = t;
      d.onclick = () => { this.value = t; this.parentNode.querySelector('[name=selectedLocation]').value = t; r.innerHTML = ''; };
      r.appendChild(d); }), 300)">
<input type=hidden name=selectedLocation><div class=dropdown-container><div class=dropdown-results></div></div></label>
<button>Submit application</button>"""),
    # a robot check in front of the posting: never got past, left for the candidate
    "robot": """<title>Verification Required</title><h1>Verification Required</h1>
<p>Slide right to secure your access</p><div class=slider></div><p>We detected unusual activity from your device.</p>""",
    # an opening button with a mark after its name
    "bang": """<title>Job</title><h1>Data Analyst</h1>
<button onclick="document.getElementById('f').hidden = false; this.remove()">Jetzt bewerben!</button>
<div id=f hidden>""" + FORM + "</div>",
    # a form in German, its CV box named only "Lebenslauf"
    "german": """<title>Stelle</title><h1>Bewerbung</h1><form onsubmit="document.title='SENT'; return false">
<label>Vorname * <input name=first required></label><label>Nachname * <input name=last required></label>
<label>E-Mail-Adresse * <input type=email name=email required></label>
<label>Telefonnummer <input type=tel name=phone></label>
<label>Lebenslauf <input type=file name=cv accept=".pdf"></label>
<button>Bewerbung absenden</button></form>""",
    # a data-consent step before the form (Jobvite): the candidate's to give
    "consent": """<title>Careers</title><h1>Data Consent</h1>
<p>We need your consent to the processing of your personal data before you apply.</p>
<label>Select your location of residence and language <select name=where><option>Other</option>
<option>England</option><option>Canada</option></select></label>
<label><input type=checkbox name=agree> I agree</label><button>Next</button>""",
    # boxes in a closed shadow root: they cannot be read, and are never called filled
    "closed": """<title>Job</title><h1>Apply</h1><div id=host></div><script>
const root = document.getElementById('host').attachShadow({mode: 'closed'});
root.innerHTML = '<label>First name <input name=first required></label><label>Email <input type=email name=email required></label>' +
  '<label>Phone <input type=tel name=phone required></label>';
</script>""",
    # a list drawn as a button that opens a menu (Teamtailor), its real box hidden
    "menu": """<title>Job</title><h1>Apply</h1><form onsubmit="document.title='SENT'; return false">
<label>Full name <input name=name></label><label><style>.remix-css-x1{color:red}</style>Email <input type=email name=email></label>
<label>Phone <input type=tel name=phone></label>
<div><span id=vl>Do you need a visa?</span>
<input class=sr-only required tabindex=-1 aria-hidden=true name=visa style="position:absolute;width:1px;height:1px;opacity:0">
<button type=button aria-haspopup=menu aria-required=true aria-labelledby="vl vs" aria-controls=vm id=vb
  onclick="document.getElementById('vm').hidden = !document.getElementById('vm').hidden"><span id=vs>Select an option</span>
  <svg aria-hidden=true><title>SVGs not supported by this browser.</title></svg></button>
<div id=vm role=menu hidden>
<button type=button role=menuitemradio aria-checked=false onclick="pick(this)">Yes, now or later</button>
<button type=button role=menuitemradio aria-checked=false onclick="pick(this)">No</button></div></div>
<button>Send</button></form><script>
function pick(o) { document.getElementById('vs').textContent = o.textContent; o.setAttribute('aria-checked', 'true');
  document.querySelector('[name=visa]').value = o.textContent; document.getElementById('vm').hidden = true; }
</script>""",
    # lists that open on a prompt with a value of its own (JazzHR: "-- No answer --")
    "noanswer": """<title>Job</title><h1>Apply</h1><form onsubmit="document.title='SENT'; return false">
<label>Full name <input name=name></label><label>Email <input type=email name=email></label>
<label>Phone <input type=tel name=phone></label>
<div><h4>Your location</h4><p>The recruiter asks for the country you live in.</p>
<select name=location><option disabled selected value="">Select country</option>
<option>United Kingdom</option><option>Scotland</option></select></div>
<label>Are you a former employee?* <select name=former><option value=resumator_no_selection>-- No answer --</option>
<option value=1>Yes</option><option value=0>No</option></select></label>
<button>Send</button></form>""",
    # a box that refuses some characters, said in its own message once left (SmartRecruiters)
    "banned": """<title>Job</title><h1>Apply</h1><form onsubmit="document.title='SENT'; return false">
<label>Full name <input name=name></label><label>Email <input type=email name=email></label>
<label>Phone <input type=tel name=phone></label>
<div class=field><label for=m>Message to the hiring team</label><textarea id=m name=message
  onblur="document.getElementById('me').textContent = this.value.indexOf(';') >= 0 ?
  'This field cannot contain following characters: ;' : ''"></textarea><p id=me></p></div>
<button>Send</button></form>""",
    # a box that shows an error once its answer is too long (SmartRecruiters: 4000 characters)
    "toolong": """<title>Job</title><h1>Apply</h1><form onsubmit="document.title='SENT'; return false">
<label>Full name <input name=name></label><label>Email <input type=email name=email></label>
<label>Phone <input type=tel name=phone></label>
<div class=field><label for=m>Why do you want this job?</label><textarea id=m name=why
  onblur="document.getElementById('me').textContent = this.value.length > 60 ?
  'The value cannot be longer than 60 characters.' : ''"></textarea>
  <p id=me class=error-text></p></div>
<button>Send</button></form>""",
    # like TribePad's careers hub: a text editor drawn in a frame of the same site, its
    # question beside the frame and its own textarea hidden
    "framed": """<title>Job</title><h1>Apply</h1><form onsubmit="document.title='SENT'; return false">
<label>Full name <input name=name></label><label>Email <input type=email name=email></label>
<label>Phone <input type=tel name=phone></label>
<div class=row><label for=sum>Personal Summary:</label>
  <textarea id=sum name=sum style="display:none"></textarea>
  <iframe id=ed style="width:500px;height:120px" srcdoc="<body contenteditable=true></body>"></iframe></div>
<button>Send</button></form>""",
    # a required question nothing answers until the candidate asks the AI for its best answer
    "rest": """<title>Job</title><h1>Apply</h1><form onsubmit="document.title='SENT'; return false">
<label>Full name <input name=name></label><label>Email <input type=email name=email></label>
<label>Phone <input type=tel name=phone></label>
<label>Why do you want this job? <textarea name=why required></textarea></label>
<button>Send</button></form>""",
    # a later page of the form that loads afresh in a tab of its own (TribePad's "Upload CV")
    "cvpage": """<title>CV upload</title><h1>Upload CV</h1><form onsubmit="document.title='SENT'; return false">
<p>You have no CV uploaded</p><label for=cvf>Choose CV</label>
<input type=file id=cvf name=cv accept=".pdf,.doc,.docx">
<button>Save and continue</button></form>""",
    # a job board's firewall turning the browser away (CV-Library)
    "secblock": """<title>Blocked</title><h1>Blocked</h1><p>You triggered a security action</p>
<p>If you believe this to be in error, please contact support@example.com</p><p>a6ae2c0c 192.0.2.1 GB</p>""",
    # a job that has closed: its page says so and shows no form
    # a closed posting that sends you on to the employer's list of openings (Greenhouse)
    "gonejob": "<title>Job</title><script>location.replace('/gonelist/board?error=true')</script>",
    "gonelist": """<title>Jobs at Acme</title><h1>Current openings at Acme</h1><p>Create a Job Alert</p>
<input placeholder="Search"><p>207 jobs</p><a href="/x/1">Account Manager</a><a href="/x/2">Sales Lead</a>""",
    # a public-sector board: the advert stays up after its closing date, with a line saying so
    "pastdate": """<title>Project Officer</title><h1>12345 - Project Officer</h1>
<p>The closing date for this job has now passed.</p><p>Job reference: 12345</p><p>Job closing date: 15/12/2026</p>
<h2>Job Advert</h2><p>We are seeking an experienced officer to support change across the region.</p>
<a href="/doc/1">Job Description (PDF)</a><a href="/doc/2">Person Specification (PDF)</a><a href="/">Go to main site</a>""",
    "closedjob": """<title>Project Manager</title><h1>Project Manager</h1>
<p>Sorry, this job has expired and is no longer accepting applications.</p><a href="/jobs">See other jobs</a>""",
    "toolong2": """<title>Job</title><h1>Apply</h1><form onsubmit="document.title='SENT'; return false">
<label>Full name <input name=name></label><label>Email <input type=email name=email></label>
<label>Phone <input type=tel name=phone></label>
<div class=field><label for=m>Why do you want this job?</label><textarea id=m name=why
  onblur="document.getElementById('me').textContent = this.value.length > 120 ?
  'The value cannot be longer than 120 characters.' : ''"></textarea>
  <p id=me class=error-text></p></div>
<button>Send</button></form>""",
    # like SmartRecruiters: a photo box first, an upload that reads the CV to fill the form,
    # and the Resume upload as a web component that takes the file, empties its box, lists
    # the file in its own shadow root and draws its box anew
    "dropzone": """<title>Job</title><h1>Apply</h1><form onsubmit="document.title='SENT'; return false">
<input type=file id=photo accept=".jpg,.png" style="position:absolute;left:-999px">
<x-drop data-test=apply-with-resume-container></x-drop>
<label>First name <input name=first></label><label>Email <input type=email name=email></label>
<h3>Resume</h3><x-drop data-test=resume-upload></x-drop>
<button>Send</button></form><script>
customElements.define('x-drop', class extends HTMLElement {
  connectedCallback() {
    const root = this.attachShadow({mode: 'open'}), host = this;
    const draw = () => {
      root.innerHTML = '<label for=f>Choose a file or drop it here</label><input type=file id=f accept=".pdf,.doc">' +
        '<ul>' + (host.got || []).map(n => '<li>' + n + '</li>').join('') + '</ul>';
      root.querySelector('input').addEventListener('change', e => {
        host.got = [...e.target.files].map(f => f.name);
        setTimeout(draw, 50);  // the box is drawn anew, empty
      });
    };
    draw();
  }
});
</script>""",
    # like SmartRecruiters' screening step: searchable lists as web components, the list
    # drawn by another component, each choice's words put in from outside its own component
    "spllist": """<title>Job</title><h1>Preliminary questions</h1><form onsubmit="document.title='SENT'; return false">
<label>Full name <input name=name></label><label>Email <input type=email name=email></label>
<x-pick label="What is your ethnic background? *" menu=m1 data-choices="Asian - Pakistani|White - British|Prefer not to say"></x-pick>
<x-pick label="Eligibility to work in the United Kingdom *" menu=m2 data-choices="I have the right to work|I require sponsorship"></x-pick>
<x-menu></x-menu>
<button>Send</button></form><script>
customElements.define('x-opt', class extends HTMLElement {
  connectedCallback() { if (this.shadowRoot) return;
    this.attachShadow({mode: 'open'}).innerHTML = '<div role=option><slot></slot></div>';
    this.onclick = () => this.pick(this.textContent.trim()); }
});
customElements.define('x-menu', class extends HTMLElement {
  connectedCallback() { this.attachShadow({mode: 'open'}); }
});
customElements.define('x-pick', class extends HTMLElement {
  connectedCallback() {
    const root = this.attachShadow({mode: 'open'}), host = this, id = this.getAttribute('menu');
    root.innerHTML = '<label for=i>' + this.getAttribute('label') + '</label>' +
      '<input id=i role=combobox aria-autocomplete=list aria-required=true aria-controls="' + id + '">';
    const input = root.querySelector('input');
    const show = () => {
      const menu = document.querySelector('x-menu').shadowRoot;
      menu.innerHTML = '<div role=listbox id="' + id + '"></div>';
      const box = menu.firstChild, typed = input.value.toLowerCase();
      host.dataset.choices.split('|').filter(c => c.toLowerCase().includes(typed)).forEach(c => {
        const o = document.createElement('x-opt'); o.textContent = c;
        o.pick = v => { input.value = v; host.dataset.value = v; menu.innerHTML = ''; };
        box.appendChild(o);
      });
    };
    input.addEventListener('focus', show); input.addEventListener('click', show); input.addEventListener('input', show);
  }
});
</script>""",
    # a form with a question only the candidate (or the AI, when asked) can answer
    "yours": """<title>Job</title><h1>Apply</h1><form onsubmit="document.title='SENT'; return false">
<label>First name <input name=first></label><label>Email <input type=email name=email></label>
<label>Phone <input type=tel name=phone></label>
<label>Notice period * <input name=notice required></label>
<button>Send</button></form>""",
    # a form that only waits for Submit: never pressed, whatever the button is called
    "trap": """<title>Job</title><form onsubmit="document.title='SENT'; return false">
<label><input type=checkbox name=ok> I agree</label><button>Submit application</button></form>""",
    # steps the candidate moves through: Visaly fills each step as it appears, never presses Next
    "steps": """<title>Job</title><div id=step><label>First name <input name=first required></label>
<label>Email <input type=email name=email></label>
<button type=button onclick="document.getElementById('step').innerHTML =
  '<label>Notice period <input name=notice required></label><button>Submit application</button>'">Next</button></div>""",
    # like SmartRecruiters' questions step: the next step's boxes are drawn again several
    # times just after it appears (each time new boxes, without Visaly's marks)
    "redraw": """<title>Job</title><div id=step><label>First name <input name=first required></label>
<label>Email <input type=email name=email></label>
<button type=button id=next>Next</button></div><script>
const second = '<label>Notice period <input name=notice required></label>' +
  '<label>What is your current base salary? <input name=salary required></label><button>Submit application</button>';
document.getElementById('next').onclick = () => {
  const step = document.getElementById('step');
  step.innerHTML = second;
  [700, 1700, 2900, 4000].forEach(t => setTimeout(() => {
    const kept = [...step.querySelectorAll('input')].map(i => i.value);
    step.innerHTML = second;
    step.querySelectorAll('input').forEach((i, n) => { i.value = kept[n] || ''; });
  }, t));
};</script>""",
    # like SmartRecruiters' questions: each question's words in the page, its box inside an
    # spl-input's own shadow root (no label, no name); one component carries its question as
    # an attribute and draws it itself
    "splq": """<title>Questions</title><h1>Preliminary questions</h1><form onsubmit="document.title='SENT'; return false">
<label>Full name <input name=name></label><label>Email <input type=email name=email></label>
<div class=q><div class=q-title><span>What is your current base salary?</span><span>*</span></div>
<div class=q-body><spl-input data-name=salary></spl-input><span>GBP</span></div></div>
<div class=q><div class=q-title><span>What is your current notice period?</span><span>*</span></div>
<div class=q-body><spl-input data-name=notice combo></spl-input></div></div>
<div class=q><spl-field label="Which team would you like to join?"><spl-input data-name=team></spl-input></spl-field></div>
<button>Submit application</button></form><script>
customElements.define('spl-input', class extends HTMLElement {
  connectedCallback() {
    const root = this.attachShadow({mode: 'open'});
    root.innerHTML = '<div class=wrap><div class=inner><input type=text aria-required=true' +
      (this.hasAttribute('combo') ? ' role=combobox' : '') + '></div></div>';
    root.querySelector('input').addEventListener('input', e => { this.dataset.value = e.target.value; });
  }
});
customElements.define('spl-field', class extends HTMLElement {
  connectedCallback() {
    const root = this.attachShadow({mode: 'open'});
    root.innerHTML = '<p>' + this.getAttribute('label') + ' *</p><slot></slot>';
  }
});</script>""",
    # the question's words drawn inside a component of their own (its shadow root), beside
    # the component that holds the box: only what is shown on the page ties them together
    "splq2": """<title>Questions</title><h1>Preliminary questions</h1><form onsubmit="document.title='SENT'; return false">
<label>Full name <input name=name></label><label>Email <input type=email name=email></label>
<div class=q><spl-text say="What is your current base salary? *"></spl-text>
<div class=row><spl-box></spl-box><span>GBP</span></div></div>
<div class=q><spl-text say="Which team would you like to join? *"></spl-text><spl-box></spl-box></div>
<button>Submit application</button></form><script>
customElements.define('spl-text', class extends HTMLElement {
  connectedCallback() { this.attachShadow({mode: 'open'}).innerHTML = '<p>' + this.getAttribute('say') + '</p>'; }
});
customElements.define('spl-box', class extends HTMLElement {
  connectedCallback() {
    const root = this.attachShadow({mode: 'open'});
    root.innerHTML = '<div><label for=i>*</label><input id=i type=text role=combobox aria-required=true></div>';
    root.querySelector('input').addEventListener('input', e => { this.dataset.value = e.target.value; });
  }
});</script>""",
    # a list that opens when clicked, drawn by the page itself
    "pick": FORM.replace("<button>Submit application</button>", """<span id=cl>Country</span>
<button type=button id=cb aria-haspopup=listbox aria-labelledby=cl onclick="lb.hidden=false">Choose</button>
<ul role=listbox id=lb hidden><li role=option onclick="cb.textContent=this.textContent; lb.hidden=true">Canada</li>
<li role=option onclick="cb.textContent=this.textContent; lb.hidden=true">Pakistan</li></ul>
<button>Submit application</button>"""),
    # like Workable: uploads labelled only "Choose file" (the question sits in a tag of its
    # own), and radio buttons and a tick box drawn over hidden ones, a radio taking a moment
    "workable": """<title>Apply</title><form onsubmit="document.title='SENT'; return false">
<label>First name <input name=first></label>
<div class=styles__field><span id=r_label>Resume</span><div class=drop>
<label for=up1 id=up1_desc>Choose file</label>
<input type=file id=up1 aria-labelledby="r_label up1_desc" style="opacity:0;position:absolute;width:1px;height:1px"></div></div>
<div class=styles__field><span id=f_label>File</span><div class=drop><label for=up2>Choose file</label>
<input type=file id=up2 aria-labelledby=f_label accept=".pdf,.png,.jpg" style="opacity:0;position:absolute;width:1px;height:1px"></div></div>
<div class=styles__field><span id=q_label>Do you speak Dutch fluently?</span>
<fieldset role=radiogroup aria-labelledby=q_label>
<div role=radio><label><input type=radio name=QA_1 value=true style="opacity:0;position:absolute"><span>YES</span></label></div>
<div role=radio><label><input type=radio name=QA_1 value=false style="opacity:0;position:absolute"><span>NO</span></label></div></fieldset></div>
<label><div role=checkbox><input type=checkbox name=privacy_policy required style="opacity:0;position:absolute"></div>
<span>I have read and accept the Privacy Notice.</span></label>
<button>Submit application</button></form><script>
document.querySelectorAll('[name=QA_1]').forEach(r => r.addEventListener('click', e => {
  const t = e.target; e.preventDefault(); setTimeout(() => { t.checked = true; }, 250); }));</script>""",
    # like Greenhouse's education block: lists you type into, one that searches the employer's
    # server (the old choices stay up a moment), closes when pressed while open and offers
    # "Other" for a school it does not know; and years, also asked for a job, kept apart
    "school": """<title>Apply</title><form onsubmit="document.title='SENT'; return false">
<label>First name <input name=first></label><div class=education--container>
""" + "".join(f"""<div class=field><label id={i}-label for={i}>{label}</label>
<div class=select__container><div class=select__control><div class=val></div>
<input id={i} role=combobox aria-controls={i}-menu aria-expanded=false aria-labelledby={i}-label style="width:60px"></div>
<div class=menu id={i}-menu></div></div></div>""" for i, label in (
        ("school", "School"), ("degree", "Degree"), ("discipline", "Discipline"))) + """
<label>Start date year <input type=number name=start></label>
<label>End date year <input type=number name=end></label></div>
<div class=employment--container><label>Start date year <input type=number name=job_start></label></div>
<button>Submit application</button></form><script>
const combo = (id, all, slow) => {
  const box = document.getElementById(id), menu = document.getElementById(id + '-menu');
  let open = false, timer;
  const show = () => { menu.innerHTML = '';
    all.filter(o => o.toLowerCase().includes(box.value.toLowerCase())).forEach(o => {
      const d = document.createElement('div'); d.setAttribute('role', 'option'); d.textContent = o;
      d.onclick = () => { box.closest('.select__control').querySelector('.val').innerHTML =
        '<div class=select__single-value>' + o + '</div>'; box.value = ''; menu.innerHTML = '';
        open = false; box.setAttribute('aria-expanded', 'false'); };
      menu.appendChild(d); }); };
  const draw = () => { clearTimeout(timer); timer = setTimeout(show, slow && box.value ? 600 : 0); };
  box.addEventListener('mousedown', () => { open = !open; box.setAttribute('aria-expanded', String(open));
    if (open) { draw(); } else { menu.innerHTML = ''; } });
  box.addEventListener('input', () => { if (open) draw(); }); };
combo('school', ['Aalto University', 'University of Lahore', 'Other'], true);
combo('degree', ["Associate's Degree", "Bachelor's Degree", "Master's Degree", 'Other'], false);
combo('discipline', ['Business', 'Marketing', 'Other'], false);</script>""",
    # a required "pill" picker drawn from divs: the reader cannot read it; a press on a pill
    # sets the hidden box and the read-only box beside the label
    "pills": """<title>Job</title><h1>Apply</h1><form onsubmit="document.title='SENT'; return false">
<label>First name <input name=first required></label>
<label>Email <input type=email name=email></label>
<fieldset><legend>Do you require visa sponsorship?</legend>
<label><input type=radio name=visa value=yes> Yes</label>
<label><input type=radio name=visa value=no> No</label></fieldset>
<div class=field><label for=team>Preferred team *</label>
<input id=team required readonly placeholder="Pick a team">
<div role=none class=pills-x1><span class=pill-a9>Engineering</span><span class=pill-b2>Design</span>
<span class=pill-c3>Sales</span></div><input type=hidden name=team_value></div>
<label>Resume <input type=file name=cv accept=".pdf,.doc"></label>
<button>Submit application</button></form><script>
document.querySelectorAll('.pills-x1 span').forEach(p => p.addEventListener('click', () => {
  document.querySelector('[name=team_value]').value = p.textContent;
  document.getElementById('team').value = p.textContent; }));</script>""",
    # nothing Visaly knows how to press: a person opens the form a few seconds later
    # a honeypot left off the screen, one faded out, one that says to leave it empty, and one
    # hidden in a box of its own: none is filled or listed. A native box hidden behind the
    # page's own list button is no honeypot: it is the list's.
    "honeypot": FORM.replace("<button>Submit application</button>", """
<div style="position:absolute;left:-9999px;top:0"><label>Website <input name=website required></label></div>
<label style="opacity:0;position:absolute">Company URL <input name=hp_url tabindex=-1></label>
<label>Leave this field empty <input name=trap_words></label>
<div aria-hidden=true style="height:0;overflow:hidden"><input name=comment_body required></div>
<button>Submit application</button>"""),
    # the candidate's own details first, then a referee's under a heading of their own
    "referee": """<title>Job</title><h1>Apply</h1><form onsubmit="document.title='SENT'; return false">
<h2>Your details</h2>
<label>First name <input name=first required></label><label>Email <input type=email name=email required></label>
<h2>Referee</h2>
<label>Email <input type=email name=ref_email></label><label>Phone <input type=tel name=ref_phone></label>
<button>Submit application</button></form>""",
    # a page that wipes the first name half a second after it is written, once
    "wipelate": FORM + """<script>let gone = false; document.querySelector('[name=first]').addEventListener('input', e => {
  if (!gone) { gone = true; const el = e.target; setTimeout(() => { el.value = ''; }, 500); } });</script>""",
    # a page that keeps putting its own value in the first name, whatever is written there
    "fight": FORM + """<script>let on = false; document.querySelector('[name=first]').addEventListener('input', e => {
  if (!on) { on = true; const el = e.target; setInterval(() => { el.value = 'Somebody Else'; }, 150); } });</script>""",
    # a page that shows its own error under a box Visaly filled
    "invalid": FORM.replace("<label>Email <input type=email name=email></label>",
                            """<div class=field><label>Email <input type=email name=email></label>
<p class=error-text id=email_error></p></div>""") + """<script>
document.querySelector('[name=email]').addEventListener('change', () => {
  document.getElementById('email_error').textContent = 'Please use your work email address.'; });</script>""",
    "person": "<title>Job</title><h1>Job</h1><div id=slot></div><template id=f>" + FORM + """</template><script>
setTimeout(() => document.getElementById('slot').appendChild(
  document.getElementById('f').content.cloneNode(true)), 5000);</script>""",
}


class Site(BaseHTTPRequestHandler):
    """Fake employer pages, and the dashboard's addresses for the helper."""

    def log_message(self, *args):
        pass

    def reply(self, body, kind="text/html; charset=utf-8", code=200):
        raw = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def answer(self, found):
        if found is None or found is False:
            return self.reply("{}", "application/json", 404)
        return self.reply(json.dumps(found if isinstance(found, dict) else {"ok": True}), "application/json")

    def do_GET(self):
        path, _, query = self.path.partition("?")
        given = self.headers.get("X-Visaly")
        if path == "/api/filler/pending":
            asked = dict(parse_qsl(query))
            return self.answer(handoff.pending(asked.get("home", "window"), given, asked.get("build")))
        if path.startswith("/api/filler/pending/"):
            return self.answer(handoff.answers(path.rsplit("/", 1)[1], given))
        if path == "/api/filler/panel":
            # only in the panel's own test, where the desk is a stand-in: the real one would
            # load the dashboard, which sets the helper's port back to Visaly's own
            return self.answer(handoff.panel(given) if self.server.desk else None)
        parts = path.strip("/").split("/")
        if parts[0] == "go" and len(parts) == 2:  # the site adds the job's name to the address
            self.send_response(302)
            self.send_header("Location", path + "/the-job")
            self.end_headers()
            return None
        page = FORM if parts[0] == "go" else PAGES.get(parts[0])
        if page is None:
            return self.reply("not found", code=404)
        return self.reply(page.replace("NAME", parts[-1]).replace("PORT", str(self.server.server_port)))

    def do_POST(self):
        path, _, query = self.path.partition("?")
        given = self.headers.get("X-Visaly")
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if path == "/api/filler/done":
            sent = json.loads(body or b"{}")
            return self.answer(handoff.done(str(sent.get("app")), sent.get("result"), given))
        if path.startswith("/api/filler/answer/"):
            told = json.loads(body or b"{}")
            return self.answer(handoff.more(path.rsplit("/", 1)[1], told.get("fields"), given,
                                            best=told.get("best") is True))
        if path.startswith("/api/filler/priority/"):
            told = json.loads(body or b"{}")
            return self.answer(handoff.priority(path.rsplit("/", 1)[1], given, done=told.get("done") is True))
        if path.startswith("/api/filler/suggest/"):
            return self.answer(handoff.suggest(path.rsplit("/", 1)[1], json.loads(body or b"{}"), given))
        if path.startswith("/api/filler/guide/"):
            return self.answer(handoff.guide(path.rsplit("/", 1)[1], json.loads(body or b"{}"), given))
        if path.startswith("/api/filler/choose/"):
            told = json.loads(body or b"{}")
            return self.answer(handoff.choose(path.rsplit("/", 1)[1], told.get("fields"), given))
        if path.startswith("/api/filler/operate/"):
            return self.answer(handoff.operate(path.rsplit("/", 1)[1], json.loads(body or b"{}"), given))
        if path.startswith("/api/filler/operated/"):
            return self.answer(handoff.operated(path.rsplit("/", 1)[1], json.loads(body or b"{}"), given))
        if path == "/api/filler/seen":
            told = json.loads(body or b"{}")
            return self.answer(handoff.seen(told.get("app"), told.get("url"), told.get("fields"), given))
        if path == "/api/filler/typed":
            told = json.loads(body or b"{}")
            return self.answer(handoff.typed(told.get("app"), told.get("typed"), given))
        if path == "/api/filler/sent":
            told = json.loads(body or b"{}")
            return self.answer(handoff.sent(told.get("app"), told.get("receipt"), told.get("url"), given,
                                            told.get("typed")))
        if path.startswith("/api/filler/open/"):  # the panel's Open button
            if not handoff.known(given):
                return self.answer(None)
            self.server.opened.append(path.rsplit("/", 1)[1])
            return self.answer({"task": 1})
        if path == "/api/filler/hello":
            asked = dict(parse_qsl(query))
            return self.answer(handoff.hello(asked.get("home", "window"), given, asked.get("build")))
        return self.reply("not found", code=404)


STATE = """() => ({first: (document.querySelector('[name=first]') || {}).value,
  email: (document.querySelector('[name=email]') || {}).value,
  visa: (document.querySelector('[name=visa]:checked') || {}).value || null,
  files: [...document.querySelectorAll('input[type=file]')].map(f => [f.name, f.files.length]),
  note: (document.getElementById('visaly-note') || {}).innerText || '', title: document.title})"""


@unittest.skipUnless(os.environ.get("JA_TEST_RENDER"), "Set JA_TEST_RENDER for browser tests")
class HelperInABrowserTests(unittest.TestCase):
    """The stress test: the real helper in a real browser, against fake employer pages."""

    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright

        cls.root = tempfile.mkdtemp(prefix="visaly-filler-")
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.port = cls.server.server_port
        cls.server.opened, cls.server.desk = [], False
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.forms, cls.also, cls.sent, cls.known = {}, [], [], {}
        cls.patches = [
            mock.patch.object(handoff.state, "folder", return_value=Path(cls.root)),
            mock.patch.object(handoff, "PORT", cls.port),
            mock.patch.object(handoff, "WAIT", 45),
            mock.patch.object(handoff, "tidy"),
            mock.patch.object(handoff, "_front"),
            mock.patch.object(handoff, "_main_pid", return_value=None),
            mock.patch.object(handoff, "payload", side_effect=lambda app: dict(cls.forms[app])),
            mock.patch.object(handoff, "launch", side_effect=cls.launch),
            mock.patch.object(handoff, "_record", side_effect=lambda app, said: cls.sent.append((app, said))),
            mock.patch.object(handoff, "_resolver", side_effect=cls.resolver),
            # the AI's other two jobs on a form: which button opens it, which choice fits
            mock.patch.object(handoff, "_ai_host", return_value=("codex", None)),
            mock.patch("ja.guide.advisor", side_effect=cls.advisor),
            mock.patch.object(handoff.hosts, "ask", side_effect=cls.matcher),
            # suggestions read what Visaly knows of the candidate; the hold is kept in this
            # test's own folder, never the computer's Visaly
            mock.patch.object(handoff.screening, "facts_for", side_effect=cls.facts),
            mock.patch.object(handoff.screening, "candidate_brief", return_value={"name": "Alex Testcase"}),
            mock.patch.object(handoff.hosts, "_calls", side_effect=cls.calls),
        ]
        for patch in cls.patches:
            patch.start()
        cls.play = sync_playwright().start()
        cls.context = cls.start()

    @classmethod
    def start(cls, profile="profile"):
        """Start the browser, as Visaly does: one lasting profile, today's helper."""
        folder, _ = handoff.helper("window")
        return cls.play.chromium.launch_persistent_context(
            str(Path(cls.root) / profile), executable_path=str(handoff.browser_binary()),
            headless=False, args=["--headless=new", f"--disable-extensions-except={folder}",
                                  f"--load-extension={folder}"])

    @classmethod
    def tearDownClass(cls):
        cls.context.close()
        cls.play.stop()
        cls.server.shutdown()
        for patch in cls.patches:
            patch.stop()
        handoff._slots.clear()
        shutil.rmtree(cls.root, ignore_errors=True)

    @classmethod
    def resolver(cls, app):
        """Stands in for the answer bank, rules and AI: answers what the test knows."""
        if cls.delay:  # the AI is slow to answer (never started, as far as the form can see)
            time.sleep(cls.delay)
        busy = cls.busy > 0  # another Visaly task is using the AI: nothing from it this time
        if busy:
            cls.busy -= 1

        def answer(fields, best=False):
            if best:  # "Fill with AI": every empty box asked, past what the AI gave up on
                cls.agains.append(app)
            cls.asked.extend(f["label"] for f in fields)
            if busy:
                return {}
            fields = [{**f, "best": True} if best else f for f in fields]  # "Fill the rest with the AI"
            cls.fields.extend(fields)
            given = {f["label"]: cls.known[f["label"]] for f in fields if f["label"] in cls.known}
            values = {label: value(next(f for f in fields if f["label"] == label)) if callable(value) else value
                      for label, value in given.items()}
            values = {label: value for label, value in values.items() if value}
            answer.report["sources"] = {label: cls.sources.get(label, "bank") for label in values}
            return values
        answer.report, answer.busy = {"parked": []}, busy
        return answer

    @classmethod
    def facts(cls, folder, app_id):
        return types.SimpleNamespace(job={"title": "Analyst", "company": "Acme"})

    @classmethod
    def calls(cls):
        folder = Path(cls.root) / ".ai-calls"
        folder.mkdir(exist_ok=True)
        return folder

    @classmethod
    def advisor(cls, host, log=None):
        def advise(looking_for, controls, page):
            cls.offered.append(controls)
            return {"label": cls.opens, "kind": "start"} if cls.opens in controls else {}
        return advise

    @classmethod
    def matcher(cls, kind, payload, validate, **_):
        if kind == "operate_control":
            return cls.operator(payload, validate)
        if kind == "suggest_answer":
            cls.suggested.extend(q["label"] for q in payload["questions"])
            return validate({"suggestions": [{"label": q["label"], "value": cls.ideas[q["label"]], "why": "from your CV"}
                                             for q in payload["questions"] if q["label"] in cls.ideas]}), "standard"
        cls.matched.extend(payload["fields"])
        return validate({"choices": {f["label"]: cls.means.get(f["answer"]) for f in payload["fields"]}}), "small"

    @classmethod
    def operator(cls, payload, validate):
        """Stands in for the AI that works a box the reader cannot read: the pill that says
        the answer, inside the row of pills, then the box read back."""
        cls.operated.append(payload)
        nodes = payload["nodes"]
        row = next(n["i"] for n in nodes if n["role"] == "none")
        box = next(n["i"] for n in nodes if n["target"])
        return validate({"steps": [{"do": "select_option", "index": row, "option": payload["answer"]},
                                   {"do": "verify_value", "index": box}]}), "standard"

    opens, means, offered, matched, operated = None, {}, [], [], []
    ideas, suggested, agains = {}, [], []  # suggested answers the stand-in AI gives; Fill with AI
    delay = 0

    @classmethod
    def launch(cls, home, url, folder):
        for address in [url, *cls.also]:
            if cls.later is not None:  # Playwright is the test thread's: it opens them there
                cls.later.append(address)
                continue
            cls.context.new_page().goto(address, wait_until="commit")

    later = None
    busy = 0
    sources = {}  # label -> where the stand-in says an answer came from ("model": the AI)
    fields = []

    def setUp(self):
        type(self).also = []
        type(self).known = {}
        type(self).asked = []
        type(self).fields = []
        type(self).busy = 0
        type(self).sources = {}
        type(self).opens, type(self).means, type(self).offered, type(self).matched = None, {}, [], []
        type(self).operated = []
        type(self).ideas, type(self).suggested, type(self).agains = {}, [], []
        type(self).delay = 0
        self.sent.clear()
        for page in self.context.pages:
            page.close()

    def fill(self, name, path, routed=False, **more):
        """Open one application's filled form, as the desk button does."""
        app = "APP-" + name
        self.forms[app] = {
            "app": app, "company": "Acme", "url": self.base + path, "site": "127.0.0.1",
            "start": ["Apply now"], "patience": 20,
            "answers": {"First name": name, "Email": f"{name}@example.com",
                        "Do you require visa sponsorship?": "Yes"},
            "files": [{"kind": "cv", "name": f"{name} CV.pdf", "type": "application/pdf",
                       "b64": base64.b64encode(b"%PDF-1.4 test").decode()}],
            **handoff.learned_parts(self.base + path),  # recipes kept from earlier forms
            **more}
        if not routed:
            return handoff.open_filled(app)
        # a page Playwright answers itself (context.route) needs this thread free to answer it
        import threading  # noqa: PLC0415

        out = {}
        def run():
            try:
                out["r"] = handoff.open_filled(app)
            except Exception as error:  # noqa: BLE001
                out["e"] = error

        type(self).later = []
        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        try:
            while worker.is_alive():
                while self.later:
                    self.context.new_page().goto(self.later.pop(0), wait_until="commit")
                self.context.cookies()  # any call lets Playwright answer the pages it routes
                worker.join(0.2)
        finally:
            type(self).later = None
        if "e" in out:
            raise out["e"]
        return out["r"]

    def page(self, part):
        # asked of the page itself: it may have moved on since this test last looked
        return [page for page in self.context.pages if part in page.evaluate("location.href")][-1]

    def assertFilled(self, page, name):
        seen = page.evaluate(STATE)
        self.assertEqual((name, f"{name}@example.com", "yes"), (seen["first"], seen["email"], seen["visa"]))
        self.assertEqual([["cv", 1]], seen["files"])
        self.assertIn("press Submit yourself", seen["note"])
        self.assertNotEqual("SENT", seen["title"])  # it never presses Submit

    def test_a_form_is_filled_the_cv_attached_and_nothing_is_sent(self):
        result = self.fill("plain", "/form/plain")
        self.assertEqual((True, 3, ["CV"], ["Phone"], "window"), (
            result["ok"], result["filled"], result["attached"], result["left"], result["home"]))
        self.assertFilled(self.page("/form/plain"), "plain")

    def test_a_posting_that_draws_its_apply_button_late_is_waited_for(self):
        self.assertTrue(self.fill("slow", "/slow/slow")["ok"])
        self.assertFilled(self.page("/slow/slow"), "slow")

    def test_a_form_that_a_person_opens_later_is_filled_when_it_appears(self):
        self.assertTrue(self.fill("person", "/person/person")["ok"])
        self.assertFilled(self.page("/person/person"), "person")

    def test_when_the_site_adds_to_the_address_the_tab_is_still_recognised(self):
        self.assertTrue(self.fill("moved", "/go/moved")["ok"])
        self.assertFilled(self.page("/go/moved/the-job"), "moved")

    def test_a_form_on_another_page_of_the_site_is_followed(self):
        self.assertTrue(self.fill("nav", "/nav/nav")["ok"])
        self.assertFilled(self.page("/deep/elsewhere/nav"), "nav")

    def test_a_form_in_a_job_board_frame_is_opened_as_the_page_and_filled(self):
        board = lambda route: route.fulfill(content_type="text/html", body=FORM)  # noqa: E731
        self.context.route("https://job-boards.greenhouse.io/**", board)
        try:
            self.assertTrue(self.fill("frame", "/frame/frame", routed=True)["ok"])
            self.assertFilled(self.page("greenhouse.io"), "frame")
        finally:
            self.context.unroute("https://job-boards.greenhouse.io/**", board)

    def test_after_the_candidate_signs_in_the_form_is_filled_by_itself(self):
        with self.assertRaisesRegex(ValueError, "sign in"):
            self.fill("login", "/login/login")
        page = self.page("/login/login")
        # the candidate signs in themselves; the site then shows the form in the same page
        page.evaluate("""() => { const all = document.getElementById('all');
            all.innerHTML = ''; all.appendChild(document.getElementById('f').content.cloneNode(true)); }""")
        page.wait_for_function("document.querySelector('[name=first]') && "
                               "document.querySelector('[name=first]').value === 'login' && "
                               "/press Submit yourself/.test(document.getElementById('visaly-note').innerText)",
                               timeout=15000)
        self.assertFilled(page, "login")
        time.sleep(0.5)  # the helper's report reaches Visaly
        self.assertIn("APP-login", handoff._handed())  # its confirmation will be recognised

    def test_a_phone_number_is_not_wiped_by_its_country_menu_and_what_is_left_says_why(self):
        result = self.fill("beef01", "/phone/x", answers={"Full name": "Alex Morgan", "Phone number": "+92 300 1234567"})
        self.assertTrue(result["ok"])
        page = self.page("/phone/x")
        self.assertEqual("+92 300 1234567", page.input_value("[name=phone]"))
        why = result["reasons"]
        self.assertEqual(1, len(result["left"]))
        self.assertIn("only you know", why[result["left"][0]])

    def test_questions_without_labels_are_named_by_their_words_not_their_codes(self):
        result = self.fill("beef04", "/codes/x", answers={"Full name": "Alex Morgan"})
        self.assertTrue(result["ok"])
        left = " ".join(result["left"])
        self.assertIn("willing to work weekends", left)
        self.assertIn("How did you hear about us", left)
        self.assertNotIn("CA_34934", left)
        self.assertNotIn("QA_12703466", left)
        self.assertIn("best describes your sales background", left)
        self.assertNotIn("SVG", left)

    def test_a_box_that_takes_only_numbers_gets_one_figure_not_a_sentence(self):
        said = "I am looking for £42,000 to £48,000 a year gross, and I am open to discussing this."
        result = self.fill("beef03", "/money/x", answers={
            "Full name": "Alex Morgan", "Salary requirements": said, "Expected salary (number)": said})
        self.assertTrue(result["ok"])
        page = self.page("/money/x")
        self.assertEqual("42,000", page.input_value("[name=pay]"))
        self.assertEqual("42000", page.input_value("[name=num]"))

    def test_a_wrong_answer_visaly_wrote_earlier_is_taken_out_of_the_page(self):
        expected = "I am looking for £42,000 to £48,000 a year gross."
        result = self.fill("beef02", "/salary/x", answers={
            "Full name": "Alex Morgan", "What are your salary expectations?": expected},
            withdrawn={"What is your current salary?": expected})
        self.assertTrue(result["ok"])
        page = self.page("/salary/x")
        self.assertEqual("", page.input_value("[name=now]"))
        self.assertEqual(expected, page.input_value("[name=want]"))
        self.assertIn("What is your current salary?", " ".join(result["left"]))

    def test_the_questions_a_form_asked_are_kept_with_their_type(self):
        from ja import knowledge
        from ja.db import transaction

        with transaction(Path(type(self).root), create=True):
            pass
        self.assertTrue(self.fill("kept", "/form/kept")["ok"])
        time.sleep(1)
        found = {q["asked"]: q for q in knowledge.view(Path(type(self).root))["questions"]}
        self.assertIn("First name", found)
        self.assertEqual("text", found["First name"]["kind"])
        sites = knowledge.view(Path(type(self).root))["sites"]
        self.assertIn("127.0.0.1", [s["host"] for s in sites])

    def test_a_greenhouse_board_gets_its_lists_tick_boxes_and_cv(self):
        self.fill("board", "/board/board", answers={
            "First Name": "board", "Do you require visa sponsorship?": "Yes. I will need a sponsored work permit.",
            "Please confirm whether any of the below applies to you": "None of the above"},
            files=[{"kind": "cv", "name": "board CV.pdf", "type": "application/pdf",
                    "b64": base64.b64encode(b"%PDF-1.4 test").decode()},
                   {"kind": "letter", "name": "board letter.pdf", "type": "application/pdf",
                    "b64": base64.b64encode(b"%PDF-1.4 letter").decode()}])
        page = self.page("/board/board")
        page.wait_for_function("document.querySelector('.select__single-value')", timeout=10000)
        seen = page.evaluate("""() => ({first: document.getElementById('first_name').value,
            visa: document.querySelector('.select__single-value').textContent,
            cv: [...document.getElementById('resume').files].map(f => f.name),
            letter: [...document.getElementById('cover_letter').files].map(f => f.name),
            ticked: [...document.querySelectorAll('[name="q1[]"]')].map(b => b.checked),
            note: document.getElementById('visaly-note').innerText, title: document.title})""")
        self.assertEqual("board", seen["first"])
        self.assertEqual("Yes", seen["visa"])
        self.assertEqual((["board CV.pdf"], ["board letter.pdf"]), (seen["cv"], seen["letter"]))
        self.assertEqual([False, True], seen["ticked"])
        self.assertNotIn("Left for you", seen["note"])
        self.assertNotEqual("SENT", seen["title"])

    def test_a_posting_that_moves_to_another_address_and_shows_a_framed_form_is_filled(self):
        board = lambda route: route.fulfill(content_type="text/html", body=FORM)  # noqa: E731
        self.context.route("https://job-boards.greenhouse.io/**", board)
        try:
            self.assertTrue(self.fill("jump", "/jump/job?gh_jid=12345678", routed=True)["ok"])
            self.assertFilled(self.page("greenhouse.io"), "jump")
        finally:
            self.context.unroute("https://job-boards.greenhouse.io/**", board)

    def test_a_form_the_posting_opens_in_a_new_tab_on_another_site_is_followed(self):
        self.assertTrue(self.fill("tab", "/tab/tab")["ok"])
        self.assertFilled(self.page("localhost"), "tab")

    def test_two_applications_one_after_the_other_each_get_their_own_answers(self):
        self.fill("first", "/form/first")
        self.fill("second", "/form/second")
        self.assertFilled(self.page("/form/first"), "first")
        self.assertFilled(self.page("/form/second"), "second")

    def test_opening_an_application_again_leaves_the_first_tab_as_the_candidate_edited_it(self):
        self.fill("twice", "/form/twice")
        first = self.page("/form/twice")
        first.fill("[name=first]", "Edited by me")
        self.assertTrue(self.fill("twice", "/form/twice")["ok"])
        self.assertEqual("Edited by me", first.evaluate(STATE)["first"])
        self.assertFilled(self.page("/form/twice"), "twice")

    def test_another_page_of_the_same_site_is_left_alone(self):
        type(self).also = [self.base + "/list/jobs"]
        self.fill("one", "/form/one")
        time.sleep(2)
        seen = self.page("/list/jobs").evaluate(STATE)
        self.assertEqual(("", ""), (seen["first"], seen["note"]))

    def test_a_sign_in_page_is_not_filled_and_the_candidate_is_told_to_sign_in(self):
        with self.assertRaisesRegex(ValueError, "sign in"):
            self.fill("gate", "/signin/gate")
        self.assertEqual("", self.page("/signin/gate").evaluate("document.querySelector('[name=e]').value"))

    def test_the_cv_goes_to_the_document_upload_not_the_photo(self):
        result = self.fill("photo", "/photo/photo")
        self.assertEqual((["CV"], False), (result["attached"], result["needs_cv"]))
        self.assertEqual([["photo", 0], ["paper", 1]], self.page("/photo/photo").evaluate(STATE)["files"])

    def test_a_box_that_imports_the_cv_into_the_form_is_left_alone(self):
        result = self.fill("importer", "/importer/importer")
        self.assertEqual(["CV"], result["attached"])
        self.assertEqual([["reader", 0], ["paper", 1]], self.page("/importer/importer").evaluate(STATE)["files"])

    def test_repeating_sections_get_one_block_per_entry_from_the_profile(self):
        entries = {
            "jobs": [{"title": "Delivery Manager", "company": "Northwind Ltd", "city": "Leeds",
                      "from": {"y": "2023", "m": "10"}, "to": None, "current": True,
                      "duties": "Ran delivery for client projects."},
                     {"title": "Sales Executive", "company": "Fabrikam", "city": "Leeds",
                      "from": {"y": "2020", "m": "06"}, "to": {"y": "2023", "m": "09"}, "current": False,
                      "duties": "Sold software to new clients."}],
            "education": [{"qualification": "BA (Hons.)", "subject": "Marketing", "school": "City University",
                           "result": "First", "from": {"y": "2014"}, "to": {"y": "2018"}}],
            "courses": [{"name": "Project Management", "provider": "", "date": {"y": "2024", "m": "03"},
                         "result": "Completed"},
                        {"name": "Negotiation", "provider": "", "date": {"y": "2021"}, "result": "Completed"}],
            "gaps": ["2018 to 06/2020"]}
        result = self.fill("council", "/council/council", entries=entries)
        page = self.page("/council/council")
        values = page.evaluate("""() => Object.fromEntries(['jt','emp','js','je','duty','q','sr','sch','yr','cn','cr','cd','refo']
            .map(n => [n, [...document.querySelectorAll('[name=' + n + ']')].map(x => x.value)]))""")
        self.assertEqual(["Delivery Manager", "Sales Executive"], values["jt"])
        self.assertEqual(["Northwind Ltd", "Fabrikam"], values["emp"])
        self.assertEqual(["01/10/2023", "01/06/2020"], values["js"])
        self.assertEqual(["", "01/09/2023"], values["je"])  # the current job has no end
        self.assertEqual(["Ran delivery for client projects.", "Sold software to new clients."], values["duty"])
        self.assertEqual([True, False], page.evaluate("[...document.querySelectorAll('[name=cur]')].map(x => x.checked)"))
        self.assertEqual((["BA (Hons.)"], ["Marketing, First"], ["City University"], ["2018"]),
                         (values["q"], values["sr"], values["sch"], values["yr"]))
        self.assertEqual(["Project Management", "Negotiation"], values["cn"])
        self.assertEqual(["01/03/2024", ""], values["cd"])  # a year alone does not fill dd/mm/yyyy
        self.assertEqual([""], values["refo"])  # a referee's block is never a job
        self.assertIn("Work history gap 2018 to 06/2020", result["left"])
        self.assertEqual("Job", page.title())  # never sent

    def submitted(self):
        for _ in range(24):
            if self.sent:
                break
            time.sleep(0.5)
        time.sleep(0.5)  # marked as sent first, then the typed answers are written
        return list(self.sent)

    def test_when_the_candidate_submits_the_employers_confirmation_marks_it_sent(self):
        self.fill("mine", "/thanks/mine")
        page = self.page("/thanks/mine")
        time.sleep(3)
        self.assertEqual([], self.sent)  # a filled form that waits is not a sent one
        page.fill("[name=phone]", "0300 1234567")
        page.click("button")  # the candidate, never Visaly
        self.assertEqual([("APP-mine", "Thank you for applying to Acme.")], self.submitted())
        # what they typed where Visaly left a field empty is kept for the next form
        bank = screening.load_bank(Path(self.root))
        self.assertEqual("0300 1234567", bank[screening.input_key("Phone")]["value"])
        self.assertEqual("candidate", bank[screening.input_key("Phone")]["source"])

    def test_typed_answers_are_kept_at_once_not_only_after_sending(self):
        self.fill("wait", "/form/wait")
        page = self.page("/form/wait")
        page.fill("[name=phone]", "0311 7654321")
        page.locator("[name=phone]").blur()
        kept = {}
        for _ in range(16):  # kept within seconds, before the form is sent (never lost)
            kept = screening.load_bank(Path(self.root)).get(screening.input_key("Phone"), {})
            if kept.get("value") == "0311 7654321":  # an earlier test's phone may be kept already
                break
            time.sleep(0.5)
        self.assertEqual("0311 7654321", kept.get("value"))
        self.assertEqual([], self.sent)  # and the form is not taken for sent

    def test_a_confirmation_on_the_page_after_the_form_marks_it_sent_too(self):
        self.fill("away", "/leave/away")
        page = self.page("/leave/away")
        page.fill("[name=phone]", "0322 5550000")
        page.click("button")
        self.assertEqual([("APP-away", "Your application has been submitted.")], self.submitted())
        # the form had gone by the time the employer confirmed: its answers were noted before
        self.assertEqual("0322 5550000",
                         screening.load_bank(Path(self.root))[screening.input_key("Phone")]["value"])

    def test_a_thank_you_page_with_a_job_alert_box_still_counts_as_sent(self):
        self.fill("beef05", "/alerts/beef05")
        page = self.page("/alerts/beef05")
        page.fill("[name=phone]", "0344 1239876")
        page.click("button")
        self.assertEqual("APP-beef05", self.submitted()[0][0])

    def test_choices_made_on_questions_visaly_left_are_kept_once_sent(self):
        result = self.fill("c0ffee", "/choose/c0ffee")
        self.assertIn("Preferred contact time", result["left"])
        page = self.page("/choose/c0ffee")
        page.fill("[name=phone]", "0333 1112222")
        page.check("input[name=when][value=e]")
        page.select_option("[name=where]", "v")
        time.sleep(2.5)  # noted as they change, before the form leaves the page
        page.click("button")
        self.assertEqual([("APP-c0ffee", "Your application has been submitted.")], self.submitted())
        bank = screening.load_bank(Path(self.root))
        self.assertEqual("Evening", bank[screening.input_key("Preferred contact time")]["value"])
        self.assertEqual("Vancouver",
                         bank[screening.input_key("What is your preferred geographic location?")]["value"])
        self.assertEqual("candidate", bank[screening.input_key("Preferred contact time")]["source"])

    def test_a_page_without_a_form_says_so(self):
        with self.assertRaisesRegex(ValueError, "did not open"):
            self.fill("noform", "/blank/noform", patience=4)
        with self.assertRaisesRegex(ValueError, "has closed"):  # one that says the job closed
            self.fill("closed", "/empty/closed", patience=4)

    def test_a_change_to_fill_js_is_used_by_a_browser_that_is_already_open(self):
        self.fill("before", "/form/before")
        changed = Path(self.root) / "changed.js"
        changed.write_text(handoff.SCRIPT.read_text("utf-8").replace(
            "Check everything, then press Submit yourself.", "CHANGED ON DISK."), "utf-8")
        with mock.patch.object(handoff, "SCRIPT", changed):
            self.fill("after", "/form/after")
        self.assertIn("CHANGED ON DISK.", self.page("/form/after").evaluate(STATE)["note"])

    def test_after_an_update_a_restarted_browser_fills_again_and_keeps_its_sign_ins(self):
        shared = self.context
        try:
            first = self.start("lasting")
            page = first.new_page()
            page.goto(self.base + "/list/x")
            page.evaluate("document.cookie = 'signed_in=yes; max-age=86400; path=/'")
            first.close()  # the candidate quits it once, after an update
            with mock.patch.object(handoff, "LOADER", handoff.LOADER + "\n// an update"):
                type(self).context = self.start("lasting")  # the next form starts it again
                self.fill("updated", "/form/updated")
                self.assertFilled(self.page("/form/updated"), "updated")
                self.assertIn("signed_in=yes", self.page("/form/updated").evaluate("document.cookie"))
                self.context.close()
        finally:
            type(self).context = shared

    def test_questions_the_saved_answers_miss_are_answered_by_visaly(self):
        type(self).known = {"Notice period": "1 month", "How did you hear about us?": "LinkedIn"}
        result = self.fill("facade", "/extra/facade")
        page = self.page("/extra/facade")
        self.assertEqual(("1 month", "li"), (page.input_value("[name=notice]"), page.input_value("[name=heard]")))
        self.assertEqual(["Phone"], result["left"])  # nobody knew it: left for the candidate
        self.assertIn("Notice period", self.asked)
        self.assertNotIn("First name", self.asked)  # what was known already is not asked again
        self.assertNotEqual("SENT", page.title())

    def test_an_answer_the_form_cannot_take_is_asked_again_with_its_choices(self):
        # the first answer is not one of the list's choices: asked once more, with them
        type(self).known = {"Notice period": "1 month",
                            "How did you hear about us?": lambda f: "LinkedIn" if f.get("tried") else "Twitter"}
        self.fill("ac1d00", "/extra/ac1d00")
        page = self.page("/extra/ac1d00")
        self.assertEqual("li", page.input_value("[name=heard]"))
        again = [f for f in self.fields if f["label"] == "How did you hear about us?" and f.get("tried")]
        self.assertEqual(("Twitter", ["LinkedIn", "Other"]), (again[0]["tried"], again[0]["options"]))
        self.assertEqual(1, len(again))  # once, never a loop

    def test_when_the_ai_is_busy_the_question_is_asked_again_and_filled(self):
        type(self).known, type(self).busy = {"Notice period": "1 month", "How did you hear about us?": "LinkedIn"}, 1
        self.fill("be5e00", "/extra/be5e00")
        page = self.page("/extra/be5e00")
        page.wait_for_function("document.querySelector('[name=notice]').value === '1 month'", timeout=40000)
        self.assertEqual("li", page.input_value("[name=heard]"))

    def test_fields_the_cv_fills_are_never_sent_to_the_ai(self):
        self.fill("c0ffee", "/school/c0ffee", answers={"First name": "cvonly"},
                  education=[{"school": "University of Education", "degree": "BBA (Hons.)",
                              "field": "Marketing", "from": "2014", "to": "2018"}], history=[])
        page = self.page("/school/c0ffee")
        page.wait_for_function("document.querySelectorAll('.select__single-value').length === 3", timeout=20000)
        self.assertFalse({"School", "Degree", "Discipline", "End date year"} & set(self.asked))

    def test_a_phone_s_country_list_the_page_sets_itself_is_not_left(self):
        # the list showed "+44" once the number was typed, yet was listed as "Country: no answer"
        result = self.fill("d1a1", "/dial/d1a1", answers={"First name": "d1a1", "Email": "d1a1@example.com",
                                                           "Phone": "+44 7700 900123"})
        self.assertNotIn("Country", result["left"])
        self.assertEqual("+44", self.page("/dial/d1a1").inner_text(".select__single-value"))

    def test_a_long_list_s_choice_far_down_is_offered_and_chosen(self):
        # the page read a typed list's first 60 choices only: "United Kingdom" was never among
        # them, so the candidate's country was left empty on every Greenhouse form
        type(self).known = {"Country": lambda f: "United Kingdom" if "United Kingdom" in (f.get("options") or []) else None}
        result = self.fill("fa2c0de", "/countries/fa2c0de")
        self.assertEqual(1, result["left"].count("Region"))  # two boxes, one question: listed once
        page = self.page("/countries/fa2c0de")
        page.wait_for_function("document.querySelector('.select__single-value') && "
                               "document.querySelector('.select__single-value').textContent === 'United Kingdom'",
                               timeout=20_000)
        self.assertNotEqual("SENT", page.title())

    def test_a_follow_up_question_that_appears_later_is_filled_too(self):
        type(self).known = {"Which visa do you need?": "Skilled Worker"}
        self.fill("decade", "/follow/decade")
        page = self.page("/follow/decade")
        page.wait_for_function("document.querySelector('[name=which]') && "
                               "document.querySelector('[name=which]').value === 'Skilled Worker'", timeout=10_000)
        self.assertNotEqual("SENT", page.title())

    def test_honeypots_are_never_filled_or_listed_and_a_list_s_hidden_box_is_no_honeypot(self):
        result = self.fill("babe01", "/honeypot/babe01",
                           answers={"First name": "babe01", "Email": "babe01@example.com",
                                    "Website": "https://example.com", "Company URL": "https://example.com",
                                    "Leave this field empty": "x", "Do you require visa sponsorship?": "Yes"})
        page = self.page("/honeypot/babe01")
        self.assertEqual("babe01", page.input_value("[name=first]"))
        for name in ("website", "hp_url", "trap_words", "comment_body"):
            self.assertEqual("", page.input_value(f"[name={name}]"), name)
        self.assertEqual(["Phone"], result["left"])  # the honeypots are no questions for the candidate
        self.assertFalse({"Website", "Company URL", "Leave this field empty"} & set(self.asked))
        # the list drawn as a menu button keeps its hidden box (no honeypot): it is answered
        self.fill("babe02", "/menu/babe02", answers={"Full name": "babe02", "Do you need a visa?": "No"})
        page = self.page("/menu/babe02")
        page.wait_for_function("document.getElementById('vs').textContent === 'No'", timeout=10000)

    def test_a_referees_email_is_left_for_the_candidate_never_given_their_own(self):
        result = self.fill("babe03", "/referee/babe03")
        page = self.page("/referee/babe03")
        self.assertEqual(("babe03", "babe03@example.com", "", ""),
                         tuple(page.input_value(f"[name={n}]") for n in ("first", "email", "ref_email", "ref_phone")))
        self.assertIn("Email (Referee)", result["left"])
        self.assertEqual("about another person: only you can give their details", result["reasons"]["Email (Referee)"])
        self.assertIn("Email (Referee)", page.evaluate("document.getElementById('visaly-note').innerText"))
        self.assertNotIn("Email", self.asked)  # never asked of the AI either

    def test_a_value_wiped_after_half_a_second_is_put_back_and_the_form_is_filled(self):
        result = self.fill("babe04", "/wipelate/babe04")
        page = self.page("/wipelate/babe04")
        self.assertEqual("babe04", page.input_value("[name=first]"))
        self.assertNotIn("First name", result["left"])
        self.assertEqual(["Phone"], result["left"])

    def test_a_value_the_page_keeps_changing_is_listed_not_counted_as_filled(self):
        result = self.fill("babe05", "/fight/babe05")
        self.assertIn("First name", result["left"])
        self.assertIn("changed Visaly", result["reasons"]["First name"])
        self.assertEqual(2, result["filled"])  # the email and the visa question, not the name
        note = self.page("/fight/babe05").evaluate("document.getElementById('visaly-note').innerText")
        self.assertNotIn("The form is filled in", note)

    def test_a_box_showing_the_page_s_error_is_listed_for_the_candidate(self):
        result = self.fill("babe06", "/invalid/babe06")
        self.assertIn("Email", result["left"])
        self.assertIn("work email", result["reasons"]["Email"])

    def test_answers_the_ai_wrote_are_marked_and_listed_and_saved_ones_are_not(self):
        type(self).known = {"Notice period": "1 month", "How did you hear about us?": "LinkedIn"}
        type(self).sources = {"Notice period": "model"}
        result = self.fill("babe07", "/extra/babe07")
        page = self.page("/extra/babe07")
        self.assertEqual("1 month", page.input_value("[name=notice]"))
        marks = page.evaluate("""() => [...document.querySelectorAll('[data-visaly-ai]')].map(x =>
            [x.name, x.getAttribute('data-visaly-ai'), x.style.outlineStyle, x.title])""")
        self.assertEqual([["notice", "Notice period", "dashed", "Written by the AI: check it before you submit"]],
                         marks)
        self.assertEqual(["Notice period"], result["ai"])  # not the saved first name or the bank's list answer
        note = page.evaluate("document.getElementById('visaly-note').innerText")
        self.assertIn("Written by the AI: check these before you submit", note)
        self.assertIn("Notice period", note)

    def test_a_value_the_page_wipes_while_it_redraws_is_put_back(self):
        self.fill("beaded", "/wipe/beaded")
        self.assertEqual("beaded", self.page("/wipe/beaded").input_value("[name=first]"))

    def test_the_visaly_panel_shows_this_form_and_opens_the_others(self):
        def row(app, company, **more):
            return {"app_id": app, "company": company, "title": "Account manager", "country": "GB",
                    "code": "robot", "headline": "Check the filled form and press Submit",
                    "todo": "", "actions": ["own"], **more}
        view = {"now": [], "sent": [{"app_id": "APP-0ld", "company": "Earlier Ltd",
                                     "title": "Sales lead", "at": "", "status": "submitted",
                                     "code": "sent_you"}],
                "needs_you": [row("APP-beef01", "Acme"), row("APP-cafe02", "Globex"),
                              row("APP-dead03", "Initech", code="email", actions=["mail"])]}
        self.fill("beef01", "/form/beef01")
        page = self.page("/form/beef01")
        # what the desk shows after this opening: filled, the phone left for the candidate
        view["needs_you"][0]["tab"] = {"state": "ready", "filled": 3, "missing": ["Phone"]}
        with mock.patch("ja.web.desk.view", return_value=view), \
                mock.patch.object(self.server, "desk", True):
            page.click("#visaly-show-panel")  # a person's click: only then may a panel open
            worker = self.context.service_workers[0]
            opened = "chrome.runtime.getContexts({contextTypes: ['SIDE_PANEL']}).then(c => c.map(x => x.documentUrl))"
            beside = []
            for _ in range(20):
                beside = worker.evaluate(opened)
                if beside:
                    break
                time.sleep(0.5)
            self.assertEqual(1, len(beside), "the Visaly panel did not open beside the form")
            # the test cannot look inside a side panel: the same page, in a tab, shows the same
            with self.context.expect_page() as shown:
                worker.evaluate("chrome.tabs.create({url: 'panel.html', active: false})")
            panel = shown.value
            panel.wait_for_load_state()
            panel.wait_for_function("document.querySelector('#here .who')?.textContent === 'Acme'",
                                    timeout=10000)
            here = panel.inner_text("#here")
            self.assertIn("Filled 3 answers, CV attached.", here)
            self.assertIn("Phone", here)
            self.assertIn("press Submit on the page yourself", here)
            waiting = panel.inner_text("#waiting")
            self.assertIn("Globex", waiting)
            self.assertNotIn("Acme", waiting)  # the form in front is not listed twice
            self.assertIn("Earlier Ltd", panel.inner_text("#sent"))
            # one that is not a form to open (an email) has no Open button there
            self.assertTrue(panel.locator(".row", has_text="Initech").locator("button").is_disabled())
            panel.locator(".row", has_text="Globex").locator("button").click()
            for _ in range(20):
                if self.server.opened:
                    break
                time.sleep(0.25)
            # closed again, so the tests after this one start without it
            worker.evaluate("chrome.sidePanel.setOptions({enabled: false})"
                            ".then(() => chrome.sidePanel.setOptions({enabled: true}))")
        self.assertEqual(["APP-cafe02"], self.server.opened)
        self.assertNotEqual("SENT", page.title())

    def test_an_optional_cover_letter_box_gets_the_letter_cut_to_whole_paragraphs(self):
        letter = ("Dear Hiring Manager,\n\nI would like to apply for this role.\n\n"
                  "A second paragraph that is far too long to fit inside the box the employer gave.")
        type(self).known = {"Cover letter (Optional)": letter}
        self.fill("1e77e2", "/letter/1e77e2")
        page = self.page("/letter/1e77e2")
        self.assertEqual("Dear Hiring Manager,\n\nI would like to apply for this role.",
                         page.input_value("[name=letter]"))
        self.assertNotEqual("SENT", page.title())

    def test_a_dropped_upload_is_attached_again_and_guessed_experience_is_set_right(self):
        history = [{"title": "Client Solutions & Delivery Manager", "company": "Northwind Tech Inc.", "city": "Lahore",
                    "description": "Led projects."},
                   {"title": "Business Development Executive", "company": "Northwind Tech Inc.", "city": "Lahore",
                    "description": "Owned the funnel."},
                   {"title": "Co-Founder & Chief Executive Officer", "company": "Link Institute", "city": "Leeds",
                    "description": "Ran a fellowship."}]
        education = [{"school": "University of Education", "degree": "BBA (Hons.)", "field": "Marketing"},
                     {"school": "Amal Academy", "degree": "Certificate", "field": "150-hour Career-Prep Fellowship"}]
        self.fill("da7aba", "/workday/da7aba", history=history, education=education)
        page = self.page("/workday/da7aba")
        page.wait_for_function("document.querySelector('[name=resume]').files.length === 1", timeout=10000)
        self.assertEqual("Link Institute", page.input_value("[name=company2]"))
        self.assertEqual("Northwind Tech Inc.", page.input_value("[name=company0]"))
        self.assertEqual("Ran a fellowship.", page.input_value("[name=desc2]"))
        self.assertEqual(("b", "c"), (page.input_value("[name=degree0]"), page.input_value("[name=degree1]")))
        self.assertEqual("150-hour Career-Prep Fellowship", page.input_value("[name=field1]"))
        self.assertNotEqual("SENT", page.title())

    def test_a_cv_is_kept_in_a_web_component_upload_that_empties_its_box(self):
        result = self.fill("d70d70", "/dropzone/d70d70")
        self.assertIn("CV", result["attached"])
        page = self.page("/dropzone/d70d70")
        page.wait_for_timeout(9000)  # long enough for Visaly to check the file held
        got = page.evaluate("[...document.querySelectorAll('x-drop')].map(x => [x.dataset.test, x.got || []])")
        self.assertEqual([["apply-with-resume-container", []], ["resume-upload", ["d70d70 CV.pdf"]]], got)
        self.assertEqual(0, page.evaluate("document.getElementById('photo').files.length"))
        self.assertNotIn("Attach your CV yourself", page.evaluate("document.body.innerText"))

    def test_searchable_lists_drawn_by_web_components_are_read_and_answered(self):
        type(self).known = {"Full name": "Alex Testcase", "Email": "alex@example.com",
                            "What is your ethnic background?": "Asian - Pakistani",
                            "Eligibility to work in the United Kingdom": "I require sponsorship"}
        type(self).fields = []
        result = self.fill("5b15b1", "/spllist/5b15b1")
        self.assertTrue(result["ok"], result)
        page = self.page("/spllist/5b15b1")
        got = page.evaluate("[...document.querySelectorAll('x-pick')].map(x => x.dataset.value || '')")
        self.assertEqual(["Asian - Pakistani", "I require sponsorship"], got)
        asked = {f["label"]: f.get("options") for f in self.fields}
        self.assertIn("Prefer not to say", asked.get("What is your ethnic background?") or [])

    def test_a_cookie_banner_is_declined_never_accepted(self):
        self.fill("accede", "/cookie/accede")
        page = self.page("/cookie/accede")
        self.assertEqual("yes", page.evaluate("document.body.dataset.declined"))
        self.assertNotEqual("ACCEPTED", page.title())
        self.assertFilled(page, "accede")

    def test_a_banner_that_cannot_be_declined_is_accepted_so_the_form_can_be_filled(self):
        self.fill("decade", "/okonly/decade")
        page = self.page("/okonly/decade")
        page.wait_for_function("document.body.dataset.accepted === 'yes'", timeout=10_000)
        self.assertFilled(page, "decade")

    def test_accept_only_essential_cookies_counts_as_declining(self):
        self.fill("facade", "/essential/facade")
        page = self.page("/essential/facade")
        self.assertEqual("yes", page.evaluate("document.body.dataset.declined"))
        self.assertNotEqual("ACCEPTED", page.title())
        self.assertFilled(page, "facade")

    def test_a_decline_behind_manage_preferences_is_found_and_accept_never_pressed(self):
        self.fill("c00c1e", "/cookieprefs/c00c1e")
        page = self.page("/cookieprefs/c00c1e")
        self.assertEqual("yes", page.evaluate("document.body.dataset.declined"))
        self.assertNotEqual("ACCEPTED", page.title())
        self.assertFilled(page, "c00c1e")

    def test_an_apply_button_named_for_screen_readers_opens_the_form_never_a_similar_job(self):
        result = self.fill("5e0a1c", "/semantic/5e0a1c")
        self.assertTrue(result["ok"], result)
        page = self.page("/semantic/5e0a1c")
        self.assertIsNone(page.evaluate("document.body.dataset.other || null"))
        self.assertFilled(page, "5e0a1c")

    def test_choices_written_otherwise_are_matched_without_the_ai(self):
        answers = {"First name": "f0221e", "Email": "f0221e@example.com",
                   "Do you require visa sponsorship?": "Yes",
                   "Country of residence": "United Kingdom"}
        result = self.fill("f0221e", "/fuzzy/f0221e", answers=answers)
        self.assertTrue(result["ok"], result)
        page = self.page("/fuzzy/f0221e")
        self.assertFilled(page, "f0221e")
        self.assertEqual("uk", page.input_value("[name=country]"))
        mine = {"Do you require visa sponsorship?", "Country of residence"}
        self.assertFalse(mine & set(self.asked))  # neither went to the AI

    def test_a_chooser_is_answered_with_apply_manually_never_autofill(self):
        self.assertTrue(self.fill("c0ffee", "/chooser/c0ffee")["ok"])
        page = self.page("/chooser/c0ffee")
        self.assertNotIn(page.title(), ("AUTOFILL", "LAST"))
        self.assertFilled(page, "c0ffee")

    def test_a_form_inside_web_components_is_read_and_filled(self):
        result = self.fill("5ad0e0", "/shadow/5ad0e0")
        self.assertTrue(result["ok"])
        page = self.page("/shadow/5ad0e0")
        inner = page.evaluate("""() => [...document.querySelectorAll('sr-input')].map(x =>
            x.shadowRoot.querySelector('input').value)""")
        self.assertEqual("5ad0e0", inner[0])
        self.assertEqual("5ad0e0@example.com", inner[1])
        self.assertEqual(["CV"], result["attached"])

    def test_a_type_and_pick_box_gets_a_picked_suggestion_not_typed_text(self):
        type(self).known = {"Current location": "Manchester", "Current location *": "Manchester"}
        self.fill("10ca7e", "/suggest/10ca7e")
        page = self.page("/suggest/10ca7e")
        page.wait_for_function("document.querySelector('[name=selectedLocation]').value !== ''", timeout=15_000)
        self.assertEqual("Manchester, England, United Kingdom",
                         page.input_value("[name=selectedLocation]"))

    def test_an_email_first_step_is_left_to_the_candidate_and_not_called_filled(self):
        with self.assertRaisesRegex(ValueError, "email first"):
            self.fill("6a7e00", "/gate/6a7e00")
        page = self.page("/gate/6a7e00")
        self.assertEqual("", page.input_value("[name=email]"))
        self.assertNotEqual("SENT", page.title())

    def test_a_job_search_page_is_never_filled_as_the_form(self):
        with self.assertRaises(ValueError):
            self.fill("5ea2c0", "/search/5ea2c0", patience=10)
        page = self.page("/search/5ea2c0")
        self.assertEqual(("", ""), (page.input_value("[name=q]"), page.input_value("[name=where]")))
        self.assertNotEqual("SEARCHED", page.title())

    def test_the_ai_finds_the_button_that_opens_the_form_and_it_is_kept_for_the_site(self):
        type(self).opens = "Start your journey"
        result = self.fill("a10e00", "/aiopen/a10e00")
        self.assertTrue(result["ok"])
        self.assertEqual("a10e00", self.page("/aiopen/a10e00").input_value("[name=first]"))
        self.assertIn("Start your journey", self.offered[0])
        self.assertNotIn("Submit application", self.offered[0])  # a sending button is never offered
        learned = handoff.forms.load_learned(Path(self.root), "127.0.0.1")
        self.assertEqual("Start your journey", learned["start"][0])
        self.assertEqual("Start your journey", learned["taught"]["start"])

    def test_the_ai_matches_an_answer_to_a_suggestion_written_otherwise(self):
        type(self).known = {"Current location": "Munich", "Current location *": "Munich"}
        type(self).means = {"Munich": "M\u00fcnchen, Bayern, Deutschland"}
        self.fill("a1c0de", "/aisuggest/a1c0de")
        page = self.page("/aisuggest/a1c0de")
        page.wait_for_function("document.querySelector('[name=selectedLocation]').value !== ''", timeout=20_000)
        self.assertEqual("M\u00fcnchen, Bayern, Deutschland", page.input_value("[name=selectedLocation]"))
        self.assertIn("M\u00fcnchenbernsdorf, Th\u00fcringen", self.matched[0]["options"])

    def test_a_robot_check_is_left_to_the_candidate_and_said_so(self):
        with self.assertRaisesRegex(ValueError, "robot check"):
            self.fill("b0b0b0", "/robot/b0b0b0", signin_wait=3)
        self.assertIn("robot check", self.page("/robot/b0b0b0").evaluate(STATE)["note"])

    def test_an_opening_button_is_found_whatever_mark_follows_its_name(self):
        result = self.fill("ba9ba9", "/bang/ba9ba9", start=["Jetzt bewerben"])
        self.assertTrue(result["ok"])
        self.assertEqual("ba9ba9", self.page("/bang/ba9ba9").input_value("[name=first]"))

    def test_a_form_in_german_is_read_and_filled_and_its_cv_box_found(self):
        type(self).known = {f"{label}{mark}": value for label, value in (
            ("Vorname", "Alex"), ("Nachname", "Testcase"), ("E-Mail-Adresse", "alex@example.com"))
            for mark in ("", " *")}  # the stand-in matches labels exactly; Visaly does not mind the mark
        result = self.fill("de0de0", "/german/de0de0")
        self.assertTrue(result["ok"])
        page = self.page("/german/de0de0")
        self.assertEqual(("Alex", "Testcase", "alex@example.com"),
                         tuple(page.input_value(f"[name={n}]") for n in ("first", "last", "email")))
        self.assertEqual(["CV"], result["attached"])
        self.assertNotEqual("SENT", page.title())

    def test_a_list_drawn_as_a_menu_button_is_read_by_its_label_and_picked(self):
        type(self).known = {"Full name": "Alex Testcase", "Email": "alex@example.com", "Phone": "+44 20 7946 0123",
                            "Do you need a visa?": "No"}
        result = self.fill("3e0003", "/menu/3e0003")
        self.assertTrue(result["ok"])
        page = self.page("/menu/3e0003")
        self.assertEqual("No", page.input_value("[name=visa]"))
        self.assertNotIn("Select an option", " ".join(map(str, self.asked)))
        self.assertNotEqual("SENT", page.title())

    def test_a_box_that_refuses_a_character_is_written_again_without_it(self):
        type(self).known = {"Full name": "Alex Testcase", "Email": "alex@example.com", "Phone": "+44 20 7946 0123",
                            "Message to the hiring team": "I can start soon; I will need a work visa."}
        result = self.fill("0b0b0b", "/banned/0b0b0b")
        self.assertTrue(result["ok"])
        page = self.page("/banned/0b0b0b")
        self.assertEqual("I can start soon, I will need a work visa.", page.input_value("[name=message]"))
        self.assertNotEqual("SENT", page.title())

    def test_an_answer_the_page_shows_an_error_for_is_corrected_by_the_ai(self):
        long = "I want to lead delivery for teams that build software customers rely on every day."
        type(self).known = {"Full name": "Alex Testcase", "Email": "alex@example.com", "Phone": "+44 20 7946 0123",
                            "Why do you want this job?":
                                lambda f: "To lead software delivery." if f.get("error") else long}
        type(self).fields = []
        result = self.fill("0c0c0c", "/toolong/0c0c0c")
        self.assertTrue(result["ok"])
        page = self.page("/toolong/0c0c0c")
        self.assertEqual("To lead software delivery.", page.input_value("[name=why]"))
        told = [f for f in self.fields if f.get("error")]
        self.assertEqual("The value cannot be longer than 60 characters.", told[0]["error"])
        self.assertEqual(long, told[0]["tried"])
        self.assertNotEqual("SENT", page.title())

    def test_a_letter_too_long_for_the_box_loses_middle_paragraphs_when_the_ai_cannot_help(self):
        letter = ("Dear Hiring Manager,\n\nI lead delivery.\n\nA long middle paragraph about one project.\n\n"
                  "Willing to relocate, will need sponsorship.\n\nYours faithfully,\n\nAlex")
        type(self).known = {"Full name": "Alex Testcase", "Email": "alex@example.com", "Phone": "+44 20 7946 0123",
                            "Why do you want this job?": lambda f: letter}  # the AI gives the same again
        result = self.fill("0d0d0d", "/toolong2/0d0d0d")
        self.assertTrue(result["ok"])
        page = self.page("/toolong2/0d0d0d")
        kept = page.input_value("[name=why]")
        self.assertLessEqual(len(kept), 100)
        self.assertIn("Dear Hiring Manager", kept)
        self.assertIn("will need sponsorship", kept)
        self.assertIn("Yours faithfully", kept)
        self.assertNotIn("middle paragraph", kept)

    def test_a_saved_letter_too_long_is_shortened_when_every_box_filled_at_once(self):
        # the letter was prepared with the application: nothing is left to ask, and the page
        # only says the letter is too long once it is written (the case that skipped the fix)
        letter = ("Dear Hiring Manager,\n\nI lead delivery.\n\nA long middle paragraph about one project.\n\n"
                  "Willing to relocate, will need sponsorship.\n\nYours faithfully,\n\nAlex")
        type(self).known = {"Why do you want this job?": lambda f: letter}  # the AI gives the same again
        result = self.fill("0e0e0e", "/toolong2/0e0e0e", answers={
            "Full name": "Alex Testcase", "Email": "alex@example.com", "Phone": "+44 20 7946 0123",
            "Why do you want this job?": letter})
        self.assertTrue(result["ok"])
        kept = self.page("/toolong2/0e0e0e").input_value("[name=why]")
        self.assertLessEqual(len(kept), 120)
        self.assertIn("Dear Hiring Manager", kept)
        self.assertIn("will need sponsorship", kept)
        self.assertIn("Yours faithfully", kept)

    def test_a_slow_ai_answer_is_collected_by_the_form_not_given_up_on(self):
        def slow(field):
            time.sleep(9)  # longer than a request waits for its job: the form asks again
            return "No"
        type(self).known = {"Full name": "Alex Testcase", "Email": "alex@example.com", "Phone": "+44 20 7946 0123",
                            "Are you a former employee?*": slow, "Are you a former employee?": slow}
        type(self).asked = []
        result = self.fill("5a5a5a", "/noanswer/5a5a5a")
        self.assertTrue(result["ok"])
        page = self.page("/noanswer/5a5a5a")
        self.assertEqual("0", page.input_value("[name=former]"))
        self.assertEqual(1, sum("former employee" in label for label in self.asked))  # one job, not two

    def test_a_list_opening_on_no_answer_is_asked_and_answered(self):
        type(self).known = {"Full name": "Alex Testcase", "Email": "alex@example.com", "Phone": "+44 20 7946 0123",
                            "Are you a former employee?*": "No", "Are you a former employee?": "No"}
        result = self.fill("0a0a0a", "/noanswer/0a0a0a")
        self.assertTrue(result["ok"])
        self.assertTrue(any("former employee" in label for label in self.asked))
        self.assertEqual("0", self.page("/noanswer/0a0a0a").input_value("[name=former]"))
        # a visible list whose question is only the heading over it is asked too (s1jobs)
        self.assertTrue(any(label.startswith("Your location") for label in self.asked))

    def test_what_is_left_says_it_is_yours_with_a_suggested_answer_to_use(self):
        type(self).ideas = {"Notice period *": "1 month", "Notice period": "1 month"}
        result = self.fill("5a6e01", "/yours/5a6e01")
        self.assertIn("Notice period", " ".join(result["left"]))
        page = self.page("/yours/5a6e01")
        page.wait_for_function("() => /Suggested: 1 month/.test(document.getElementById('visaly-note').innerText)",
                               timeout=20_000)
        self.assertIn("You need to fill these", page.evaluate(STATE)["note"])
        self.assertEqual("", page.input_value("[name=notice]"))  # never put in by itself
        page.get_by_text("Use", exact=True).click()
        page.wait_for_function("() => document.querySelector('[name=notice]').value === '1 month'", timeout=15_000)
        # outlined in blue as the AI's, once Visaly has read the box back
        page.wait_for_function("() => document.querySelector('[name=notice]').hasAttribute('data-visaly-ai')",
                               timeout=15_000)
        self.assertNotIn("Notice period", page.evaluate(STATE)["note"].split("Written by the AI")[0].split("You need")[-1])

    def test_the_card_says_at_once_when_the_ai_cannot_work_and_what_to_do(self):
        self.fill("5a6e02", "/yours/5a6e02",
                  writer={"ready": False, "say": "your AI writer is signed out (Settings, Writer)"})
        note = self.page("/yours/5a6e02").evaluate(STATE)["note"]
        self.assertIn("The AI is not working", note)
        self.assertIn("Your AI writer is signed out", note)
        self.assertIn("sign in to your AI writer again", note)

    def test_an_ai_that_has_not_started_is_said_at_once_and_the_form_still_fills_when_it_answers(self):
        type(self).known = {"Notice period *": "1 month", "Notice period": "1 month"}
        type(self).delay = 14  # past the 6 seconds a request waits: the form polls, and sees no AI call
        result = self.fill("5a6e04", "/yours/5a6e04", slow_after=3)
        self.assertTrue(result["ai_slow"])  # "The AI has not started on your form" was on the card
        page = self.page("/yours/5a6e04")
        self.assertEqual("1 month", page.input_value("[name=notice]"))  # and it filled once the AI answered
        self.assertNotIn("has not started", page.evaluate(STATE)["note"])

    def test_fill_with_ai_puts_the_form_first_and_asks_again_for_what_was_left(self):
        result = self.fill("5a6e03", "/yours/5a6e03")
        self.assertIn("Notice period", " ".join(result["left"]))
        page = self.page("/yours/5a6e03")
        type(self).known = {"Notice period *": "1 month", "Notice period": "1 month"}
        held = []
        with mock.patch.object(handoff.hosts, "ready", return_value={"ready": True}), \
                mock.patch.object(handoff.hosts, "hold_for_form", side_effect=lambda *a: held.append("on")), \
                mock.patch.object(handoff.hosts, "lift_hold", side_effect=lambda: held.append("off")):
            page.click("#visaly-fill-ai")
            page.wait_for_function("() => document.querySelector('[name=notice]').value === '1 month'", timeout=30_000)
            page.wait_for_function("() => !/Filling/.test((document.getElementById('visaly-fill-ai') || {}).innerText || '')",
                                   timeout=15_000)
        self.assertEqual(["on", "off"], held)  # other AI work waited, then went on
        self.assertIn("APP-5a6e03", self.agains)  # asked again, past what the AI gave up on
        self.assertNotEqual("SENT", page.title())

    def test_a_consent_step_before_the_form_is_left_to_the_candidate(self):
        with self.assertRaisesRegex(ValueError, "consent"):
            self.fill("c0c0c0", "/consent/c0c0c0", signin_wait=3)
        page = self.page("/consent/c0c0c0")
        self.assertFalse(page.is_checked("[name=agree]"))

    def test_boxes_that_cannot_be_read_are_never_called_filled(self):
        with self.assertRaises(ValueError):
            self.fill("c105ed", "/closed/c105ed", patience=10)
        self.assertNotIn("The form is filled in", self.page("/closed/c105ed").evaluate(STATE)["note"])

    def test_a_box_the_reader_cannot_read_is_worked_by_the_ai_once_then_by_its_recipe(self):
        recipes = Path(self.root) / "browser" / "recipes.json"
        recipes.unlink(missing_ok=True)
        said = {"First name": "p11111", "Email": "p11111@example.com",
                "Do you require visa sponsorship?": "Yes", "Preferred team": "Design"}
        result = self.fill("b11111", "/pills/b11111", answers=said)
        page = self.page("/pills/b11111")
        self.assertEqual(("Design", "Design"), tuple(page.evaluate(
            "[document.getElementById('team').value, document.querySelector('[name=team_value]').value]")))
        self.assertNotIn("Preferred team", result["left"])
        self.assertEqual(1, len(self.operated))
        self.assertEqual(("Preferred team", "choice", "Design"), (
            self.operated[0]["question"], self.operated[0]["kind"], self.operated[0]["answer"]))
        kept = json.loads(recipes.read_text("utf-8"))
        self.assertEqual(1, len(kept))
        entry = next(iter(kept.values()))
        self.assertEqual(("ANSWER", 1, "ai"), (entry["steps"][0]["option"], entry["ok"], entry["provenance"]))
        self.assertNotEqual("SENT", page.evaluate("document.title"))
        # another form with the same kind of control: the recipe, without the AI
        type(self).operated = []
        said = {**said, "First name": "p22222", "Email": "p22222@example.com", "Preferred team": "Sales"}
        result = self.fill("b22222", "/pills/b22222", answers=said)
        self.assertEqual("Sales", self.page("/pills/b22222").evaluate("document.getElementById('team').value"))
        self.assertNotIn("Preferred team", result["left"])
        self.assertEqual([], self.operated)
        self.assertEqual(2, next(iter(json.loads(recipes.read_text("utf-8")).values()))["ok"])

    def test_a_button_that_sends_the_form_is_never_pressed_even_if_named_as_the_opener(self):
        with self.assertRaises(ValueError):
            self.fill("deface", "/trap/deface", start=["Submit application", "Apply now"], patience=8)
        self.assertNotEqual("SENT", self.page("/trap/deface").title())

    def test_each_step_the_candidate_moves_to_is_filled_and_next_is_never_pressed(self):
        type(self).known = {"Notice period": "1 month"}
        self.fill("efface", "/steps/efface")
        page = self.page("/steps/efface")
        time.sleep(2)
        self.assertEqual(0, page.locator("[name=notice]").count())  # Visaly did not move on
        self.assertEqual("efface", page.input_value("[name=first]"))
        page.click("text=Next")  # the candidate
        page.wait_for_function("document.querySelector('[name=notice]') && "
                               "document.querySelector('[name=notice]').value === '1 month'", timeout=10_000)
        self.assertNotEqual("SENT", page.title())

    def test_a_step_whose_boxes_are_drawn_again_is_still_filled(self):
        type(self).known = {"Notice period": "1 month", "What is your current base salary?": "1000 USD"}
        self.fill("aface0", "/redraw/aface0")
        page = self.page("/redraw/aface0")
        page.click("text=Next")  # the candidate
        page.wait_for_function("document.querySelector('[name=notice]') && "
                               "document.querySelector('[name=notice]').value === '1 month' && "
                               "document.querySelector('[name=salary]').value === '1000 USD'", timeout=20_000)
        self.assertNotEqual("SENT", page.title())

    def test_questions_beside_web_component_boxes_are_read_and_filled(self):
        type(self).known = {"What is your current base salary?": "1000 USD",
                            "What is your current notice period?": "30 days",
                            "Which team would you like to join?": "Delivery"}
        type(self).asked = []
        self.fill("acaba0", "/splq/acaba0")
        page = self.page("/splq/acaba0")
        got = page.evaluate("[...document.querySelectorAll('spl-input')].map(e => e.dataset.value || '')")
        self.assertEqual("1000 USD", got[0])
        self.assertEqual("Delivery", got[2])  # its question is the component's own label
        self.assertNotEqual("SENT", page.title())

    def test_a_text_editor_in_a_frame_of_the_same_site_is_read_and_written(self):
        type(self).known = {"Full name": "Alex Testcase", "Email": "alex@example.com", "Phone": "+44 20 7946 0123",
                            "Personal Summary:": "Delivery manager for software and AI projects."}
        self.fill("acaba2", "/framed/acaba2")
        page = self.page("/framed/acaba2")
        page.wait_for_timeout(300)
        said = page.evaluate("document.getElementById('ed').contentDocument.body.innerText")
        self.assertIn("Delivery manager for software", said)
        self.assertNotEqual("SENT", page.title())

    def test_the_rest_is_filled_by_the_ai_when_the_candidate_presses_its_button(self):
        type(self).known = {"Full name": "Alex Testcase", "Email": "alex@example.com", "Phone": "+44 20 7946 0123",
                            # only a best guess, given when the candidate asks for one
                            "Why do you want this job?": lambda f: "To lead delivery." if f.get("best") else None}
        result = self.fill("acaba3", "/rest/acaba3")
        self.assertIn("Why do you want this job?", " ".join(result["left"]))
        page = self.page("/rest/acaba3")
        page.click("[data-visaly-rest]")
        page.wait_for_function("document.querySelector('[name=why]').value.length > 0", timeout=20000)
        self.assertEqual("To lead delivery.", page.input_value("[name=why]"))
        self.assertNotEqual("SENT", page.title())

    def test_a_later_page_of_the_form_in_a_new_tab_is_filled_too(self):
        self.assertTrue(self.fill("acaba4", "/form/acaba4")["ok"])
        later = self.context.new_page()  # opened by the site, with no link to the first tab
        later.goto(self.base + "/cvpage/next")
        later.wait_for_function("document.getElementById('cvf').files.length > 0", timeout=20000)
        self.assertEqual("acaba4 CV.pdf", later.evaluate("document.getElementById('cvf').files[0].name"))
        self.assertNotEqual("SENT", later.title())

    def test_a_site_that_blocks_the_browser_is_left_to_the_candidate_at_once(self):
        with self.assertRaises(ValueError) as said:
            self.fill("acaba5", "/secblock/acaba5")
        self.assertIn("refused Visaly", str(said.exception))
        self.assertIn("your own browser", str(said.exception))

    def test_a_job_that_has_closed_is_said_to_be_closed_not_searched_for_a_form(self):
        with self.assertRaises(ValueError) as said:
            self.fill("acaba6", "/closedjob/acaba6")
        self.assertIn("has closed", str(said.exception))
        self.assertIn("will not be tried again", str(said.exception))
        with self.assertRaises(ValueError) as said:  # the advert stays up past its closing date
            self.fill("acaba8", "/pastdate/acaba8")
        self.assertIn("has closed", str(said.exception))
        with self.assertRaises(ValueError) as said:  # sent on to the list of every opening
            self.fill("acaba7", "/gonejob/8328988")
        self.assertIn("has closed", str(said.exception))

    def test_a_question_drawn_in_a_component_of_its_own_is_read_from_the_page(self):
        type(self).known = {"What is your current base salary?": "1000 USD", "Full name": "Alex Testcase",
                            "Which team would you like to join?": "Delivery"}
        result = self.fill("acaba1", "/splq2/acaba1")
        self.assertEqual([], result["left"])  # a box calling itself a list that took the words
        got = self.page("/splq2/acaba1").evaluate("[...document.querySelectorAll('spl-box')].map(e => e.dataset.value || '')")
        self.assertEqual(["1000 USD", "Delivery"], got)

    def test_a_list_that_opens_on_a_click_gets_the_right_choice(self):
        self.fill("bead00", "/pick/bead00", answers={"First name": "bead00", "Email": "bead00@example.com",
                                                     "Do you require visa sponsorship?": "Yes", "Country": "Pakistan"})
        self.assertEqual("Pakistan", self.page("/pick/bead00").inner_text("#cb"))

    def test_a_workable_form_gets_its_cv_hidden_radio_and_tick_box(self):
        result = self.fill("work00", "/workable/work00", answers={
            "First name": "work00", "Do you speak Dutch fluently?": "NO",
            "I have read and accept the Privacy Notice.": "yes"})
        page = self.page("/workable/work00")
        seen = page.evaluate("""() => ({cv: [...document.getElementById('up1').files].map(f => f.name),
            other: document.getElementById('up2').files.length,
            dutch: (document.querySelector('[name=QA_1]:checked') || {}).value || null,
            privacy: document.querySelector('[name=privacy_policy]').checked, title: document.title})""")
        self.assertEqual((["work00 CV.pdf"], 0), (seen["cv"], seen["other"]))
        self.assertEqual(("false", True), (seen["dutch"], seen["privacy"]))
        self.assertEqual([], result["left"])
        self.assertNotEqual("SENT", seen["title"])

    def test_education_lists_get_the_cv_school_degree_subject_and_years(self):
        self.fill("edu000", "/school/edu000", answers={
            "First name": "edu000", "School": "University of Education", "Discipline": "Marketing"},
            education=[{"school": "University of Education", "degree": "BBA (Hons.)",
                        "field": "Marketing", "from": "2014", "to": "2018"}], history=[])
        page = self.page("/school/edu000")
        page.wait_for_function("document.querySelectorAll('.select__single-value').length === 3",
                               timeout=20000)
        seen = page.evaluate("""() => ({lists: [...document.querySelectorAll('.select__control')]
              .map(c => (c.querySelector('.select__single-value') || {}).textContent || ''),
            years: ['start', 'end', 'job_start'].map(n => document.querySelector(`[name=${n}]`).value)})""")
        self.assertEqual(["Other", "Bachelor's Degree", "Marketing"], seen["lists"])
        self.assertEqual(["2014", "2018", ""], seen["years"])

if __name__ == "__main__":
    unittest.main()


class OwnAnswersFirstTests(unittest.TestCase):
    def test_the_candidates_own_answer_replaces_one_written_when_the_form_was_prepared(self):
        import tempfile
        from pathlib import Path

        from ja import screening

        with tempfile.TemporaryDirectory() as folder:
            screening.remember(Path(folder), "Do you need sponsorship?", "Yes", "listbox", ["Yes", "No"])
            got = handoff.own_first(Path(folder), {"Do you need sponsorship?*": "Yes. I hold no visa for Canada.",
                                                   "City": "Lahore"})
        self.assertEqual({"Do you need sponsorship?*": "Yes", "City": "Lahore"}, got)

