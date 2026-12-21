"""What Visaly has learnt about application forms: the questions they ask (and how they ask
them), the kinds of forms on each site, every time a form was filled, and what went wrong and
how it was put right.

Kept in the candidate's database (tables form_sites, form_questions, form_question_sites,
form_visits, form_issues) and written out as a readable report, forms-knowledge.md, in the
candidate's folder. The questions forms ask that have no answer yet are what to ask the
candidate, so that the next form can be filled and submitted without stopping.
"""

import json
from datetime import UTC, datetime
from urllib.parse import urlsplit

from . import forms, screening
from .db import transaction
from .portal import input_key

KINDS = screening.KINDS
REPORT = "forms-knowledge.md"

# How the forms of each portal behave, as seen while filling them.
PORTALS = {
    "workday": ("multi-step form behind a sign-in",
                ["sign-in first", "several steps", "reads the CV itself and prefills"]),
    "greenhouse": ("single page", ["often shown in a frame on the employer's own site",
                                   "lists you type into", "tick-box questions"]),
    "workable": ("single page", ["questions drawn after the CV is attached"]),
    "lever": ("single page", []),
    "ashby": ("single page", []),
    "smartrecruiters": ("multi-step form", []),
}

# What failed while filling forms, why, and how it was put right (2026-12-13/14). Added to the
# database once; new ones are added with issue().
SEED = [
    ("filling", "", "Forms opened in a separate test browser instead of Visaly's own browser",
     "The helper extension was loaded into another profile", "One helper, in Visaly's browser", "8985967", "fixed"),
    ("filling", "", "Visaly's browser kept running an old copy of the helper, so forms were not filled",
     "A browser keeps its copy of an extension's loader", "Helper folder per build; an old one is detected and the candidate asked to close the browser once", "b69d75c", "fixed"),
    ("queue", "", "Tasks stayed queued for ever after 'unable to open database file'",
     "The disk was full; the worker thread died on the error", "The worker retries; disk space freed", "1a7639c", "fixed"),
    ("queue", "", "Opening a filled form waited up to 5 minutes",
     "It waited behind the batch's writing and sending", "Form openings have a line of their own", "7ce4717", "fixed"),
    ("answers", "workable.com", "An optional cover-letter box was left empty",
     "Optional letter boxes were skipped", "A letter box is always filled, cut to its length limit", "a5bdee2", "fixed"),
    ("answers", "", "'I do not have a licence' was not chosen for a driving-licence question",
     "A 'no' written in words was not recognised", "Worded no options are chosen", "d94465a", "fixed"),
    ("answers", "", "Choices made on questions Visaly left were lost",
     "Only typed answers were kept", "Choices (lists, radio buttons, tick boxes) are kept for later forms", "003b9f2", "fixed"),
    ("workday", "myworkdayjobs.com", "The CV attached on 'Autofill with Resume' was dropped",
     "Workday redraws the page after an upload", "Attached again, then dropped onto the drop zone, until it holds", "b8ce973", "fixed"),
    ("workday", "myworkdayjobs.com", "Workday put the wrong company and degrees in My Experience",
     "Workday's own CV reader misread the CV", "Experience and education are set to the CV's own entries", "b8ce973", "fixed"),
    ("workday", "myworkdayjobs.com", "After signing in, the CV step was not filled",
     "Visaly stopped at the sign-in; Workday moved on without a new page load", "Visaly waits for the sign-in and carries on by itself", "39b6b9a", "fixed"),
    ("workday", "myworkdayjobs.com", "The phone number was put in Phone Extension",
     "Any question mentioning 'phone' was given the number", "Only the phone-number field gets it; earlier wrong answers are dropped", "c30d8ca", "fixed"),
    ("greenhouse", "databricks.com", "The form on the employer's site was not filled",
     "It is a Greenhouse form inside a frame", "The frame's form is opened as the page and filled", "a237627", "fixed"),
    ("greenhouse", "databricks.com", "Nothing was filled after the posting moved to another address",
     "databricks.com/...?gh_jid=N moves to www.databricks.com/...-N", "The job's number in the new address ties it to the application", "508b94c", "fixed"),
    ("greenhouse", "greenhouse.io", "Dropdowns, tick boxes and the CV were left on Greenhouse",
     "Lists you type into, 'Attach' labels and tick-box groups were not understood", "Each handled as a list, the CV found by the words around it, tick boxes as one question", "a69fee5", "fixed"),
    ("greenhouse", "greenhouse.io", "Greenhouse dropdowns did not open",
     "They open only on a whole press on the box", "Pressed the way they need", "9ebde12", "fixed"),
    ("answers", "greenhouse.io", "Visa dropdowns were left although answers were saved",
     "Answers written when the form was prepared were sentences and won over the candidate's Yes/No", "The candidate's own saved answers win; sentences are matched by their first word", "5b9cd42", "fixed"),
    ("jobs", "", "An Australian job was written for 'Sydney, Canada'",
     "'Sydney, Australia' was read as Sydney, Nova Scotia", "A country outside the markets is recognised and the job left out", "f2726c8", "fixed"),
    ("email", "", "A rejection email was not picked up",
     "The Mail app took minutes to list a 55,000-message inbox, so checks timed out", "Only the newest messages are asked for; Gmail can be read directly (IMAP); emails can be pasted on the Replies page", "", "fixed"),
    ("answers", "careers.patsnap.com", "The phone number was not filled on a form with a country-code menu",
     "Visaly chose the country after typing the number, and the menu wipes the number", "The country-code menu is left alone: the number with its +code sets it; a wiped number is put back", "", "fixed"),
    ("jobs", "careers.patsnap.com", "A Yes/No question about telling one's manager was left: the job was for the company's own staff",
     "Titles marked (Internal) were treated like any other job", "Jobs only for a company's own staff are never picked", "", "fixed"),
    ("answers", "", "'Current salary' got the same answer as 'salary expectation'",
     "Any question mentioning salary got the expected range", "Current pay is its own question, left for the candidate; old wrong answers are not reused", "", "fixed"),
    ("answers", "job-boards.greenhouse.io", "'Which of the following best describes you?' was answered 'I am an AI or automated program'",
     "The AI answered a question that checks who is filling in the form", "Such questions are never answered by Visaly, either way, and never saved: the candidate answers them", "", "fixed"),
    ("answers", "jobs.workable.com", "'Salary requirements' showed 4,200,048,000",
     "The box keeps digits only, so '£42,000 to £48,000 ...' ran together", "A box that takes only numbers gets one figure (the first, 42000)", "", "fixed"),
    ("panel", "", "The panel did not say why a question was left empty",
     "Only the question was listed", "Each question left shows its reason (not in your profile, choices do not fit, AI busy, page refused)", "", "fixed"),
]


