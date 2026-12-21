"""Answering an application form's questions before the form is opened.

Some hiring platforms publish every question of a job's form, with its choices: Greenhouse
(`?questions=true` on the job board API) and Recruitee (the offer's open questions). Once the
CV and letter are written, Visaly reads those questions and answers them as the form would ask
them (the answer bank, the candidate's standing answers and rules, then the AI once for what is
left), and keeps the answers with the application. When the candidate opens the form, it fills
from them at once instead of waiting for the AI.

python -m ja.web.ahead APP-ID   (prints one JSON line: how many were answered ahead)
"""

import json
import re
import sys
import urllib.request
from urllib.parse import parse_qs, urlsplit

from .. import screening, tracking
from ..applylinks import resolve
from . import state

TIMEOUT = 10
# the platforms' kinds of question, as the form's own controls are called in fill.js
GREENHOUSE_TYPES = {"input_text": "text", "textarea": "textarea", "multi_value_single_select": "select",
                    "multi_value_multi_select": "checkbox", "input_hidden": None, "input_file": None}
SKIP = re.compile(r"^(first|last|full|preferred)? ?name$|^e-?mail|^phone|^resume|^cv\b|^cover letter$",
                  re.IGNORECASE)  # filled from the profile and the documents, never asked


def _get_json(url):
    request = urllib.request.Request(url, headers={"Accept": "application/json",  # noqa: S310
                                                   "User-Agent": "Visaly"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as reply:  # noqa: S310 - https only
        return json.loads(reply.read().decode("utf-8"))


def greenhouse_ids(url, board=None):
    """(board, job id) of a Greenhouse form or posting link, else None. Most employers link
    to the job on their own site (`?gh_jid=<id>`): then the board Visaly found it on
    (`greenhouse:<board>`) names it."""
    parts = urlsplit(url or "")
    host = (parts.hostname or "").lower()
    query = parse_qs(parts.query)
    if (board or "").startswith("greenhouse:") and (query.get("gh_jid") or [""])[0].isdigit():
        return board.split(":", 1)[1], query["gh_jid"][0]
    if host.endswith("greenhouse.io"):
        if query.get("for") and query.get("token"):  # the embedded form
            return query["for"][0], query["token"][0]
        found = re.match(r"^/([\w-]+)/jobs/(\d+)", parts.path)
        if found:
            return found.group(1), found.group(2)
    return None


def recruitee_ids(url):
    """(company, offer slug) of a Recruitee posting, else None."""
    parts = urlsplit(url or "")
    host = (parts.hostname or "").lower()
    found = re.match(r"^/o/([\w-]+)", parts.path)
    if host.endswith(".recruitee.com") and found:
        return host.split(".")[0], found.group(1)
    return None


def questions(url, get=_get_json, board=None):
    """The form's own questions for a posting, as fill.js would see them: label, type,
    required, options. Empty when the platform does not publish them."""
    found = []
    ids = greenhouse_ids(url, board)
    if ids:
        data = get(f"https://boards-api.greenhouse.io/v1/boards/{ids[0]}/jobs/{ids[1]}?questions=true")
        for item in data.get("questions") or []:
            label = " ".join(str(item.get("label") or "").split())
            fields = [f for f in item.get("fields") or [] if GREENHOUSE_TYPES.get(f.get("type"))]
            if not label or not fields or SKIP.search(label):
                continue
            field = fields[0]
            found.append({"label": label[:300], "type": GREENHOUSE_TYPES[field["type"]],
                          "required": bool(item.get("required")),
                          "options": [str(v.get("label"))[:200] for v in field.get("values") or []][:60]})
        return found
    ids = recruitee_ids(url)
    if ids:
        offer = get(f"https://{ids[0]}.recruitee.com/api/offers/{ids[1]}").get("offer") or {}
        for item in offer.get("open_questions") or []:
            label = " ".join(str(item.get("body") or item.get("title") or "").split())
            if not label or SKIP.search(label):
                continue
            options = [str(o.get("body") or o.get("title") or "")[:200]
                       for o in item.get("open_question_options") or []]
            kind = str(item.get("kind") or "")
            found.append({"label": label[:300], "required": bool(item.get("required")),
                          "type": "select" if options and "single" in kind else
                          "checkbox" if options else "textarea" if "text" in kind and "string" not in kind else "text",
                          "options": [o for o in options if o][:60]})
    return found


def answer_ahead(app_id, *, host=None, get=_get_json):
    """Answer an application's published form questions now and keep the answers."""
    from . import extract, handoff  # noqa: PLC0415 - the reading tools load late

    folder = state.folder()
    with state.db() as connection:
        package = tracking.ready_package(connection, folder, app_id)
    url = resolve(package.get("apply_url"), package.get("company")) or package.get("apply_url")
    board = None
    with state.db() as connection:  # the board the job was found on: names a Greenhouse job
        found = connection.execute(  # linked on the employer's own site
            "SELECT j.external_id FROM applications a JOIN jobs j ON j.id = a.job_id"
            " WHERE a.id = ?", (app_id,)).fetchone()
        if found and found[0]:
            row = connection.execute("SELECT board FROM vacancies WHERE id = ?",
                                     (str(found[0]).rsplit("-", 1)[0],)).fetchone()
            board = row[0] if row else None
    try:
        asked = questions(url, get=get, board=board)
    except (OSError, ValueError, KeyError, TypeError):
        asked = []
    if not asked:
        return {"app": app_id, "asked": 0, "answered": 0}
    try:
        saved = json.loads((folder / "applications" / app_id / "answers.json").read_text("utf-8"))
    except (OSError, ValueError):
        saved = {}
    known = {screening.input_key(label) for label in (saved.get("answers") or {})}
    asked = [q for q in asked if screening.input_key(q["label"]) not in known]
    if not asked:
        return {"app": app_id, "asked": 0, "answered": 0}
    answer = screening.resolver_for(folder, app_id, host=host if host is not None else extract.cloud_host())
    values = answer(asked) or {}
    report = getattr(answer, "report", None) or {}
    handoff.keep_answers(folder, app_id, asked, values, report, ahead=state.now())
    return {"app": app_id, "asked": len(asked), "answered": len(values)}


def main():
    result = answer_ahead(sys.argv[1])
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
