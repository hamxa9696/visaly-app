"""Send one application from the dashboard's queue: `python -m ja.web.submit APP_ID`.

Uses the engine's own submission (portal adapters for Greenhouse, Lever and Ashby, the generic
form walker for the rest) and records the outcome as the daily run does. Robot checks, sign-ins
and questions outside the profile stop it: they are recorded as `submit_blocked` with the reason,
and the dashboard turns that into steps for the candidate. Prints one JSON line.
"""

import hashlib
import json
import os
import re
import sys
from datetime import date

from .. import forms, formtypes, guide, hosts, naming, policy, portal, run, tracking
from ..applylinks import eures_id, resolve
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


def application_email(package, how, given, job_number, docs, where=None):
    """A short, specific application email: the role, why this candidate (the opening of the
    cover letter written for this job), the employer's screening questions answered, contact."""
    from .. import screening  # noqa: PLC0415

    name = given.get("Full name") or ""
    title, company = package.get("title") or "advertised", package.get("company") or ""
    letter = screening.letter_text(docs.parent.parent, docs.name)
    opening = _pitch(letter)
    replies = [f"{q}\n{given[q]}" for q in how["questions"] if given.get(q)]
    city = given.get("City") or ""
    country = (package.get("country") or ("CA" if job_number else "")).upper()
    from ..screening import COUNTRY_NAMES  # noqa: PLC0415
    there = COUNTRY_NAMES.get(country) or "the country"
    body = "\n\n".join(filter(None, [
        "Dear Hiring Manager,",
        f"I am applying for the {title} position{f' at {company}' if company else ''}, advertised "
        f"{where or f'on Job Bank (job number {job_number})'}. My CV and cover letter are attached.",
        opening,
        ("My answers to your screening questions:\n\n" + "\n\n".join(replies)) if replies else "",
        " ".join(filter(None, [
            f"I am based in {city} and ready to relocate to {there} for this role." if city else "",
            support_line(state.folder(), {"country": country})])),
        "Thank you for considering my application. I would welcome the chance to talk.",
        "Kind regards,\n" + "\n".join(filter(None, [name, given.get("Phone"), given.get("Email")])),
    ]))
    files = [str(naming.named_copy(docs / f)) for f in ("cv.pdf", "letter.pdf") if (docs / f).is_file()]
    seen = f" (Job Bank #{job_number})" if job_number else ""
    # one line, and no dangling dash when the profile has no name yet
    subject = " ".join(f"Application for {title}{seen}{f' – {name}' if name.strip() else ''}".split())
    email = {"to": how["email"], "subject": subject,
             "body": body, "attachments": files, "include": how["include"], "pitch": opening}
    (docs / "email.json").write_text(json.dumps(email, ensure_ascii=False, indent=1), "utf-8")
    return email


def _pitch(letter):
    """The letter's first proof (a paragraph with a figure: "I closed US$2M+ ..."), not its
    career story, which read as generic on its own in a short email."""
    # a letter saved on Windows, or with spaces on its blank lines, has paragraphs too
    long = [p.strip() for p in re.split(r"\n[ \t]*\n", str(letter or "").replace("\r\n", "\n"))
            if len(p.strip()) > 120]
    return next((p for p in long if any(c.isdigit() for c in p)), long[0] if long else "")


CLICHES = ("passionate", "excited", "thrilled", "perfect fit", "dynamic", "synergy", "leverage",
           "i believe i would be", "i am confident that", "hit the ground running", "i am writing to",
           "!")


# capitalised words an email uses that name nothing the candidate could have invented
PLAIN = {"CV", "CVs", "English", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
         "Saturday", "Sunday", "January", "February", "March", "April", "May", "June", "July",
         "August", "September", "October", "November", "December"}

GREETING = re.compile(
    r"(?m)^\s*(dear|hi|hello|hey|greetings|good (morning|afternoon|evening)|to whom it may concern"
    r"|kind regards|best regards|warm regards|regards|best wishes|best,|yours (sincerely|faithfully"
    r"|truly)|sincerely|many thanks|thank you for (your time|considering|reading))(?!\w)", re.I)


def _numbers(text):
    """The figures in a text, as written without separators: "$2M", "1.5", "6+" → 2, 1.5, 6."""
    return {n.replace(",", "").rstrip(".") for n in re.findall(r"\d[\d,.]*", text)}


