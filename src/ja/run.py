"""Unattended daily cycle: discover → extract → prepare → write letters → submit.

Model calls go through `hosts.ask` and are made outside database transactions, so a slow
host never holds the candidate database lock.
"""

import imaplib
import json
import os
import sqlite3
import sys
from datetime import date, datetime
from datetime import time as clock
from pathlib import Path

from . import (
    boards,
    digest,
    discovery,
    hosts,
    mail,
    policy,
    screening,
    sponsors,
    tracking,
    workflow,
)
from .db import transaction
from .inputs import encode, read_object

BATCH = 5
# Countries with official employer lists Rolecraft can turn into job sources (docs/PATHWAYS.md).
DEFAULT_COUNTRIES = ("CA", "IE", "GB", "NL", "FI")
DESCRIPTION_LIMIT = 6000
EXTRACTION_FIELDS = (
    "requirements",
    "hiring_problem",
    "languages_required",
    "accepts_english",
    "english_only",
    "client_facing",
    "public_sector_form",
    "recipient",
    "reference",
)


def paused(folder):
    return (folder / "PAUSED").exists()


def set_paused(folder, value):
    flag = folder / "PAUSED"
    if value:
        flag.touch(mode=0o600, exist_ok=True)
    else:
        flag.unlink(missing_ok=True)
    return {"paused": value}


def event(connection, kind, ref=None, detail=None):
    connection.execute(
        "INSERT INTO run_events(at, kind, ref, detail) VALUES (?, ?, ?, ?)",
        (datetime.now().isoformat(timespec="seconds"), kind, ref, detail),
    )


def local_day(at):
    """The day on this computer's clock of a stored time. Outcomes are kept in UTC, run events
    in this computer's time (no zone), model calls as seconds: an application sent at 01:00 in
    Karachi is sent "today" there, though it is still yesterday in UTC."""
    from datetime import datetime  # noqa: PLC0415

    try:
        if isinstance(at, (int, float)):
            return datetime.fromtimestamp(at).date()
        when = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
    except (ValueError, OverflowError, OSError):
        return None
    return when.astimezone().date() if when.tzinfo else when.date()


def happened_today(connection, kind, today):
    """How many `kind` events happened on `today` by this computer's clock."""
    from datetime import timedelta  # noqa: PLC0415

    rows = connection.execute(
        "SELECT at FROM run_events WHERE kind = ? AND at >= ?",
        (kind, (today - timedelta(days=2)).isoformat()),
    ).fetchall()
    return sum(local_day(row[0]) == today for row in rows)


def logger(folder):
    def log(kind, ref, host, tier, est_in, est_out, outcome):
        with transaction(folder) as connection:
            hosts.record(connection, kind, ref, host, tier, est_in, est_out, outcome)

    return log


def schedule_of(settings):
    schedule = settings.get("schedule", {})
    return {
        "daily_at": schedule.get("daily_at", "07:00"),
        "slots": schedule.get("slots", ["08:00", "13:00", "18:00"]),
        "max_per_day": int(schedule.get("max_per_day", 30)),
        "per_slot": int(schedule.get("per_slot", 10)),
    }


def job_id_for(source, external_id):
    from .inputs import digest

    return "J-" + digest([source, external_id])[:16]


# ---------------------------------------------------------------------------
# Daily R&D: discovery, shortlist, extraction, preparation (no letters yet)
# ---------------------------------------------------------------------------


def note(message):
    """Progress for whoever is watching; stdout stays machine-readable JSON."""
    if not os.environ.get("JA_QUIET"):
        print(f"[rolecraft] {message}", file=sys.stderr, flush=True)