MORE_PORTALS = {"greenhouse.io": "greenhouse", "lever.co": "lever", "ashbyhq.com": "ashby",
                "icims.com": "icims", "taleo.net": "taleo", "successfactors.com": "successfactors",
                "jobvite.com": "jobvite", "breezy.hr": "breezy", "pinpointhq.com": "pinpoint"}


def portal_of(url):
    try:
        name = forms.portal_for(str(url))[0]
    except ValueError:  # not an https address (a test page on this Mac)
        name = "generic"
    if name != "generic":
        return name
    host = (urlsplit(str(url)).hostname or "").lower()
    return next((p for suffix, p in MORE_PORTALS.items() if host == suffix or host.endswith("." + suffix)),
                "generic")


def now():
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _seed(connection):
    for area, site, problem, cause, fix, ref, status in SEED:
        connection.execute(
            "INSERT OR IGNORE INTO form_issues(at, area, site, problem, cause, fix, ref, status) "
            "VALUES (?,?,?,?,?,?,?,?)", (now(), area, site or None, problem, cause, fix, ref or None, status))


def issue(folder, area, problem, cause="", fix="", site="", ref="", status="open"):
    """Note something that went wrong (and, when known, how it was put right)."""
    if status not in ("fixed", "open", "workaround") or not problem.strip():
        raise ValueError("Give the problem, and a status of fixed, open or workaround.")
    with transaction(folder) as connection:
        _seed(connection)
        connection.execute(
            "INSERT INTO form_issues(at, area, site, problem, cause, fix, ref, status) VALUES "
            "(?,?,?,?,?,?,?,?) ON CONFLICT(problem) DO UPDATE SET cause=excluded.cause, "
            "fix=excluded.fix, ref=excluded.ref, status=excluded.status, at=excluded.at",
            (now(), area, site or None, problem.strip()[:300], cause[:500], fix[:500], ref[:80] or None, status))


