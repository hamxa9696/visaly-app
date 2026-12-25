"""One applying run from the dashboard: country by country, until each has its number sent.

Start → for the first country in the candidate's order, take the best jobs (forms Visaly can
send first, then the strongest visa route), and for each one in turn: read the ad, write the CV
and letter, send. A job that stops for the candidate (robot check, sign-in, a question) is put
aside with its steps and the run moves on. When the country has `per_country` sent, or no jobs
are left, the next country starts. Every step is logged.

The run only drives the dashboard's own task queue (prepare, write, submit), so the usual
memory checks, the one-writer lock and the engine's submission checks all still apply. Sending
needs the candidate's one-time consent; the daily limit pauses the run until tomorrow.
"""

import json
import re
import threading
import time
import uuid
from datetime import date
from urllib.parse import parse_qs, urlsplit

from .. import policy, run
from ..portal import VENDORS
from . import autopilot, fit, fresh, places, state, tasks

DEFAULT_PER_COUNTRY = 10
ACTIVE = ("picked", "reading", "writing", "sending")
# stops only the candidate can clear. "stuck" (an email waiting in the Outbox) and "posting"
# (no way to apply named) were missing: the next batch picked the job again, wrote the email
# a second time beside the one in the Outbox, or stopped the same way again
HUMAN = {"robot", "signin", "question", "check", "email", "form", "stuck", "posting"}
_lock = threading.Lock()


def _path():
    return state.folder() / "dashboard-run.json"


def load():
    try:
        return json.loads(_path().read_text("utf-8"))
    except (FileNotFoundError, ValueError):
        return None


def _save(data):
    from .. import desktop  # noqa: PLC0415

    desktop.write_private(_path(), json.dumps(data, indent=1))
    remember_batches(data)


def _batches_path():
    return state.folder() / "batches.json"


