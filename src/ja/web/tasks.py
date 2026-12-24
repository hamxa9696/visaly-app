"""The task queue: the only way the app does slow work.

One worker thread takes tasks in order. Model tasks (reading an ad, writing documents) run as
child processes, one at a time, never two models together, with a memory guard that stops a
child if the Mac runs low. Network tasks (search) run in the worker thread itself. The queue
lives in the candidate database, so the same tasks could later be taken by a worker on another
machine (the hosted-core / Mac-worker split).
"""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

from .. import desktop, hosts, policy
from . import sources, state

ROOT = Path(__file__).resolve().parents[3]
MODEL_KINDS = {"prepare", "write"}
KINDS = MODEL_KINDS | {"search", "careers", "submit", "jobbank", "kb", "daily", "read_ads", "write_ahead",
                       "handover", "workable", "eures", "boards", "s1jobs", "strategy", "review", "results",
                       "fill_details", "fill_salary", "fill_common", "local_setup", "ahead"}
STOP_BELOW = 8  # % free memory: stop a model child before the Mac starts swapping hard
BATCH_MAX = 5  # cloud writes that share one Codex/Claude call
GATHER_SECONDS = 8  # how long the first cloud write waits for others to join its call
_wake = threading.Event()
_children = {}


def total_gb():
    """This computer's memory in GB (0 when it cannot be read)."""
    return desktop.total_gb()


def free_percent():
    """Free memory in percent (100 when it cannot be read)."""
    found = desktop.free_percent()
    return 100 if found is None else found


APPLY_KINDS = {"prepare", "write", "write_ahead", "submit", "handover"}


class SetupNeeded(ValueError):
    """Applying waits for the candidate's details; searching does not."""


def ready_to_apply():
    """What is still missing before Visaly may prepare or send applications ([] when ready)."""
    from . import firstrun  # noqa: PLC0415

    return firstrun.apply_gap(state.folder())


BOARDS_KNOWN = 50  # boards found in the candidate's countries before the check slows down
CATCH_UP = 120  # employers checked per search until then (about 13 s each, so ~25 minutes)


def board_checks(countries, asked=None):
    """How many listed employers one search checks for a job board: 40, or 120 while fewer
    than 50 boards are known in these countries, so a new computer (or a country just added)
    catches up in days, not months. A number asked for is never lowered."""
    from .. import boards  # noqa: PLC0415

    limit = int(asked or 40)
    try:
        behind = len(boards.seeds(countries)) < BOARDS_KNOWN
    except (OSError, ValueError, sqlite3.Error):
        behind = False
    return max(limit, CATCH_UP) if behind else limit


def add(kind, ref=None, payload=None):
    if kind not in KINDS:
        raise ValueError(f"Unknown task kind: {kind}")
    if kind in APPLY_KINDS:
        missing = ready_to_apply()
        if missing:
            raise SetupNeeded("Finish set-up before applying. Still needed: " + "; ".join(missing) + ".")
    task_id = "W-" + uuid.uuid4().hex[:12]
    with state.db() as connection:
        same = connection.execute(
            "SELECT id FROM web_tasks WHERE kind=? AND ref IS ? AND status IN ('queued','running')",
            (kind, ref),
        ).fetchone()
        if same:
            return same["id"]
        connection.execute(
            "INSERT INTO web_tasks(id, kind, ref, payload_json, status, created_at) "
            "VALUES (?, ?, ?, ?, 'queued', ?)",
            (task_id, kind, ref, state.dumps(payload or {}), state.now()),
        )
    _wake.set()
    return task_id


def listing(limit=50, since=None):
    """Recent tasks, newest first; `since` hides older ones (the dashboard's fresh start)."""
    with state.db() as connection:
        rows = connection.execute(
            "SELECT * FROM web_tasks WHERE created_at >= ? OR status IN ('queued','running') "
            "ORDER BY created_at DESC LIMIT ?", (since or "", limit)
        ).fetchall()
    return [
        {**dict(row), "payload": state.loads(row["payload_json"], {}),
         "result": state.loads(row["result_json"])}
        for row in rows
    ]


