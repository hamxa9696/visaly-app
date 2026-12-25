"""Automatic applying from the dashboard: a queue that sends ready applications one at a time.

- Runs only after the candidate turns on automatic sending (one-time consent, revocable) and
  never while Rolecraft is paused. Respects the daily limit from the schedule settings.
- Each send is a `submit` task in the dashboard's worker (`python -m ja.web.submit`), so the
  live progress is the task's progress and the engine's own checks still apply.
- Whatever stops a send (robot check, sign-in, a question outside the profile, a broken link)
  becomes a plain "needs you" card with the steps to finish it.
"""

import json
import re
from datetime import date
from urllib.parse import urlsplit

from .. import formtypes, policy, run
from . import state, tasks

LIVE = ("queued", "running")


def plain_reason(detail):
    """One plain sentence: exactly what stopped the send."""
    text = str(detail or "").split("\nQUESTIONS ", 1)[0].strip()
    upper = text.upper()
    if '"state":"uncertain"' in text.replace(" ", "") or '"confirmation": null' in text:
        return ("Sent, but the employer's page showed no clear confirmation. Check your email "
                "for a receipt, then mark it sent.")
    asked = questions_of(detail)
    if asked:
        shown = "; ".join(f"“{q.rstrip('*').strip()[:90]}”" for q in asked[:3])
        more = f" and {len(asked) - 3} more" if len(asked) > 3 else ""
        return f"The form asks something your profile can't answer yet: {shown}{more}."
    if "CAPTCHA_REFUSED_OWN" in upper:
        return ("This employer's form checks for robots when Submit is pressed, so Visaly "
                "did not press it and nothing was sent. Open the filled form, check it and "
                "press Submit yourself.")
    if "CAPTCHA_REFUSED" in upper:
        return ("The employer's robot check turns automatic sends away, so nothing was sent. "
                "The form is waiting in a tab, filled in: press Submit there yourself.")
    if "CAPTCHA" in upper or "ANTI_BOT" in upper:
        return "A robot check appeared on the form."
    if "EMAIL_STUCK" in upper:
        return ("The email is still waiting in your mail program's Outbox: nothing went to the "
                "employer yet.")
    if "EMAIL_APPLY" in upper:
        return ("The employer takes applications by email. The email is ready in Visaly with your "
                "CV and letter: open it in Mail and press Send.")
    if "NO_ROUTE" in upper:
        return _no_route(text)
    if "JOB BANK DIRECT APPLY" in upper:
        return "This job is applied for on Job Bank itself, which needs your own Job Bank sign-in."
    if "ACCOUNT" in upper:
        return "The site asks you to sign in or create an account first."
    if "FORM_AMBIGUOUS" in upper:
        return "Visaly couldn't tell which button sends the form, so it didn't press any."
    if "FORM_UNAVAILABLE" in upper:
        why = text.split(":", 1)[-1].strip()
        return "The form didn't load in time." if "manually" in why else f"The form didn't load: {why}"
    if "REDIRECTED OUTSIDE" in upper:
        return "The posting sends applicants to another website."
    return text[:200] or "Sending stopped without a reason."


CODE_NAME = re.compile(r"^\*?\s*\S*[\d_]\S*\s*\*?$")  # a field's code ("CA_34934"), not a question


def readable(questions):
    """(questions with words the candidate can answer, how many are only a field code)."""
    words = [q for q in questions if not CODE_NAME.match(q.strip())]
    return words, len(questions) - len(words)


def questions_of(detail):
    """The full list of form questions saved with a stop, if any."""
    text = str(detail or "")
    if "\nQUESTIONS " not in text:  # older stops: the labels after the reason, cut short
        head, _, labels = text.partition(":")
        if any(code in head.upper() for code in ("UNANSWERED", "NEEDS_", "SENSITIVE", "UNSUPPORTED")):
            return [q.strip() for q in labels.split(";") if q.strip()][:-1] or [labels.strip()]
        return []
    try:
        return [q for q in json.loads(text.split("\nQUESTIONS ", 1)[1]) if q.strip()]
    except ValueError:
        return []


