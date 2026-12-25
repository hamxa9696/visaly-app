"""The Application desk: one organised view of the applications in hand.

Three bands, in the order the candidate needs them: what Visaly is working on now, what
waits for the candidate, and what was sent. Every row carries one code from CODES, so the
page, the badges and the counts all say the same thing.
"""

import json
import re
from pathlib import Path

from . import autopilot, campaign, decline, state

# code -> (label on the chip, tone). Tones: teal = Visaly is working, amber = your turn,
# green = sent, grey = skipped.
CODES = {
    "working": ("Working", "teal"), "queued": ("Next in line", "teal"),
    "answer": ("Answer needed", "amber"), "signin": ("Sign in", "amber"),
    "robot": ("Robot check", "amber"), "submit": ("Check and submit", "amber"),
    "email": ("Send email", "amber"), "confirm": ("Confirm it went", "amber"),
    "posting": ("Find how to apply", "amber"), "ready": ("Ready to send", "amber"),
    "stuck": ("Stuck in Mail", "amber"), "board": ("Try again", "amber"),
    "sent": ("Sent by Visaly", "green"), "sent_you": ("Sent by you", "green"),
    "skipped": ("Skipped", "grey"), "failed": ("Failed", "red"),
}
CODE_OF = {"question": "answer", "signin": "signin", "robot": "robot", "email": "email",
           "check": "confirm", "posting": "posting", "ready": "ready",
           "stuck": "stuck", "board": "board"}  # every other stop: open the filled form and submit
STEPS = [("read", "Read the ad"), ("write", "Write CV and letter"), ("send", "Fill the form"),
         ("submit", "Submit")]
STEP_OF = {"handover": "send", "prepare": "read", "read_ads": "read", "write": "write", "write_ahead": "write",
           "submit": "send", "picked": "read", "reading": "read", "writing": "write",
           "sending": "send"}
STAMP = re.compile(r"\d{4}-\d\d-\d\dT[\d:.+Z-]+")
PLAIN = [
    (r"CV_FIRST_LOOK: \d+ relevant, approved", "Your record has too few achievements that match "
     "this job to write an honest CV for it. Add more on What Visaly knows."),
    (r"LANGUAGE_REQUIREMENT", "Client-facing sales there needs the local language."),
    (r"No document version passed", "The CV could not be made to pass Visaly's own checks."),
    (r"timed out|could not take over", "The writer did not answer in time."),
    (r"no verified|VERIFIED APPLICATION URL", "The posting has no working application link."),
    (r"closed|no longer", "The posting has closed."),
]


INDEX = Path(__file__).parent / "static" / "index.html"
ENTRY = re.compile(r"/assets/(index-[\w-]+\.js)")
_build = {"mtime": None, "name": None}


def build():
    """The name of the web app's current script file. A page that loaded an older one reloads
    itself, so it never shows buttons the server now sends but that page cannot draw."""
    try:
        mtime = INDEX.stat().st_mtime
        if mtime != _build["mtime"]:
            found = ENTRY.search(INDEX.read_text("utf-8"))
            _build.update(mtime=mtime, name=found.group(1) if found else None)
    except OSError:
        return None
    return _build["name"]


def _plain(detail):
    text = str(detail or "")
    for pattern, said in PLAIN:
        if re.search(pattern, text, re.IGNORECASE):
            return said
    return re.sub(r"^[A-Z_]{4,}: ?", "", text.split("\n")[0])[:200] or "Skipped."