def cancel(task_id):
    with state.db() as connection:
        connection.execute(
            "UPDATE web_tasks SET status='cancelled', finished_at=? WHERE id=? AND status='queued'",
            (state.now(), task_id),
        )
    child = _children.get(task_id)
    if child and child.poll() is None:
        child.terminate()


def _update(task_id, **fields):
    keys = ", ".join(f"{k}=?" for k in fields)
    with state.db() as connection:
        connection.execute(f"UPDATE web_tasks SET {keys} WHERE id=?", (*fields.values(), task_id))


AI_DOING = {  # what a task's AI calls are doing, in the candidate's words
    "prepare": "writing a CV and cover letter", "write": "writing CVs and cover letters for your batch",
    "write_ahead": "writing CVs and cover letters for your batch", "read_ads": "reading the job ads of your batch",
    "kb": "organising what Visaly knows from your documents", "review": "reviewing your recent CVs and letters",
    "results": "reviewing what your applications got back", "strategy": "working out which roles suit you", "fill_details": "filling in your set-up answers",
    "fill_salary": "estimating your salary", "fill_common": "answering common questions from your documents",
    "submit": "answering questions on another application", "daily": "reading replies from employers",
    "ahead": "answering the form questions of a written application ahead",
}


def _child(task_id, args, progress, every=False, model=True, stage=None):
    """Run a model step as its own process; stop it if memory runs out. task_id may be a list
    (a batch: cancelling any of its tasks stops the call). every=True returns every result line
    (one per job of a batch) instead of the last."""
    ids = task_id if isinstance(task_id, list) else [task_id]
    cloud = "--provider" in args and args[args.index("--provider") + 1] in ("codex", "claude")
    model = model and not cloud  # a cloud writer loads no model: memory is not its problem
    if model and free_percent() < 25:
        raise RuntimeError("Not enough free memory to load the model (needs 25%). Close some "
                           "apps (and Yuna) and try again.")
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    try:  # what its AI calls are for, as an open form waiting for the AI is told
        with state.db() as connection:
            row = connection.execute("SELECT kind FROM web_tasks WHERE id=?", (ids[0],)).fetchone()
        env["VISALY_AI_KIND"] = row["kind"] if row else "other"
        env["VISALY_AI_LABEL"] = AI_DOING.get(env["VISALY_AI_KIND"], "working on a Visaly task")
    except (ValueError, sqlite3.Error):
        pass
    if stage:  # the child writes its current step here, for the Application desk
        env["VISALY_STAGE_FILE"] = stage
    # Model calls that pick a host themselves ("auto") use the candidate's chosen writer, not
    # whichever CLI happens to be first on PATH (which may not be signed in).
    # (none chosen yet before set-up is finished: the host decides, as before)
    try:
        writer = policy.load(state.folder()).get("writer")
    except (ValueError, OSError):
        writer = None
    if writer in ("codex", "claude") and env.get("ROLECRAFT_HOST") in (None, "", "auto"):
        env["ROLECRAFT_HOST"] = writer
    # files, not pipes: a pipe read only at the end stalls the child once it is full, and on
    # Windows that is 4 KB (a batch's reports), so the child and Visaly waited on each other
    errors = tempfile.TemporaryFile("w+", encoding="utf-8")
    output = tempfile.TemporaryFile("w+", encoding="utf-8")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    child = subprocess.Popen(
        [sys.executable, "-m", *args], cwd=ROOT, env=env,
        stdout=output, stderr=errors, text=True,
    )
    for one in ids:
        _children[one] = child
    lowest, started = 100, time.time()
    try:
        while child.poll() is None:
            free = free_percent()
            lowest = min(lowest, free)
            if model and free < STOP_BELOW:
                child.kill()
                raise RuntimeError(f"Stopped: free memory fell to {free}%.")
            progress(f"Working... {int(time.time() - started)} s" + (f", memory free {free}%" if model else ""))
            time.sleep(2)
        child.wait()
        output.seek(0)
        out = output.read()
        errors.seek(0)
        err = errors.read()[-4000:]
        lines = [line for line in out.splitlines() if line.startswith("{")]
    finally:
        for one in ids:
            _children.pop(one, None)
        errors.close()
        output.close()
    if every:
        if child.returncode not in (0, None) and not lines:
            last = [x for x in err.strip().splitlines() if x.strip()][-1:] or ["no detail"]
            raise RuntimeError(f"The model step stopped: {last[0][:300]}")
        seconds = round(time.time() - started)
        return [{**json.loads(line), "seconds": seconds, "memory_low": lowest} for line in lines]
    result = json.loads(lines[-1]) if lines else {}
    if child.returncode not in (0, None) and not result:
        last = [x for x in err.strip().splitlines() if x.strip()][-1:] or ["no detail"]
        raise RuntimeError(f"The model step stopped: {last[0][:300]}")
    if result.get("ok") is False:
        raise RuntimeError(result.get("error") or "failed")
    return {**result, "seconds": round(time.time() - started), "memory_low": lowest}


