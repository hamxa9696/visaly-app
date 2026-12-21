"""A new person's whole journey through the real app: Visaly started as its own process on a
free port with an empty data folder, driven over HTTP exactly as its pages drive it. Edge cases
(broken, hostile and odd documents, wrong answers) and stress (saves and reads at the same
moment) run against the same server. Background work is queued but never run
(JA_HOLD_TASKS=1): no job site is searched and no writer is called.

Run with JA_TEST_JOURNEY=1 (about a minute)."""

import base64
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
RUN = os.environ.get("JA_TEST_JOURNEY") == "1"

CV_TEXT = ("Jordan Testcase\nManchester, United Kingdom | +44 7700 900123 | jordan@example.com\n\n"
           "Summary\nOperations coordinator with five years in logistics and a Master of Science.\n\n"
           "Experience\n"
           + "Operations Coordinator, Northwind Ltd, 2021 to now. Planned weekly routes for 40 "
             "drivers and cut late deliveries by 18%.\n" * 12
           + "\nEducation\nMSc Supply Chain Management, 2020\n\nSkills\nPlanning, Excel, budgets\n")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def pdf(text):
    """A small real PDF with one page of text (what a CV saved from Word looks like)."""
    lines = [line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
             for line in text.splitlines()[:60]]
    stream = "BT /F1 9 Tf 40 800 Td 11 TL " + " ".join(f"({line}) '" for line in lines) + " ET"
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
               "/Resources << /Font << /F1 5 0 R >> >> >>",
               f"<< /Length {len(stream.encode('latin-1', 'replace'))} >>\nstream\n{stream}\nendstream",
               "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = io.BytesIO(), []
    out.write(b"%PDF-1.4\n")
    for n, body in enumerate(objects, 1):
        offsets.append(out.tell())
        out.write(f"{n} 0 obj\n{body}\nendobj\n".encode("latin-1", "replace"))
    start = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode())
    return out.getvalue()


def docx(text):
    """A small real Word document."""
    body = "".join(f"<w:p><w:r><w:t xml:space=\"preserve\">{line.replace('&', '&amp;').replace('<', '&lt;')}"
                   "</w:t></w:r></w:p>" for line in text.splitlines())
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                   f"<w:body>{body}</w:body></w:document>")
    return out.getvalue()


def data_url(raw):
    return "data:application/octet-stream;base64," + base64.b64encode(raw).decode()