def search(folder, summary, discovery_settings, seeds_path, settings, host, invoker):
    if discovery_settings.get("sponsor_registers", True):
        note("Refreshing official employer and sponsor lists...")
        summary["registers"] = sponsors.refresh()
        discovery.register_evidence.cache_clear()
    if settings.get("mailbox"):
        try:
            summary["mail"] = mail.check(folder, host=host, invoker=invoker)
        except (ValueError, OSError, imaplib.IMAP4.error, sqlite3.Error) as error:
            summary["mail"] = {"status": "error", "error": str(error)[:200]}
    seeds = read_object(Path(seeds_path).expanduser()).get("boards") if seeds_path else []
    if discovery_settings.get("employer_boards", True):
        countries = discovery_settings.get("countries", DEFAULT_COUNTRIES)
        try:
            note("Checking listed employers for public job boards (slow on purpose)...")
            summary["boards"] = boards.build(
                countries, limit=int(discovery_settings.get("board_checks_per_day", 20)),
                places=policy.load(folder).get("targets", {}).get("cities") or [],
            )
            known = {(seed.get("adapter"), seed.get("board")) for seed in seeds}
            seeds = seeds + [
                seed
                for seed in boards.seeds(countries)
                if (seed["adapter"], seed["board"]) not in known
            ]
        except (sqlite3.Error, OSError, ValueError) as error:
            summary["boards"] = {"status": "error", "error": str(error)[:200]}
    if seeds:
        with transaction(folder) as connection:
            state = discovery.states(connection)
        note(f"Reading {len(seeds)} job boards...")
        batches = list(discovery.fetch_batches(seeds, state))
        with transaction(folder) as connection:
            summary["discovered"] = discovery.persist(connection, batches)
    with transaction(folder) as connection:
        event(connection, "discovery_done", None)


def daily(folder, *, host, settings, invoker=hosts.invoke, today=None):
    today = today or date.today()
    summary = {"discovered": [], "extracted": 0, "prepared": 0, "skipped": [], "limit": False}
    discovery_settings = settings.get("discovery", {})
    seeds_path = discovery_settings.get("seeds")
    with transaction(folder) as connection:
        searched = happened_today(connection, "discovery_done", today)
    if searched:
        # A rerun the same day (e.g. after the session answered a task) skips straight to ranking.
        note("Job search already ran today; continuing with ranking and documents.")
    else:
        search(folder, summary, discovery_settings, seeds_path, settings, host, invoker)
    limit = schedule_of(settings)["max_per_day"] * 2
    with transaction(folder) as connection:
        revision = workflow.confirmed_profile(connection)
        profile = json.loads(revision["profile_json"]) if revision else None
        picks = discovery.shortlist(
            connection,
            allow_unspecified=bool(discovery_settings.get("allow_unspecified", False)),
            limit=limit,
            candidate=profile,
            remote_only=bool(discovery_settings.get("remote_only", False)),
            roles_only=bool(discovery_settings.get("roles_only", True)),
            remote_market=discovery_settings.get("remote_market"),
        )["vacancies"]
        pending = []
        for item in picks:
            row, data = discovery.vacancy(connection, item["vacancy_id"])
            external = f"{item['vacancy_id']}-{row['content_hash'][:12]}"
            if connection.execute(
                "SELECT 1 FROM jobs WHERE id = ?", (job_id_for(data["source"], external),)
            ).fetchone():
                continue
            if happened_today(connection, f"extract_failed:{item['vacancy_id']}", today):
                continue
            pending.append(
                {
                    "vacancy_id": item["vacancy_id"],
                    "title": data["title"],
                    "company": data["company"],
                    "location": item["location"],
                    "text": data["description"][:DESCRIPTION_LIMIT],
                }
            )
    log = logger(folder)
    if pending:
        note(f"Reading requirements for {len(pending)} new jobs...")
    for start in range(0, len(pending), BATCH):
        batch = pending[start : start + BATCH]
        wanted = [item["vacancy_id"] for item in batch]

        def validate(result, wanted=wanted):
            jobs = result.get("jobs")
            if not isinstance(jobs, list) or [j.get("vacancy_id") for j in jobs] != wanted:
                raise ValueError(f"Return exactly one entry per vacancy, in order: {wanted}.")
            checked = []
            with transaction(folder) as connection:
                for entry in jobs:
                    fields = {k: entry[k] for k in EXTRACTION_FIELDS if entry.get(k) is not None}
                    fields["letter_date"] = today.isoformat()
                    try:
                        checked.append(discovery.enrich(connection, entry["vacancy_id"], fields))
                    except (ValueError, TypeError) as error:
                        raise ValueError(f"{entry['vacancy_id']}: {error}") from error
            return checked

        try:
            jobs, _tier = hosts.ask(
                "extract_job",
                {"vacancies": batch},
                validate,
                host=host,
                ref=",".join(wanted),
                log=log,
                invoker=invoker,
            )
        except hosts.HostLimit:
            summary["limit"] = True
            break
        except hosts.HostError as error:
            summary["host_error"] = str(error)[:200]
            break
        except hosts.TaskFailed as error:
            with transaction(folder) as connection:
                for vacancy_id in wanted:
                    event(connection, f"extract_failed:{vacancy_id}", vacancy_id, str(error)[:300])
            summary["skipped"] += [{"vacancy_id": v, "reason": "EXTRACT_FAILED"} for v in wanted]
            continue
        summary["extracted"] += len(jobs)
        with transaction(folder) as connection:
            for job in jobs:
                stored = workflow.store_job(connection, job)
                try:
                    workflow.prepare(connection, stored["job_id"])
                    summary["prepared"] += 1
                except ValueError as error:
                    reason = str(error).split(":", 1)[0][:60]
                    event(connection, "prepare_skipped", stored["job_id"], str(error)[:300])
                    summary["skipped"].append({"job_id": stored["job_id"], "reason": reason})
    with transaction(folder) as connection:
        event(connection, "daily_done", None, encode(summary))
    return summary