def _run(task):
    kind, ref, payload = task["kind"], task["ref"], state.loads(task["payload_json"], {})

    def progress(message):
        _update(task["id"], progress=message[:200])

    if kind == "search":
        return sources.search(state.db, payload.get("query", ""),
                              payload.get("sources", ["arbeitnow", "jobtech"]), progress)
    if kind == "jobbank":
        from . import jobbank  # noqa: PLC0415

        with state.db() as connection:
            known = {r["external_id"] for r in connection.execute(
                "SELECT external_id FROM vacancies WHERE board LIKE 'jobbank:%'")}
        seen_file = state.folder() / "jobbank-seen.json"  # postings read and turned down
        class Seen(set):  # saved after every posting, so a restart loses nothing
            def add(self, item):
                super().add(item)
                seen_file.write_text(json.dumps(sorted(self)), "utf-8")

        seen = Seen(json.loads(seen_file.read_text("utf-8")) if seen_file.is_file() else [])
        stored = {"new": 0, "changed": 0, "unchanged": 0}

        def keep(row):  # each posting saved as it is read (one board per province), so a
            with state.db() as connection:  # restart never loses one already marked as read
                got = sources.store(connection, row["board"], [row])
            for key in stored:
                stored[key] += got.get(key, 0)
        try:
            if payload.get("roles"):  # the candidate's own kinds of role, LMIA or not
                from . import fresh  # noqa: PLC0415

                rows = jobbank.collect_roles(fresh.settings(state.folder())["categories"],
                                             int(payload.get("pages") or 1), progress,
                                             frozenset(known), seen=seen, keep=keep)
            else:
                rows = jobbank.collect(payload.get("provinces") or jobbank.PROVINCES,
                                       int(payload.get("pages") or 1), progress, frozenset(known),
                                       abroad_only=payload.get("abroad_only", True), seen=seen,
                                       keep=keep)
        finally:
            seen_file.write_text(json.dumps(sorted(seen)), "utf-8")
        return {**stored, "found": len(rows)}
    if kind == "s1jobs":  # Scotland's own job site; no model
        return sources.s1_run(state.db, progress)
    if kind in ("workable", "boards", "eures"):  # no model: titles are filtered before anything is kept
        countries = payload.get("countries") or state.search_countries()
        if kind == "workable":
            return sources.workable_run(state.db, countries, progress)
        if kind == "eures":
            return sources.eures_run(state.db, countries, progress)
        from .firstrun import _answers  # noqa: PLC0415

        # the candidate's preferred places (a city, or a region such as Scotland) come first
        places = payload.get("places") or _answers(state.folder()).get("target_cities") or []
        return sources.boards_run(state.db, countries, board_checks(countries, payload.get("limit")),
                                  progress, places=places)
    if kind == "careers":
        progress(f"Reading {ref}...")
        rows = sources.careers_page(ref, company=payload.get("company"))
        with state.db() as connection:
            stored = sources.store(connection, rows[0]["board"] if rows else "careers", rows)
        return {**stored, "found": len(rows)}
    if kind == "handover":  # the form, filled in, in a plain browser window for the candidate
        from . import handoff  # noqa: PLC0415

        started = time.time()
        try:
            return handoff.open_filled(
                ref, lambda text: progress(f"{text}, {round(time.time() - started)} s"))
        except ValueError as error:
            raise RuntimeError(str(error)) from error
    if kind == "submit":
        progress("Opening the application form...")
        handle, stage = tempfile.mkstemp(prefix="visaly-stage-")
        os.close(handle)

        def said(message):  # the send's own words for its step, with the seconds so far
            try:
                step = Path(stage).read_text("utf-8").strip()
            except OSError:
                step = ""
            progress(message.replace("Working...", (step or "Opening the application form") + ","))

        try:
            result = _child(task["id"], ["ja.web.submit", ref], said, model=False, stage=stage)
        finally:
            Path(stage).unlink(missing_ok=True)
        if result.get("state") == "busy":
            raise RuntimeError("Another Rolecraft run is working; Visaly will try again shortly.")
        # a stop the candidate finishes: the desk's button opens the form, filled in, in
        # Visaly's browser. Nothing opens by itself: automatic sending stays out of sight.
        return result
    if kind == "prepare":
        from . import extract  # noqa: PLC0415

        # the cloud writer reads the ad: nothing is loaded here, so memory is not watched
        return _child(task["id"], ["ja.web.extract", ref], progress, model=not extract.cloud_host())
    if kind == "read_ads":  # a batch's ads, read together in one cloud call
        progress("Reading the batch's job ads together...")
        return _child(task["id"], ["ja.web.extract", "--many", *(payload.get("ids") or [])],
                      lambda m: progress(m.replace("Working...", "Reading the batch's job ads...")),
                      model=False)
    if kind == "write_ahead":  # queue the batch's writes together so they share calls
        from . import campaign  # noqa: PLC0415 - campaign imports this module

        return {"queued": campaign.write_ahead(payload.get("ids") or [])}
    if kind == "daily":  # the 24-hourly job search: lists, boards, job APIs, replies
        progress("Reading job boards and sponsor lists...")
        return _child(task["id"], ["ja.web.daily"], lambda m: progress(
            m.replace("Working...", "Reading job boards and sponsor lists...")), model=False)
    if kind == "kb":  # one strong-model call that reorganises the candidate's documents
        return _child(task["id"], ["ja.web.vault", "--rebuild"], progress, model=False)
    if kind == "review":  # the best model reviews recent CVs and letters; its rules apply from then on
        progress("Reviewing your latest CVs and cover letters...")
        return _child(task["id"], ["ja.writer.review", "--sent-total", str(payload.get("sent_total") or 0)],
                      progress, model=False)
    if kind == "local_setup":  # the writer on this computer: MLX or Ollama's model, downloaded once
        progress("Setting up the writer on this computer (a 2-3 GB download, once)...")
        return _child(task["id"], ["ja.web.localmodel"], progress, model=False)
    if kind.startswith("fill_"):  # set-up and form answers filled from the documents and goals
        from .autofill import TASKS  # noqa: PLC0415

        progress(TASKS[kind[5:]] + "...")
        return _child(task["id"], ["ja.web.autofill", kind[5:], json.dumps(payload or {})], progress,
                      model=False)
    if kind == "ahead":  # the form's published questions, answered before it is opened
        progress("Answering the form's questions ahead...")
        return _child(task["id"], ["ja.web.ahead", ref], progress, model=False)
    if kind == "results":  # the best model reads what sent applications got back
        progress("Reading what your applications got back...")
        args = ["ja.writer.results"] + (["--host", payload["host"]] if payload.get("host") in hosts.HOSTS else []) \
            + (["--collar", payload["collar"]] if payload.get("collar") in ("white", "blue") else [])
        return _child(task["id"], args, progress, model=False)
    if kind == "strategy":  # one strong-model call: which roles and industries suit them
        progress("Working out which roles and industries suit you best...")
        return _child(task["id"], ["ja.writer.strategy"], progress, model=False)
    if kind == "write":
        args = ["ja.writer.cli", "--job", ref]
        writer = payload.get("writer") or policy.load(state.folder()).get("writer", "codex")
        if writer in ("codex", "claude"):
            args += ["--provider", writer]
        if payload.get("preview"):
            args.append("--preview-bridges")
        elif payload.get("app_id"):
            args += ["--package", payload["app_id"]]
        return _child(task["id"], args, progress)
    raise ValueError(f"Unknown task kind {kind}")


