import json
import time
from math import ceil
from pathlib import Path
from uuid import uuid4

from .inputs import compile_profile, digest, encode, read_job, read_object, text
from .market import skill_root
from .models import build_letter, build_models
from .render import publish
from .roles import resolve_family

LEASE_SECONDS = 15 * 60
MAX_ATTEMPTS = 3
APP_HARD_BUDGET = 9_000
OUTPUT_RESERVE = 600


def stage(connection, folder, path, sources):
    profile, files = compile_profile(read_object(path), Path(sources).resolve())
    fingerprint = digest(profile)
    source_dir = folder / "sources"
    source_dir.mkdir(mode=0o700, exist_ok=True)
    for sha256, content in files.values():
        copy = source_dir / sha256
        if not copy.exists():
            temporary = source_dir / f".{uuid4().hex}"
            try:
                with temporary.open("xb") as handle:
                    handle.write(content)
                temporary.rename(copy)
            finally:
                temporary.unlink(missing_ok=True)
    review = folder / "confirm"
    review.mkdir(mode=0o700, exist_ok=True)
    sheet = review / f"{fingerprint}.json"
    if not sheet.exists():
        temporary = review / f".{uuid4().hex}"
        try:
            temporary.write_text(json.dumps(profile, ensure_ascii=False, indent=2) + "\n", "utf-8")
            temporary.rename(sheet)
        finally:
            temporary.unlink(missing_ok=True)
    connection.execute(
        "INSERT OR IGNORE INTO profile_revisions(digest, profile_json) VALUES (?, ?)",
        (fingerprint, encode(profile)),
    )
    return {"digest": fingerprint, "review_file": str(sheet)}


def confirm(connection, fingerprint):
    row = connection.execute(
        "SELECT confirmed_at FROM profile_revisions WHERE digest = ?",
        (fingerprint,),
    ).fetchone()
    if not row:
        raise ValueError("Unknown profile digest. Stage and review the profile first.")
    if row["confirmed_at"] is None:
        connection.execute(
            "UPDATE profile_revisions SET confirmed_at = ? WHERE digest = ?",
            (str(time.time_ns()), fingerprint),
        )
    return {"digest": fingerprint, "confirmed": True}


def import_job(connection, path):
    return store_job(connection, read_job(read_object(path)))