# ---------------------------------------------------------------------------
# Submission slot: write letters and submit, within the slot quota
# ---------------------------------------------------------------------------


def quota(connection, folder, settings, today):
    """Applications this slot may complete: the adaptive slot size, capped by the daily limit.

    In auto mode the count is submissions; in review mode it is documents made ready.
    """
    schedule = schedule_of(settings)
    counted = "submitted" if policy.auto_submit_enabled(folder) else "docs_ready"
    done_today = happened_today(connection, counted, today)
    per_slot = int(settings.get("_adaptive", {}).get("per_slot", schedule["per_slot"]))
    return max(0, min(per_slot, schedule["max_per_day"] - done_today))


def write_letter(folder, host, invoker):
    """Lease one queued letter task, answer it on the routed tier, and complete it."""
    with transaction(folder) as connection:
        code, task = workflow.lease(connection)
    if code != 0:
        return None
    log = logger(folder)

    def validate(result):
        with transaction(folder) as connection:
            status, outcome = workflow.complete(
                connection, folder, task["task_id"], task["lease_id"], result
            )
            if status == 2:
                raise ValueError(outcome["error"])
            return outcome

    try:
        outcome, tier = hosts.ask(
            "write_letter",
            task["payload"],
            validate,
            host=host,
            ref=task["task_id"],
            log=log,
            invoker=invoker,
        )
    except hosts.TaskFailed as error:
        with transaction(folder) as connection:
            workflow.fail(connection, task["task_id"], task["lease_id"], str(error)[:200])
        return {"task_id": task["task_id"], "state": "parked", "reason": "TASK_FAILED:write_letter"}
    return {**outcome, "tier": tier}


def submit(folder, app_id, today, submitter, *, host=None, invoker=hosts.invoke):
    """Submit one application. Form questions are answered live by the screening engine."""
    with transaction(folder) as connection:
        package = tracking.ready_package(connection, folder, app_id)
    package = {**package, "candidate_folder": str(folder)}
    answers = screening.resolver_for(folder, app_id, host=host, invoker=invoker)

    def begin(review_digest):
        with transaction(folder) as connection:
            tracking.begin_submission(connection, app_id, review_digest)

    def finish(observation):
        with transaction(folder) as connection:
            return tracking.finish_submission(connection, folder, app_id, observation)

    try:
        return submitter(package, answers, None, begin, finish)
    except ValueError as error:
        if str(error).startswith("CAPTCHA_REFUSED"):  # the employer said no: nothing was sent
            with transaction(folder) as connection:
                connection.execute("DELETE FROM submission_attempts WHERE application_id = ? "
                                   "AND state = 'started'", (app_id,))
        raise _parked(answers, error)  # noqa: B904 - the cause is kept on the new error
    except RuntimeError as error:
        raise _parked(answers, error)  # noqa: B904


def _parked(answers, error):
    """The questions Visaly could not answer, when they are why the send stopped."""
    parked = (answers.report or {}).get("parked") or []
    if not parked:
        return error
    reasons = ", ".join(sorted({item["reason"] for item in parked}))
    labels = "; ".join(item["label"] for item in parked)
    stop = ValueError(f"{reasons}: {labels[:200]}")
    stop.questions = [item["label"] for item in parked]  # the dashboard asks these
    stop.__cause__ = error
    return stop