@unittest.skipUnless(RUN, "set JA_TEST_JOURNEY=1 to start Visaly and walk a new person through it")
class Journey(unittest.TestCase):
    """One server for the whole class: the steps follow one another as a person's would."""

    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory(prefix="visaly-journey-")
        cls.port = free_port()
        env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
        env.update(JA_DATA_HOME=cls.home.name, VISALY_PORT=str(cls.port), JA_NO_NOTIFY="1",
                   JA_HOLD_TASKS="1", PYTHONPATH=str(ROOT / "src"))
        cls.log = open(Path(cls.home.name) / "server.log", "w", encoding="utf-8")  # noqa: SIM115
        cls.server = subprocess.Popen([sys.executable, "-m", "ja.web.app", "--no-browser"],
                                      cwd=ROOT, env=env, stdout=cls.log, stderr=subprocess.STDOUT)
        for _ in range(100):
            try:
                cls.get("/api/setup")
                break
            except OSError:
                time.sleep(0.2)
        else:
            raise RuntimeError("Visaly did not start: " + (Path(cls.home.name) / "server.log").read_text("utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.server.terminate()
        cls.server.wait(10)
        cls.log.close()
        cls.home.cleanup()

    @classmethod
    def call(cls, method, path, body=None, expect=200):
        request = Request(f"http://127.0.0.1:{cls.port}{path}", method=method,
                          data=None if body is None else json.dumps(body).encode("utf-8"),
                          headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=60) as response:
                status, raw = response.status, response.read()
        except HTTPError as error:
            status, raw = error.code, error.read()
        if expect is not None and status != expect:
            raise AssertionError(f"{method} {path}: {status} (wanted {expect}) {raw[:400]!r}")
        if status >= 500:  # whatever else a call may answer, never a server error
            raise AssertionError(f"{method} {path}: server error {status} {raw[:400]!r}")
        if os.environ.get("JA_TEST_JOURNEY_SHOW"):
            print(f"  {status} {method} {path} {raw[:160]!r}", file=sys.stderr)
        try:
            return json.loads(raw) if raw else None
        except ValueError:
            return raw

    @classmethod
    def get(cls, path, expect=200):
        return cls.call("GET", path, expect=expect)

    @classmethod
    def post(cls, path, body=None, expect=200):
        return cls.call("POST", path, body or {}, expect=expect)

    def upload(self, name, raw, folder=None, expect=200):
        return self.post("/api/documents", {"name": name, "data": data_url(raw), "folder": folder}, expect=expect)

    def kinds(self):
        return {d["name"]: d for d in self.get("/api/documents")["documents"]}

    def server_errors(self):
        return [line for line in (Path(self.home.name) / "server.log").read_text("utf-8").splitlines()
                if "Traceback" in line or " 500 " in line]

    # --- the journey, in the order a person takes it ------------------------------------

    def test_1_first_page_before_anything(self):
        status = self.get("/api/setup")
        self.assertEqual("start", status["step"])
        self.assertFalse(status["started"])
        # every page the app may show before set-up answers without a server error
        for path in ("/api/stats", "/api/desk", "/api/jobs", "/api/batches", "/api/documents",
                     "/api/tasks", "/api/settings", "/api/writers", "/api/applications"):
            self.call("GET", path, expect=None)
        self.assertEqual([], self.server_errors())

    def test_2_who_are_you_with_wrong_then_right_answers(self):
        self.post("/api/setup/start", {"name": "", "email": "jordan@example.com"}, expect=None)
        self.post("/api/setup/start", {"name": "Jordan Testcase", "email": "not an email"}, expect=None)
        self.assertFalse(self.get("/api/setup")["started"])
        status = self.post("/api/setup/start", {"name": "Jordan Tëstcase-O'Brien", "email": "jordan@example.com"})
        self.assertTrue(status["started"])
        self.assertEqual("writer", status["step"])  # the writer comes before anything that uses it

    def test_3_writer(self):
        writers = self.get("/api/writers")
        ready = [w for w in ("codex", "claude") if self.get("/api/setup")["writers"].get(w)]
        if not ready:
            self.skipTest(f"no writer signed in on this computer: {writers}")
        self.post("/api/settings/writer", {"writer": "nonsense"}, expect=None)
        self.assertEqual("writer", self.get("/api/setup")["step"])
        self.post("/api/settings/writer", {"writer": ready[0]})
        self.assertEqual("documents", self.get("/api/setup")["step"])

    def test_4_documents_every_kind_and_every_odd_case(self):
        # odd and hostile files are refused with a reason, never a server error
        self.upload("photo.png", b"\x89PNG\r\n", expect=400)
        self.upload("../../escape.txt", b"Only a note.", expect=None)
        self.assertFalse((Path(self.home.name) / "escape.txt").exists())
        self.upload(".hidden.txt", b"x", expect=400)
        self.upload("big.pdf", b"%PDF-1.4\n" + b"0" * 20_500_000, expect=400)
        self.upload("broken.pdf", b"this is not a pdf at all", expect=None)  # said, not a crash
        self.assertEqual("This file is empty.", self.upload("empty.txt", b"")["warning"])
        self.assertEqual([], self.server_errors())
        # no CV yet: set-up waits on the documents step
        self.upload("Forklift course.pdf", pdf("This certifies that Jordan Testcase has successfully "
                                               "completed counterbalance forklift training."))
        self.assertEqual("documents", self.get("/api/setup")["step"])
        # the CV, a real Word file named after its owner; a degree, a letter, a scan with no words
        self.upload("Jordan Tëstcase.docx", docx(CV_TEXT))
        self.upload("BSc Business.pdf", pdf("This is to certify that the degree of Bachelor of Science "
                                            "in Business has been conferred upon Jordan Testcase."), "Docs/Degrees")
        short = self.upload("Letter to Northwind.txt", b"Dear Hiring Manager,\nI am writing to apply.\nKind regards,\nJordan")
        self.assertIsNone(short["warning"])  # a short typed letter is no scan
        self.assertIn("scanned", self.upload("scan.pdf", pdf(""))["warning"])
        again = self.upload("Letter to Northwind.txt", b"Dear Hiring Manager,\nI am writing to apply.\nKind regards,\nJordan")
        self.assertTrue(again.get("same"))  # the same file twice is kept once
        clash = self.upload("Letter to Northwind.txt", b"Dear Sir or Madam,\nAnother letter entirely.\nYours sincerely", "Old/Letters")
        self.assertNotEqual("Letter to Northwind.txt", clash["name"])  # another file of the same name is kept too
        kinds = self.kinds()
        self.assertEqual("cv", kinds["Jordan Tëstcase.docx"]["kind"])
        self.assertEqual("degree", kinds["BSc Business.pdf"]["kind"])
        self.assertEqual("certificate", kinds["Forklift course.pdf"]["kind"])
        self.assertEqual("letter", kinds["Letter to Northwind.txt"]["kind"])
        self.assertFalse(kinds["scan.pdf"]["readable"])
        # a wrong kind is put right by the candidate, and stays so
        self.post("/api/documents/kind", {"name": "scan.pdf", "kind": "certificate"})
        self.post("/api/documents/kind", {"name": "scan.pdf", "kind": "made-up"}, expect=400)
        self.post("/api/documents/kind", {"name": "not-mine.pdf", "kind": "cv"}, expect=400)
        self.assertEqual("certificate", self.kinds()["scan.pdf"]["kind"])
        status = self.get("/api/setup")
        if status["steps"]["writer"]:
            self.assertEqual("answers", status["step"])
        self.assertEqual([], self.server_errors())

    def test_5_goals_filled_from_the_cv_then_answered(self):
        found = self.get("/api/setup")["details"]["found"]
        self.assertEqual("+44 7700 900123", found.get("phone"))  # read from the Word CV, nothing typed
        good = {"city": "Manchester", "languages": [{"code": "en", "level": "C1"}],
                "target_countries": ["GB", "IE"], "role_families": ["project_delivery"],
                "needs_sponsorship": True, "notice_period": "1 month", "hands_on": True,
                "salary_floor": {"GBP": "32,000", "EUR": "abc"}}
        for wrong in ({**good, "target_countries": []}, {**good, "languages": []},
                      {**good, "role_families": ["astronaut"]}, {**good, "city": "  "}):
            self.post("/api/setup/answers", wrong, expect=400)
        status = self.post("/api/setup/answers", good)
        self.assertEqual({"GBP": 32000}, status["answers"]["salary_floor"])  # the bad figure is dropped
        if status["steps"]["writer"]:
            self.assertEqual("form", status["step"])

    def test_6_form_answers(self):
        fields = {f["key"]: f for f in self.get("/api/form-answers")["fields"]}
        self.assertIn("address", fields)
        self.assertIn("postcode", fields)
        self.post("/api/form-answers", {"values": {"address": "12 Park Road", "postcode": "M1 1AA",
                                                   "driving_licence": True, "unknown_key": "x"}})
        fields = {f["key"]: f for f in self.get("/api/form-answers")["fields"]}
        self.assertEqual("12 Park Road", fields["address"]["value"])
        self.assertIs(True, fields["driving_licence"]["value"])
        status = self.post("/api/setup/form")
        self.assertTrue(status["steps"]["form"])

    def test_7_every_page_after_set_up_answers(self):
        for path in ("/api/overview", "/api/stats", "/api/replies", "/api/jobs", "/api/sources",
                     "/api/find-jobs", "/api/applications", "/api/documents", "/api/strategy",
                     "/api/fill", "/api/review", "/api/library", "/api/knowledge", "/api/desk",
                     "/api/decline-reasons", "/api/queue", "/api/form-answers", "/api/email-auto",
                     "/api/run", "/api/batches", "/api/batches?place=GB,IE&collar=blue&routes=only",
                     "/api/tasks", "/api/settings", "/api/writers", "/api/setup", "/api/profile",
                     "/api/chat", "/api/forms/knowledge", "/api/filler/panel"):
            self.call("GET", path, expect=None)
        # an unknown application or file is "not found", never a server error
        for path in ("/api/applications/APP-nothing", "/api/jobs/V-nothing",
                     "/api/files/APP-nothing/cv.pdf", "/api/documents/file?name=nothing.pdf",
                     "/api/library/file?path=../../etc/passwd"):
            self.call("GET", path, expect=None)
        self.assertEqual([], self.server_errors())

    def test_8_stress_saves_and_reads_at_the_same_moment(self):
        failures = []

        def worker(n):
            try:
                for i in range(5):
                    self.post("/api/form-answers", {"question": f"Question {n}-{i} asked by a form?", "value": f"Answer {n}-{i}"})
                    self.get("/api/form-answers")
                    self.get("/api/desk")
            except Exception as error:  # noqa: BLE001 - collected and reported below
                failures.append(repr(error))

        threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(120)
        self.assertEqual([], failures)
        saved = {s["question"] for s in self.get("/api/form-answers")["saved"]}
        self.assertEqual(40, sum(q.startswith("question ") for q in saved))  # not one answer lost
        uploads = []

        def send(n):
            try:
                self.upload(f"Reference {n}.txt", f"Reference letter number {n} for Jordan.".encode())
            except Exception as error:  # noqa: BLE001
                uploads.append(repr(error))

        threads = [threading.Thread(target=send, args=(n,)) for n in range(12)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(120)
        self.assertEqual([], uploads)
        self.assertEqual(12, sum(name.startswith("Reference ") for name in self.kinds()))
        self.assertEqual([], self.server_errors())

    def test_9_sending_ends_set_up_and_starts_the_first_search(self):
        status = self.get("/api/setup")
        if not status["steps"]["writer"]:
            self.skipTest("no writer on this computer: the profile steps need one")
        # the profile and what Visaly knows are built by the writer: settled here as the writer
        # would leave them, then confirmed through the pages
        os.environ["JA_DATA_HOME"] = self.home.name
        sys.path.insert(0, str(ROOT / "tests"))
        from test_autonomy import FIXTURES, FakeHost  # noqa: PLC0415
        from test_firstrun import Now  # noqa: PLC0415
        from ja.inputs import read_object  # noqa: PLC0415
        from ja.web import firstrun  # noqa: PLC0415
        from ja.writer import kb  # noqa: PLC0415

        for source in (FIXTURES / "sources").glob("*.txt"):  # the files the profile below cites
            self.upload(source.name, source.read_bytes())
        firstrun.build_profile(runner=Now, invoker=FakeHost({"compile_profile": [read_object(FIXTURES / "profile.json")] * 20}))
        self.assertEqual("done", firstrun._build["state"], firstrun._build)
        draft = self.get("/api/setup")["draft"]
        self.post("/api/setup/confirm", {"digest": "0" * 64}, expect=None)
        self.post("/api/setup/confirm", {"digest": draft["digest"]})
        _, folder = firstrun.current()
        kb.save(folder / "writer" / "kb.yaml", {"version": 1, "facts": [{"id": "F1", "text": "Cut late deliveries by 18%."}],
                                                "stories": [], "values": [], "motivation": [], "inferences": []})
        self.post("/api/knowledge/confirm")
        self.assertEqual("sending", self.get("/api/setup")["step"])
        status = self.post("/api/setup/sending", {"auto": False})
        self.assertTrue(status["done"])
        kinds = {t["kind"] for t in self.get("/api/tasks")}
        self.assertIn("daily", kinds)  # the first job search was queued by itself
        self.assertEqual([], self.server_errors())


if __name__ == "__main__":
    unittest.main()