def cloud_writer(task):
    """The cloud writer ('codex' or 'claude') of a write task that can share a call: one that
    packages an application (not a preview). None for every other task."""
    if task["kind"] != "write":
        return None
    payload = state.loads(task["payload_json"], {})
    writer = payload.get("writer") or policy.load(state.folder()).get("writer", "codex")
    if writer in ("codex", "claude") and payload.get("app_id") and not payload.get("preview"):
        return writer
    return None


def claim_more(first, writer, stop=None, wait=GATHER_SECONDS):
    """Queued cloud writes for the same writer, claimed to join `first` in one call (up to
    BATCH_MAX in all). Waits a few seconds for writes the candidate is still adding."""
    deadline, joined = time.time() + wait, []
    while len(joined) < BATCH_MAX - 1:
        with state.db() as connection:
            rows = connection.execute(
                "SELECT * FROM web_tasks WHERE status='queued' AND kind='write' "
                "ORDER BY created_at, rowid").fetchall()
            for row in rows:
                if len(joined) >= BATCH_MAX - 1:
                    break
                if row["id"] != first["id"] and cloud_writer(row) == writer:
                    connection.execute(
                        "UPDATE web_tasks SET status='running', started_at=? WHERE id=? "
                        "AND status='queued'", (state.now(), row["id"]))
                    joined.append(dict(row))
        if len(joined) >= BATCH_MAX - 1 or time.time() >= deadline or (stop and stop.is_set()):
            break
        _wake.wait(1)
        _wake.clear()
    return joined


