"""Start Visaly on a clean data folder and check that a brand-new user's first pages answer:
set-up, the writer check and the job list. Used by the Windows and Mac checks on GitHub.

python tests/smoke_start.py
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

PORT = os.environ.get("VISALY_PORT", "8799")


def get(path):
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api{path}", timeout=10) as reply:  # noqa: S310
        return json.loads(reply.read().decode("utf-8"))


def main():
    data = tempfile.mkdtemp(prefix="visaly-smoke-")
    env = {**os.environ, "JA_DATA_HOME": data, "VISALY_PORT": PORT, "JA_NO_NOTIFY": "1",
           "PYTHONIOENCODING": "utf-8"}
    server = subprocess.Popen([sys.executable, "-m", "ja.web.app"], env=env)
    try:
        for _ in range(60):
            try:
                status = get("/setup")
                break
            except OSError:
                time.sleep(1)
        else:
            raise SystemExit("Visaly did not start within a minute.")
        assert status["step"] == "start", status
        writers = get("/writers")["writers"]
        assert set(writers) == {"codex", "claude", "local"}, writers
        page = urllib.request.urlopen(f"http://127.0.0.1:{PORT}/", timeout=10).read().decode("utf-8")  # noqa: S310
        assert "<div id=\"root\">" in page or "id=\"root\"" in page, page[:200]
        print("Visaly starts on a clean computer: set-up, writers and the page answer.")
    finally:
        server.terminate()
        server.wait(timeout=20)


if __name__ == "__main__":
    main()