def _todo(code, need, tab, company):
    """(headline, one sentence on what to do) in plain words."""
    form = (need or {}).get("form") or {}
    if code == "answer":
        count = len((need or {}).get("questions") or [])
        coded = (need or {}).get("coded") or 0
        if coded and not count:
            return (f"Answer {coded} question{'s' if coded != 1 else ''} on the form itself",
                    "The form does not show Visaly the words of these questions, only codes. "
                    "Press Open the filled form: everything else is filled in; answer them "
                    "there and press Submit.")
        if coded:
            return (f"Answer {count} question{'s' if count != 1 else ''} the AI could not answer",
                    f"Type your answer and press Save and send. {coded} more "
                    f"question{'s' if coded != 1 else ''} show no words to Visaly: answer "
                    f"{'them' if coded != 1 else 'it'} in the filled form.")
        return (f"Answer {count} question{'s' if count != 1 else ''} the AI could not answer"
                if count else "Answer the employer's questions",
                "Type your answer and press Save and send. Visaly sends the application and "
                "keeps the answer for every future form.")
    if code == "signin" and (need or {}).get("title") == autopilot.JOB_BANK_APPLY:
        return ("Apply on Job Bank with your own sign-in",
                "This employer takes applications only through Job Bank's Direct Apply. Press "
                "Open the posting, press Apply on Job Bank and sign in to your own Job Bank "
                "account (Visaly never signs in for you). Upload the CV Visaly wrote, send it, "
                "then press I already sent it.")
    if code == "signin":
        return (f"Sign in on {form.get('name') or 'the employer’s site'}",
                "Open the form, sign in with your own account, then press Open the filled "
                "form again and Visaly fills it in. Visaly never signs in for you.")
    if code == "robot" and (need or {}).get("own"):
        return ("Check the filled form and press Submit",
                "This employer's form checks for robots when Submit is pressed and turns "
                "automated sends away, so Visaly does not press it. Press Open the filled "
                "form: a browser window opens with everything filled in and your CV attached. "
                "Check it and press Submit there.")
    if code == "robot":
        return ("Press Submit yourself",
                "This employer's robot check turns automatic sends away. The form is filled "
                "in: open it, check it and press Submit.")
    found_on = ((need or {}).get("email") or {}).get("found_on")
    if code == "email" and found_on:
        to = ((need or {}).get("email") or {}).get("to")
        return ("Send the application email",
                f"The job board named no way to apply, so Visaly found {to} on the employer's "
                f"own website ({found_on}). Check it is the right company, then press Open in "
                "Mail: the email opens with your CV and letter attached; read it and press Send.")
    if code == "email":
        return ("Send the application email",
                "The employer takes applications by email. It opens with your CV and "
                "letter attached: read it and press Send.")
    if code == "board":
        return ("Let Visaly try again",
                "This job board has no form to fill: the posting says how to apply, usually by "
                "email. Press Let Visaly try again: it reads the posting, writes the email for "
                "this job and prepares it with your CV and cover letter attached.")
    if code == "stuck":
        return ("The email is waiting in Mail's Outbox",
                "Mail did not send it, so nothing went to the employer. Open Mail and see what it "
                "says about your account (often: sign in again). Then send it from Mail and press "
                "I already sent it, or delete it from the Outbox and press Send now.")
    if code == "ready":
        why = str((need or {}).get("title") or "").rstrip(".")
        return ("Ready to send",
                f"Your CV and cover letter are written. Visaly could not send it on its own"
                f"{f' ({why.lower()})' if why else ''}. Press Send now to try again, or open the "
                "filled form and send it yourself.")
    if code == "posting":
        why = str(((need or {}).get("steps") or [""])[0] or "").strip()
        return ("Find how to apply",
                (why + " " if why else "The job board lists this job but names no form, email "
                 "address or web page to apply on. ")
                + "Open the posting or the employer's own website, apply there with the CV and "
                "cover letter Visaly wrote, then press I already sent it.")
    if code == "confirm":
        return ("Did it go through?",
                f"Visaly pressed Submit but the page showed no confirmation. Look for a "
                f"confirmation email from {company or 'the employer'}, then tell Visaly.")
    left = (tab or {}).get("missing") or []
    if left:
        return ("Finish the form and press Submit",
                f"The form is filled in except {len(left)} "
                f"question{'s' if len(left) != 1 else ''} only you can answer. Open it, answer "
                "there and press Submit.")
    return ("Check the form and press Submit",
            "Visaly could not finish this one itself. Open the filled form, check it and "
            "press Submit.")


def _answers(app_id):
    """What Visaly worked out for this form, shown beside the filled form it opens."""
    path = state.folder() / "applications" / app_id / "answers.json"
    try:
        record = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(record, dict) or not isinstance(record.get("answers") or {}, dict):
        return []
    seen = {str(f) for f in record.get("fields") or [] if isinstance(f, str)}  # the form's fields at the last look
    saved = {label: value for label, value in (record.get("answers") or {}).items()
             if not seen or label in seen}
    return [{"label": re.sub(r"^\*|\*\s*$", "", str(label)).strip(), "value": str(value)}
            for label, value in saved.items() if str(value).strip()][:40]