def run_writes(tasks, writer):
    """One writer call for several applications; each task gets its own job's result."""
    ids = [t["id"] for t in tasks]

    def progress(message):
        for task_id in ids:
            _update(task_id, progress=f"{message} (writing {len(ids)} together)"[:200])

    args = ["ja.writer.cli", "--provider", writer]
    for task in tasks:
        args += ["--job", task["ref"], "--package", state.loads(task["payload_json"], {})["app_id"]]
    try:
        lines = _child(ids, args, progress, every=True)
    except Exception as error:  # noqa: BLE001 — the whole call failed: every task shows why
        for task_id in ids:
            _update(task_id, status="failed", error=str(error)[:400], finished_at=state.now(),
                    progress=None)
        return
    by_job = {}
    for line in lines:
        by_job[line.get("job") or ""] = line
    for task in tasks:
        result = by_job.get(task["ref"])
        if result is None:
            _update(task["id"], status="failed", error="The writer returned nothing for this job.",
                    finished_at=state.now(), progress=None)
        elif result.get("error"):
            _update(task["id"], status="failed", error=str(result["error"])[:400],
                    finished_at=state.now(), progress=None)
        else:
            _update(task["id"], status="done", result_json=state.dumps(result),
                    finished_at=state.now(), progress=None)
            answer_ahead_later(task)


def answer_ahead_later(task):
    """A written application whose form publishes its questions: answered next, so the form
    fills at once when the candidate opens it."""
    from .ahead import greenhouse_ids, recruitee_ids  # noqa: PLC0415

    try:
        app_id = state.loads(task["payload_json"], {}).get("app_id")
        if not app_id:
            return
        with state.db() as connection:
            row = connection.execute(
                "SELECT json_extract(j.job_json, '$.apply_url') AS url FROM applications a "
                "JOIN jobs j ON j.id = a.job_id WHERE a.id = ?", (app_id,)).fetchone()
        url = (row["url"] if row else "") or ""
        if greenhouse_ids(url) or recruitee_ids(url) or "gh_jid=" in url:
            add("ahead", app_id)
    except (ValueError, sqlite3.Error):
        pass


SLOW_KINDS = ("jobbank", "daily", "workable", "eures", "boards", "s1jobs", "local_setup")  # long reads of slow sites run beside the worker, not in its queue
# Opening a filled form for the candidate is waited on by a person: it has a line of its own,
# so it starts at once even while a batch is writing or sending (it waited up to 5 minutes).
OPEN_KINDS = ("handover",)