# job boards that list a job and take no application themselves: host, path under it
BOARDS = (("jobbank.gc.ca", "/jobsearch"), ("europa.eu", "/eures"))


def board_only(url):
    """A job board that lists the job and takes no application itself (Job Bank, EURES). Read
    from the address's own host: jobbank.gc.ca.example.com, or a link that only names Job Bank
    in its path or query, is another site."""
    try:
        parts = urlsplit(str(url or "").strip())
        host = (parts.hostname or "").lower().rstrip(".")
    except ValueError:  # not a web address at all ("http://[")
        return False
    if parts.scheme.lower() not in ("http", "https"):
        return False
    path = parts.path.lower()
    return any((host == site or host.endswith("." + site))
               and (path == under or path.startswith(under + "/")) for site, under in BOARDS)


def _no_route(text):
    """The sentence a NO_ROUTE stop gives (written for the candidate), else a plain one."""
    said = text.split(":", 1)[1].strip() if ":" in text else ""
    return said or ("The job board lists this job but says nothing about how to apply: no form, "
                    "no email address, no web page. Nothing was sent.")


JOB_BANK_APPLY = "Apply on Job Bank"  # the card for Job Bank's Direct Apply (own sign-in)


# what an application on such a board may show; anything else (a slow page, a mail program
# that failed, an old "open the form") is tried again from the posting
BOARD_KINDS = ("email", "stuck", "posting", "question", "check")
BOARD_STOP = ("board", "Let Visaly try again",
              ["This job board has no form to fill: the posting says how to apply, usually by "
               "email (on Job Bank, under How to apply).",
               "Press Let Visaly try again. Visaly reads the posting again, writes the email for "
               "this job and prepares it with your CV and cover letter attached.",
               "Or press Open the posting to look yourself."], ["retry", "posting"])