def store_job(connection, job):
    job_id = "J-" + digest([job["source"], job["external_id"]])[:16]
    content_hash = digest(job)
    old = connection.execute("SELECT content_hash FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if old and old["content_hash"] != content_hash:
        raise ValueError(
            "This job ID already exists with different content. Use a new revision ID."
        )
    family, _ = resolve_family(job["title"])
    connection.execute(
        "INSERT INTO jobs(id, source, external_id, content_hash, job_json, role_family) "
        "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET role_family=excluded.role_family",
        (job_id, job["source"], job["external_id"], content_hash, encode(job), family),
    )
    return {"job_id": job_id, "existing": bool(old)}


def confirmed_profile(connection):
    return connection.execute(
        "SELECT * FROM profile_revisions WHERE confirmed_at IS NOT NULL "
        "ORDER BY confirmed_at DESC, rowid DESC LIMIT 1",
    ).fetchone()


COUNTRY_NAMES = {
    "CA": "Canada",
    "IE": "Ireland",
    "GB": "the United Kingdom",
    "NL": "the Netherlands",
    "FI": "Finland",
    "FR": "France",
    "IT": "Italy",
    "CH": "Switzerland",
    "DE": "Germany",
    "SE": "Sweden",
    "NO": "Norway",
    "DK": "Denmark",
    "LU": "Luxembourg",
    "PT": "Portugal",
    "AE": "the United Arab Emirates",
    "SA": "Saudi Arabia",
    "QA": "Qatar",
    "KW": "Kuwait",
    "OM": "Oman",
    "BH": "Bahrain",

    "AU": "Australia",
    "US": "the United States",
}


def relocation_line(connection, job):
    """One factual sentence on relocation and permits, from the candidate's own answers."""
    from . import policy

    path = connection.execute("PRAGMA database_list").fetchone()["file"]
    if not path:
        return None
    settings = policy.load(Path(path).parent).get("relocation") or {}
    if not settings.get("needs_sponsorship"):
        return None
    country = COUNTRY_NAMES.get(job.get("country", ""), job.get("country", ""))
    city = job.get("city") or ""
    place = country if not city or city.casefold() in country.casefold() else f"{city}, {country}"
    move = (
        "Willing to relocate to" if settings.get("willing_to_relocate", True) else "Seeking work in"
    )
    return f"{move} {place}; will need an employer-sponsored work permit."


def support_line(folder, job):
    """The candidate's own standing sentences on helping the employer through sponsorship (and,
    for Canada, references from Canada-based companies). Added after the relocation line."""
    import json

    said = {}
    for path in (folder / "onboarding" / "sources" / "onboarding-answers.json",
                 folder / "answers.json"):
        if path.is_file():
            said.update(json.loads(path.read_text("utf-8")))
    parts = [_sentence(said.get("sponsorship_support"), "On sponsorship")]
    if job.get("country", "").upper() == "CA":
        parts.append(_sentence(said.get("canada_references"), "References in Canada"))
    return " ".join(p for p in parts if p) or None


def _sentence(text, topic):
    """The candidate's own words as a sentence a reader can follow. A full sentence ("I can
    provide Canadian references.") stands as written; a note ("Renesis Tech Inc.", "Willing to
    provide all the support") is said under its topic and closed, so two notes side by side
    never read as one wrong sentence ("...all the support Renesis Tech Inc.")."""
    text = " ".join(str(text or "").split())
    if not text:
        return None
    first = text.split(" ", 1)[0]
    if first in ("I", "I'm", "I’m", "My", "We", "Our") and len(text.split()) >= 4:
        return text if text[-1] in ".!?" else text + "."
    text = text[0].upper() + text[1:]
    return f"{topic}: {text}" + ("" if text[-1] in ".!?" else ".")


def prepare(connection, job_id):
    profile = confirmed_profile(connection)
    if not profile:
        raise ValueError("Stage and confirm a compiled profile before preparing a job.")
    job = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if not job:
        raise ValueError("Unknown job ID. Import a structured job first.")
    application = "APP-" + digest([job_id, profile["digest"]])[:16]
    task_id = "T-" + application[4:]
    existing = connection.execute(
        "SELECT state FROM applications WHERE id = ?", (application,)
    ).fetchone()
    if existing:
        return {"application_id": application, "task_id": task_id, "state": existing["state"]}
    job_data = json.loads(job["job_json"])
    if not job_data.get("apply_url"):
        raise ValueError(
            "NO_LIVE_POSTING: documents are only drafted for a vacancy with a verified, live "
            "application link."
        )
    candidate = json.loads(profile["profile_json"])
    line = relocation_line(connection, job_data)
    if line:
        candidate["relocation_line"] = line
    model, brief = build_models(candidate, job_data)
    payload = encode(brief)
    if len(payload.encode()) > 6144:
        raise ValueError("The letter brief exceeds its 6 KB limit. Shorten extracted requirements.")
    connection.execute(
        "INSERT INTO applications(id, job_id, profile_digest, state, model_json) "
        "VALUES (?, ?, ?, 'qualified', ?)",
        (application, job_id, profile["digest"], encode(model)),
    )
    connection.execute(
        "INSERT INTO tasks(id, type, application_id, payload_json, status) "
        "VALUES (?, 'write_letter', ?, ?, 'queued')",
        (task_id, application, payload),
    )
    return {"application_id": application, "task_id": task_id, "state": "qualified"}


def park(connection, task, reason):
    connection.execute(
        "UPDATE tasks SET status = 'failed', lease_id = NULL, leased_until = NULL WHERE id = ?",
        (task["id"],),
    )
    connection.execute(
        "UPDATE applications SET state = 'parked', park_reason = ? WHERE id = ?",
        (reason, task["application_id"]),
    )


def ledger(connection, task_id=None):
    return dict(
        connection.execute(
            "SELECT COALESCE(SUM(est_in), 0) AS est_in, COALESCE(SUM(est_out), 0) AS est_out "
            "FROM token_ledger WHERE (? IS NULL OR task_id = ?)",
            (task_id, task_id),
        ).fetchone()
    )


def estimate(content):
    return ceil(len(content) / 4)


def lease(connection):
    now = int(time.time())
    expired = connection.execute(
        "SELECT * FROM tasks WHERE status = 'leased' AND leased_until <= ?",
        (now,),
    ).fetchall()
    for task in expired:
        if task["attempts"] >= MAX_ATTEMPTS:
            park(connection, task, "TASK_FAILED:write_letter")
        else:
            connection.execute(
                "UPDATE tasks SET status = 'queued', lease_id = NULL, leased_until = NULL "
                "WHERE id = ?",
                (task["id"],),
            )
    queued = connection.execute(
        "SELECT * FROM tasks WHERE status = 'queued' ORDER BY rowid"
    ).fetchall()
    parked_for_budget = False
    for task in queued:
        prompt = skill_root() / "prompts/write_letter.md"
        cost = estimate(prompt.read_text("utf-8") + task["payload_json"])
        if sum(ledger(connection, task["id"]).values()) + cost + OUTPUT_RESERVE > APP_HARD_BUDGET:
            park(connection, task, "BUDGET_APP")
            parked_for_budget = True
            continue
        lease_id = uuid4().hex
        connection.execute(
            "UPDATE tasks SET status = 'leased', attempts = attempts + 1, lease_id = ?, "
            "leased_until = ? WHERE id = ?",
            (lease_id, now + LEASE_SECONDS, task["id"]),
        )
        connection.execute(
            "INSERT INTO token_ledger(task_id, at, est_in, est_out) VALUES (?, ?, ?, 0)",
            (task["id"], now, cost),
        )
        return 0, {
            "task_id": task["id"],
            "lease_id": lease_id,
            "type": task["type"],
            "prompt_file": str(prompt),
            "payload": json.loads(task["payload_json"]),
            "limits": {"max_output_tokens": OUTPUT_RESERVE},
        }
    return (4, {"status": "budget_reached"}) if parked_for_budget else (3, {"status": "empty"})


def checked_lease(connection, task_id, lease_id):
    task = connection.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if not task:
        raise ValueError("Unknown task.")
    if task["status"] == "done":
        return task
    if (
        task["status"] != "leased"
        or task["lease_id"] != lease_id
        or task["leased_until"] <= time.time()
    ):
        raise ValueError("Task lease is stale. Run ja next to lease available work.")
    return task


def complete(connection, folder, task_id, lease_id, result):
    task = checked_lease(connection, task_id, lease_id)
    app_id = task["application_id"]
    document_path = folder / "applications" / app_id
    if task["status"] == "done":
        if task["result_json"] != encode(result):
            raise ValueError("This task was already completed with a different result.")
        return 0, {"application_id": app_id, "state": "docs_ready", "documents": str(document_path)}
    output = estimate(encode(result))
    connection.execute(
        "INSERT INTO token_ledger(task_id, at, est_in, est_out) VALUES (?, ?, 0, ?)",
        (task_id, int(time.time()), output),
    )
    if sum(ledger(connection, task_id).values()) > APP_HARD_BUDGET:
        park(connection, task, "BUDGET_APP")
        return 4, {"application_id": app_id, "state": "parked", "reason": "BUDGET_APP"}
    if output > OUTPUT_RESERVE:
        return 2, {"error": f"Letter result exceeds the {OUTPUT_RESERVE}-token estimate limit."}
    data = connection.execute(
        "SELECT applications.model_json, jobs.job_json, profile_revisions.profile_json "
        "FROM applications JOIN jobs ON jobs.id = applications.job_id "
        "JOIN profile_revisions ON profile_revisions.digest = applications.profile_digest "
        "WHERE applications.id = ?",
        (app_id,),
    ).fetchone()
    model = json.loads(data["model_json"])
    try:
        letter = build_letter(
            model,
            json.loads(data["job_json"]),
            json.loads(data["profile_json"]),
            json.loads(task["payload_json"]),
            result,
        )
    except (ValueError, TypeError) as error:
        return 2, {"error": str(error)}
    document_path = publish(folder, app_id, {"cv": model["cv"], "letter": letter})
    connection.execute(
        "UPDATE tasks SET status = 'done', lease_id = NULL, leased_until = NULL, result_json = ? "
        "WHERE id = ?",
        (encode(result), task_id),
    )
    connection.execute("UPDATE applications SET state = 'docs_ready' WHERE id = ?", (app_id,))
    return 0, {"application_id": app_id, "state": "docs_ready", "documents": str(document_path)}


def fail(connection, task_id, lease_id, reason):
    task = checked_lease(connection, task_id, lease_id)
    if task["status"] == "done":
        raise ValueError("Task is already complete.")
    text(reason, "Failure reason", 200)
    park(connection, task, "TASK_FAILED:write_letter")
    return {
        "application_id": task["application_id"],
        "state": "parked",
        "reason": "TASK_FAILED:write_letter",
    }


def status(connection):
    return {
        "profiles": [
            dict(row)
            for row in connection.execute("SELECT digest, confirmed_at FROM profile_revisions")
        ],
        "applications": [
            dict(row)
            for row in connection.execute(
                "SELECT id, job_id, state, park_reason FROM applications ORDER BY rowid",
            )
        ],
        "tokens": ledger(connection),
    }