def default_submitter(package, answers, approved, begin, finish):
    """Dedicated adapter for Greenhouse, Lever and Ashby; the generic walker for the rest."""
    from .applylinks import resolve
    from .forms import route_generic
    from .portal import portal_vendor, route_application
    from .render import chromium_override

    package = {**package, "apply_url": resolve(package.get("apply_url"), package.get("company"))}

    try:
        portal_vendor(package.get("apply_url") or "")
    except ValueError:
        return route_generic(package, answers, approved, chromium_override(), begin, finish)
    return route_application(package, answers, approved, chromium_override(), begin, finish)


READY_SQL = (
    "SELECT a.id FROM applications a WHERE a.state = 'docs_ready' "
    "AND (a.park_reason IS NULL OR a.park_reason NOT LIKE 'DISMISSED%') "  # set aside by the candidate
    "AND NOT EXISTS (SELECT 1 FROM run_events e WHERE e.ref = a.id "
    "AND e.kind IN ('submitted', 'submit_blocked', 'submit_uncertain') "
    "AND e.id > COALESCE((SELECT MAX(r.id) FROM run_events r WHERE r.ref = a.id "
    "AND r.kind = 'submit_retry'), 0)) "
    "AND NOT EXISTS (SELECT 1 FROM application_outcomes o WHERE o.application_id = a.id) "
    "ORDER BY a.rowid"
)


def ready_to_submit(folder):
    with transaction(folder) as connection:
        return [row["id"] for row in connection.execute(READY_SQL)]


def slot(folder, *, host, settings, invoker=hosts.invoke, submitter=default_submitter, today=None):
    """One submission slot.

    Review mode: write up to `quota` letters and stop at docs_ready.
    Auto mode: top up ready applications to `quota` with new letters, then submit `quota`.
    """
    today = today or date.today()
    auto = policy.auto_submit_enabled(folder)
    summary = {"letters": 0, "submitted": 0, "blocked": [], "parked": [], "limit": False}
    with transaction(folder) as connection:
        allowed = quota(connection, folder, settings, today)
    to_write = max(0, allowed - len(ready_to_submit(folder))) if auto else allowed
    while to_write > 0 and not paused(folder):
        note("Writing a cover letter...")
        try:
            outcome = write_letter(folder, host, invoker)
        except hosts.HostLimit:
            summary["limit"] = True
            break
        except hosts.HostError as error:
            summary["parked"].append({"reason": "HOST_ERROR", "detail": str(error)[:200]})
            break
        if outcome is None:
            break
        if outcome.get("state") != "docs_ready":
            summary["parked"].append(outcome)
            continue
        summary["letters"] += 1
        to_write -= 1
        with transaction(folder) as connection:
            event(connection, "docs_ready", outcome["application_id"])
    if auto:
        for app_id in ready_to_submit(folder)[:allowed]:
            if paused(folder):
                break
            note(f"Submitting {app_id}...")
            try:
                result = submit(folder, app_id, today, submitter, host=host, invoker=invoker)
            except (ValueError, RuntimeError) as error:
                with transaction(folder) as connection:
                    event(connection, "submit_blocked", app_id, str(error)[:300])
                summary["blocked"].append({"application_id": app_id, "reason": str(error)[:120]})
                continue
            kind = "submitted" if result.get("state") == "submitted" else "submit_uncertain"
            with transaction(folder) as connection:
                event(connection, kind, app_id, encode(result)[:500])
            summary["submitted"] += kind == "submitted"
    if host == hosts.SESSION:
        summary["for_session"] = session_forms(folder)
    adapt(folder, settings, summary)
    with transaction(folder) as connection:
        event(connection, "slot_done", None, encode(summary))
    return summary


# Forms the code could not finish but an agent in a browser can; bot checks, sign-ins,
# redirects and uncertain submissions stay with the candidate.
SESSION_FORM_CODES = (
    "FORM_AMBIGUOUS",
    "FORM_INCOMPLETE",
    "FORM_TOO_LONG",
    "FORM_UNAVAILABLE",
    "FORM_VALIDATION",
    "Portal run could not finish",
)