def _help(kind, detail):
    """Plain steps for what stopped an application. Returns (type, title, steps, actions)."""
    text = str(detail or "").split("\nQUESTIONS ", 1)[0]
    upper = text.upper()
    open_step = ("Press Open the filled form. It opens in Visaly's browser with your CV and "
                 "answers already filled in.")
    done_step = "Visaly sees the employer's confirmation and marks it sent for you."
    if kind == "submit_uncertain":
        return ("check", "Check it was sent",
                ["The form was submitted but the site showed no clear confirmation.",
                 "Look for a confirmation email or open the posting to check.",
                 "Then tell Visaly whether it went through."], ["sent", "retry"])
    if "EMAIL_STUCK" in upper:
        return ("stuck", "The email is waiting in Mail's Outbox",
                ["Visaly gave the email to Mail, but Mail did not send it: it is still in the "
                 "Outbox. Nothing went to the employer.",
                 "Open Mail and see what it says about your account (often: sign in again).",
                 "Then send it from Mail and press I already sent it, or delete it from the "
                 "Outbox and press Send now."], ["retry", "sent"])
    if "EMAIL_APPLY" in upper:
        return ("email", "Send the application email",
                ["The employer asked for applications by email.",
                 "Press Open the email: it opens written, with your CV and cover letter, and "
                 "the employer's screening questions answered.",
                 "Read it, press Send, then mark it as sent here."], ["mail", "sent"])
    if "NO_ROUTE" in upper:
        return ("posting", "Find how to apply",
                [_no_route(text),
                 "Open the posting, or look for the job on the employer's own website, and apply "
                 "there with the CV and cover letter Visaly wrote.",
                 "Then mark it as sent here, or decline it."], ["posting", "sent"])
    if "JOB BANK DIRECT APPLY" in upper:
        return ("signin", JOB_BANK_APPLY,
                ["Open the posting and press Apply on Job Bank.",
                 "Sign in to your Job Bank Plus account (or create one with your own email). "
                 "Visaly never signs in for you.",
                 "Upload the CV Visaly wrote for this job, send, then mark it as sent here."],
                ["own", "sent"])
    if "CAPTCHA_REFUSED_OWN" in upper:  # only a person in their own browser passes this check
        return ("robot", "Check the filled form and press Submit",
                ["This employer's form checks for robots when Submit is pressed and turns "
                 "automated sends away, so Visaly did not press it. Nothing was sent.",
                 "Press Open the filled form: Visaly's browser opens it with everything filled "
                 "in and your CV attached.",
                 "Check the form and press Submit there.", done_step],
                ["own", "files", "sent"])
    if "CAPTCHA_REFUSED" in upper:
        return ("robot", "Send it yourself",
                ["The employer's robot check turned away Visaly's automatic send. Nothing was sent.",
                 open_step, "Press Submit yourself. If the site shows a robot check or emails "
                 "you a security code, complete it there (Visaly never does this).",
                 done_step], ["own", "sent"])
    if "CAPTCHA" in upper or "ANTI_BOT" in upper:
        return ("robot", "Solve a robot check",
                [open_step, "Complete the robot check yourself (Visaly never does this).",
                 "Press the site's Submit button.", done_step], ["own", "sent"])
    head = upper.split(":", 1)[0]  # the stop's own code, not words inside a quoted question
    if "NOT_SENT" in head:
        return ("form", "Send it again",
                ["You said this application did not go through.", open_step,
                 "Or press Try again and Visaly sends it."], ["retry", "own", "sent"])
    if "NEEDS_ACCOUNT" in upper or any(word in head for word in ("ACCOUNT", "LOGIN", "SIGN")):
        return ("signin", "Sign in to the employer's site",
                [open_step, "Sign in there, or create an account with your own email and "
                 "password. Visaly never signs in for you; Visaly's browser keeps you signed in.",
                 "Finish the form and press Submit.", done_step],
                ["own", "retry", "sent"])
    if any(code in upper for code in ("SENSITIVE_QUESTION", "UNANSWERED", "NEEDS_", "UNSUPPORTED",
                                      "UNRESOLVED REQUIRED FIELDS")):
        labels = text.split(":", 1)[1].strip() if ":" in text else ""
        return ("question", "Answer the employer's questions",
                ["Answer them below. Visaly saves each answer for every future form.",
                 "Press Save and send. Visaly fills the form again and sends it.",
                 "Or press Open the filled form, answer there and press Submit yourself."],
                ["answer", "own", "sent"])
    if "FORM_UNAVAILABLE" in upper:
        return ("form", "The form didn't load",
                ["Visaly opened the posting but could not find a form to fill in.",
                 "It tries again in the next run. You can also open it and apply yourself."],
                ["retry", "own", "sent"])
    if "VERIFIED APPLICATION URL" in upper or "FORM_DESTINATION" in upper:
        return ("link", "No working application link",
                ["The posting's apply link is missing or no longer opens a form.",
                 "Open the posting to check whether it is still open.",
                 "If it is open, apply there yourself and mark it as sent."], ["own", "sent"])
    if upper.startswith("FORM_") or "PORTAL RUN" in upper:
        return ("form", "Finish the form",
                ["Visaly filled what it could but could not finish this form.", open_step,
                 "Check the remaining fields and press Submit.", done_step], ["own", "sent"])
    return ("error", "Sending stopped",
            [f"What happened: {text[:160]}" if text else "The send stopped without a reason.",
             "Press Try again. If it stops again, open it and finish it yourself."],
            ["retry", "own"])


def _draft(app_id):
    """The ready application email, or None when there is none or it no longer reads (a
    half-written or hand-edited email.json once emptied the whole desk)."""
    path = state.folder() / "applications" / app_id / "email.json"
    try:
        draft = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return draft if isinstance(draft, dict) else None