# "own": open the form in Visaly's browser, filled in, for the candidate to finish
ACTIONS = {
    "answer": ["answer", "own"], "signin": ["own"], "robot": ["own"],
    "submit": ["own", "retry"], "email": ["mail"], "confirm": ["sent", "retry", "own"],
    "posting": ["posting"], "ready": ["retry", "own"], "stuck": ["retry"],
    "board": ["retry", "posting"],
}
# what opening the form said when a job board lists the job and has no form to fill
NO_FORM = ("EURES only lists this job", "This job is applied for by email")


def _json(text, default=None):
    """A stored JSON object, or `default` when it is missing, broken or not an object."""
    try:
        value = json.loads(text) if text else None
    except (TypeError, ValueError):
        value = None
    return value if isinstance(value, dict) else ({} if default is None else default)


class Sent(list):
    """The newest submissions to show (at most SHOWN), with the count and the ids of all of
    them: with hundreds sent, the count said 60 and older ones came back as waiting."""

    def __init__(self, rows, total=None, ids=None):
        super().__init__(rows)
        self.total = len(rows) if total is None else total
        self.ids = {row["app_id"] for row in rows} if ids is None else ids


SHOWN = 60


def _sent(connection):
    """Every application with a recorded submission, newest first."""
    ids = {row[0] for row in connection.execute(
        "SELECT DISTINCT o.application_id FROM application_outcomes o WHERE o.status = 'submitted'")}
    rows = connection.execute(
        "SELECT o.application_id, o.at, o.reference, o.evidence_json, j.job_json, "
        "(SELECT status FROM application_outcomes l WHERE l.application_id = o.application_id "
        " ORDER BY l.id DESC LIMIT 1) AS latest, "
        "(SELECT COUNT(*) FROM application_outcomes l WHERE l.application_id = o.application_id) "
        " AS n FROM application_outcomes o JOIN applications a ON a.id = o.application_id "
        "JOIN jobs j ON j.id = a.job_id WHERE o.status = 'submitted' ORDER BY o.at DESC LIMIT ?",
        (SHOWN,)).fetchall()
    out = []
    for row in rows:
        job = _json(row["job_json"])
        seen = str(_json(row["evidence_json"]).get("observed", "")).strip()
        marked = bool(STAMP.fullmatch(seen))  # pressed 'I already sent it': no proof on file
        mine = marked or seen.startswith("You submitted")
        out.append({
            "app_id": row["application_id"], "company": job.get("company") or "",
            "title": job.get("title") or "Application", "country": job.get("country"),
            "at": row["at"], "code": "sent_you" if mine else "sent", "status": row["latest"],
            "proof": None if marked else seen[:220],
            # marked by hand, or an email handed to the mail program (it can sit unsent in
            # the Outbox): the same ones tracking.take_back_self_report lets go
            "can_take_back": (marked or seen.startswith("Emailed to ")) and row["n"] == 1
                             and not row["reference"],
        })
    return Sent(out, len(ids), ids)


