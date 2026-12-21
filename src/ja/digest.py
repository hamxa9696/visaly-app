"""Daily digest: one page with what happened since the last digest and what needs the candidate.

Written to <candidate>/digests/<date>.html and .md (plus latest.html). On macOS a local
notification summarises it. Nothing is sent anywhere else.
"""

import json
import os
import re
from datetime import UTC, datetime, timedelta
from html import escape

from . import desktop, tracking
from .db import transaction

ADVICE = {
    # Each line works in both modes: say it to Claude/Codex, or run the command yourself.
    "FORM_INCOMPLETE": "Tell me the missing answer(s), or run `ja answer --label ... --value ...`, then `ja retry {id}`",
    "UNANSWERED": "Tell me the missing answer(s), or run `ja answer --label ... --value ...`, then `ja retry {id}`",
    "SENSITIVE_QUESTION": "A personal question needs your own answer: tell me, or run `ja answer`, then `ja retry {id}`",
    "CAPTCHA": "The portal asks for human verification. Apply yourself: {url}",
    "FORM_VALIDATION": "The portal rejected a step. Apply yourself: {url}",
    "FORM_DESTINATION": "The form sends data to another site. Check it yourself: {url}",
    "FORM_AMBIGUOUS": "The form layout was unclear. Apply yourself: {url}",
    "FORM_UNAVAILABLE": "No application form was found. Apply yourself: {url}",
    "FORM_TOO_LONG": "The form has too many steps. Apply yourself: {url}",
    "REVIEW_ONLY": "Turn on automatic submission or apply yourself: {url}",
    "APP_DOCS_MATCH": "Documents changed after they were built. Say 'retry {id}' or run `ja retry {id}`",
    "RECONCILE": "A confirmation was already showing. Check your email for {company}.",
}
ACTION_STATUSES = {"interview", "assessment", "offer"}


def reason_code(detail):
    match = re.match(r"([A-Z_]{4,})(?::|,)", detail or "")
    return match[1] if match else "OTHER"