def session_forms(folder):
    """Blocked applications the invoking session may finish in its own browser."""
    found = []
    with transaction(folder) as connection:
        rows = connection.execute(
            "SELECT a.id, e.kind, e.detail FROM applications a "
            "JOIN run_events e ON e.id = (SELECT MAX(r.id) FROM run_events r WHERE r.ref = a.id "
            "AND r.kind IN ('submitted', 'submit_blocked', 'submit_uncertain', 'submit_retry')) "
            "WHERE a.state = 'docs_ready' AND NOT EXISTS "
            "(SELECT 1 FROM application_outcomes o WHERE o.application_id = a.id) ORDER BY a.rowid"
        ).fetchall()
        for row in rows:
            app_id, last = row["id"], row
            if last["kind"] != "submit_blocked" or not str(last["detail"] or "").startswith(
                SESSION_FORM_CODES
            ):
                continue
            package = tracking.ready_package(connection, folder, app_id)
            found.append(
                {
                    **package,
                    "reason": str(last["detail"])[:200],
                    "next": (
                        "Open apply_url in the built-in browser and fill it only from the "
                        "confirmed profile, the saved answers and these documents. Stop for a "
                        "CAPTCHA, a sign-in or anything not in the profile. After a visible "
                        "confirmation, run: ja application record "
                        f"{app_id} --status submitted --observed '<confirmation text>'"
                    ),
                }
            )
    return found


def adapt(folder, settings, summary):
    """Halve the slot size after a usage-limit hit; restore it after three clean slots."""
    data = policy.load(folder)
    base = schedule_of(settings)["per_slot"]
    state = data.setdefault("_adaptive", {"per_slot": base, "clean": 0})
    if summary["limit"]:
        state.update(per_slot=max(1, int(state.get("per_slot", base)) // 2), clean=0)
    else:
        state["clean"] = int(state.get("clean", 0)) + 1
        if state["clean"] >= 3:
            state.update(per_slot=base, clean=0)
    policy.save(folder, data)


# ---------------------------------------------------------------------------
# Entry point used by `ja run` and the scheduler
# ---------------------------------------------------------------------------


def due_slots(connection, slots, now):
    done = happened_today(connection, "slot_done", now.date())
    passed = sum(clock.fromisoformat(value) <= now.time() for value in slots)
    return max(0, passed - done)


def run(
    folder,
    *,
    phase="auto",
    host=None,
    invoker=hosts.invoke,
    submitter=default_submitter,
    now=None,
):
    """Run whatever is due. `phase`: auto (scheduler), daily, slot, or all."""
    now = now or datetime.now()
    if paused(folder):
        return {"status": "paused"}
    settings = policy.load(folder)
    host = host or settings.get("host", "auto")
    if invoker is hosts.invoke:
        host = hosts.detect_host(host)
    elif host == "auto":
        host = "claude"
    schedule = schedule_of(settings)
    with transaction(folder) as connection:
        if phase == "auto":
            daily_needed = (
                not happened_today(connection, "daily_done", now.date())
                and clock.fromisoformat(schedule["daily_at"]) <= now.time()
            )
            slot_needed = due_slots(connection, schedule["slots"], now) > 0
        else:
            daily_needed = phase in ("daily", "all")
            slot_needed = phase in ("slot", "all")
    result = {"host": host, "daily": None, "slot": None}
    if daily_needed:
        result["daily"] = daily(
            folder, host=host, settings=settings, invoker=invoker, today=now.date()
        )
        if settings.get("digest", {}).get("enabled", True):
            result["digest"] = digest.build(
                folder, now=now, send_notification=settings.get("digest", {}).get("notify", False)
            )
    if slot_needed and not paused(folder):
        result["slot"] = slot(
            folder,
            host=host,
            settings=policy.load(folder),
            invoker=invoker,
            submitter=submitter,
            today=now.date(),
        )
    return result


def retry(folder, app_id):
    """Put a skipped or uncertain application back in the submission queue."""
    with transaction(folder) as connection:
        row = connection.execute(
            "SELECT state FROM applications WHERE id = ?", (app_id,)
        ).fetchone()
        if not row or row["state"] != "docs_ready":
            raise ValueError("Only applications with finished documents can be retried.")
        if connection.execute(
            "SELECT 1 FROM application_outcomes WHERE application_id = ?", (app_id,)
        ).fetchone():
            raise ValueError("This application is already on record as submitted.")
        event(connection, "submit_retry", app_id)
    return {"application_id": app_id, "queued": True}


def usage(connection):
    rows = connection.execute(
        "SELECT tier, outcome, COUNT(*) AS calls, SUM(est_in) AS est_in, SUM(est_out) AS est_out "
        "FROM agent_calls GROUP BY tier, outcome ORDER BY tier"
    ).fetchall()
    return [dict(row) for row in rows]
