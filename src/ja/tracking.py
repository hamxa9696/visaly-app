import hashlib
import json
import re
from collections import Counter

from .discovery import canonical_url, now
from .inputs import encode, text

OUTCOMES = (
    "submitted",
    "acknowledged",
    "assessment",
    "interview",
    "offer",
    "rejected",
    "withdrawn",
)
ATTACHMENTS = ("cv.pdf", "cv.docx", "letter.pdf", "letter.docx")


def application(connection, app_id):
    row = connection.execute(
        "SELECT a.id, a.state, j.job_json FROM applications AS a "
        "JOIN jobs AS j ON j.id = a.job_id WHERE a.id = ?",
        (app_id,),
    ).fetchone()
    if row is None:
        raise ValueError("Unknown application ID.")
    return row, json.loads(row["job_json"])


def ready_package(connection, folder, app_id):
    row, job = application(connection, app_id)
    if row["state"] != "docs_ready":
        raise ValueError("Finish the application documents first.")
    root = folder / "applications" / app_id
    files = []
    for name in ATTACHMENTS:
        path = root / name
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"Application document is missing: {name}")
        files.append({"file": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    return {
        "application_id": app_id,
        "title": job["title"],
        "company": job["company"],
        "apply_url": job.get("apply_url"),
        "country": job.get("country"),
        "city": job.get("city"),
        "region": job.get("region"),
        "documents": files,
    }


def record_outcome(connection, folder, app_id, status, reference, observed):
    if status not in OUTCOMES:
        raise ValueError("Unknown application outcome.")
    observation = text(observed, "Observed confirmation or employer reply", 1500)
    reference = text(reference, "Employer reference", 120) if reference else None
    row, job = application(connection, app_id)
    if row["state"] != "docs_ready":
        raise ValueError("Finish the application documents before recording an external outcome.")
    if not job.get("apply_url"):
        raise ValueError("Record outcomes against an application with a verified apply URL.")
    prior = connection.execute(
        "SELECT status, reference, evidence_json FROM application_outcomes "
        "WHERE application_id = ? ORDER BY id",
        (app_id,),
    ).fetchall()
    evidence = encode({"observed": observation})
    if any(event["status"] == status and event["evidence_json"] == evidence for event in prior):
        return {"application_id": app_id, "status": status, "existing": True}

    if status == "submitted":
        if prior:
            raise ValueError("This application already has a recorded submission.")
        others = connection.execute(
            "SELECT j.job_json FROM application_outcomes AS o "
            "JOIN applications AS a ON a.id=o.application_id JOIN jobs AS j ON j.id=a.job_id "
            "WHERE o.status='submitted'",
        ).fetchall()
        target = canonical_url(job["apply_url"])
        if any(
            canonical_url(json.loads(other["job_json"])["apply_url"]) == target for other in others
        ):
            raise ValueError("A submission to this vacancy is already on record.")
        ready_package(connection, folder, app_id)
    elif not prior:
        raise ValueError("Record the observed submission before adding a later outcome.")
    elif prior[-1]["status"] in {"offer", "rejected", "withdrawn"}:
        raise ValueError("This application already has a recorded terminal outcome.")

    connection.execute(
        "INSERT INTO application_outcomes(application_id, status, at, reference, evidence_json) "
        "VALUES (?, ?, ?, ?, ?)",
        (app_id, status, now(), reference, evidence),
    )
    return {"application_id": app_id, "status": status, "existing": False}


def take_back_self_report(connection, app_id):
    """The candidate marked an application sent by hand and it had not gone through: remove
    that mark. Only a lone submission with nothing from the employer (no reference, no
    confirmation text, no later reply) can be taken back; real evidence stays."""
    rows = connection.execute(
        "SELECT id, status, reference, evidence_json FROM application_outcomes "
        "WHERE application_id = ? ORDER BY id", (app_id,)).fetchall()
    if not rows:
        return {"application_id": app_id, "removed": False}
    try:
        evidence = json.loads(rows[0]["evidence_json"] or "{}")
    except (TypeError, ValueError):  # unreadable: not a mark by hand, so it stays as sent
        evidence = {}
    observed = str((evidence if isinstance(evidence, dict) else {}).get("observed", ""))
    # marked by hand, or an email Visaly handed to the mail program: neither is the employer's
    # own word, and an email can stay unsent in the mail program's Outbox
    stamped = re.fullmatch(r"\d{4}-\d\d-\d\dT[\d:.+Z-]+", observed.strip()) \
        or observed.startswith("Emailed to ")
    if len(rows) != 1 or rows[0]["status"] != "submitted" or rows[0]["reference"] or not stamped:
        raise ValueError("This one has the employer's own confirmation or a later reply on "
                         "record, so it stays as sent.")
    connection.execute("DELETE FROM application_outcomes WHERE id = ?", (rows[0]["id"],))
    connection.execute("DELETE FROM submission_attempts WHERE application_id = ? AND "
                       "state = 'uncertain'", (app_id,))
    return {"application_id": app_id, "removed": True}


def report(connection):
    rows = connection.execute(
        "SELECT a.id, a.state, a.park_reason, j.job_json, o.status, o.at, o.reference, "
        "s.state AS submission_state, s.updated_at AS submission_at "
        "FROM applications AS a JOIN jobs AS j ON j.id=a.job_id "
        "LEFT JOIN application_outcomes AS o ON o.id=(SELECT MAX(id) FROM application_outcomes "
        "WHERE application_id=a.id) LEFT JOIN submission_attempts AS s ON s.application_id=a.id "
        "ORDER BY a.rowid",
    ).fetchall()
    items = []
    for row in rows:
        job = json.loads(row["job_json"])
        items.append(
            {
                "application_id": row["id"],
                "title": job["title"],
                "company": job["company"],
                "status": row["status"]
                or (
                    "uncertain"
                    if row["submission_state"] in {"started", "uncertain"}
                    else "dismissed"  # set aside by the candidate (dashboard fresh start)
                    if row["state"] == "parked"
                    and (row["park_reason"] or "").startswith("DISMISSED")
                    else row["state"]
                ),
                "updated_at": row["at"] or row["submission_at"],
                "reference": row["reference"],
            }
        )
    return {"counts": dict(Counter(item["status"] for item in items)), "applications": items}


def report_markdown(connection):
    result = report(connection)
    lines = ["# Application status", ""]
    if not result["applications"]:
        return "\n".join([*lines, "No applications recorded."])
    lines.extend(
        f"- {status.replace('_', ' ').capitalize()} · {count}"
        for status, count in sorted(result["counts"].items())
    )
    lines.extend(["", "## Applications", ""])

    def escaped(value):
        return (
            str(value)
            .replace("\\", "\\\\")
            .replace("|", "\\|")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )

    lines.extend(
        [
            "| Employer | Role | Status | Reference |",
            "|---|---|---|---|",
        ]
    )
    for item in result["applications"]:
        values = [
            item["company"],
            item["title"],
            item["status"].replace("_", " "),
            item["reference"] or "—",
        ]
        lines.append("| " + " | ".join(escaped(value) for value in values) + " |")
    return "\n".join(lines)


def begin_submission(connection, app_id, review_digest):
    row, job = application(connection, app_id)
    if row["state"] != "docs_ready" or not job.get("apply_url"):
        raise ValueError("The application needs complete documents and a verified application URL.")
    key = canonical_url(job["apply_url"])
    existing = connection.execute(
        "SELECT state FROM submission_attempts WHERE canonical_url=?",
        (key,),
    ).fetchone()
    previous = connection.execute(
        "SELECT j.job_json FROM application_outcomes AS o "
        "JOIN applications AS a ON a.id=o.application_id JOIN jobs AS j ON j.id=a.job_id "
        "WHERE o.status='submitted'",
    ).fetchall()
    if existing or any(
        canonical_url(json.loads(other["job_json"])["apply_url"]) == key for other in previous
    ):
        raise ValueError("A submission is already recorded or requires reconciliation.")
    connection.execute(
        "INSERT INTO submission_attempts(canonical_url, application_id, review_digest, state, updated_at)"
        " VALUES (?, ?, ?, 'started', ?)",
        (key, app_id, review_digest, now()),
    )


def finish_submission(connection, folder, app_id, observation):
    status = "confirmed" if observation else "uncertain"
    row = connection.execute(
        "UPDATE submission_attempts SET state=?, updated_at=?, observation=? "
        "WHERE application_id=? AND state='started'",
        (status, now(), observation, app_id),
    )
    if row.rowcount != 1:
        raise ValueError("The submission requires manual reconciliation.")
    if observation:
        record_outcome(connection, folder, app_id, "submitted", None, observation)
    return {
        "application_id": app_id,
        "state": "submitted" if observation else "uncertain",
        "confirmation": observation,
    }
