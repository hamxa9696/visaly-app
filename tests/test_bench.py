"""The form-filling bench: the real helper fills practice pages of every kind of control a job
form is made of, and each page says, from its own state, what it took. See tests/bench/.

Run with JA_TEST_RENDER=1. Each control is its own subtest; the score per page is printed.
"""

import base64
import json
import os
import re
import unittest
from pathlib import Path

import test_filler

from ja.web import handoff

BENCH = Path(__file__).parent / "bench"
SHARED = (BENCH / "bench.js").read_text("utf-8")
CONTROLS = ["native", "combobox", "buttons", "dates", "upload", "labels", "typing"]
# controls the helper does not fill yet: the bench reports them but does not fail on them.
# Take one off this list when it holds.
NOT_YET = set()


def page_of(name):
    html = (BENCH / f"{name}.html").read_text("utf-8")
    return f"<script>{SHARED}</script>\n" + html


def expected(html):
    found = re.search(r'<script id="expect" type="application/json">(.*?)</script>', html, re.S)
    out = {}
    for label, value in json.loads(found.group(1)).items():
        given, read = value if isinstance(value, list) else (value, value)
        out[label] = (given, read)
    return out


def same(want, got):
    fold = lambda s: re.sub(r"[\s]+", "", str(s).lower())  # noqa: E731
    return fold(want) == fold(got) or (bool(fold(want)) and fold(want) in fold(got) and
                                       (len(want) > 3 or fold(got).endswith(".pdf")))


for name in CONTROLS:
    test_filler.PAGES["bench-" + name] = page_of(name)

# the browser and the fake Visaly come from the helper's own browser tests
SHARED_PARTS = ("setUpClass", "start", "tearDownClass", "resolver", "launch", "fill", "page",
                "setUp", "later", "busy", "fields", "advisor", "matcher", "facts", "calls")


@unittest.skipUnless(os.environ.get("JA_TEST_RENDER"), "Set JA_TEST_RENDER for browser tests")
class BenchTests(unittest.TestCase):
    scores = {}

    def run_page(self, name):
        html = (BENCH / f"{name}.html").read_text("utf-8")
        want = expected(html)
        app = "APP-bench" + name
        self.forms[app] = {
            "app": app, "company": "Northwind", "url": f"{self.base}/bench-{name}/x", "site": "127.0.0.1",
            "start": ["Apply now"], "patience": 20,
            "answers": {label: given for label, (given, _) in want.items() if given is not None},
            "files": [{"kind": kind, "name": f"Alex Rivera {title}.pdf", "type": "application/pdf",
                       "b64": base64.b64encode(b"%PDF-1.4 bench").decode()}
                      for kind, title in (("cv", "CV"), ("letter", "Cover letter"))]}
        errors = []
        listen = lambda message: message.type == "error" and errors.append(message.text)  # noqa: E731
        self.context.on("console", listen)
        self.context.on("weberror", lambda error: errors.append(str(error.error)))
        try:
            handoff.open_filled(app)
        except ValueError:
            pass  # a page the helper gives up on still says what it took
        page = self.page(f"/bench-{name}/")
        page.wait_for_timeout(1500)
        got = page.evaluate("benchRead()")
        said = page.evaluate("(document.getElementById('visaly-note') || {}).innerText || ''")
        held = 0
        for label, (_, read) in want.items():
            ok = same(read, got.get(label, ""))
            held += ok
            with self.subTest(control=f"{name}: {label}"):
                if f"{name}: {label}" not in NOT_YET:
                    self.assertTrue(ok, f"wanted {read!r}, the page took {got.get(label)!r}")
        self.scores[name] = (held, len(want), {k: got.get(k) for k in want if not same(want[k][1], got.get(k, ""))},
                             " ".join(said.split())[:300] + (f" errors: {errors[:3]}" if errors else ""))
        self.assertNotEqual("SENT", page.title())  # it never presses Submit

    @classmethod
    def tearDownClass(cls):
        print("\nForm-filling bench (held / controls):")
        for name, (held, count, missed, said) in cls.scores.items():
            print(f"  {name:10} {held}/{count}" + (f"   missed: {missed}\n             note: {said}" if missed else ""))
        test_filler.HelperInABrowserTests.__dict__["tearDownClass"].__func__(cls)


for part in SHARED_PARTS:
    if part not in BenchTests.__dict__:
        setattr(BenchTests, part, test_filler.HelperInABrowserTests.__dict__[part])
for name in CONTROLS:
    setattr(BenchTests, f"test_{name}", lambda self, name=name: self.run_page(name))

if __name__ == "__main__":
    unittest.main()