RESUMABLE = {"daily", "jobbank", "boards", "workable", "eures", "s1jobs", "careers", "search", "kb",
             "read_ads", "strategy", "review", "results", "fill_details", "fill_salary", "fill_common"}


def resume(cut):
    """Work a restart cut off (the computer slept, the app was closed) starts again by itself:
    finding jobs and organising documents above all. Twice at most, so a task that always
    breaks does not loop. Sending and writing are never restarted on their own."""
    for row in cut:
        payload = state.loads(row["payload_json"], {})
        tries = int(payload.get("resumed") or 0)
        if row["kind"] in RESUMABLE and tries < 2:
            add(row["kind"], row["ref"], {**payload, "resumed": tries + 1})


def worker(stop, kinds=None):
    """Take queued tasks one at a time until `stop` is set. The main worker takes every kind but
    the slow ones; a second worker takes only those, so a long read never holds up sending."""
    slow = ",".join(f"'{k}'" for k in SLOW_KINDS)
    opening = ",".join(f"'{k}'" for k in OPEN_KINDS)
    pick = {"slow": f"kind IN ({slow})", "open": f"kind IN ({opening})"}.get(
        kinds, f"kind NOT IN ({slow},{opening})")
    try:
        with state.db() as connection:  # a restart leaves nothing half-running
            cut = connection.execute(
                f"SELECT * FROM web_tasks WHERE status='running' AND {pick}").fetchall()  # noqa: S608
            connection.execute(
                "UPDATE web_tasks SET status='failed', error='Interrupted by a restart', "
                f"finished_at=? WHERE status='running' AND {pick}", (state.now(),)  # noqa: S608
            )
        resume(cut)
    except (ValueError, sqlite3.Error, OSError):
        pass
    while not stop.is_set():
        try:
            with state.db() as connection:
                task = connection.execute(
                    f"SELECT * FROM web_tasks WHERE status='queued' AND {pick} "  # noqa: S608
                    "ORDER BY created_at, rowid LIMIT 1"
                ).fetchone()
                if task:
                    connection.execute(
                        "UPDATE web_tasks SET status='running', started_at=? WHERE id=?",
                        (state.now(), task["id"]),
                    )
        except ValueError:  # no candidate yet
            task = None
        except (sqlite3.Error, OSError):
            # the database could not be opened for a moment (seen 2026-12-13): the worker
            # stopped for good and every task after it waited. Try again shortly instead.
            stop.wait(2)
            continue
        if not task and kinds == "slow":
            stop.wait(10)
            continue
        if not task and kinds == "open":
            stop.wait(0.5)
            continue
        if not task:
            try:
                from . import campaign  # noqa: PLC0415 - campaign imports this module

                if not ready_to_apply() and campaign.step():
                    continue
            except Exception:  # noqa: BLE001, S110 - the queue never stops the worker
                pass
            _wake.wait(5)
            _wake.clear()
            continue
        writer = cloud_writer(task)
        if writer:  # cloud writes share one call: the fixed cost is paid once
            run_writes([dict(task), *claim_more(dict(task), writer, stop)], writer)
            continue
        try:
            result = _run(dict(task))
            _update(task["id"], status="done", result_json=state.dumps(result),
                    finished_at=state.now(), progress=None)
            if task["kind"] == "write":
                answer_ahead_later(dict(task))
        except Exception as error:  # noqa: BLE001 — every failure is shown in the app
            _update(task["id"], status="failed", error=str(error)[:400],
                    finished_at=state.now(), progress=None)


def _daily_running():
    with state.db() as connection:
        row = connection.execute(
            "SELECT id FROM web_tasks WHERE kind = 'daily' AND status IN ('queued', 'running')"
        ).fetchone()
    return row["id"] if row else None