def check_pitch(paragraphs, sources, company, posting=""):
    """The writer's paragraphs, or a ValueError that says what to fix: length, clichés, and no
    figure the CV or letter does not state (an email must not claim more than they do)."""
    if not isinstance(paragraphs, list) or not 1 < len(paragraphs) < 5 \
            or not all(isinstance(p, str) and p.strip() for p in paragraphs):
        raise ValueError("Return two to four non-empty paragraphs.")
    text = "\n\n".join(p.strip() for p in paragraphs)
    words = len(text.split())
    problems = []
    if not 120 <= words <= 260:
        problems.append(f"Write 150 to 230 words; this is {words}.")
    invented = sorted(_numbers(text) - _numbers(sources))
    if invented:
        problems.append(f"These figures are not in the CV or letter: {', '.join(invented)}.")
    # a name (a tool, employer, certificate, place) the documents, the posting and the job do
    # not give: words capitalised mid-sentence are names
    known = (sources + "\n" + posting + "\n" + (company or "")).lower()
    names = set()
    for word in re.findall(r"(?<=[a-zß-ÿ,;:] )[A-ZÀ-Þ][\w&+.'’-]*[\w+]", text):
        name = re.sub(r"['’]s$", "", word)  # "Northwind's": the employer's own name
        if name.lower() not in known and not name.startswith(("I'", "I’")) and name not in PLAIN:
            names.add(name)
    if names:
        problems.append(f"These names are not in the CV, letter or posting: "
                        f"{', '.join(sorted(names))}.")
    used = [c for c in CLICHES if c in text.lower()]
    if used:
        problems.append(f"Remove: {', '.join(used)}.")
    if GREETING.search(text):
        problems.append("Leave out the greeting and sign-off; Visaly adds them.")
    if re.search(r"[—–―]|\s-{1,2}\s|--", text):  # an unspaced em dash is a dash too
        problems.append("Do not use dashes as punctuation.")
    if problems:
        raise ValueError(" ".join(problems))
    return [p.strip() for p in paragraphs]


def _cv_text(folder, app_id):
    path = folder / "applications" / app_id / "doc-model.json"
    try:
        blocks = json.loads(path.read_text("utf-8"))["cv"]["blocks"]
    except (OSError, ValueError, KeyError, TypeError):
        return ""
    if not isinstance(blocks, list):
        return ""
    return "\n".join(str(b.get("text")) for b in blocks if isinstance(b, dict) and b.get("text"))


def _posting_text(package, docs):
    """The advertisement itself: Job Bank's posting text, or what EURES showed."""
    found = re.search(r"jobbank\.gc\.ca/jobsearch/(jobposting(?:tfw)?)/(\d+)",
                      package.get("apply_url") or "")
    if found:
        from . import jobbank  # noqa: PLC0415

        try:
            return str(jobbank.posting(found.group(2), found.group(1))["description"] or "")[:4000]
        except (OSError, ValueError, KeyError, TypeError, RuntimeError):
            return ""
    how = _how(docs)
    who = how.get("employer") if isinstance(how.get("employer"), dict) else {}
    return "\n\n".join(p for p in (how.get("text"), who.get("about"))
                       if isinstance(p, str) and p.strip())[:4000]