def view():
    status = campaign.status()
    run = status.get("run")
    queue = autopilot.status()
    items = (run or {}).get("items") or []
    by_app = {i["app_id"]: i for i in items if i.get("app_id")}
    by_vacancy = {i["vacancy_id"]: i for i in items}
    by_job = {i["job_id"]: i for i in items if i.get("job_id")}  # a write names its job, not its vacancy
    needs = {n["application_id"]: n for n in [*queue["retry_next_run"], *queue["needs_you"]]}
    with state.db() as connection:
        active = [dict(r) for r in connection.execute(
            "SELECT id, kind, ref, payload_json, status, progress, created_at, started_at "
            "FROM web_tasks WHERE status IN ('running', 'queued') AND kind IN "
            "('prepare', 'write', 'submit', 'read_ads', 'write_ahead', 'handover') "
            "ORDER BY status = 'running' DESC, created_at, rowid")]
        sent = _sent(connection)
        handed = {}  # app -> the last time its filled form was opened for the candidate
        for row in connection.execute(
                "SELECT ref, status, result_json, error, finished_at FROM web_tasks WHERE "
                "kind = 'handover' AND status IN ('done', 'failed') ORDER BY finished_at"):
            handed[row["ref"]] = dict(row)
        who = {}
        for task in active:
            payload = _json(task["payload_json"])
            app_id = task["ref"] if task["kind"] in ("submit", "handover") \
                else payload.get("app_id")
            task["app_id"] = app_id
            if app_id and app_id not in by_app:
                who[app_id] = autopilot._who(connection, app_id)
        gone = decline.declined(connection)  # set aside by the candidate, with a reason
        # the batch's jobs that wait their turn: picked for this run, not started yet. They
        # were shown only while their CVs were being written, and then left the list, as if
        # the batch had lost them
        started = set(by_vacancy)
        in_line = []
        for country in (run or {}).get("countries") or []:
            for card in country.get("shortlist") or []:
                if card.get("id") in started or country.get("state") == "done" \
                        or run.get("status") not in ("running", "waiting"):
                    continue
                found = campaign._existing(connection, card["id"]) or {}
                in_line.append({**card, "app_id": found.get("app_id"),
                                "written": found.get("state") == "docs_ready"})
    # declined applications leave every list, as sent ones leave the waiting lists
    sent_ids = {row["app_id"] for row in sent} | set(getattr(sent, "ids", ())) | gone

    def base(item=None, app_id=None):
        person = who.get(app_id) or needs.get(app_id) or {}
        item = item or {}
        return {"app_id": item.get("app_id") or app_id, "vacancy_id": item.get("vacancy_id"),
                "company": item.get("company") or person.get("company") or "",
                "title": item.get("title") or person.get("title") or "Application",
                "country": item.get("country") or person.get("country"),
                "url": item.get("url") or person.get("url"),
                "documents": item.get("documents") or []}

    now, busy = [], set()
    for task in active:
        item = by_app.get(task["app_id"]) or by_vacancy.get(task["ref"]) or by_job.get(task["ref"])
        running = task["status"] == "running"
        row = {"task_id": task["id"], "code": "working" if running else "queued",
               "step": STEP_OF[task["kind"]], "progress": task["progress"] if running else None,
               "since": task["started_at"] or task["created_at"]}
        if task["kind"] in ("read_ads", "write_ahead"):
            count = len(_json(task["payload_json"]).get("ids") or [])
            row.update(app_id=None, vacancy_id=None, documents=[], url=None, country=None,
                       company=f"Batch {(run or {}).get('batch') or ''}".strip(),
                       title=(f"Reading all {count} job ads in one call"
                              if task["kind"] == "read_ads"
                              else f"Lining up {count} CVs and letters to write together"))
        elif item or task["app_id"]:
            row.update(base(item, task["app_id"]))
        else:
            row.update(app_id=None, vacancy_id=task["ref"], documents=[], url=None,
                       country=None, company="", title="Reading a job ad")
        if row.get("app_id"):
            busy.add(row["app_id"])
        if row.get("vacancy_id"):
            busy.add(row["vacancy_id"])
        if item and item.get("job_id"):
            busy.add(item["job_id"])
        now.append(row)
    live = bool(run) and run.get("status") in ("running", "waiting")
    for item in items:  # between two steps of a live run: the next step is about to start
        if live and item["stage"] in STEP_OF \
                and not ({item["vacancy_id"], item["app_id"], item.get("job_id")} & busy) \
                and item["app_id"] not in sent_ids and item["app_id"] not in needs:
            now.append({**base(item), "task_id": None, "code": "queued",
                        "step": STEP_OF[item["stage"]], "progress": None, "since": item.get("at")})

    for card in in_line:  # after those being worked on, in the batch's own order
        if {card["id"], card["app_id"]} & busy or card["app_id"] in sent_ids:
            continue
        now.append({**base({"vacancy_id": card["id"], "app_id": card["app_id"],
                            "company": card.get("company"), "title": card.get("title"),
                            "country": card.get("country")}),
                    "task_id": None, "code": "queued", "step": "send" if card["written"] else "write",
                    "progress": None, "since": None})

    yours, seen = [], set()

    def need_row(basis, need, at):
        app_id = basis["app_id"]
        tab = None
        code = CODE_OF.get((need or {}).get("type"), "submit")
        # a robot check that only a person in their own browser passes
        own = code == "robot" and "own" in ((need or {}).get("actions") or [])
        headline, todo = _todo(code, {**(need or {}), "own": own}, tab, basis["company"])
        actions = ["own"] if own else list(ACTIONS[code])
        if "own" in actions and app_id in handed:  # what the last opening of the filled form did
            last = handed[app_id]
            done = _json(last["result_json"]) if last["status"] == "done" else {}
            tab = {"state": "ready" if done else "failed", "filled": done.get("filled", 0),
                   "missing": done.get("left") or [], "reasons": done.get("reasons") or {},
                   "home": done.get("home"),
                   "note": "" if done else "The filled form could not be opened: "
                           + str(last["error"] or "try once more")[:160]}
            if done.get("needs_cv"):
                actions.append("files")  # the form took no file from Visaly: attach it by hand
            if not done and str(last["error"] or "").startswith(NO_FORM):
                # there is no form to open: trying again reads how this job is applied for
                actions = ["retry", *[a for a in actions if a not in ("own", "retry")]]
                headline = "Let Visaly try again"
                todo = ("There is no form to open for this job. Press Let Visaly try again: it "
                        "reads how the posting says to apply and prepares the email, or tells "
                        "you where to apply.")
        if code == "answer" and not (need or {}).get("questions"):
            actions = ["retry", "own"]
        if code == "signin" and (need or {}).get("title") == autopilot.JOB_BANK_APPLY:
            actions = ["posting"]  # no filled form: Apply on Job Bank is on the posting
        if autopilot.board_only(basis.get("url")) and code != "signin" and "own" in actions:
            # Job Bank and EURES: no form to open, only the posting to read
            actions = [*[a for a in actions if a != "own"], "posting"]
        return {**basis, "code": code, "headline": headline, "todo": todo, "actions": actions,
                "questions": (need or {}).get("questions") or [],
                "email": (need or {}).get("email"), "form": (need or {}).get("form"),
                "tab": tab and {k: tab.get(k) for k in ("state", "filled", "missing", "reasons", "note", "home")},
                "answers": _answers(app_id) if "own" in actions else [],
                "at": (need or {}).get("at") or at}

    for item in reversed(items):
        app_id = item.get("app_id")
        written = any(d["file"].endswith(".pdf") for d in item.get("documents") or [])
        waiting = item["stage"] == "needs_you" or (item["stage"] == "skipped" and written) \
            or (app_id in needs and item["stage"] != "sent")
        if not app_id or not waiting or app_id in busy or app_id in sent_ids:
            continue
        seen.add(app_id)
        yours.append(need_row(base(item), needs.get(app_id), item.get("at")))
    earlier = []
    # set aside for "the next run": shown as cards to send now, never only as a line of text
    waiting = [{**n, "type": "ready"} for n in queue["retry_next_run"]]
    for need in [*queue["needs_you"], *waiting]:  # from earlier runs
        app_id = need["application_id"]
        if app_id in seen or app_id in busy or app_id in sent_ids or need["type"] == "prep":
            continue
        seen.add(app_id)
        earlier.append(need_row(base(None, app_id), need, need.get("at")))
    yours += earlier
    later = []  # every one is a card under Needs you now
    batches, current = campaign.batch_of(), (run or {}).get("batch")
    in_run = {i.get("app_id") for i in items}
    for row in yours:
        row["batch"] = batches.get(row["app_id"]) or (current if row["app_id"] in in_run else None)

    over = [item for item in reversed(items)
            if item["stage"] == "skipped" and item.get("app_id") not in seen | busy | sent_ids
            and (item.get("app_id") or item["vacancy_id"]) not in busy]
    # a step of Visaly's own failed (an error, not a judgement on the job): shown apart, with
    # the reason and Try again, so a batch never ends with its jobs quietly set aside
    failed = [{**base(item), "code": "failed", "reason": _plain(item.get("detail")),
               "step": item.get("failed_step")} for item in over if campaign.is_failed(item)]
    skipped = [{**base(item), "code": "skipped", "reason": _plain(item.get("detail"))}
               for item in over if not campaign.is_failed(item)]
    return {
        "build": build(),
        "codes": {code: {"label": label, "tone": tone} for code, (label, tone) in CODES.items()},
        "declines": decline.reasons(),  # why the candidate may decline a waiting job
        "steps": [{"id": key, "label": label} for key, label in STEPS],
        "run": run and {"batch": run.get("batch"), "status": run["status"],
                        "started_at": run.get("started_at"), "sent": run.get("sent", 0)},
        "now": now, "needs_you": yours, "later": later, "sent": sent, "skipped": skipped, "failed": failed,
        "log": ((run or {}).get("log") or [])[:40],
        "counts": {"working": len(now), "needs_you": len(yours),
                   "sent": max(getattr(sent, "total", 0), len(sent)),
                   "skipped": len(skipped), "failed": len(failed)},
    }