def _kind(field):
    kind = field.get("kind") or field.get("type") or "text"
    return KINDS.get(kind, kind)


def record(folder, application_id, url, fields, left=()):
    """One step of a form, as the helper saw it: its questions, how each was asked, and which
    were filled or left. Called by the helper after every step it fills."""
    host = (urlsplit(str(url or "")).hostname or "").lower()
    if not host or not isinstance(fields, list):
        return 0
    portal = portal_of(url)
    kind, traits = PORTALS.get(portal, ("single page", []))
    left = {input_key(str(x)) for x in (left or [])}
    at = now()
    counted = 0
    with transaction(folder) as connection:
        _seed(connection)
        for field in fields[:120]:
            if not isinstance(field, dict):
                continue
            asked = " ".join(str(field.get("label") or "").split()).strip(" *")[:300]
            key = input_key(asked)
            if not key or field.get("type") == "password":
                continue
            options = [" ".join(str(o).split())[:200] for o in (field.get("options") or [])][:40]
            unanswered = key in left or bool(field.get("left"))
            connection.execute(
                "INSERT INTO form_questions(key, asked, kind, options_json, required, seen, filled, "
                "left, first_seen, last_seen) VALUES (?,?,?,?,?,1,?,?,?,?) ON CONFLICT(key) DO UPDATE "
                "SET asked=excluded.asked, kind=excluded.kind, options_json=CASE WHEN "
                "excluded.options_json != '[]' THEN excluded.options_json ELSE options_json END, "
                "required=MAX(required, excluded.required), seen=seen+1, filled=filled+excluded.filled, "
                "left=left+excluded.left, last_seen=excluded.last_seen",
                (key, asked, _kind(field), json.dumps(options, ensure_ascii=False),
                 int(bool(field.get("required"))), int(not unanswered), int(unanswered), at, at))
            connection.execute(
                "INSERT INTO form_question_sites(key, host, seen) VALUES (?,?,1) "
                "ON CONFLICT(key, host) DO UPDATE SET seen=seen+1", (key, host))
            counted += 1
        visits = connection.execute(
            "SELECT COUNT(*) FROM form_visits WHERE host=? AND application_id IS ?",
            (host, application_id)).fetchone()[0]
        connection.execute(
            "INSERT INTO form_sites(host, portal, kind, traits_json, first_seen, last_seen, visits, "
            "steps, questions) VALUES (?,?,?,?,?,?,1,1,?) ON CONFLICT(host) DO UPDATE SET "
            "last_seen=excluded.last_seen, visits=visits+1, steps=MAX(steps, ?), "
            "questions=(SELECT COUNT(*) FROM form_question_sites WHERE host=excluded.host)",
            (host, portal, kind, json.dumps(traits), at, at, counted, visits + 1))
        connection.execute(
            "INSERT INTO form_visits(application_id, host, url, at, fields, filled, left_json) "
            "VALUES (?,?,?,?,?,?,?)",
            (application_id, host, str(url)[:500], at, counted,
             sum(1 for f in fields if isinstance(f, dict) and not f.get("left")),
             json.dumps(sorted(left)[:40], ensure_ascii=False)))
    return counted


