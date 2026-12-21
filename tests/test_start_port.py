"""Visaly's port: a busy usual port (another program on 8765) never shows the candidate
another program's "404 Not Found"; Visaly uses the next free port, or the Visaly already
running a few ports on."""

import json
import socket
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from ja.web import app


def serve(port, body, code=200):
    class Reply(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(code)
            self.end_headers()
            self.wfile.write(body.encode("utf-8"))

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", port), Reply)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def free_run(length=4):
    """The first of `length` free ports in a row."""
    for _ in range(50):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            first = probe.getsockname()[1]
        if first + length < 65000 and not any(app._taken(first + n) for n in range(length)):
            return first
    raise unittest.SkipTest("no free ports in a row")


class PortTests(unittest.TestCase):
    def setUp(self):
        self.servers = []

    def tearDown(self):
        for server in self.servers:
            server.shutdown()
            server.server_close()

    def test_a_free_usual_port_is_used(self):
        first = free_run()
        self.assertEqual((first, False), app.choose_port(first))

    def test_another_program_on_the_usual_port_moves_visaly_to_the_next_free_one(self):
        first = free_run()
        self.servers.append(serve(first, "Not Found", 404))  # another program's page
        self.assertEqual((first + 1, False), app.choose_port(first))

    def test_a_visaly_already_running_a_port_further_is_used_again(self):
        first = free_run()
        self.servers.append(serve(first, "Not Found", 404))
        self.servers.append(serve(first + 2, json.dumps({"step": "start"})))
        self.assertEqual((first + 2, True), app.choose_port(first))

    def test_the_chosen_port_reaches_the_form_helper_and_the_tasks(self):
        before, env = app.PORT, app.os.environ.get("VISALY_PORT")
        try:
            app._use_port(54321)
            self.assertEqual((54321, 54321), (app.PORT, app.handoff.PORT))
            self.assertIn("127.0.0.1:54321", app.LOCAL_HOSTS)
            self.assertEqual("54321", app.os.environ["VISALY_PORT"])
        finally:
            app._use_port(before)
            if env is None:
                app.os.environ.pop("VISALY_PORT", None)
            else:
                app.os.environ["VISALY_PORT"] = env


class StartLineTests(unittest.TestCase):
    def test_the_address_is_written_at_once_for_the_installer_to_read(self):
        # Visaly started on the next port, but its address sat in Python's output buffer, so
        # install.sh saw an empty log and said "Visaly did not start"
        import subprocess, sys, os, tempfile, time  # noqa: E401, PLC0415
        first = free_run()
        log = tempfile.TemporaryFile("w+", encoding="utf-8")
        env = {**os.environ, "VISALY_PORT": str(first), "JA_DATA_HOME": tempfile.mkdtemp(prefix="visaly-port-"),
               "JA_NO_NOTIFY": "1", "PYTHONPATH": os.pathsep.join(sys.path)}
        env.pop("PYTHONUNBUFFERED", None)
        child = subprocess.Popen([sys.executable, "-m", "ja.web.app"], stdout=log, stderr=subprocess.STDOUT, env=env)
        try:
            said = ""
            for _ in range(60):
                time.sleep(0.5)
                log.seek(0)
                said = log.read()
                if f"http://127.0.0.1:{first}" in said:
                    break
            self.assertIn(f"Visaly is starting at http://127.0.0.1:{first}", said)
        finally:
            child.terminate()
            child.wait(10)


if __name__ == "__main__":
    unittest.main()
