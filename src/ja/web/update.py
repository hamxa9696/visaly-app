"""A newer Visaly: found by asking the repository it was installed from, and put in place with
one button. People install once and rarely think of `git pull`, so fixes never reached them.

Updating pulls the new code (only a fast-forward), installs any new packages into the same
Python environment, then starts Visaly again on the same port. It waits while a task runs, and
it never touches a copy with changes of its own (a developer's checkout).
"""

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import state

ROOT = Path(__file__).resolve().parents[3]  # the folder Visaly was installed in (git clone)
CHECK_EVERY = 6 * 3600  # seconds between looks at the repository
_lock = threading.Lock()
_last = {"at": 0.0, "status": None}
_updating = threading.Event()


def _git(*args, timeout=30):
    """(exit code, output) of a git command in Visaly's folder; never asks for a sign-in."""
    git = shutil.which("git")
    if not git:
        return 127, ""
    try:
        done = subprocess.run(  # noqa: S603
            [git, "-C", str(ROOT), *args], capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=timeout, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""
    return done.returncode, done.stdout.strip()


def check():
    """What the repository Visaly came from says: {"available", "behind", "can_update",
    "why"}. `why` says what stops an update: "not_git" (not installed from git), "offline",
    "own_changes" (this copy was changed here), "diverged" (it has its own commits)."""
    if _git("rev-parse", "--is-inside-work-tree")[0] != 0:
        return {"available": False, "behind": 0, "can_update": False, "why": "not_git"}
    if _git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")[0] != 0:
        return {"available": False, "behind": 0, "can_update": False, "why": "not_git"}
    if _git("fetch", "--quiet", timeout=60)[0] != 0:
        return {"available": False, "behind": 0, "can_update": False, "why": "offline"}
    behind = int(_git("rev-list", "--count", "HEAD..@{u}")[1] or 0)
    ahead = int(_git("rev-list", "--count", "@{u}..HEAD")[1] or 0)
    changed = bool(_git("status", "--porcelain", "--untracked-files=no")[1])
    why = "own_changes" if changed else "diverged" if ahead else None
    return {"available": behind > 0, "behind": behind, "can_update": behind > 0 and not why, "why": why}


def status(force=False):
    """check(), looked up at most every few hours; `updating` while an update runs."""
    with _lock:
        if force or _last["status"] is None or time.time() - _last["at"] > CHECK_EVERY:
            _last["status"], _last["at"] = check(), time.time()
        return {**_last["status"], "updating": _updating.is_set()}


def busy():
    """True while a task is queued or running, or a batch is going: an update would cut it."""
    try:
        with state.db() as connection:
            row = connection.execute(
                "SELECT COUNT(*) FROM web_tasks WHERE status IN ('queued', 'running')").fetchone()
        if row and row[0]:
            return True
        run_file = state.folder() / "dashboard-run.json"
        if run_file.is_file():
            return json.loads(run_file.read_text(encoding="utf-8")).get("status") == "running"
    except (OSError, ValueError):  # no candidate yet, or nothing written yet
        return False
    return False


def start(port):
    """Pull, install and restart. Returns (True, None) once it has begun, or (False, reason).
    The page waits for Visaly to answer again, then reloads."""
    if _updating.is_set():
        return True, None
    if busy():
        return False, "Visaly is working on something. Update when it has finished."
    found = status(force=True)
    if not found["can_update"]:
        return False, {"own_changes": "This copy of Visaly has changes of its own, so it is not updated by itself.",
                       "diverged": "This copy of Visaly has changes of its own, so it is not updated by itself.",
                       "offline": "The update could not be reached. Check your internet connection."}.get(
                           found.get("why"), "There is no update to install.")
    _updating.set()
    threading.Thread(target=_apply, args=(port,), daemon=True, name="visaly-update").start()
    return True, None


def _apply(port):
    try:
        if _git("pull", "--ff-only", "--quiet", timeout=300)[0] != 0:
            raise RuntimeError("git pull")
        # new packages the new code needs, into the same environment Visaly runs in
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "-e", f"{ROOT}[render,web]"],  # noqa: S603
                       cwd=ROOT, capture_output=True, timeout=900, check=True)
        subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"],  # noqa: S603
                       cwd=ROOT, capture_output=True, timeout=900, check=False)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        _updating.clear()
        with _lock:
            _last["status"] = None  # looked up again on the next visit
        return
    restart(port)


RESTARTER = """
import runpy, socket, sys, time
port = int(sys.argv[1])
for _ in range(120):  # until the old Visaly has let go of its port
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", port)) != 0:
            break
    time.sleep(0.5)
sys.argv = ["visaly", "--no-browser"]
runpy.run_module("ja.web.app", run_name="__main__")
"""


def restart(port):
    """Start the new Visaly once this one has stopped, on the same port, then stop this one.
    The new one runs on its own: closing this window or terminal does not stop it."""
    from .. import desktop  # noqa: PLC0415

    log = open(state.data_root() / "visaly.log", "a", encoding="utf-8")  # noqa: SIM115
    subprocess.Popen(  # noqa: S603
        [sys.executable, "-c", RESTARTER, str(port)], cwd=ROOT, stdin=subprocess.DEVNULL,
        stdout=log, stderr=log, env={**os.environ, "VISALY_PORT": str(port)}, **desktop.detached())
    threading.Timer(1.0, lambda: os._exit(0)).start()  # after the page has its answer