def find_jobs():
    """Queue the full job search now (also what the 24-hour schedule runs): the sponsor lists,
    employer boards and job APIs, Job Bank, Workable, EURES and, with the UK among the
    candidate's countries, s1jobs. At most one search at a time."""
    from . import daily  # noqa: PLC0415

    busy = _daily_running()
    if busy:
        return busy  # one search at a time
    daily.save(last=state.now())
    countries = state.search_countries()
    first = add("daily")
    # the wider search: Workable's job site, and the job boards of employers on the official
    # sponsor lists (40 more checked each time, then every board found so far is read). Without
    # these a new install, on any computer, read only one or two employer boards.
    add("workable", "all", {"countries": None})
    add("eures", "all", {"countries": None})  # the EU's own job portal, flagged postings
    add("boards", "all", {"countries": None, "limit": 40})
    if "GB" in countries:
        add("s1jobs", "all", {})  # Scotland's own job site
    # Canada's Job Bank last: read only for someone looking in Canada, and the slowest read
    # (most of an hour on some computers). Searches run one at a time, so first it held up
    # every other country, and a search cut short found jobs in Canada only.
    if "CA" in countries:
        add("jobbank", "daily", {"pages": 1})
        # and the candidate's own kinds of role from employers open to applicants abroad
        add("jobbank", "roles", {"roles": True, "pages": 2})
    return first


def sent_total():
    with state.db() as connection:
        return connection.execute("SELECT COUNT(DISTINCT application_id) FROM application_outcomes "
                                  "WHERE status = 'submitted'").fetchone()[0]


def review_if_due():
    """Queue the weekly review of the CVs and letters when it is due (writer/review.py)."""
    from ..writer import review  # noqa: PLC0415

    total = sent_total()
    with state.db() as connection:  # a failed review (writer signed out, plan limit) waits a day
        last = connection.execute("SELECT status, created_at FROM web_tasks WHERE kind='review' "
                                  "ORDER BY created_at DESC LIMIT 1").fetchone()
    if last and (last["status"] in ("queued", "running") or last["status"] == "failed"
                 and last["created_at"] > state.now_minus(86400)):
        return None
    if review.due(state.folder(), total):
        return add("review", None, {"sent_total": total})
    return None


def _schedule(stop):
    """Every 24 hours, while the app is open: find new jobs."""
    from . import daily  # noqa: PLC0415

    stop.wait(60)  # let the app settle after a start
    while not stop.is_set():
        try:
            if daily.due():
                find_jobs()
        except Exception:  # noqa: BLE001, S110 - no candidate yet, or a locked file: next pass
            pass
        try:  # a weekly critical review of the CVs and letters, once five more were sent
            review_if_due()
        except Exception:  # noqa: BLE001, S110 - no candidate yet, or a locked file: next pass
            pass
        try:  # employer replies: read the inbox every half hour while something is waiting
            from . import inbox  # noqa: PLC0415

            if inbox.waiting() and inbox.due():
                inbox.check()
        except Exception:  # noqa: BLE001, S110
            pass
        stop.wait(300)


def start():
    hosts.forget_calls()  # notes left by a stopped or killed run would hold forms back
    stop = threading.Event()
    if os.environ.get("JA_HOLD_TASKS") == "1":  # tests of the whole app: queued, never run
        return stop
    threading.Thread(target=_schedule, args=(stop,), name="visaly-daily", daemon=True).start()
    thread = threading.Thread(target=worker, args=(stop,), name="visaly-worker", daemon=True)
    thread.start()
    threading.Thread(target=worker, args=(stop, "slow"), name="visaly-sources", daemon=True).start()
    threading.Thread(target=worker, args=(stop, "open"), name="visaly-open", daemon=True).start()
    threading.Thread(target=_warm, name="visaly-warm", daemon=True).start()
    return stop


def _warm():
    """Work out the Jobs page's batches once, soon after Visaly starts: the first time reads
    every job against the CV (about 15 s); later visits reuse it and take under a second."""
    time.sleep(5)
    try:
        from . import campaign  # noqa: PLC0415

        campaign.batches()
    except Exception:  # noqa: BLE001 - only a head start; the page works it out itself
        pass


def wake():
    """Let the worker look at the queue now (e.g. automatic sending was just turned on)."""
    _wake.set()