def collect(folder, since, until=None):
    until = until or datetime.now()
    local_since, local_until = (
        since.isoformat(timespec="seconds"),
        until.isoformat(timespec="seconds"),
    )
    utc_since = since.astimezone(UTC).isoformat(timespec="seconds")
    with transaction(folder) as connection:
        jobs = {
            row["id"]: json.loads(row["job_json"])
            for row in connection.execute(
                "SELECT a.id, j.job_json FROM applications a JOIN jobs j ON j.id = a.job_id"
            )
        }
        events = connection.execute(
            "SELECT kind, ref, detail, at FROM run_events WHERE at >= ? AND at < ? ORDER BY id",
            (local_since, local_until),
        ).fetchall()
        outcomes = connection.execute(
            "SELECT application_id, status, at, evidence_json FROM application_outcomes "
            "WHERE at >= ? ORDER BY id",
            (utc_since,),
        ).fetchall()
        calls = connection.execute(
            "SELECT tier, outcome, COUNT(*) AS n, SUM(est_in + est_out) AS tokens "
            "FROM agent_calls WHERE at >= ? GROUP BY tier, outcome",
            (int(since.timestamp()),),
        ).fetchall()
        mail_rows = connection.execute(
            "SELECT action, COUNT(*) AS n FROM mail_seen WHERE seen_at >= ? GROUP BY action",
            (utc_since,),
        ).fetchall()
        totals = connection.execute(
            "SELECT o.status, COUNT(*) AS n FROM application_outcomes o WHERE o.id = "
            "(SELECT MAX(id) FROM application_outcomes WHERE application_id = o.application_id) "
            "GROUP BY o.status"
        ).fetchall()
        everything = tracking.report(connection)["applications"]
        ready = connection.execute(
            "SELECT COUNT(*) FROM applications WHERE state = 'docs_ready' AND id NOT IN "
            "(SELECT application_id FROM application_outcomes)"
        ).fetchone()[0]

    def describe(app_id):
        job = jobs.get(app_id, {})
        return {
            "id": app_id,
            "company": job.get("company", "?"),
            "title": job.get("title", "?"),
            "url": job.get("apply_url", ""),
        }

    data = {
        "since": local_since,
        "until": local_until,
        "submitted": [],
        "replies": [],
        "skipped": [],
        "uncertain": [],
        "needs_you": [],
        "problems": [],
        "notes": [],
        "mail": {row["action"]: row["n"] for row in mail_rows},
        "usage": [dict(row) for row in calls],
        "totals": {row["status"]: row["n"] for row in totals},
        "ready": ready,
        "all": everything,
        "discovered": 0,
        "prepared": 0,
    }
    for row in outcomes:
        item = describe(row["application_id"])
        if row["status"] == "submitted":
            data["submitted"].append(item)
        else:
            observed = json.loads(row["evidence_json"]).get("observed", "")
            data["replies"].append({**item, "status": row["status"], "evidence": observed[:200]})
    for row in events:
        kind, detail = row["kind"], row["detail"] or ""
        if kind == "submit_blocked":
            code = reason_code(detail)
            item = describe(row["ref"])
            advice = ADVICE.get(code, "Apply yourself: {url}").format(**item)
            data["skipped"].append(
                {**item, "reason": code, "detail": detail[:200], "advice": advice}
            )
        elif kind == "submit_uncertain":
            data["uncertain"].append(describe(row["ref"]))
        elif kind == "daily_done":
            summary = json.loads(detail or "{}")
            data["discovered"] += (
                sum(
                    item.get("new", 0) if isinstance(item, dict) else 0
                    for item in summary.get("discovered", [])
                )
                if isinstance(summary.get("discovered"), list)
                else 0
            )
            data["prepared"] += summary.get("prepared", 0)
            if summary.get("host_error"):
                data["problems"].append(
                    "The AI CLI is not working: "
                    + str(summary["host_error"])[:160]
                    + ". Open a terminal and sign in (run `claude`, then /login)."
                )
            mail_state = summary.get("mail") or {}
            if mail_state.get("status") == "error":
                data["problems"].append(
                    "Mailbox check failed: " + mail_state.get("error", "")[:160]
                )
            for register in summary.get("registers", []) or []:
                if register.get("status") == "error":
                    data["problems"].append(
                        f"Sponsor register {register['country']} did not refresh; "
                        "the previous copy is still used."
                    )
        elif kind == "slot_done":
            summary = json.loads(detail or "{}")
            if summary.get("limit"):
                data["notes"].append(
                    "A plan usage limit was reached; the next slot continues automatically "
                    "with a smaller batch."
                )
    # What needs the candidate, most urgent first.
    for reply in data["replies"]:
        if reply["status"] in ACTION_STATUSES:
            data["needs_you"].append(
                f"Reply to {reply['company']} ({reply['title']}): {reply['status']}"
            )
    data["needs_you"] += data["problems"]
    for item in data["uncertain"]:
        data["needs_you"].append(
            f"Check whether {item['company']} ({item['title']}) received your application: "
            "Submit was clicked but no confirmation appeared."
        )
    accounts = {}
    for item in data["skipped"]:
        if item["reason"] == "NEEDS_ACCOUNT":
            host = item["url"].split("/")[2] if "//" in item["url"] else item["id"]
            accounts.setdefault(host, []).append(item)
            continue
        data["needs_you"].append(f"{item['company']} ({item['title']}): {item['advice']}")
    for host, group in accounts.items():
        ids = " ".join(dict.fromkeys(item["id"] for item in group))
        data["needs_you"].append(
            f"Sign in to {host} once ({len(group)} application(s) waiting): say 'open {host} "
            f"to sign in', or run `ja portal login --url {group[0]['url']}`; then `ja retry {ids}`"
        )
    return data