def batch_of():
    """{application: the batch it was prepared in}: kept after a new run replaces the last."""
    try:
        known = json.loads(_batches_path().read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(known, dict):  # not the file Visaly writes: no batches known
        return {}
    out = {}
    for app_id, batch in known.items():  # a batch is a whole number; anything else is dropped
        try:
            number = int(batch)
        except (TypeError, ValueError, OverflowError):
            continue
        if number > 0 and not isinstance(batch, bool):
            out[str(app_id)] = number
    return out


def remember_batches(data):
    """Note the batch of each application this run has, so its card keeps its batch later."""
    from .. import desktop  # noqa: PLC0415

    if not isinstance(data, dict) or not data.get("batch"):
        return
    try:
        batch = int(data["batch"])
    except (TypeError, ValueError, OverflowError):
        return
    known = batch_of()
    new = {i["app_id"]: batch for i in data.get("items") or []
           if isinstance(i, dict) and i.get("app_id") and i["app_id"] not in known}
    if new:
        desktop.write_private(_batches_path(), json.dumps({**known, **new}, indent=1))


def _log(data, text, level="info", country=None):
    data["log"].append({"at": state.now(), "country": country or _country(data), "text": text,
                        "level": level})
    data["log"] = data["log"][-400:]


def _country(data):
    countries = data.get("countries") or []
    index = data.get("current", 0)
    return countries[index] if index < len(countries) else None


def sendable(url):
    """Forms Visaly can usually send on its own: Greenhouse, Lever, Ashby (and Greenhouse
    forms embedded in a careers page)."""
    if not url:
        return False
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if any(host in hosts for hosts in VENDORS.values()):
        return True
    return bool(parse_qs(parts.query).get("gh_jid"))


# --- starting and stopping -----------------------------------------------------------------


def shortlist(country, blue=True, cards=None, every_route=False):
    """The relevant jobs in one country, from titles alone (no model call): the candidate's own
    kind of role (white collar) first, then hands-on jobs anyone can be trained for (blue
    collar) when `blue`. Other professions and jobs aimed at another region never appear.
    `every_route`: jobs with no visa route on record come too (lane 'open'), for the batches
    that follow once every job with a route has been tried."""
    from .app import jobs  # noqa: PLC0415 - the same list the Jobs page shows

    if cards is None:
        cards = jobs(country=country, family=True, blue=blue, limit=200)["jobs"]
    else:  # every country's list, built once (in the Jobs page's order): this country's part
        cards = [c for c in cards if (c["country"] or "").upper() == country.upper()]
        cards = cards if every_route else cards[:200]
    cards = [c for c in cards
             if (c["route_kind"] in ("programme", "register", "ad", "form") or every_route)
             and c["saved"] != "hidden"]
    cards.sort(key=lambda c: (c["collar"] != "white", -c["chance"], not sendable(c["url"])))
    return [{"id": c["id"], "title": c["title"], "company": c["company"], "collar": c["collar"],
             "category": c["category"], "lane": "program" if c["route_kind"] == "programme"
             else "visa" if c["route_kind"] in ("register", "ad", "form") else "open", "route": c["tier_label"], "sendable": sendable(c["url"]), "chance": c["chance"],
             "size": c["size"], "location": c.get("location") or ""}
            for c in cards]


def _all_cards(blue):
    """Every country's relevant jobs, in the Jobs page's order (built once per batches call;
    it was built again for each country, six times a page)."""
    from .app import jobs  # noqa: PLC0415

    return jobs(family=True, blue=blue, every=True)["jobs"]


# --- batches: every found job, by priority, in runs of a fixed size ---------------------------

DEFAULT_BATCH = 10


def _tried(folder):
    """Jobs a run has already taken (sent, waiting on the candidate, or skipped): they never
    go into a later batch. Remembered across runs."""
    dash = policy.load(folder).get("dashboard", {})
    known = set(dash.get("batched") or [])
    items = (load() or {}).get("items", [])
    # a job skipped for a hiccup (busy database, writer signed out) was never really tried
    again = {i["vacancy_id"] for i in items  # a job Visaly failed on was not tried either
             if is_failed(i) or (i["stage"] == "skipped" and (i.get("transient")
                                                              or transient(i.get("detail"))))}
    current = {i["vacancy_id"] for i in items} - again
    if (current - known) or (again & known):
        known = (known | current) - again
        fresh.save(folder, batched=sorted(known))
    return known


COLLARS = ("white", "blue")  # the candidate's own kind of role; hands-on work


def batches(size=None, per_company=None, any_role=None, place=None, collar=None, routes=None):
    """All relevant jobs with a visa route, best chance first, cut into batches. Inside a
    batch no employer appears more than `per_company` times; the rest move to later batches.
    `place`: only jobs in these countries (CA) or parts of one (GB-SCT, Scotland), comma
    separated. `collar`: 'white' (your own kind of role) or 'blue' (hands-on work) alone.
    `routes`: 'only' keeps jobs with a visa route; otherwise they come first, then the rest."""
    wanted = {p.strip() for p in str(place or "").upper().split(",") if p.strip()}
    place = ",".join(sorted(wanted))
    collar = collar if collar in COLLARS else None
    routes = "only" if routes == "only" else "first"
    folder = state.folder()
    dash = policy.load(folder).get("dashboard", {})
    size = max(3, min(int(size or dash.get("batch_size") or DEFAULT_BATCH), 30))
    per_company = max(1, min(int(per_company or dash.get("per_company") or 2), 10))
    any_role = dash.get("any_role", True) if any_role is None else bool(any_role)
    any_role = any_role or collar == "blue"  # hands-on work asked for by name
    from ..writer import results  # noqa: PLC0415

    # what the candidate applied after reviewing their results, for each writer
    by_collar = {c: results.active(folder, c) for c in results.COLLARS}
    changes = {"country_first": list(dict.fromkeys(by_collar["white"]["country_first"]
                                                   + by_collar["blue"]["country_first"]))}
    order = fresh.settings(folder)["countries"]
    first = [c for c in changes["country_first"] if c in order]
    order = first + [c for c in order if c not in first]
    tried = _tried(folder)
    pool, seen, left_out = [], set(), {}
    own = fit.profile()
    every = _all_cards(any_role)  # one list for every country, not one build per country
    listed = [(rank, code, shortlist(code, blue=any_role, cards=every, every_route=True))
              for rank, code in enumerate(order)]
    eligible = []
    with state.read() as connection:
        ads = {row["id"]: json.loads(row["vacancy_json"]).get("description") or ""
               for row in connection.execute("SELECT id, vacancy_json FROM vacancies")}
        applied = _applied(connection)
        for rank, code, cards in listed:
            for card in cards:
                if card["id"] in tried:
                    continue
                found = _existing(connection, card["id"])
                if job_key(card["company"], card["title"]) in applied and not found:
                    continue  # the same job, applied for from another board
                if found and found["app_id"] and (_done_before(connection, found["app_id"])
                                                  or found["state"] == "parked"):
                    continue
                eligible.append((rank, code, card))
    # Matching can be expensive; do not hold the database's writer lock while doing it.
    for rank, code, card in eligible:
        same = (card["company"].casefold(), " ".join(card["title"].casefold().split()))
        if same in seen:
            continue
        seen.add(same)
        mine = by_collar["blue" if card.get("collar") == "blue" else "white"]
        if results.matches(card["title"], mine["stop_role"]):
            why = "you chose to stop applying for these roles (Strategy page)"
            left_out[why] = left_out.get(why, 0) + 1
            continue
        match = fit.of(card["id"], card["title"], card["company"], ads.get(card["id"], ""),
                       own=own, country=code, collar=card.get("collar"))
        if not match["fits"]:
            left_out[match["why"]] = left_out.get(match["why"], 0) + 1
            continue
        pool.append({**card, "country": code, "rank": rank, "close": match["close"],
                     "focus": results.matches(card["title"], mine["focus_role"]),
                     "matched": match["matched"],
                     "region": places.region_of(code, card.get("location"))})
    # the places a batch can be made for, with how many jobs each has
    counts = {}
    for card in pool:
        for key in filter(None, (card["country"], card["region"])):
            counts[key] = counts.get(key, 0) + 1
    where = [{"code": c, "name": places.place_name(c), "n": n, "part_of": places.REGIONS[c][0]
              if c in places.REGIONS else None}
             for c, n in sorted(counts.items(), key=lambda x: (places.place_name(x[0]).casefold()))]
    if wanted:
        pool = [card for card in pool if wanted & {card["country"], card["region"]}]
    if collar:
        pool = [card for card in pool if (card["collar"] or "white") == collar]
    if routes == "only":
        pool = [card for card in pool if card["lane"] != "open"]
    # priority: every job with a visa route before any without one (those come once the
    # routes are used up); then your own roles, how close the title is to a role on your CV,
    # how much of the ad your CV supports, and the chance of an interview
    # (roles the candidate chose to focus on, on the Strategy page, before other roles)
    pool.sort(key=lambda c: (c["lane"] == "open", not c["focus"], c["collar"] != "white", -c["close"],
                             -(c["matched"] + c["chance"] / 10), not c["sendable"], c["rank"]))
    out, waiting = [], pool
    while waiting and len(out) < 200:
        batch, later, per = [], [], {}
        for card in waiting:
            name = card["company"].casefold()
            if len(batch) < size and per.get(name, 0) < per_company:
                batch.append(card)
                per[name] = per.get(name, 0) + 1
            else:
                later.append(card)
        if not batch:
            break
        countries = {}
        for card in batch:
            countries[card["country"]] = countries.get(card["country"], 0) + 1
        out.append({"jobs": [{k: card[k] for k in ("id", "title", "company", "country", "collar",
                                                   "category", "lane", "route", "sendable",
                                                   "chance", "size", "close", "matched")}
                             for card in batch],
                    "countries": [{"country": c, "name": places.COUNTRY_NAMES.get(c, c), "n": n}
                                  for c, n in countries.items()],
                    "auto": sum(card["sendable"] for card in batch),
                    "own_roles": sum(card["collar"] == "white" for card in batch),
                    "top": max(card["chance"] for card in batch),
                    "low": min(card["chance"] for card in batch)})
        waiting = later
    done = int(dash.get("batches_done") or 0)
    for index, batch in enumerate(out):
        batch["number"] = done + index + 1
    return {"size": size, "per_company": per_company, "any_role": any_role, "done": done,
            "jobs": len(pool), "batches": out, "place": place or None, "places": where,
            "collar": collar, "routes": routes,
            "left_out": [{"why": why, "n": n} for why, n in sorted(left_out.items(),
                                                                    key=lambda x: -x[1])]}


def start_batch(ids, size=None, per_company=None, any_role=None, place=None, collar=None, routes=None):
    """Run exactly these jobs (one batch), in priority order within each country."""
    folder = state.folder()
    missing = tasks.ready_to_apply()
    if missing:  # said once, before anything is queued, instead of every job failing on it
        raise ValueError("Before Visaly can apply, it still needs " + "; ".join(missing) + ".")
    plan = batches(size, per_company, any_role, place, collar, routes)
    wanted = set(ids or [])
    chosen = next((b for b in plan["batches"] if wanted and wanted <= {j["id"] for j in b["jobs"]}),
                  None) if wanted else (plan["batches"][0] if plan["batches"] else None)
    if not chosen:
        raise ValueError("That batch has changed. Reload the page and start it again.")
    jobs_in = [j for j in chosen["jobs"] if not wanted or j["id"] in wanted]
    order = [c["country"] for c in chosen["countries"]]
    fresh.save(folder, batch_size=plan["size"], per_company=plan["per_company"],
               any_role=plan["any_role"], batches_done=plan["done"] + 1)
    from . import extract  # noqa: PLC0415

    with _lock:
        going = (load() or {}).get("status") == "running"
    together = not going and policy.auto_submit_enabled(folder) and extract.cloud_host()
    if together:
        # queued first, in this order: one call reads every ad; each job is prepared from its
        # reading; then the CVs and letters of every job that passed are written together,
        # up to five per call, so the writer's fixed instructions are paid once per call
        ids = [j["id"] for j in jobs_in]
        tasks.add("read_ads", f"batch-{chosen['number']}", {"ids": ids})
        with state.db() as connection:
            known = {key: _existing(connection, key) for key in ids}
        for key in ids:
            found = known[key]
            if not (found and found["app_id"] and found["state"] in ("qualified", "docs_ready")):
                tasks.add("prepare", key)
        tasks.add("write_ahead", f"batch-{chosen['number']}", {"ids": ids})
    out = start(per_country=min(30, len(jobs_in)), countries=order, program=len(jobs_in),
                per_company=10, any_role=plan["any_role"], only=jobs_in, batch=chosen["number"])
    if together:
        with _lock:
            data = load()
            _log(data, f"Reading all {len(jobs_in)} job ads in one call, then writing the CVs and "
                       "cover letters together, up to five per call.")
            _save(data)
    return status() if together else out


def start(per_country=DEFAULT_PER_COUNTRY, countries=None, program=None, per_company=2,
          any_role=True, only=None, batch=None):
    folder = state.folder()
    if not policy.auto_submit_enabled(folder):
        raise PermissionError(policy.CONSENT_TEXT)
    per_country = max(1, min(int(per_country), 30))
    program = per_country // 2 if program is None else max(0, min(int(program), per_country))
    per_company = max(1, min(int(per_company or 2), 10))
    order = [c for c in (countries or fresh.settings(folder)["countries"]) if c]
    with _lock:
        data = load()
        if data and data["status"] == "running":
            raise ValueError("A run is already going.")
        data = {"id": uuid.uuid4().hex[:8], "status": "running", "started_at": state.now(),
                "per_country": per_country, "program": program, "per_company": per_company,
                "countries": order, "current": 0, "items": [], "log": [], "program_done": [],
                "any_role": bool(any_role)}
        # step 1: the relevant jobs of every country, read from the titles; applying (step 2)
        # only ever takes jobs from these lists
        if only is not None:  # one batch: exactly these jobs
            data["batch"] = batch
            data["shortlist"] = {code: [j for j in only if j["country"] == code] for code in order}
        else:
            data["shortlist"] = {code: shortlist(code, blue=bool(any_role)) for code in order}
        names = ", ".join(places.COUNTRY_NAMES.get(c, c) for c in order)
        if only is not None:
            _log(data, f"Batch {batch} started: {len(only)} jobs, best chance first.")
        else:
            _log(data, f"Run started: {per_country} applications per country ({program} from "
                       f"immigration program employers, {per_country - program} from employers that "
                       f"offer visas), at most {per_company} per company, in this order: {names}. "
                       + ("Blue-collar jobs count too, after your own roles." if any_role
                          else "Only jobs in your roles."))
        for code in order:
            found = data["shortlist"][code]
            white = sum(c["collar"] == "white" for c in found)
            name = places.COUNTRY_NAMES.get(code, code)
            _log(data, f"{name}: {len(found)} relevant jobs found ({white} in your roles"
                       + (f", {len(found) - white} blue collar" if any_role else "") + ")."
                       if found else f"{name}: no relevant jobs with a visa route yet.")
        _log(data, f"Applying, starting with {places.COUNTRY_NAMES.get(order[0], order[0])}.")
        _save(data)
        if only is None:
            fresh.save(folder, per_country=per_country, program_per_country=program,
                       per_company=per_company, any_role=bool(any_role))
    tasks.wake()
    return status()


def stop():
    with _lock:
        data = load()
        if data and data["status"] in ("running", "waiting"):
            data["status"] = "stopped"
            _log(data, "Run stopped by you. Documents already written are kept.")
            _save(data)
    return status()


def resume():
    with _lock:
        data = load()
        if data and data["status"] in ("stopped", "waiting") and _country(data):
            data["status"] = "running"
            _log(data, "Run resumed.")
            _save(data)
    tasks.wake()
    return status()


# --- the driver ----------------------------------------------------------------------------


def _task(task_id):
    with state.db() as connection:
        row = connection.execute("SELECT * FROM web_tasks WHERE id = ?", (task_id,)).fetchone()
    return dict(row) if row else None


def job_key(company, title):
    """One job however many boards list it: the company as it is known and the title."""
    from ..naming import trading_name  # noqa: PLC0415

    words = lambda s: " ".join(re.sub(r"[^\w]+", " ", str(s or "").casefold()).split())  # noqa: E731
    from .. import sponsors  # noqa: PLC0415

    return sponsors.core(trading_name(company)) or words(company), words(title)


def _applied(connection):
    """Every job an application was already made for (sent, waiting on the candidate, or being
    prepared), by company and title: the same job found again on another board is not taken."""
    keys = set()
    for row in connection.execute(
            "SELECT json_extract(j.job_json, '$.company') AS company, "
            "json_extract(j.job_json, '$.title') AS title FROM applications a "
            "JOIN jobs j ON j.id = a.job_id"):
        keys.add(job_key(row["company"], row["title"]))
    return keys


def _existing(connection, vacancy_id):
    """The prepared job and application for a vacancy, if any."""
    row = connection.execute(
        "SELECT j.id AS job_id, a.id AS app_id, a.state FROM jobs j LEFT JOIN applications a "
        "ON a.job_id = j.id WHERE j.external_id LIKE ? ORDER BY a.rowid DESC LIMIT 1",
        (f"{vacancy_id}-%",)).fetchone()
    return dict(row) if row else None


def _done_before(connection, app_id):
    """Sent already, or stopped for something only the candidate can do (then it waits in
    'needs you'). A stop caused by the form itself (no form found, an error) is tried again."""
    if connection.execute("SELECT 1 FROM application_outcomes WHERE application_id = ?",
                          (app_id,)).fetchone():
        return True
    event = connection.execute(
        "SELECT kind, detail FROM run_events WHERE ref = ? AND kind IN ('submitted', "
        "'submit_blocked', 'submit_uncertain', 'submit_retry') ORDER BY id DESC LIMIT 1",
        (app_id,)).fetchone()
    if not event or event["kind"] in ("submit_retry",):
        return False
    if event["kind"] == "submitted":
        return True
    return autopilot._help(event["kind"], event["detail"])[0] in HUMAN


def _next_job(data, country, lane):
    """The best untried job in this country and lane, in the candidate's roles. 'program':
    employers taking part in an immigration program. 'visa': employers on an official sponsor
    list, or ads that offer sponsorship."""
    from .app import jobs  # noqa: PLC0415 - the same list the Jobs page shows

    tried = {item["vacancy_id"] for item in data["items"]}
    same = lambda c: (c["company"].casefold(), " ".join(c["title"].casefold().split()))  # noqa: E731
    tried_jobs = {same(item) for item in data["items"]}  # one job posted under several ids
    per_company = {}
    for item in data["items"]:
        if item["stage"] != "skipped":
            per_company[item["company"]] = per_company.get(item["company"], 0) + 1
    cap = data.get("per_company", 2)
    # a batch names its own jobs (any route, or none on record, once the routes are used up)
    kinds = ("programme",) if lane == "program" else \
        ("register", "ad", "form", "none") if data.get("batch") is not None else ("register", "ad")
    any_role = data.get("any_role", False)
    listed = data.get("shortlist", {}).get(country)
    allowed = {c["id"] for c in listed} if listed is not None else None
    # a batch's own jobs are found wherever they stand in the country's list (it holds 555
    # jobs in one country, where the first 200 alone missed every job without a route)
    cards = [c for c in jobs(country=country, family=True, blue=any_role, limit=200,
                             every=allowed is not None)["jobs"]
             if c["route_kind"] in kinds and (allowed is None or c["id"] in allowed)]
    mine = set(fresh.settings(state.folder())["categories"])
    cards = [c for c in cards if c["saved"] != "hidden" and c["id"] not in tried
             and same(c) not in tried_jobs
             and per_company.get(c["company"], 0) < cap]
    # the candidate's own roles first, then forms Visaly can send itself, then the best route
    cards.sort(key=lambda c: (c["collar"] != "white", -c["chance"], not sendable(c["url"])))
    with state.db() as connection:
        applied = _applied(connection)
        for card in cards:
            found = _existing(connection, card["id"])
            if not found and job_key(card["company"], card["title"]) in applied:
                continue  # the same job, applied for from another board
            if found and found["app_id"] and (_done_before(connection, found["app_id"])
                                              or found["state"] == "parked"):
                continue
            return card, found
    return None, None


TRANSIENT = ("database is locked", "timed out", "not logged in", "could not take over",
             "interrupted by a restart", "usage limit", "rate limit", "returned nothing",
             # set-up not finished (what Visaly knows not confirmed yet): the job is still good
             "kb_unconfirmed", "finish set-up", "kb.yaml", "hiring problem must be")


def transient(error):
    """A failure of the machinery (a busy database, a slow or signed-out writer), not of the
    job: worth another try, and the job stays available for a later batch."""
    return any(mark in str(error).lower() for mark in TRANSIENT)


def skip_reason(error):
    """Why a job was skipped, in the candidate's words (the raw reason stays in the task)."""
    text, low = str(error), str(error).lower()
    if "database is locked" in low:
        return "Visaly was busy saving something else."
    if "kb_unconfirmed" in low or "kb.yaml" in low:
        return "What Visaly knows about you is not confirmed yet (Documents page). Confirm it, then run the batch again."
    if "timed out" in low:
        return "The writer took too long to answer."
    if "not logged in" in low and "could not take over" not in low:
        return "The writer is not signed in. Sign in to Codex or Claude, then run the batch again."
    if "usage limit" in low or "rate limit" in low:
        return "The writer has reached its usage limit for now."
    if "cv_first_look" in low or "no approved positioning" in low:
        return "Not a match: your CV has too little experience this job asks for."
    if "extract_thin" in low:
        return "The ad was too short to read what the job needs."
    if "hiring problem" in low or "must be nonempty" in low:
        return "The ad could not be read properly."
    if "failed the checks twice" in low:
        return "The CV and letter did not pass Visaly's quality checks twice, so nothing was sent."
    return text.split(" Requirements read:")[0]


def is_failed(item):
    """True when a step of Visaly's own failed on this job (an error, not a judgement on the
    job). A job saved before failures were marked: skipped before it had an application, for
    a reason other than not matching."""
    if item.get("stage") != "skipped":
        return False
    if "failed" in item:
        return bool(item["failed"])
    return not item.get("app_id") and not str(item.get("detail") or "").startswith("Not a match")


def finished_line(data):
    """The run's last log line: what was sent, and what failed on Visaly's side."""
    total = sum(i["stage"] == "sent" for i in data["items"])
    failed = sum(is_failed(i) for i in data["items"])
    return (f"Run finished: {total} applications sent"
            + (f", {failed} failed (on the Application desk under Failed, with the reason and Try again)."
               if failed else "."))


def retry_failed(vacancy_ids=None):
    """Try again the jobs whose step failed on Visaly's side (all of them, or these), from where
    they are: an ad not read yet is read, written documents are sent."""
    with _lock:
        data = load()
        if not data:
            raise ValueError("There is no batch to try again.")
        chosen = [i for i in data["items"] if is_failed(i)
                  and (not vacancy_ids or i["vacancy_id"] in set(vacancy_ids))]
        if not chosen:
            raise ValueError("No failed jobs to try again.")
        for item in chosen:
            item.update(stage="picked", task_id=None, detail=None, failed=False, transient=False, tries=0)
            _step_item(data, item)  # starts its next step now
        _log(data, f"Trying again: {len(chosen)} failed {'job' if len(chosen) == 1 else 'jobs'}.")
        if data["status"] == "done":
            data["status"] = "running"
        _save(data)
    tasks.wake()
    return len(chosen)


def _item(card, found, lane="visa"):
    return {"lane": lane, "vacancy_id": card["id"], "country": card["country"], "title": card["title"],
            "company": card["company"], "url": card["url"], "route": card["tier_label"],
            "sendable": sendable(card["url"]), "job_id": found and found["job_id"],
            "app_id": found and found["app_id"], "stage": "picked", "task_id": None,
            "detail": None, "at": state.now()}


def _advance_country(data, why):
    country = _country(data)
    sent = sum(i["stage"] == "sent" for i in data["items"] if i["country"] == country)
    name = places.COUNTRY_NAMES.get(country, country)
    _log(data, f"{name}: {sent} sent. {why}", "done")
    data["current"] += 1
    nxt = _country(data)
    if nxt:
        _log(data, f"Looking for jobs in {places.COUNTRY_NAMES.get(nxt, nxt)}.")
    else:
        data["status"] = "done"
        _log(data, finished_line(data), "done")


def _step_item(data, item):
    """Move one job forward by at most one stage. Returns True when something changed."""
    name = f"{item['company']} · {item['title']}"
    stage = item["stage"]
    if stage == "picked":
        if item["app_id"]:
            with state.db() as connection:
                row = connection.execute("SELECT state FROM applications WHERE id = ?",
                                         (item["app_id"],)).fetchone()
            current = row["state"] if row else None
            if current == "docs_ready":
                return _send(data, item, f"Documents already written for {name}. Sending.")
            if current == "qualified":
                return _write(data, item)
        item.update(stage="reading", task_id=tasks.add("prepare", item["vacancy_id"]))
        _log(data, f"Reading the ad: {name}.")
        return True
    task = _task(item["task_id"]) if item["task_id"] else None
    if not task or task["status"] in ("queued", "running"):
        return False
    if task["status"] != "done":
        error = task["error"] or "stopped"
        if "memory" in error.lower():
            data["status"] = "waiting"
            data["wait_for"] = "memory"
            item.update(stage="picked", task_id=None)
            _log(data, f"Waiting: {error} The run carries on by itself when memory frees up.", "warn")
            return True
        if "Another Rolecraft run" in error:  # the schedule or an agent holds the lock: wait
            if not item.get("wait_until"):
                item["wait_until"] = time.time() + 60
                _log(data, "Another Rolecraft run is working. Trying again in a minute.", "warn")
                return True
            if item["wait_until"] > time.time():
                return False
            item.update(wait_until=None, task_id=tasks.add("submit", item["app_id"]))
            return True
        if transient(error) and item.get("tries", 0) < 2:  # a hiccup, not the job: once more
            item["tries"] = item.get("tries", 0) + 1
            kind = {"reading": "prepare", "writing": "write", "sending": "submit"}.get(stage)
            if kind == "prepare":
                item["task_id"] = tasks.add("prepare", item["vacancy_id"])
            elif kind == "write":
                return _write(data, item, again=True)
            else:
                item["task_id"] = tasks.add("submit", item["app_id"])
            if kind != "write":
                _log(data, f"{name}: {skip_reason(error)} Trying again.", "warn")
            return True
        low = error.lower()
        if "not logged in" in low or "usage limit" in low or "rate limit" in low:
            # every other job would fail the same way: stop here instead of burning the batch
            item.update(stage="picked", task_id=None, tries=0)
            data["status"] = "stopped"
            _log(data, f"Stopped: {skip_reason(error)} Nothing was lost; press Resume to carry on.",
                 "warn")
            return True
        # Visaly's own step failed: not a judgement on the job. It shows as Failed on the
        # desk, with the reason and Try again, and stays free for a later batch
        item.update(stage="skipped", detail=skip_reason(error)[:240], transient=transient(error),
                    failed=True, failed_step={"reading": "read", "writing": "write"}.get(stage, "send"))
        _log(data, f"Failed {name}: {skip_reason(error)[:200]}", "error")
        return True
    result = state.loads(task["result_json"], {})
    if stage == "reading":
        item.update(job_id=result.get("job_id"), app_id=result.get("application_id"))
        if result.get("state") not in ("qualified", "docs_ready") or not item["app_id"]:
            item.update(stage="skipped", detail=f"Not a match: {result.get('state')}")
            _log(data, f"Skipped {name}: it did not pass the profile checks.", "warn")
            return True
        if result.get("state") == "docs_ready":
            return _send(data, item, f"Documents already written for {name}. Sending.")
        return _write(data, item)
    if stage == "writing":
        return _send(data, item, f"CV and cover letter written for {name}. Sending.")
    if stage == "sending":
        with state.db() as connection:
            event = connection.execute(
                "SELECT kind, detail FROM run_events WHERE ref = ? AND kind IN ('submitted', "
                "'submit_blocked', 'submit_uncertain') ORDER BY id DESC LIMIT 1",
                (item["app_id"],)).fetchone()
        kind = event["kind"] if event else "submit_blocked"
        if kind == "submitted":
            item.update(stage="sent", detail=None, at=state.now())
            _log(data, f"Sent: {name}.", "done")
        else:
            detail = event["detail"] if event else ""
            reason = autopilot.plain_reason(detail)
            human = autopilot._help(kind, detail)[0] in HUMAN
            item.update(stage="needs_you" if human else "skipped", detail=reason, at=state.now())
            _log(data, f"{'Needs you' if human else 'Not sent'}: {name}. {reason} Moving on.", "warn")
        return True
    return False


def _write(data, item, again=False):
    item.update(stage="writing", task_id=tasks.add("write", item["job_id"], {"app_id": item["app_id"]}))
    _log(data, ("The writer took too long or dropped out. Writing again: " if again else
                "Writing the CV and cover letter: ") + f"{item['company']} · {item['title']}.")
    return True


def _send(data, item, text):
    item.update(stage="sending", task_id=tasks.add("submit", item["app_id"]))
    _log(data, text)
    return True


def _ready_again(data):
    """A run that waited for memory or for tomorrow picks itself up again."""
    reason = data.get("wait_for") or ""
    if reason == "memory":
        return tasks.free_percent() >= 30
    if reason.startswith("day:"):
        return date.today().isoformat() > reason[4:]
    return False


def step():
    """One pass of the driver. Called by the dashboard worker between tasks."""
    with _lock:
        data = load()
        if data and data["status"] == "waiting" and _ready_again(data):
            data["status"], data["wait_for"] = "running", None
            _log(data, "Carrying on: there is room again.")
            _save(data)
        if not data or data["status"] != "running":
            return False
        folder = state.folder()
        if run.paused(folder) or not policy.auto_submit_enabled(folder):
            data["status"] = "waiting"
            _log(data, "Waiting: Rolecraft is paused or automatic sending was turned off.", "warn")
            _save(data)
            return False
        country = _country(data)
        # a job sent again after the run moved on (Try again, or the candidate's answer)
        late = next((i for i in data["items"] if i["country"] != country and i.get("task_id")
                     and i["stage"] in ("reading", "writing", "sending")), None)
        if late:
            if _step_item(data, late):
                _save(data)
                return True
            if (_task(late["task_id"]) or {}).get("status") in ("queued", "running"):
                return False  # still working on it
        if not country:
            data["status"] = "done"
            _save(data)
            return False
        mine = [i for i in data["items"] if i["country"] == country]
        active = next((i for i in mine if i["stage"] in ACTIVE), None)
        if active:
            changed = _step_item(data, active)
            if changed:
                _save(data)
            return changed
        if sum(i["stage"] == "sent" for i in mine) >= data["per_country"]:
            _advance_country(data, f"Reached {data['per_country']}.")
            _save(data)
            return True
        limit = run.schedule_of(policy.load(folder))["max_per_day"]
        with state.db() as connection:
            today = run.happened_today(connection, "submitted", date.today())
        if today >= limit:
            data["status"] = "waiting"
            data["wait_for"] = "day:" + date.today().isoformat()
            _log(data, f"Daily limit of {limit} sent reached. The run carries on tomorrow.", "warn")
            _save(data)
            return False
        name = places.COUNTRY_NAMES.get(country, country)
        program_sent = sum(i["stage"] == "sent" and i.get("lane") == "program" for i in mine)
        card, found, lane = None, None, "visa"
        if program_sent < data.get("program", 0) and country not in data["program_done"]:
            card, found = _next_job(data, country, "program")
            lane = "program"
            if not card:
                data["program_done"].append(country)
                _log(data, f"{name}: no more immigration program jobs to try ({program_sent} sent). "
                           f"Filling the rest from employers that offer visas.", "warn")
        if not card:
            card, found = _next_job(data, country, "visa")
            lane = "visa"
        if not card:
            _advance_country(data, "No more jobs with a visa route here.")
            _save(data)
            return True
        item = _item(card, found, lane)
        if item["app_id"]:
            fresh.revive(item["app_id"])
        data["items"].append(item)
        how = "" if item["sendable"] else " (the form may need you)"
        kind = "immigration program employer" if lane == "program" else \
            "offers visas" if card["route_kind"] != "none" else "no visa route on record"
        _log(data, f"Next ({kind}): {item['company']} · {item['title']}, {item['route']}{how}.")
        _step_item(data, item)
        _save(data)
        return True


def write_ahead(vacancy_ids):
    """Queue the write of every prepared job at once; the worker then joins up to five in
    one call. Returns how many were queued."""
    with state.db() as connection:
        found = [_existing(connection, key) for key in vacancy_ids]
    count = 0
    for job in found:
        if job and job["app_id"] and job["state"] == "qualified":
            tasks.add("write", job["job_id"], {"app_id": job["app_id"]})
            count += 1
    return count


def note_sent(app_id):
    """The candidate submitted this application themselves: say so in the run's log."""
    with _lock:
        data = load()
        for item in (data or {}).get("items", []):
            if item["app_id"] == app_id and item["stage"] != "sent":
                item.update(stage="sent", detail=None, at=state.now(), by="you")
                _log(data, f"Sent by you: {item['company']} · {item['title']}.", "done",
                     country=item["country"])
                _save(data)


def retry_item(app_id):
    """After the candidate answered or signed in: send this application again."""
    with _lock:
        data = load()
        task = tasks.add("submit", app_id)
        if data:
            for item in data["items"]:
                if item["app_id"] == app_id and item["stage"] in ("needs_you", "skipped"):
                    item.update(stage="sending", task_id=task, detail=None)
                    _log(data, f"Trying again: {item['company']} · {item['title']}.",
                         country=item["country"])
                    if data["status"] == "done":
                        data["status"] = "running"
            _save(data)
    return task


# --- what the page shows -------------------------------------------------------------------


def _documents(app_id):
    if not app_id:
        return []
    folder = state.folder() / "applications" / app_id
    names = {"cv.pdf": "CV", "letter.pdf": "Cover letter", "answers.json": "Answers",
             "blocker.png": "Where it stopped", "after-submit.png": "After sending"}
    return [{"name": label, "file": file} for file, label in names.items()
            if (folder / file).is_file()]


_pool_cache = {"at": 0, "value": {}}


def _pools():
    """How many jobs each lane has per country, in the candidate's roles (for the Start
    dialog). Counted at most every five minutes."""
    if time.time() - _pool_cache["at"] < 300:
        return _pool_cache["value"]
    from .app import jobs  # noqa: PLC0415

    out = {group["country"]: {"visa": group["register"] + group["ad"], "program": group["programme"]}
           for group in jobs(family=True, limit=1)["groups"] if group["country"]}
    for group in jobs(family=True, blue=True, limit=1)["groups"]:  # with blue-collar jobs
        if group["country"] in out:
            out[group["country"]].update(visa_any=group["register"] + group["ad"],
                                         program_any=group["programme"])
    _pool_cache.update(at=time.time(), value=out)
    return out


def status():
    data = load()
    folder = state.folder()
    dash = policy.load(folder).get("dashboard", {})
    per = dash.get("per_country", DEFAULT_PER_COUNTRY)
    base = {"consented": policy.auto_submit_enabled(folder), "consent_text": policy.CONSENT_TEXT,
            "per_country_default": per, "program_default": dash.get("program_per_country", per // 2),
            "per_company_default": dash.get("per_company", 2), "pools": _pools(),
            "any_role_default": dash.get("any_role", True), "countries_default": fresh.settings(folder)["countries"]}
    if not data:
        return {**base, "run": None}
    live = {}
    with state.db() as connection:
        for item in data["items"]:
            if item["task_id"] and item["stage"] in ACTIVE:
                row = connection.execute("SELECT status, progress FROM web_tasks WHERE id = ?",
                                         (item["task_id"],)).fetchone()
                live[item["vacancy_id"]] = row and row["progress"]
        stops = {}
        for item in data["items"]:  # say exactly what stopped it, from the latest send
            over = item["stage"] == "sending" and (not item.get("task_id") or (connection.execute(
                "SELECT status FROM web_tasks WHERE id = ?", (item["task_id"],)).fetchone()
                or {"status": "done"})["status"] not in ("queued", "running"))
            if (item["stage"] in ("needs_you", "skipped") or over) and item["app_id"]:
                # the candidate pressed Submit in the filled tab (or marked it sent): it is sent
                sent = connection.execute(
                    "SELECT at FROM application_outcomes WHERE application_id = ? AND "
                    "status = 'submitted' ORDER BY id LIMIT 1", (item["app_id"],)).fetchone()
                if sent:
                    stops[item["vacancy_id"]] = {"stage": "sent", "detail": None,
                                                 "at": sent["at"], "by": "you"}
                    continue
                event = connection.execute(
                    "SELECT kind, detail FROM run_events WHERE ref = ? AND kind IN ('submitted', "
                    "'submit_blocked', 'submit_uncertain') ORDER BY id DESC LIMIT 1",
                    (item["app_id"],)).fetchone()
                if event and event["kind"] == "submitted" and over:
                    stops[item["vacancy_id"]] = {"stage": "sent", "detail": None}
                elif event and event["kind"] != "submitted":
                    human = autopilot._help(event["kind"], event["detail"])[0] in HUMAN
                    stops[item["vacancy_id"]] = {"stage": "needs_you" if human else "skipped",
                                                 "detail": autopilot.plain_reason(event["detail"])}
    items = [{**i, **stops.get(i["vacancy_id"], {}), "progress": live.get(i["vacancy_id"]),
              "documents": _documents(i["app_id"])} for i in data["items"]]
    countries = []
    for index, code in enumerate(data["countries"]):
        mine = [i for i in items if i["country"] == code]
        countries.append({"country": code, "name": places.COUNTRY_NAMES.get(code, code),
                          "sent": sum(i["stage"] == "sent" for i in mine),
                          "program_sent": sum(i["stage"] == "sent" and i.get("lane") == "program"
                                              for i in mine),
                          "needs_you": sum(i["stage"] == "needs_you" for i in mine),
                          "tried": len(mine),
                          "shortlist": data.get("shortlist", {}).get(code),
                          "state": "done" if index < data["current"] else
                          "now" if index == data["current"] else "next"})
    return {**base, "run": {**{k: data[k] for k in ("id", "status", "started_at", "per_country",
                                                      "current")},
                            "batch": data.get("batch"),
                            "program": data.get("program", 0), "per_company": data.get("per_company", 2),
                            "country": _country(data), "countries": countries, "items": items,
                            "sent": sum(i["stage"] == "sent" for i in items),
                            "sent_by_you": sum(i.get("by") == "you" for i in items),
                            "log": data["log"][-120:][::-1]}}