def _last_events(connection):
    """The latest submission event of each ready application."""
    rows = connection.execute(
        "SELECT a.id, e.kind, e.detail, e.at FROM applications a "
        "JOIN run_events e ON e.id = (SELECT MAX(r.id) FROM run_events r WHERE r.ref = a.id "
        "AND r.kind IN ('submitted', 'submit_blocked', 'submit_uncertain', 'submit_retry')) "
        "WHERE a.state = 'docs_ready' AND (a.park_reason IS NULL OR a.park_reason NOT LIKE "
        "'DISMISSED%') AND NOT EXISTS "
        "(SELECT 1 FROM application_outcomes o WHERE o.application_id = a.id) "
        # being sent again right now: not waiting on anyone until that attempt ends
        "AND NOT EXISTS (SELECT 1 FROM web_tasks t WHERE t.kind = 'submit' AND t.ref = a.id "
        "AND t.status IN ('queued', 'running'))"
    ).fetchall()
    return {row["id"]: dict(row) for row in rows}


def _who(connection, app_id):
    row = connection.execute(
        "SELECT j.job_json FROM applications a JOIN jobs j ON j.id = a.job_id WHERE a.id = ?",
        (app_id,)).fetchone()
    data = json.loads(row["job_json"]) if row else {}
    return {"application_id": app_id, "title": data.get("title") or "Application",
            "company": data.get("company") or "", "country": data.get("country"),
            "url": data.get("apply_url")}


def status():
    folder = state.folder()
    settings = policy.load(folder)
    limit = run.schedule_of(settings)["max_per_day"]
    with state.db() as connection:
        live = [dict(r) for r in connection.execute(
            "SELECT * FROM web_tasks WHERE kind IN ('submit', 'write') AND status IN "
            "('queued', 'running') ORDER BY created_at")]
        ready = [row["id"] for row in connection.execute(run.READY_SQL)]
        last = _last_events(connection)
        sent_today = run.happened_today(connection, "submitted", date.today())
        sending = [{**_who(connection, t["ref"]), "progress": t["progress"], "status": t["status"],
                    "task_id": t["id"]} for t in live if t["kind"] == "submit"]
        busy = {t["ref"] for t in live if t["kind"] == "submit"}
        up_next = [_who(connection, a) for a in ready if a not in busy]
        needs = []
        for app_id, event in last.items():
            if event["kind"] not in ("submit_blocked", "submit_uncertain"):
                continue
            kind, title, steps, actions = _help(event["kind"], event["detail"])
            who = _who(connection, app_id)
            if board_only(who.get("url")) and kind not in BOARD_KINDS \
                    and "NEEDS_ACCOUNT" not in str(event["detail"] or "").upper():
                # Job Bank and EURES have no form Visaly fills: the posting says how to apply
                # (an email under "How to apply"), so trying again reads it and writes the email
                kind, title, steps, actions = BOARD_STOP
            asked, coded = readable(questions_of(event["detail"]))
            if kind == "question" and not asked:  # the questions were not kept: collect them
                actions = ["retry", "own", "sent"]
            draft = _draft(app_id) if kind == "email" else None
            needs.append({**who, "job_title": who["title"], "type": kind, "questions": asked, "coded": coded, "title": title,
                          "steps": steps, "actions": actions, "at": event["at"],
                          "form": {k: kind_of[k] for k in ("id", "name", "shape", "handling")}
                          if (kind_of := formtypes.of(who["url"]))["id"] != "generic" else None,
                          "email": {k: draft.get(k) for k in ("to", "subject", "body", "include",
                                                               "found_on")}
                          if draft else None})
        recent = [{**_who(connection, r["ref"]), "at": r["at"]} for r in connection.execute(
            "SELECT ref, at FROM run_events WHERE kind = 'submitted' ORDER BY id DESC LIMIT 6")]
        writing = [{**_who_job(connection, t["ref"]), "progress": t["progress"],
                    "status": t["status"]} for t in live if t["kind"] == "write"]
        for row in connection.execute(
                "SELECT id, park_reason FROM applications WHERE state = 'parked' AND "
                "(park_reason IS NULL OR park_reason NOT LIKE 'DISMISSED%')"):
            who = _who(connection, row["id"])
            needs.append({**who, "job_title": who["title"], "type": "prep", "title": "Documents need a look",
                          "steps": [f"Preparing stopped: {row['park_reason'] or 'no reason given'}.",
                                    "Open the application to see what is missing, then write it again."],
                          "actions": ["review"], "at": None})
        to_write = [_who(connection, row["id"]) for row in connection.execute(
            "SELECT id FROM applications WHERE state = 'qualified' AND (park_reason IS NULL OR "
            "park_reason NOT LIKE 'DISMISSED%') ORDER BY rowid")]
    needs.sort(key=lambda n: n["at"] or "", reverse=True)
    # Stops caused by the form itself (no form found, an error) are tried again by the next
    # run on their own; only what the candidate must do is shown as 'needs you'.
    retry_next = [n for n in needs if n["type"] in ("link", "form", "error")]
    needs = [n for n in needs if n["type"] not in ("link", "form", "error")]
    submission = settings["submission"]
    return {
        "auto": policy.auto_submit_enabled(folder), "paused": run.paused(folder),
        "consent_text": policy.CONSENT_TEXT, "consented_at": submission.get("consented_at"),
        "limit": limit, "sent_today": sent_today, "sending": sending, "writing": writing,
        "up_next": up_next, "to_write": to_write, "retry_next_run": retry_next, "needs_you": needs, "recent": recent,
    }