def view(folder):
    """Everything known, with each question's saved answer (or none)."""
    bank = screening.load_bank(folder)
    with transaction(folder) as connection:
        _seed(connection)
        questions = [dict(r) for r in connection.execute(
            "SELECT q.*, (SELECT GROUP_CONCAT(host, ', ') FROM form_question_sites s "
            "WHERE s.key = q.key) AS sites FROM form_questions q ORDER BY q.seen DESC, q.key")]
        sites = [dict(r) for r in connection.execute("SELECT * FROM form_sites ORDER BY last_seen DESC")]
        visits = [dict(r) for r in connection.execute(
            "SELECT * FROM form_visits ORDER BY id DESC LIMIT 50")]
        issues = [dict(r) for r in connection.execute(
            "SELECT * FROM form_issues ORDER BY status = 'fixed', id DESC")]
    for question in questions:
        question["options"] = json.loads(question.pop("options_json") or "[]")
        saved = bank.get(question["key"]) or {}
        question["answer"] = saved.get("value")
        question["answer_source"] = saved.get("source")
        sensitive = screening.sensitive_category(question["key"])
        question["private"] = bool(sensitive)
    for site in sites:
        site["traits"] = json.loads(site.pop("traits_json") or "[]")
    for visit in visits:
        visit["left"] = json.loads(visit.pop("left_json") or "[]")
    need = [q for q in questions if not q["answer"] and not q["private"] and q["left"] > 0]
    return {"questions": questions, "sites": sites, "visits": visits, "issues": issues,
            "need_answer": need,
            "kinds": sorted({q["kind"] for q in questions})}


def write_report(folder):
    """The readable copy, forms-knowledge.md in the candidate's folder. Returns its path."""
    data = view(folder)
    lines = ["# What Visaly knows about application forms", "",
             f"Updated {now()}. Kept in Visaly's database; this file is rewritten each time.", ""]
    lines += ["## Questions that still need your answer", ""]
    if data["need_answer"]:
        lines += ["| Question | Type | Choices | Asked on |", "|---|---|---|---|"]
        lines += [f"| {cell(q['asked'])} | {q['kind']} | {cell('; '.join(q['options'][:8]))} | {cell(q['sites'] or '')} |"
                  for q in data["need_answer"]]
    else:
        lines.append("None: every question a form has asked so far has an answer.")
    lines += ["", "## Questions forms ask", "",
              "| Question | Type | Choices | Saved answer | Seen | Filled | Left | Sites |",
              "|---|---|---|---|---|---|---|---|"]
    for q in data["questions"]:
        answer = "(private: from your privacy choices)" if q["private"] else (q["answer"] or "—")
        lines.append(f"| {cell(q['asked'])} | {q['kind']} | {cell('; '.join(q['options'][:8]))} | "
                     f"{cell(answer)} | {q['seen']} | {q['filled']} | {q['left']} | {cell(q['sites'] or '')} |")
    lines += ["", "## Types of questions", ""]
    for kind in data["kinds"]:
        count = sum(1 for q in data["questions"] if q["kind"] == kind)
        lines.append(f"- {kind}: {count}")
    lines += ["", "## Forms and types of forms", "",
              "| Site | Portal | Kind of form | How it behaves | Visits | Questions | Last seen |",
              "|---|---|---|---|---|---|---|"]
    lines += [f"| {s['host']} | {s['portal']} | {s['kind']} | {cell('; '.join(s['traits']))} | "
              f"{s['visits']} | {s['questions']} | {s['last_seen'][:10]} |" for s in data["sites"]]
    lines += ["", "## What failed and how it was solved", "",
              "| Status | Area | Site | What happened | Why | How it was solved | Commit |",
              "|---|---|---|---|---|---|---|"]
    lines += [f"| {i['status']} | {i['area']} | {i['site'] or ''} | {cell(i['problem'])} | {cell(i['cause'] or '')} | "
              f"{cell(i['fix'] or '')} | {i['ref'] or ''} |" for i in data["issues"]]
    path = folder / REPORT
    path.write_text("\n".join(lines) + "\n", "utf-8")
    path.chmod(0o600)
    return path


def cell(text):
    return " ".join(str(text).split()).replace("|", "/")[:220]


def from_bank(folder):
    """Questions already answered on earlier forms (the answer bank) that were seen before this
    database existed: added so the record starts complete."""
    bank = screening.load_bank(folder)
    at = now()
    with transaction(folder) as connection:
        _seed(connection)
        for key, entry in bank.items():
            if not isinstance(entry, dict):
                continue
            connection.execute(
                "INSERT OR IGNORE INTO form_questions(key, asked, kind, options_json, required, seen, "
                "filled, left, first_seen, last_seen) VALUES (?,?,?,?,0,1,1,0,?,?)",
                (key, entry.get("asked") or key, entry.get("kind") or "text",
                 json.dumps(entry.get("options") or [], ensure_ascii=False), at, at))
    return len(bank)