def _how(docs):
    """how-to-apply.json as a dict, or {} (missing, broken, or not an object)."""
    try:
        how = json.loads((docs / "how-to-apply.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return how if isinstance(how, dict) else {}


def better_email(folder, docs, package, email, host=None, invoker=None):
    """The ready email with its middle written for this job by the candidate's writer: the
    posting's own asks tied to what the CV shows, nothing it does not. The plain email is kept
    when there is no writer or its answer fails the checks."""
    from ..writer.build import choose_host  # noqa: PLC0415

    pitch = email.get("pitch") or _pitch(screening_letter(folder, docs.name))
    if not pitch or pitch not in email.get("body", ""):
        return email
    host = host or choose_host(folder)
    if not host:
        return email
    cv, letter = _cv_text(folder, docs.name), screening_letter(folder, docs.name)
    how = _how(docs)
    found = how.get("found") if isinstance(how.get("found"), dict) else {}
    who = how.get("employer") if isinstance(how.get("employer"), dict) else {}
    payload = {"job": {k: package.get(k) for k in ("title", "company", "city", "country")},
               "posting": _posting_text(package, docs),
               "employer_site": found.get("site") or how.get("employer_site") or who.get("website"),
               "cv": cv[:6000], "letter": letter[:4000], "draft": pitch}
    extra = {"invoker": invoker} if invoker else {}
    paragraphs = None
    for _ in range(2):  # once more when the writer's connection dropped
        try:
            paragraphs, _ = hosts.ask(
                "application_email", payload,
                lambda result: check_pitch(result.get("paragraphs"), cv + "\n" + letter,
                                           package.get("company"), payload["posting"]),
                host=host, ref=docs.name, **extra)
            break
        except hosts.TaskFailed:  # answers that failed the checks three times
            break
        except (RuntimeError, OSError, ValueError):
            continue
    if not paragraphs:  # the plain email stays
        return email
    middle = "\n\n".join(paragraphs)
    better = {**email, "body": email["body"].replace(pitch, middle, 1), "pitch": middle,
              "written": "writer"}
    (docs / "email.json").write_text(json.dumps(better, ensure_ascii=False, indent=1), "utf-8")
    return better


def screening_letter(folder, app_id):
    from .. import screening  # noqa: PLC0415

    return screening.letter_text(folder, app_id)


def writer_search(folder):
    """The candidate's writer, searching the web for one employer; None without a writer."""
    from ..writer.build import choose_host  # noqa: PLC0415

    host = choose_host(folder)
    if not host:
        return None

    def ask(payload):
        def check(result):
            if not isinstance(result, dict):
                raise TypeError("Return one JSON object.")
            return result
        return hosts.ask("find_employer", payload, check, host=host, ref=payload.get("company"))[0]
    return ask


def eures(package, answers, docs, how_of=None, find=None, ask=None):
    """EURES only lists a job: send it the way its posting says. The employer's own page goes
    on to the usual sending, an email address gets a ready email the candidate sends from their
    mail app. When the posting names no way to apply, Visaly finds the employer's own site:
    this job on their careers page is sent like any form, else the address they take
    applications at gets the ready email (never sent without the candidate reading it)."""
    from ..applylinks import eures_how  # noqa: PLC0415

    how = (how_of or eures_how)(package["apply_url"]) or {}
    write = lambda: (docs / "how-to-apply.json").write_text(  # noqa: E731
        json.dumps(how, ensure_ascii=False, indent=1), "utf-8")
    write()
    if how.get("link"):
        return {**package, "apply_url": how["link"]}

    if how.get("emails"):
        raise _email(package, answers, docs, how["emails"][0], how.get("text") or "", "on EURES")
    who = how.get("employer") or {}
    route = _employer_route(
        package, answers, docs, how, write, find, ask, name=who.get("name"),
        about=who.get("about"), website=who.get("website"), where="on EURES")
    if route:
        return route
    where = (how.get("found") or {}).get("careers") or (how.get("found") or {}).get("site")
    raise ValueError("NO_ROUTE: EURES lists this job but names no form, email address or web "
                     "page to apply on" + (f", and {where} shows no email address or this job"
                                           if where else ", and Visaly could not find the "
                                           "employer's own website") + ". Nothing was sent.")


def _email(package, answers, docs, address, include, where, job_number=None, found_on=None):
    """The ready application email, as the stop that shows it on the candidate's card."""
    given = answers([{"label": q, "type": "text", "required": True, "options": []}
                     for q in ("Full name", "Email", "Phone", "City")])
    ready = application_email(package, {"email": address, "questions": [], "include": include},
                              given, job_number, docs, where=where)
    if found_on:  # found by Visaly, not given by the posting: the candidate checks it first
        ready["found_on"] = found_on
        (docs / "email.json").write_text(json.dumps(ready, ensure_ascii=False, indent=1), "utf-8")
    return EmailReady(ready)


def _employer_route(package, answers, docs, how, write, find, ask, *, name=None, about=None,
                    website=None, where=None, job_number=None):
    """When a job board names no way to apply: the employer's own site. This job on their
    careers page goes on to the usual sending (returned); the address they take applications
    at gets the ready email (raised). None when neither is found."""
    from .. import employer  # noqa: PLC0415

    website = str(website or "").strip() or None
    if website and website.lower().startswith("http://"):
        website = "https://" + website[len("http://"):]
    found = (find or employer.find)(
        name or package.get("company") or "", package.get("title") or "", about or "",
        package.get("country"), website=website,
        place=tuple(filter(None, (package.get("city"), package.get("region")))),
        ask=ask if ask is not None else writer_search(docs.parent.parent)) or {}
    how["found"] = found
    write()
    if found.get("job"):
        return {**package, "apply_url": found["job"]}
    if found.get("emails"):
        raise _email(package, answers, docs, found["emails"][0], how.get("include") or "", where,
                     job_number, found.get("site") or found.get("careers")
                     or (found.get("pages") or [None])[0])
    return None


def job_bank(package, answers, docs, how_of=None, find=None, ask=None):
    """Job Bank postings: read "how to apply". A website goes on to the usual sending; an email
    address gets a ready email (CV, letter, answers to the employer's screening questions) that
    the candidate sends from Mail; Direct Apply needs the candidate's own Job Bank sign-in."""
    import re  # noqa: PLC0415

    from . import jobbank  # noqa: PLC0415

    found = re.search(r"/(jobposting(?:tfw)?)/(\d+)", package.get("apply_url") or "", re.I)
    if not found:
        # trying again cannot add a number: the posting itself says how to apply
        raise ValueError("NO_ROUTE: the Job Bank link has no posting number, so Visaly could "
                         "not read how to apply. Nothing was sent.")
    path, job_id = found.group(1).lower(), found.group(2)
    how = {"email": None, "website": None, "direct_apply": False, "include": "", "questions": [],
           "other": [], **((how_of or jobbank.how_to_apply)(job_id, path) or {})}
    write = lambda: (docs / "how-to-apply.json").write_text(  # noqa: E731
        json.dumps(how, ensure_ascii=False, indent=1), "utf-8")
    write()
    # the number the posting shows ("Job Bank #3665116"), not the one in its web address
    number = str(how.get("number") or job_id)
    if how["website"] and not how["email"] and not jobbank._on_job_bank(how["website"]):  # noqa: SLF001
        return {**package, "apply_url": how["website"]}
    if how["email"]:
        labels = ["Full name", "Email", "Phone", "City"]
        fields = [{"label": q, "type": "text", "required": True, "options": []}
                  for q in [*labels, *how["questions"]]]
        given = answers(fields)
        missing = [q for q in how["questions"] if not given.get(q)]
        if missing:
            # a question card: answered once, then the email is written (it was a "try
            # again" card that asked nothing and stopped the same way each time)
            stop = ValueError("UNANSWERED: Answer the employer's screening questions first.")
            stop.questions = missing
            raise stop
        raise EmailReady(application_email(package, how, given, number, docs))
    # Direct Apply (the candidate's own Job Bank sign-in) or by post only: the employer's own
    # site first, for this job there or the address they take applications at
    route = _employer_route(package, answers, docs, how, write, find, ask,
                            website=how.get("employer_site"),
                            where=f"on Job Bank (job number {number})", job_number=number)
    if route:
        return route
    if how["direct_apply"]:
        raise ValueError("NEEDS_ACCOUNT: Job Bank Direct Apply needs your own Job Bank sign-in.")
    # no online way at all: a card to find one, never "try again", which read the same page
    # and stopped the same way each time
    other = " or ".join(way.lower() for way in how.get("other") or [])
    raise ValueError("NO_ROUTE: " + (
        f"Job Bank takes applications for this job only {other} (see How to apply on the "
        "posting), not online" if other else
        "Job Bank lists this job but names no form, email address or web page to apply on")
        + ", and Visaly found no other way on the employer's own website. Nothing was sent.")


def _on_job_bank(url):
    """A Job Bank address, by its own host: jobbank.gc.ca.example.com is another site."""
    from . import jobbank  # noqa: PLC0415

    return jobbank._on_job_bank(url)  # noqa: SLF001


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
            if _on_job_bank(package.get("apply_url")) or eures_id(package.get("apply_url")):
                try:
                    package = (eures if eures_id(package.get("apply_url")) else job_bank)(
                        package, capture, docs)
                except EmailReady as ready:
                    ready.email = better_email(folder, docs, package, ready.email)
                    if ready.email.get("found_on") or not policy.load(folder).get(
                            "dashboard", {}).get("email_auto", {}).get("on"):
                        raise  # the candidate sends it from the card
                    from . import mailer  # noqa: PLC0415

                    mailer.check()  # before the attempt is recorded, so a failure leaves nothing
                    begin(hashlib.sha256(json.dumps(ready.email, sort_keys=True).encode()).hexdigest())
                    try:
                        went = mailer.send(ready.email, folder / "applications")
                    except RuntimeError as error:
                        # Mail kept it in its Outbox: not sent, so not recorded as started
                        with transaction(folder) as connection:
                            connection.execute(
                                "DELETE FROM submission_attempts WHERE application_id = ? AND "
                                "state = 'started'", (app_id,))
                        raise ValueError(f"EMAIL_STUCK: {str(error).removeprefix('Mail: ')}") \
                            from error
                    return finish(f"Emailed to {ready.email['to']} from "
                                  f"{'Mail' if went == 'mail' else 'your mailbox'}: "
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