def _who_job(connection, job_id):
    row = connection.execute("SELECT job_json FROM jobs WHERE id = ?", (job_id,)).fetchone()
    data = json.loads(row["job_json"]) if row else {}
    return {"job_id": job_id, "title": data.get("title") or "Job", "company": data.get("company") or ""}


def tick():
    """Queue the next send when automatic sending is on and nothing is being sent."""
    try:
        folder = state.folder()
    except ValueError:
        return None
    if not policy.auto_submit_enabled(folder) or run.paused(folder):
        return None
    limit = run.schedule_of(policy.load(folder))["max_per_day"]
    with state.db() as connection:
        if connection.execute("SELECT 1 FROM web_tasks WHERE kind = 'submit' AND status IN "
                              "('queued', 'running')").fetchone():
            return None
        failed = connection.execute(  # a failed start (busy, crash) waits two minutes
            "SELECT 1 FROM web_tasks WHERE kind = 'submit' AND status = 'failed' AND "
            "finished_at >= strftime('%Y-%m-%dT%H:%M:%S', 'now', '-2 minutes')").fetchone()
        if failed or run.happened_today(connection, "submitted", date.today()) >= limit:
            return None
        ready = [row["id"] for row in connection.execute(run.READY_SQL)]
        writing = connection.execute("SELECT 1 FROM web_tasks WHERE kind = 'write' AND status IN "
                                     "('queued', 'running')").fetchone()
        recent_fail = {r["ref"] for r in connection.execute(
            "SELECT ref FROM web_tasks WHERE kind = 'write' AND status = 'failed' AND "
            "finished_at >= strftime('%Y-%m-%dT%H:%M:%S', 'now', '-30 minutes')")}
        waiting = [(r["id"], r["job_id"]) for r in connection.execute(
            "SELECT id, job_id FROM applications WHERE state = 'qualified' ORDER BY rowid")
            if r["job_id"] not in recent_fail]
    if ready:
        return tasks.add("submit", ready[0])
    if waiting and not writing:  # nothing ready to send: write the next application's documents
        app_id, job_id = waiting[0]
        return tasks.add("write", job_id, {"app_id": app_id})
    return None


def set_auto(on, consent=False):
    return policy.set_submission(state.folder(), "auto" if on else "review", consent=consent)


def retry(app_id):
    return run.retry(state.folder(), app_id)
