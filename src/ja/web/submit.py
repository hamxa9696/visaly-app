"""Send one application from the dashboard's queue: `python -m ja.web.submit APP_ID`.

Uses the engine's own submission (portal adapters for Greenhouse, Lever and Ashby, the generic
form walker for the rest) and records the outcome as the daily run does. Robot checks, sign-ins
and questions outside the profile stop it: they are recorded as `submit_blocked` with the reason,
and the dashboard turns that into steps for the candidate. Prints one JSON line.
"""

import hashlib
import json
import os
import sys
from datetime import date

from .. import forms, formtypes, guide, hosts, naming, policy, portal, run, tracking
from ..applylinks import resolve
from ..db import Busy, exclusive, transaction
from ..inputs import encode
from ..render import chromium_override
from ..workflow import support_line
from . import state, tabs


class EmailReady(ValueError):
    """The employer takes applications by email; the email is ready."""

    def __init__(self, email):
        super().__init__(f"EMAIL_APPLY: the employer takes applications by email at {email['to']}.")
        self.email = email


def application_email(package, how, given, job_number, docs):
    """A short, specific application email: the role, why this candidate (the opening of the
    cover letter written for this job), the employer's screening questions answered, contact."""
    from .. import screening  # noqa: PLC0415

    name = given.get("Full name") or ""
    title, company = package.get("title") or "advertised", package.get("company") or ""
    letter = screening.letter_text(docs.parent.parent, docs.name)
    long = [p for p in letter.split("\n\n") if len(p) > 120]
    # the letter's first proof (a paragraph with a figure: "I closed US$2M+ ..."), not its
    # career story, which read as generic on its own in a short email
    opening = next((p for p in long if any(c.isdigit() for c in p)), long[0] if long else "")
    replies = [f"{q}\n{given[q]}" for q in how["questions"] if given.get(q)]
    city = given.get("City") or ""
    body = "\n\n".join(filter(None, [
        "Dear Hiring Manager,",
        f"I am applying for the {title} position{f' at {company}' if company else ''}, advertised "
        f"on Job Bank (job number {job_number}). My CV and cover letter are attached.",
        opening,
        ("My answers to your screening questions:\n\n" + "\n\n".join(replies)) if replies else "",
        " ".join(filter(None, [
            f"I am based in {city} and ready to relocate to Canada for this role." if city else "",
            support_line(state.folder(), {"country": "CA"})])),
        "Thank you for considering my application. I would welcome the chance to talk.",
        "Kind regards,\n" + "\n".join(filter(None, [name, given.get("Phone"), given.get("Email")])),
    ]))
    files = [str(naming.named_copy(docs / f)) for f in ("cv.pdf", "letter.pdf") if (docs / f).is_file()]
    email = {"to": how["email"], "subject": f"Application for {title} (Job Bank #{job_number}) – {name}",
             "body": body, "attachments": files, "include": how["include"]}
    (docs / "email.json").write_text(json.dumps(email, ensure_ascii=False, indent=1), "utf-8")
    return email


def job_bank(package, answers, docs):
    """Job Bank postings: read "how to apply". A website goes on to the usual sending; an email
    address gets a ready email (CV, letter, answers to the employer's screening questions) that
    the candidate sends from Mail; Direct Apply needs the candidate's own Job Bank sign-in."""
    import re  # noqa: PLC0415

    from . import jobbank  # noqa: PLC0415

    found = re.search(r"/(jobposting(?:tfw)?)/(\d+)", package["apply_url"])
    if not found:
        raise ValueError("FORM_DESTINATION: the Job Bank link has no posting number.")
    how = jobbank.how_to_apply(found.group(2), found.group(1))
    (docs / "how-to-apply.json").write_text(json.dumps(how, ensure_ascii=False, indent=1), "utf-8")
    if how["website"] and not how["email"]:
        return {**package, "apply_url": how["website"]}
    if how["email"]:
        labels = ["Full name", "Email", "Phone", "City"]
        fields = [{"label": q, "type": "text", "required": True, "options": []}
                  for q in [*labels, *how["questions"]]]
        given = answers(fields)
        missing = [q for q in how["questions"] if not given.get(q)]
        if missing:
            stop = ValueError("Answer the employer's screening questions first.")
            stop.questions = missing
            raise stop
        raise EmailReady(application_email(package, how, given, found.group(2), docs))
    if how["direct_apply"]:
        raise ValueError("NEEDS_ACCOUNT: Job Bank Direct Apply needs your own Job Bank sign-in.")
    raise ValueError("FORM_UNAVAILABLE: Job Bank shows no online way to apply for this job.")


def _known_refuser(folder, package):
    url = resolve(package.get("apply_url"), package.get("company"))
    try:
        portal.portal_vendor(url or "")
    except ValueError:
        return False
    return tabs.refuses(folder, url)


def main(app_id):
    try:
        with exclusive():  # one Rolecraft writer at a time, as the schedule and agents use
            return send(app_id)
    except Busy:
        print(json.dumps({"ok": True, "state": "busy"}))
        return 0