def headline(data):
    parts = [f"{len(data['submitted'])} applied"]
    interviews = sum(r["status"] in ACTION_STATUSES for r in data["replies"])
    if interviews:
        parts.append(f"{interviews} interview/assessment/offer")
    rejections = sum(r["status"] == "rejected" for r in data["replies"])
    if rejections:
        parts.append(f"{rejections} rejected")
    if data["needs_you"]:
        parts.append(f"{len(data['needs_you'])} need you")
    return ", ".join(parts)


def markdown(data):
    lines = [f"# Rolecraft daily digest — {data['until'][:10]}", "", f"**{headline(data)}**", ""]
    if data["needs_you"]:
        lines += ["## Needs you", "", *[f"- {item}" for item in data["needs_you"]], ""]
    lines += ["## Applied", ""]
    lines += [f"- {i['company']} — {i['title']}" for i in data["submitted"]] or ["- None"]
    lines += ["", "## Employer replies", ""]
    lines += [f"- {r['company']} — {r['title']}: **{r['status']}**" for r in data["replies"]] or [
        "- None"
    ]
    if data["skipped"]:
        lines += ["", "## Skipped (not sent)", ""]
        lines += [f"- {s['company']} — {s['title']}: {s['reason']}" for s in data["skipped"]]
    lines += [
        "",
        "## Pipeline",
        "",
        (
            f"- New vacancies found: {data['discovered']}; documents prepared: "
            f"{data['prepared']}; waiting to submit: {data['ready']}"
        ),
        "- All applications: "
        + (", ".join(f"{k} {v}" for k, v in sorted(data["totals"].items())) or "none"),
    ]
    if data["mail"]:
        lines.append(
            "- Mail checked: " + ", ".join(f"{k} {v}" for k, v in sorted(data["mail"].items()))
        )
    calls = sum(row["n"] for row in data["usage"])
    tokens = sum(row["tokens"] or 0 for row in data["usage"])
    lines.append(f"- Model calls: {calls} (≈{tokens:,} tokens)")
    lines += [f"- {note}" for note in data["notes"]]
    if data["all"]:
        lines += [
            "",
            "## All applications",
            "",
            "| Employer | Role | Status | Updated |",
            "|---|---|---|---|",
        ]
        lines += [
            "| "
            + " | ".join(
                str(v).replace("|", "/")
                for v in (
                    a["company"],
                    a["title"],
                    a["status"].replace("_", " "),
                    (a["updated_at"] or "")[:10],
                )
            )
            + " |"
            for a in data["all"]
        ]
    return "\n".join(lines) + "\n"


CSS = """
body{font:15px/1.5 -apple-system,"Segoe UI",Arial,sans-serif;color:#1a1a1a;max-width:760px;
margin:32px auto;padding:0 20px}h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:28px 0 8px;
border-bottom:1px solid #ddd;padding-bottom:4px}.head{font-size:17px;color:#1f3864;font-weight:600}
.muted{color:#666;font-size:13px}ul{padding-left:20px}li{margin:4px 0}.need li{color:#8a1c1c}
.tag{display:inline-block;padding:0 6px;border-radius:4px;font-size:12px;background:#eef;color:#1f3864}
.tag.rejected{background:#f3f3f3;color:#555}.tag.interview,.tag.offer,.tag.assessment{background:#e6f4ea;color:#1e6b34}
table{border-collapse:collapse;width:100%;font-size:14px}th,td{text-align:left;padding:5px 8px;
border-bottom:1px solid #eee}th{color:#555;font-weight:600}
code{background:#f4f4f4;padding:1px 4px;border-radius:3px;font-size:13px}
"""


def html(data):
    def esc(value):
        text = escape(str(value))
        return re.sub(r"`([^`]+)`", r"<code>\1</code>", text)

    def items(rows, empty="None"):
        return "".join(f"<li>{row}</li>" for row in rows) or f"<li class=muted>{empty}</li>"

    parts = [
        "<!doctype html><html lang=en><meta charset=utf-8>",
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">",
        f"<title>Rolecraft digest {esc(data['until'][:10])}</title><style>{CSS}</style>",
        f"<h1>Daily digest — {esc(data['until'][:10])}</h1>",
        f"<p class=muted>Since {esc(data['since'].replace('T', ' '))}</p>",
        f"<p class=head>{esc(headline(data))}</p>",
    ]
    if data["needs_you"]:
        parts += [
            "<h2>Needs you</h2><ul class=need>",
            items(esc(i) for i in data["needs_you"]),
            "</ul>",
        ]
    parts += [
        "<h2>Applied</h2><ul>",
        items(f"{esc(i['company'])} — {esc(i['title'])}" for i in data["submitted"]),
        "</ul><h2>Employer replies</h2><ul>",
        items(
            f"{esc(r['company'])} — {esc(r['title'])} "
            f"<span class='tag {esc(r['status'])}'>{esc(r['status'])}</span>"
            for r in data["replies"]
        ),
        "</ul>",
    ]
    if data["skipped"]:
        parts += [
            "<h2>Skipped (not sent)</h2><ul>",
            items(
                f"{esc(s['company'])} — {esc(s['title'])}: {esc(s['reason'])}"
                for s in data["skipped"]
            ),
            "</ul>",
        ]
    calls = sum(row["n"] for row in data["usage"])
    tokens = sum(row["tokens"] or 0 for row in data["usage"])
    totals = ", ".join(f"{k} {v}" for k, v in sorted(data["totals"].items())) or "none"
    parts += [
        "<h2>Pipeline</h2><ul>",
        (
            f"<li>New vacancies found: {data['discovered']} · documents prepared: "
            f"{data['prepared']} · waiting to submit: {data['ready']}</li>"
        ),
        f"<li>All applications: {esc(totals)}</li>",
        (
            "<li>Mail checked: "
            + esc(", ".join(f"{k} {v}" for k, v in sorted(data["mail"].items())))
            + "</li>"
        )
        if data["mail"]
        else "",
        f"<li>Model calls: {calls} (≈{tokens:,} tokens)</li>",
        "".join(f"<li class=muted>{esc(note)}</li>" for note in data["notes"]),
        "</ul>",
        (
            "<h2>All applications</h2><table><tr><th>Employer<th>Role<th>Status<th>Updated</tr>"
            + "".join(
                f"<tr><td>{esc(a['company'])}<td>{esc(a['title'])}"
                f"<td><span class='tag {esc(a['status'])}'>{esc(a['status'].replace('_', ' '))}</span>"
                f"<td>{esc((a['updated_at'] or '')[:10])}</tr>"
                for a in data["all"]
            )
            + "</table>"
        )
        if data["all"]
        else "",
        "</html>",
    ]
    return "\n".join(parts)


def last_digest(folder):
    with transaction(folder) as connection:
        row = connection.execute(
            "SELECT at FROM run_events WHERE kind = 'digest_done' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return datetime.fromisoformat(row["at"]) if row else None


def notify(text):
    return desktop.notify("Rolecraft", text)


def build(folder, *, since=None, now=None, send_notification=False):
    now = now or datetime.now()
    since = since or last_digest(folder) or now - timedelta(days=1)
    data = collect(folder, since.astimezone(), now.astimezone())
    target = folder / "digests"
    target.mkdir(mode=0o700, exist_ok=True)
    stamp = now.strftime("%Y-%m-%d")
    old = os.umask(0o077)
    try:
        (target / f"{stamp}.md").write_text(markdown(data), "utf-8")
        page = html(data)
        (target / f"{stamp}.html").write_text(page, "utf-8")
        (target / "latest.html").write_text(page, "utf-8")
    finally:
        os.umask(old)
    with transaction(folder) as connection:
        connection.execute(
            "INSERT INTO run_events(at, kind, ref, detail) VALUES (?, 'digest_done', ?, ?)",
            (now.isoformat(timespec="seconds"), stamp, headline(data)),
        )
    notified = notify(f"{headline(data)}. Open digests/latest.html") if send_notification else False
    return {
        "headline": headline(data),
        "html": str(target / f"{stamp}.html"),
        "markdown": str(target / f"{stamp}.md"),
        "needs_you": data["needs_you"],
        "notified": notified,
    }