def send(app_id):
    os.environ.pop("ROLECRAFT_HOST", None)  # the dashboard is not an agent session
    folder = state.folder()
    if not policy.auto_submit_enabled(folder):
        print(json.dumps({"ok": False, "error": "Automatic sending is off. Turn it on in Auto-apply."}))
        return 1
    writer = policy.load(folder).get("writer")
    host = hosts.detect_host(writer if writer in hosts.HOSTS else "auto")
    docs = folder / "applications" / app_id
    (docs / "blocker.png").unlink(missing_ok=True)

    def submitter(package, answers, approved, begin, finish):
        """The engine's own submitter; also keeps the answers given and a picture on a stop."""
        package = {**package, "screenshot": str(docs / "blocker.png"),
                   "after_screenshot": str(docs / "after-submit.png"),
                   "after_text": str(docs / "after-submit.txt")}

        def capture(fields):
            values = answers(fields)
            capture.values = values
            capture.labels = [f.get("label") for f in fields if f.get("type") != "file"]
            return values

        capture.values, capture.labels = {}, []
        try:
            if "arbeitnow." in (package.get("apply_url") or ""):
                # a job-board listing: send through the employer's own form it links to
                package = {**package, "apply_url": resolve(package["apply_url"],
                                                           package.get("company"))}
            if "jobbank.gc.ca" in (package.get("apply_url") or ""):
                try:
                    package = job_bank(package, capture, docs)
                except EmailReady as ready:
                    if not policy.load(folder).get("dashboard", {}).get("email_auto", {}).get("on"):
                        raise  # the candidate sends it from the card
                    from . import mailer  # noqa: PLC0415

                    mailer.check()  # before the attempt is recorded, so a failure leaves nothing
                    begin(hashlib.sha256(json.dumps(ready.email, sort_keys=True).encode()).hexdigest())
                    mailer.send(ready.email, folder / "applications")
                    return finish(f"Emailed to {ready.email['to']} from "
                                  f"{'Mail' if mailer.mail_app() else 'your mailbox'}: "
                                  f"{ready.email['subject']}")
            kind = formtypes.of(resolve(package.get("apply_url"), package.get("company")))
            if kind.get("handling") == "account":
                # nothing to try: the form sits behind the candidate's own account there
                raise ValueError(f"NEEDS_ACCOUNT: {kind['name']} needs your own account at this "
                                 "employer, so sign in there (your CV and cover letter are ready).")
            if _known_refuser(folder, package):
                # this employer's robot check turned the last automatic send away: read the
                # form and answer it (kept for the ready tab), but do not press Submit again
                review = portal.review_application(
                    {**package, "apply_url": resolve(package.get("apply_url"),
                                                     package.get("company"))},
                    capture, chromium_override())
                if review["missing_required_fields"]:
                    stop = ValueError("Complete the unresolved required fields before "
                                      "submitting: "
                                      + "; ".join(review["missing_required_fields"])[:200])
                    stop.questions = list(review["missing_required_fields"])
                    raise stop
                raise ValueError("CAPTCHA_REFUSED: this employer's robot check turns automatic "
                                 "sends away. Nothing was sent.")
            return run.default_submitter(package, capture, approved, begin, finish)
        finally:
            report = getattr(answers, "report", None) or {}
            record = {"at": state.now(), "answers": capture.values, "fields": capture.labels,
                      "unanswered": [p["label"] for p in report.get("parked", [])],
                      "sources": {k: report.get(k, 0) for k in ("bank", "rules", "model")}}
            path = docs / "answers.json"
            try:  # an attempt that never reached the questions keeps what was answered before
                before = json.loads(path.read_text("utf-8"))
            except (OSError, ValueError):
                before = {}
            # where the form itself is: opened directly when the candidate submits it themselves
            record["form_url"] = forms.found["form_url"] or before.get("form_url")
            record["brief"] = report.get("brief") or before.get("brief")
            record["unknown"] = sorted({*(before.get("unknown") or []),
                                        *(report.get("unknown") or [])}
                                       - set(capture.values))
            if not capture.values and before.get("answers"):
                record.update(answers=before["answers"], fields=before.get("fields") or [],
                              sources=before.get("sources") or record["sources"])
            else:
                record["answers"] = {**(before.get("answers") or {}), **capture.values}
            path.write_text(json.dumps(record, ensure_ascii=False, indent=1), "utf-8")
            path.chmod(0o600)

    # a page whose buttons the walker does not know: one small question to the model
    forms.advisor = guide.advisor(host, run.logger(folder))
    try:
        result = run.submit(folder, app_id, date.today(), submitter, host=host)
    except Exception as error:  # noqa: BLE001 - every stop becomes a 'needs you' card
        detail = str(error)[:300]
        if "CAPTCHA_REFUSED" in detail:
            with transaction(folder) as connection:
                url = tracking.ready_package(connection, folder, app_id).get("apply_url")
            tabs.note_refusal(folder, resolve(url))
        questions = getattr(error, "questions", None)
        if questions:  # kept whole, so the dashboard can ask each one
            detail += "\nQUESTIONS " + json.dumps([q[:300] for q in questions[:30]])
        with transaction(folder) as connection:
            run.event(connection, "submit_blocked", app_id, detail)
        print(json.dumps({"ok": True, "state": "blocked", "reason": str(error)[:300]}))
        return 0
    kind = "submitted" if result.get("state") == "submitted" else "submit_uncertain"
    with transaction(folder) as connection:
        run.event(connection, kind, app_id, encode(result)[:500])
    print(json.dumps({"ok": True, "state": kind}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
