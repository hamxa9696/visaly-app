"""Visaly's local API and web app server. Start with `ja web` (or `python -m ja.web.app`).

Listens on 127.0.0.1 only and refuses requests whose Host or Origin is not this machine, so a
web page elsewhere can't drive it (DNS-rebinding and cross-site protection).
"""

import glob
import json
import os
from collections import Counter
from datetime import UTC, datetime, timedelta
import re
import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from .. import desktop, discovery, hosts, keystore, library, naming, policy, run, sponsors, tracking
from ..roles import resolve_family
from ..writer import crystalbank
from . import (assistant, autopilot, campaign, daily, decline, desk, firstrun, formanswers, fresh, handoff, inbox, places, sources, state,
               tasks, vault)

PORT = int(os.environ.get("VISALY_PORT") or 8765)  # another port only for a second copy (tests)
handoff.PORT = PORT
STATIC = Path(__file__).parent / "static"
LOCAL_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}", "127.0.0.1:5173", "localhost:5173"}


@asynccontextmanager
async def lifespan(_app):
    stop = tasks.start()

    def warm():  # the first load of the lists is slow; do it before the candidate asks
        try:
            firstrun.writer_details()  # the local writer's state: kept five minutes
            stats()
            campaign.batches()  # reads every ad once to see which jobs fit the CV
        except Exception:  # noqa: BLE001, S110 - no candidate yet
            pass

    threading.Thread(target=warm, name="visaly-warm", daemon=True).start()

    def tidy():  # the readable Documents folder follows every new CV, letter and reply
        while not stop.wait(5):
            try:
                library.refresh(state.folder(), every=60)
            except ValueError:  # no candidate yet
                pass

    threading.Thread(target=tidy, name="visaly-library", daemon=True).start()
    from . import emailsent  # noqa: PLC0415

    emailsent.start(stop)  # an email sent from the candidate's mailbox is marked sent
    yield
    stop.set()


app = FastAPI(title="Visaly", lifespan=lifespan, docs_url=None, redoc_url=None)


@app.exception_handler(tasks.SetupNeeded)
def setup_needed(_request, error):
    """Applying before set-up is finished: say what is still needed (searching never asks)."""
    return JSONResponse({"detail": str(error), "setup_needed": True}, status_code=409)


@app.middleware("http")
async def local_only(request: Request, call_next):
    if request.headers.get("host") not in LOCAL_HOSTS:
        return JSONResponse({"detail": "Visaly only answers on this computer."}, 403)
    origin = request.headers.get("origin")
    if request.method != "GET" and origin and origin.split("//", 1)[-1] not in LOCAL_HOSTS:
        # one exception: Visaly's own form helper saying what it filled in, with its pass
        path = request.url.path
        if not ((path in ("/api/filler/done", "/api/filler/hello", "/api/filler/sent",
                          "/api/filler/typed", "/api/filler/seen", "/api/filler/trace") or path.startswith(("/api/filler/answer/",
                                                                   "/api/filler/open/",
                                                                   "/api/filler/decline/",
                                                                   "/api/filler/guide/",
                                                                   "/api/filler/choose/",
                                                                   "/api/filler/operate/",
                                                                   "/api/filler/operated/",
                                                                   "/api/filler/priority/",
                                                                   "/api/filler/suggest/")))
                and handoff.known(request.headers.get("x-visaly"))):
            return JSONResponse({"detail": "Cross-site request refused."}, 403)
    try:
        return await call_next(request)
    except ValueError as error:
        return JSONResponse({"detail": str(error)}, 400)


def fail(message, code=400):
    raise HTTPException(code, message)


# --- overview ------------------------------------------------------------------------------


@app.get("/api/overview")
def overview(brief: bool = False):
    try:
        name = state.candidate()
    except ValueError:
        return {"ready": False}
    if brief:  # Today needs only who it is for; the numbers come from /api/stats
        return {"ready": True, "candidate": name}
    marks = fresh.settings(state.folder())
    since = marks["jobs_since"] or ""
    with state.db() as connection:
        report = tracking.report(connection)
        open_jobs = connection.execute(
            "SELECT COUNT(*) FROM vacancies WHERE missed_runs < 2 AND last_seen >= ?",
            (since,)).fetchone()[0]
        new_jobs = connection.execute(
            "SELECT COUNT(*) FROM vacancies WHERE missed_runs < 2 AND first_seen >= "
            "strftime('%Y-%m-%dT%H:%M:%S', 'now', '-1 day') AND last_seen >= ?",
            (since,)).fetchone()[0]
        saved = connection.execute(
            "SELECT COUNT(*) FROM saved_jobs WHERE state='saved'").fetchone()[0]
    needs = [a for a in report["applications"] if a["status"] in ("parked", "uncertain")]  # not
    # 'dismissed': the candidate set those aside
    to_write = [a for a in report["applications"] if a["status"] == "qualified"]
    return {
        "ready": True,
        "candidate": name,
        "counts": report["counts"],
        "open_jobs": open_jobs,
        "new_jobs": new_jobs,
        "saved_jobs": saved,
        "needs_you": needs[:12],
        "to_write": to_write[:12],
        "tasks": tasks.listing(8, since=marks["activity_since"]),
        "destinations": jobs(family=True, limit=1)["groups"],
        "board_check": _board_check(),
        "journey": _journey(report["applications"]),
        "memory_free": tasks.free_percent(),
        "auto_submit": policy.auto_submit_enabled(state.folder()),
    }


SENT = {"submitted", "uncertain", "acknowledged", "assessment", "interview", "offer", "rejected"}


def _by_country(applications, where):
    """Sent applications per country, with the employers' answers, most sent first."""
    from .places import COUNTRY_NAMES  # noqa: PLC0415

    rows = {}
    for app in applications:
        if app["status"] not in SENT - {"uncertain"}:
            continue
        code = (where.get(app["application_id"]) or "").upper() or "??"
        row = rows.setdefault(code, {"country": code, "name": COUNTRY_NAMES.get(code, code),
                                     "sent": 0, "replied": 0, "interview": 0})
        row["sent"] += 1
        row["replied"] += app["status"] in ("offer", "interview", "assessment", "rejected")
        row["interview"] += app["status"] in ("offer", "interview", "assessment")
    return sorted(rows.values(), key=lambda r: -r["sent"])
REPLIED = ("offer", "interview", "assessment", "acknowledged", "rejected")


@app.get("/api/stats")
def stats():
    """The numbers on Today: jobs found, applications sent, replies, and the last two weeks."""
    marks = fresh.settings(state.folder())
    # days are the candidate's own: times are kept in UTC, "today" is by this computer's clock
    today = datetime.now().astimezone().date()
    midnight = datetime.combine(today, datetime.min.time()).astimezone().astimezone(UTC)
    with state.db() as connection:
        report = tracking.report(connection)
        sent_at = [str(run.local_day(row["at"])) for row in connection.execute(
            "SELECT MIN(at) AS at FROM application_outcomes WHERE status='submitted' "
            "GROUP BY application_id") if row["at"]]
        calls = connection.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(est_in + est_out), 0) AS tokens FROM agent_calls "
            "WHERE at >= ?", (int(midnight.timestamp()),)).fetchone()
        # where the sent applications went, and which countries answered
        where = {row["id"]: row["country"] for row in connection.execute(
            "SELECT a.id, json_extract(j.job_json, '$.country') AS country FROM applications a "
            "JOIN jobs j ON j.id = a.job_id")}
    queue = autopilot.status()
    found = jobs(family=True, blue=bool(marks.get("any_role", True)), limit=1)
    routed = lambda g: g["programme"] + g["register"] + g["ad"]  # noqa: E731
    count = lambda states: sum(a["status"] in states for a in report["applications"])  # noqa: E731
    # a reply is the employer's answer; an automatic "we received your application" is not one
    sent, replied = count(SENT - {"uncertain"}), count(set(REPLIED) - {"acknowledged"})
    days = [(today - timedelta(days=back)).isoformat() for back in range(13, -1, -1)]
    return {
        "jobs": {"relevant": found["total"], "with_route": sum(routed(g) for g in found["groups"]),
                 "new_today": sum(g["new"] for g in found["groups"]),
                 "countries": [{"country": g["country"], "name": g["name"], "total": g["total"],
                                "new": g["new"], "with_route": routed(g)}
                               for g in found["groups"] if g["country"]]},
        "applications": {"sent": sent, "sent_today": sent_at.count(today.isoformat()),
                         "sent_week": sum(d >= (today - timedelta(days=6)).isoformat() for d in sent_at),
                         "queue": len(queue["up_next"]) + len(queue["to_write"]),
                         "working": len(queue["sending"]) + len(queue["writing"]),
                         "needs_you": len(queue["needs_you"])},
        "replies": {"total": replied, "interview": count({"interview", "assessment"}),
                    "offer": count({"offer"}), "rejected": count({"rejected"}),
                    "acknowledged": count({"acknowledged"}),
                    "rate": round(100 * replied / sent) if sent else None},
        "days": [{"day": d, "sent": sent_at.count(d)} for d in days],
        "written": count(SENT | {"docs_ready", "parked"}),
        "by_country": _by_country(report["applications"], where),
        "model": {"calls_today": calls["n"], "tokens_today": calls["tokens"]},
        "search": daily.settings(),
    }


@app.get("/api/replies")
def replies():
    """Applications employers have answered, newest first within each kind of answer, and the
    ones still waiting."""
    with state.db() as connection:
        report = tracking.report(connection)
        history = {}
        for row in connection.execute(
                "SELECT application_id, status, at, evidence_json FROM application_outcomes "
                "ORDER BY id"):
            proof = state.loads(row["evidence_json"], {})
            note = proof.get("observation") or proof.get("subject") or proof.get("summary") \
                if isinstance(proof, dict) else None
            history.setdefault(row["application_id"], []).append(
                {"status": row["status"], "at": row["at"], "note": (note or "")[:300] or None})
        country = {row["id"]: json.loads(row["job_json"]).get("country") for row in
                   connection.execute("SELECT a.id, j.job_json FROM applications a "
                                      "JOIN jobs j ON j.id = a.job_id")}
    groups = {status: [] for status in REPLIED}
    waiting = []
    for item in report["applications"]:
        entry = {**item, "country": country.get(item["application_id"]),
                 "timeline": history.get(item["application_id"], [])}
        if item["status"] in groups:
            groups[item["status"]].append(entry)
        elif item["status"] == "submitted":
            waiting.append(entry)
    for found in (*groups.values(), waiting):
        found.sort(key=lambda a: a["updated_at"] or "", reverse=True)
    return {"groups": groups, "waiting": waiting, "mailbox": inbox.status(),
            "unclear": inbox.unclear()}


@app.post("/api/replies/paste")
def replies_paste(body: dict = Body(...)):
    """An employer's email the candidate pasted: matched to its application and recorded when
    its meaning is clear (or when the candidate says what it means)."""
    from .. import mail  # noqa: PLC0415

    try:
        return mail.check_text(state.folder(), body.get("text"), body.get("application_id"),
                               status=body.get("status"))
    except ValueError as error:
        fail(str(error))


@app.post("/api/replies/check")
def replies_check():
    """Read the inbox now and record what employers answered."""
    return {"result": inbox.check(), "mailbox": inbox.status()}


def _journey(applications):
    """How far applications have got (for the Today banner's scene) and the latest thing an
    employer-facing application did."""
    count = lambda states: sum(a["status"] in states for a in applications)  # noqa: E731
    sent = [a for a in applications if a["status"] in SENT and a.get("updated_at")]
    latest = max(sent, key=lambda a: a["updated_at"], default=None)
    return {
        "ready": count({"docs_ready"}), "applied": count(SENT),
        "replied": count({"acknowledged", "assessment", "interview", "offer", "rejected"}),
        "interview": count({"assessment", "interview", "offer"}), "offer": count({"offer"}),
        "rejected": count({"rejected"}),
        "latest": latest and {k: latest.get(k) for k in ("status", "updated_at", "title", "company")},
    }


def _board_check():
    """Live progress of the Canadian employer careers-board check (shown on Today)."""
    from .. import boards

    try:
        return boards.progress("CA")
    except Exception:  # noqa: BLE001 - a missing register file only hides the line
        return None


# --- jobs ----------------------------------------------------------------------------------


def _forms():
    """Employers whose application form asked about sponsorship (evidence kept by screening)."""
    try:
        return sponsors.forms()
    except Exception:  # noqa: BLE001 - a missing register file only hides this evidence
        return {}


_PARSED, _CARDS = {}, {}  # each job's parsed record and card, until the job itself changes


def _parsed(row):
    key = (row["id"], hash(row["vacancy_json"]))
    if key not in _PARSED:
        if len(_PARSED) > 30_000:
            _PARSED.clear()
        _PARSED[key] = json.loads(row["vacancy_json"])
    return _PARSED[key]


def _vacancy_card(row, data, saved, postings=1, mine=(), forms=None):
    """A job's card, worked out once until the job, its saved state, its employer's count of
    openings or the candidate's categories change (the Jobs page asks every 15 s: building
    2,500 cards each time took seconds while a search was running beside it)."""
    key = (row["id"], hash(row["vacancy_json"]) if "vacancy_json" in row.keys() else id(data),
           row["first_seen"], row["last_seen"] if "last_seen" in row.keys() else None,
           saved.get(row["id"]), postings, tuple(sorted(mine)), len(forms or ()))
    if key not in _CARDS:
        if len(_CARDS) > 30_000:
            _CARDS.clear()
        _CARDS[key] = _build_card(row, data, saved, postings, mine, forms)
    return dict(_CARDS[key])


def _build_card(row, data, saved, postings=1, mine=(), forms=None):
    tier = discovery.tier_of(data["sponsorship"])
    loc = data.get("structured_location") or {}
    location = data.get("location") or ", ".join(filter(None, [loc.get("city"),
                                                               loc.get("country")]))
    country = places.country_of(loc.get("country"), location, row["board"])
    route, route_kind = places.route_of(data["sponsorship"], country)
    form = None
    if route_kind == "none" and forms:  # the third kind of evidence: the form asks
        form = sponsors.form_evidence(data["company"], country, forms)
        if form:
            route, route_kind = places.FORM_ROUTE, "form"
    postings = max(postings, int(data.get("board_size") or 0))  # every open job on its board
    card = {
        "id": row["id"], "title": data["title"], "company": data["company"],
        "location": location, "country": country,
        "country_name": places.COUNTRY_NAMES.get(country, country or "Country not stated"),
        "remote": bool(data.get("remote")),
        "tier": tier, "tier_label": route, "route_kind": route_kind,
        "category": places.category_of(data["title"]),
        "collar": places.collar_of(data["title"]),
        "sponsorship": data["sponsorship"].get("category"),
        "source": data.get("source"), "board": row["board"],
        "family": places.family_of(data["title"]),
        "first_seen": row["first_seen"], "saved": saved.get(row["id"]),
        "last_seen": row["last_seen"] if "last_seen" in row.keys() else None,
        "posted_at": data.get("posted_at"),
        "closes_at": data.get("closes_at") or (data.get("jobbank") or {}).get("until"),
        "url": data.get("apply_url"),
        "restriction": places.restriction(row["id"], data["title"], data.get("description")),
        "size": places.size_of(postings),
        "evidence": form or data["sponsorship"].get("evidence"),
    }
    card["chance"] = places.chance(card, postings, mine)
    return card


@app.get("/api/jobs")
def jobs(q: str = "", tier: int = 0, remote: bool = False, family: bool = False,
         view: str = "all", country: str = "", category: str = "", limit: int = 50,
         offset: int = 0, blue: bool = False, collar: str = "", every: bool = False):
    """Jobs since the fresh start, grouped by country in the candidate's order, best visa route
    first within each country. `family` keeps the candidate's categories; `category` picks one."""
    limit = max(1, min(limit, 200))
    marks = fresh.settings(state.folder())
    order, wanted = marks["countries"], set(marks["categories"])
    with state.read() as connection:
        saved = {r["vacancy_id"]: r["state"] for r in connection.execute(
            "SELECT vacancy_id, state FROM saved_jobs")}
        rows = connection.execute(
            "SELECT id, board, vacancy_json, first_seen, last_seen FROM vacancies WHERE missed_runs < 2 "
            "AND (last_seen >= ? OR id IN (SELECT vacancy_id FROM saved_jobs WHERE state='saved'))",
            (marks["jobs_since"] or "",)).fetchall()
    words = [w for w in q.lower().split() if w]
    cards, everywhere = [], []
    loaded = [(row, _parsed(row)) for row in rows]
    firm = lambda data: (data["company"] or "").casefold().strip()  # noqa: E731
    postings = Counter(firm(data) for _, data in loaded)  # open jobs per employer
    forms = _forms()
    for row, data in loaded:
        if saved.get(row["id"]) == "hidden" and view != "hidden":
            continue
        if view == "saved" and saved.get(row["id"]) != "saved":
            continue
        if view == "hidden" and saved.get(row["id"]) != "hidden":
            continue
        if data["sponsorship"].get("category") == "D":
            continue
        if words:
            hay = f"{data['title']} {data['company']} {data.get('location', '')}".lower()
            if not all(w in hay or w in data["description"][:4000].lower() for w in words):
                continue
        card = _vacancy_card(row, data, saved, postings[firm(data)], wanted, forms)
        if family and card["restriction"]:  # citizens only, or a security clearance
            continue
        if tier and card["tier"] > tier:
            continue
        if remote and not card["remote"]:
            continue
        if family and card["category"] not in wanted and not (blue and card["collar"] == "blue"):
            continue
        if collar and card["collar"] != collar:
            continue
        if family and places.aimed_elsewhere(card["title"], card["country"]):
            continue
        if category and card["category"] != category:
            continue
        if card["country"] not in order:  # only the candidate's destination countries
            continue
        everywhere.append(card)
        if country and (card["country"] or "").upper() != country.upper():
            continue
        cards.append(card)
    rank = lambda c: places.country_rank(c["country"], order)  # noqa: E731
    cards.sort(key=lambda c: c["first_seen"], reverse=True)  # newest first within a tier
    cards.sort(key=lambda c: (rank(c), c["tier"] or 9))
    by_country = {code: {"country": code, "name": places.COUNTRY_NAMES.get(code, code),
                         "total": 0, "new": 0, "programme": 0, "register": 0, "ad": 0}
                  for code in order}
    day_ago = (datetime.now(UTC) - timedelta(days=1)).isoformat(timespec="seconds")
    for card in everywhere:
        group = by_country.setdefault(card["country"], {
            "country": card["country"], "name": card["country_name"], "total": 0, "new": 0,
            "programme": 0, "register": 0, "ad": 0})
        group["total"] += 1
        group["new"] += (card["first_seen"] or "") >= day_ago
        if card["route_kind"] in group:
            group[card["route_kind"]] += 1
    groups = sorted(by_country.values(), key=lambda g: places.country_rank(g["country"], order))
    return {"total": len(cards), "jobs": cards if every else cards[offset: offset + limit],
            "countries": [g["country"] for g in groups if g["country"]], "groups": groups,
            "categories": places.CATEGORIES, "since": marks["jobs_since"]}


@app.get("/api/jobs/{vacancy_id}")
def job(vacancy_id: str):
    with state.db() as connection:
        row, data = discovery.vacancy(connection, vacancy_id)
        saved = {r["vacancy_id"]: r["state"] for r in connection.execute(
            "SELECT vacancy_id, state FROM saved_jobs WHERE vacancy_id=?", (vacancy_id,))}
        external = f"{vacancy_id}-{row['content_hash'][:12]}"
        prepared = connection.execute(
            "SELECT j.id AS job_id, a.id AS app_id, a.state FROM jobs j LEFT JOIN applications a "
            "ON a.job_id=j.id WHERE j.external_id=?", (external,)).fetchone()
    return {**_vacancy_card(row, data, saved), "description": data["description"],
            "sponsorship_detail": data["sponsorship"],
            "prepared": dict(prepared) if prepared else None}


@app.post("/api/jobs/{vacancy_id}/mark")
def mark(vacancy_id: str, body: dict = Body(...)):
    choice = body.get("state")
    with state.db() as connection:
        if choice in ("saved", "hidden"):
            connection.execute(
                "INSERT INTO saved_jobs(vacancy_id, state, at) VALUES (?, ?, ?) ON CONFLICT"
                "(vacancy_id) DO UPDATE SET state=excluded.state, at=excluded.at",
                (vacancy_id, choice, state.now()))
        else:
            connection.execute("DELETE FROM saved_jobs WHERE vacancy_id=?", (vacancy_id,))
    return {"ok": True}


@app.post("/api/jobs/{vacancy_id}/prepare")
def prepare(vacancy_id: str):
    return {"task": tasks.add("prepare", vacancy_id)}


@app.post("/api/dashboard/fresh")
def dashboard_fresh(body: dict = Body(default={})):
    """Fresh start (reversible): see fresh.start."""
    return fresh.start(state.folder(), countries=body.get("countries"),
                       categories=body.get("categories"))


@app.post("/api/start-over")
def start_over():
    """Set every unsent application aside and put the last run away (reversible)."""
    if (campaign.load() or {}).get("status") == "running":
        fail("Stop the run first.")
    return fresh.clear_queue(state.folder())


@app.get("/api/sources")
def source_list():
    have_adzuna = bool(sources.keychain("visaly-adzuna", "app_id"))
    return [{"id": k, **v, "ready": (not v["key"]) or have_adzuna}
            for k, v in sources.SOURCES.items() if k != "boards"]


@app.post("/api/search")
def search(body: dict = Body(...)):
    query = str(body.get("query", "")).strip()[:120]
    chosen = [s for s in body.get("sources") or ["arbeitnow", "jobtech", "adzuna"]
              if s in sources.SOURCES]
    return {"task": tasks.add("search", query or None, {"query": query, "sources": chosen})}


@app.get("/api/find-jobs")
def find_jobs_state():
    """The daily job search: whether it is on, when it last ran and when it runs next."""
    with state.db() as connection:
        live = connection.execute(
            "SELECT kind, progress, status FROM web_tasks WHERE kind IN ('daily', 'search', "
            "'jobbank', 'careers', 'workable', 'eures', 'boards', 's1jobs') AND status IN "
            "('queued', 'running') "
            "ORDER BY created_at"
        ).fetchall()
        last = connection.execute(
            "SELECT result_json, finished_at FROM web_tasks WHERE kind='daily' AND "
            "status='done' ORDER BY finished_at DESC LIMIT 1").fetchone()
    return {**daily.settings(), "running": [dict(r) for r in live],
            "wait_until": daily.wait_until(),
            "last_result": state.loads(last["result_json"], {}) if last else None,
            "last_finished": last["finished_at"] if last else None}


@app.post("/api/find-jobs")
def find_jobs(body: dict = Body(default={})):
    """Search now, or switch the 24-hour search on or off."""
    if "on" in body:
        daily.save(on=bool(body["on"]))
    if body.get("now"):
        later = daily.wait_until()
        if later:  # once every 24 hours, whether pressed or scheduled
            fail("Jobs were searched less than 24 hours ago; "
                 f"the next search can start at {later}.", 409)
        tasks.find_jobs()
    return find_jobs_state()


@app.post("/api/careers")
def careers(body: dict = Body(...)):
    url = discovery.safe_url(str(body.get("url", "")))
    company = str(body.get("company") or "").strip()[:120]
    return {"task": tasks.add("careers", url, {"company": company} if company else None)}


@app.post("/api/sources/{name}")
def run_source(name: str, body: dict = Body(default={})):
    """Widen the pool without a model: `workable` reads Workable's job site country by
    country; `boards` checks employers on the official lists for a hosted job board and reads
    the boards found; `s1jobs` reads Scotland's own job site. All keep only titles the
    candidate could do."""
    if name not in ("workable", "boards", "s1jobs"):
        raise HTTPException(404, "Unknown source.")
    countries = [str(c).upper()[:2] for c in body.get("countries") or []]
    payload = {"countries": countries or None, "limit": int(body.get("limit") or 40)}
    places = [str(p).strip()[:60] for p in body.get("places") or [] if str(p).strip()][:20]
    if places:  # employers in these places first (a city, or a region such as Scotland)
        payload["places"] = places
    return {"task": tasks.add(name, ",".join(countries) or "all", payload)}


# --- applications --------------------------------------------------------------------------


def _finished(report):
    """The run's finished letter: {'text': paragraphs, 'problems': [...]}, or None. The local
    writer records it as the 'assembled' draft; Claude and Codex record each try, and the last
    one that passed is the letter sent (without this, every letter they wrote showed as having
    problems and could not be opened)."""
    drafts = report.get("drafts") or []
    assembled = [d for d in drafts if d.get("attempt") == "assembled"]
    if assembled:
        return assembled[0]
    for draft in reversed(drafts):
        answer = draft.get("answer") if isinstance(draft.get("answer"), dict) else {}
        letter = answer.get("letter")
        if str(draft.get("slot", "")).startswith("cloud:") and isinstance(letter, list) and letter:
            if not draft.get("problems"):
                return {"text": [str(p) for p in letter], "problems": []}
    return None


def _letters(job_id):
    root = state.folder() / "writer" / "out"
    found = []
    runs = glob.glob(str(root / f"{glob.escape(job_id)}-*"))
    for path in sorted(runs, key=lambda p: Path(p).stat().st_mtime, reverse=True):  # newest
        report = Path(path) / "report.json"
        if report.is_file():
            data = state.loads(report.read_text("utf-8"), {})
            final = _finished(data)
            found.append({"folder": Path(path).name, "provider": data.get("provider"),
                          "model": data.get("model"), "seconds": data.get("seconds"),
                          "passed": bool(final) and not final.get("problems"),
                          "has_pdf": (Path(path) / "letter.pdf").is_file()})
    return found


@app.get("/api/applications")
def applications():
    with state.db() as connection:
        report = tracking.report(connection)
        rows = {r["id"]: r for r in connection.execute(
            "SELECT a.id, a.job_id, a.park_reason, j.job_json, "
            "(SELECT evidence_json FROM application_outcomes o WHERE o.application_id = a.id "
            " AND o.status = 'submitted' ORDER BY o.id DESC LIMIT 1) AS sent_evidence "
            "FROM applications a JOIN jobs j ON j.id=a.job_id")}
    queue = autopilot.status()
    where = {}  # application id -> (section, plain line), most specific last
    for n in queue["retry_next_run"]:
        where[n["application_id"]] = ("queue", "Will be tried again on the next run.")
    for n in queue["up_next"]:
        where[n["application_id"]] = ("queue", "Documents ready: waiting its turn to be sent.")
    for n in queue["to_write"]:
        where[n["application_id"]] = ("queue", "Waiting for its CV and cover letter to be written.")
    for n in queue["needs_you"]:
        where[n["application_id"]] = ("you", n["title"] + "." if n["title"] else None)
    for n in queue["sending"]:
        where[n["application_id"]] = ("now", "Being sent right now.")
    items = []
    for item in report["applications"]:
        row = rows.get(item["application_id"])
        job_data = json.loads(row["job_json"]) if row else {}
        status = item["status"]
        if status in ("submitted", "acknowledged", "assessment", "interview", "offer"):
            section, line = "sent", None
        elif status in ("rejected", "withdrawn", "dismissed") or (
                row and (row["park_reason"] or "").startswith("DISMISSED")):
            section, line = "closed", None
        else:
            section, line = where.get(item["application_id"], (
                "you" if status in ("parked", "uncertain") else "queue",
                autopilot.plain_reason(row["park_reason"]) if row and row["park_reason"] else None))
        evidence = state.loads(row["sent_evidence"], {}) if row and row["sent_evidence"] else {}
        seen = str((evidence if isinstance(evidence, dict) else {}).get("observed") or "")
        # how it went: an email Visaly sent, a form Visaly sent, or one the candidate sent
        how = ("email" if seen.startswith("Emailed to") else "you"
               if seen.startswith("You submitted") or desk.STAMP.fullmatch(seen.strip())
               else "form" if seen else None)
        items.append({**item, "job_id": row["job_id"] if row else None, "sent_how": how,
                      "sent_to": seen.split(" ", 3)[2] if how == "email" else None,
                      "park_reason": row["park_reason"] if row else None,
                      "country": job_data.get("country"), "url": job_data.get("apply_url"),
                      "section": section, "line": line})
    return {"counts": report["counts"], "applications": items}


@app.get("/api/applications/{app_id}")
def application(app_id: str):
    with state.db() as connection:
        row, job_data = tracking.application(connection, app_id)
        row = connection.execute("SELECT * FROM applications WHERE id=?", (app_id,)).fetchone()
        outcomes = [dict(r) for r in connection.execute(
            "SELECT status, at, reference FROM application_outcomes WHERE application_id=? "
            "ORDER BY id", (app_id,))]
    docs = state.folder() / "applications" / app_id
    files = sorted(p.name for p in docs.glob("*") if p.is_file()) if docs.is_dir() else []
    return {"id": app_id, "state": row["state"], "park_reason": row["park_reason"],
            "job_id": row["job_id"], "job": job_data, "outcomes": outcomes, "files": files,
            "letters": _letters(row["job_id"])}


@app.get("/api/applications/{app_id}/sent")
def application_sent(app_id: str):
    """Exactly what went (or would go) to the employer: the answers, the CV and letter text,
    how and when it was sent, and the candidate's verdicts on each part."""
    from ..writer import feedback as fb  # noqa: PLC0415

    folder = state.folder()
    docs = folder / "applications" / app_id
    if not docs.is_dir() or "/" in app_id or ".." in app_id:
        fail("Unknown application.", 404)
    saved = state.loads((docs / "answers.json").read_text("utf-8"), {}) if (
        docs / "answers.json").is_file() else {}
    given = saved.get("answers") or {}
    answers = [{"question": q, "answer": given[q]} for q in (saved.get("fields") or given)
               if q in given]
    model = state.loads((docs / "doc-model.json").read_text("utf-8"), {}) if (
        docs / "doc-model.json").is_file() else {}

    def text_of(kind):
        return [{"type": b.get("type"), "text": b.get("text")}
                for b in (model.get(kind) or {}).get("blocks", []) if b.get("text")]

    with state.db() as connection:
        attempt = connection.execute(
            "SELECT state, updated_at, observation FROM submission_attempts WHERE "
            "application_id = ?", (app_id,)).fetchone()
        events = [dict(r) for r in connection.execute(
            "SELECT at, kind, substr(detail, 1, 400) AS detail FROM run_events WHERE ref = ? "
            "AND kind LIKE 'submit%' ORDER BY id DESC LIMIT 8", (app_id,))]
    email = state.loads((docs / "email.json").read_text("utf-8"), None) if (
        docs / "email.json").is_file() else None
    for event in events:
        event["plain"] = autopilot.plain_reason(event["detail"]) if event["detail"] else None
    return {
        "answers": answers, "answered_at": saved.get("at"),
        "cv": text_of("cv"), "letter": text_of("letter"),
        "attempt": dict(attempt) if attempt else None, "events": events,
        "email": {k: email.get(k) for k in ("to", "subject", "body")} if email else None,
        "pictures": [n for n in ("after-submit.png", "portal.png", "screenshot.png")
                     if (docs / n).is_file()],
        "feedback": fb.latest(folder, app_id),
    }


def _editing(work):
    from . import editor  # noqa: PLC0415

    try:
        return work(editor)
    except editor.Refused as error:
        fail(str(error), 409)


@app.get("/api/applications/{app_id}/editor")
def editor_document(app_id: str):
    """The CV and letter as editable parts, whether they may still change, and the latest
    changes the writer learns from."""
    return _editing(lambda e: e.document(app_id))


@app.post("/api/applications/{app_id}/editor/rewrite")
def editor_rewrite(app_id: str, body: dict = Body(...)):
    """The AI's new words for the selected ones; nothing is saved until the candidate accepts."""
    return _editing(lambda e: e.rewrite(app_id, body.get("kind"), body.get("index"),
                                        body.get("start"), body.get("end"), body.get("instruction")))


@app.post("/api/applications/{app_id}/editor/apply")
def editor_apply(app_id: str, body: dict = Body(...)):
    """Keep a change (the AI's or typed): the PDF and Word files are made again from it."""
    return _editing(lambda e: e.apply(app_id, body.get("kind"), body.get("index"), body.get("text"),
                                      instruction=body.get("instruction") or "",
                                      selected=body.get("selected") or "",
                                      replacement=body.get("replacement") or "",
                                      fact=body.get("fact")))


@app.post("/api/applications/{app_id}/editor/undo")
def editor_undo(app_id: str):
    return _editing(lambda e: e.undo(app_id))


@app.post("/api/applications/{app_id}/feedback")
def application_feedback(app_id: str, body: dict = Body(...)):
    """The candidate's verdict on one part: good/bad with a note; for a form answer, a correct
    answer is kept for every later form asking the same question."""
    from ..writer import feedback as fb  # noqa: PLC0415
    from ..writer import lessons  # noqa: PLC0415

    part = body.get("part")
    if part not in fb.PARTS:
        fail("Unknown part.")
    verdict = body.get("verdict")
    if verdict not in ("good", "bad", None):
        fail("Verdict is good or bad.")
    with state.db() as connection:
        row, job_data = tracking.application(connection, app_id)
    record = {"app_id": app_id, "job_id": row["job_id"], "company": job_data.get("company"),
              "title": job_data.get("title"), "part": part, "verdict": verdict,
              "note": str(body.get("note") or "")[:1000]}
    if body.get("rating") is not None:
        record["rating"] = max(1, min(5, int(body["rating"])))
        if part == "overall":
            lessons.annotate(state.folder(), row["job_id"], rating=record["rating"])
    if part == "answers":
        record["question"] = str(body.get("question") or "")[:400]
        correction = str(body.get("correction") or "").strip()
        if correction:
            record["correction"] = correction[:2000]
            formanswers.save_bank_answer(record["question"], correction)
    fb.save(state.folder(), record)
    return {"ok": True, "feedback": fb.latest(state.folder(), app_id)}


@app.get("/api/documents")
def documents_list():
    return vault.documents()


@app.post("/api/documents")
def documents_upload(body: dict = Body(...)):
    try:
        added = vault.upload(body.get("name"), str(body.get("data") or ""), body.get("folder"))
        library.refresh(state.folder(), every=0)
        return {**added, **vault.documents()}
    except ValueError as error:
        fail(str(error))


@app.get("/api/strategy")
def strategy_get():
    from ..writer import strategy  # noqa: PLC0415

    return strategy.load(state.folder())


@app.post("/api/fill/{name}")
def fill(name: str, body: dict = Body(default={})):
    """Read details from the CV, estimate salaries, or answer common form questions (one AI call,
    queued like every other): autofill.py."""
    from . import autofill  # noqa: PLC0415

    if name not in autofill.TASKS:
        fail("Unknown.", 404)
    payload = {"countries": [str(c).upper()[:2] for c in body.get("countries") or []]} if name == "salary" else {}
    if name == "salary" and not payload["countries"]:
        payload = {}
    return autofill.start(name, payload)


@app.get("/api/fill")
def fill_state():
    from . import autofill  # noqa: PLC0415

    folder = state.folder()
    return {"jobs": autofill.job_state(), "details": autofill.details(folder), "salary": autofill.salary(folder)}


@app.get("/api/review")
def review_view():
    """The latest critical reviews of the CVs and letters, and the rules in use."""
    from ..writer import review  # noqa: PLC0415

    folder = state.folder()
    saved = review.load(folder)
    with state.db() as connection:
        last = connection.execute("SELECT status, error, progress FROM web_tasks WHERE kind='review' "
                                  "ORDER BY created_at DESC LIMIT 1").fetchone()
    total = tasks.sent_total()
    since = total - int(((saved.get("reviews") or [{}])[-1]).get("sent_total") or 0)
    return {"reviews": saved.get("reviews", [])[-6:], "rules": saved.get("rules", []),
            "off": saved.get("off", []), "sent_total": total, "since_last": since,
            "every_days": review.EVERY_DAYS, "new_sent": review.NEW_SENT,
            "task": dict(last) if last else None}


@app.post("/api/review")
def review_now():
    return {"task": tasks.add("review", None, {"sent_total": tasks.sent_total()})}


@app.post("/api/review/rule")
def review_rule(body: dict = Body(...)):
    """Switch one of the review's rules off (or on again): the candidate has the last word."""
    from ..writer import review  # noqa: PLC0415

    folder = state.folder()
    saved = review.load(folder)
    rule, on = str(body.get("rule") or ""), bool(body.get("on"))
    if rule not in (saved.get("rules") or []):
        fail("Unknown rule.", 404)
    off = set(saved.get("off") or [])
    off = off - {rule} if on else off | {rule}
    saved["off"] = sorted(off)
    path = folder / "writer" / review.FILE
    path.write_text(json.dumps(saved, ensure_ascii=False, indent=1), "utf-8")
    return review_view()


def _collar(value):
    return value if value in ("white", "blue") else "white"


@app.get("/api/strategy/results")
def results_view(collar: str = "white"):
    """What sent applications of one kind of work (white or blue collar) got back: every
    analysis of it, newest first, the changes in force for its writer, whether another analysis
    can run yet, and which model does which job."""
    from ..writer import results  # noqa: PLC0415

    collar = _collar(collar)
    folder = state.folder()
    rows = results.gather(folder, collar)
    with state.db() as connection:
        last = connection.execute("SELECT status, error, progress, ref FROM web_tasks WHERE kind='results' "
                                  "AND (ref IS ? OR (? = 'white' AND ref IS NULL)) "
                                  "ORDER BY created_at DESC LIMIT 1", (collar, collar)).fetchone()
    analyses = results.reviews(folder, collar)
    cited = {i for a in analyses for f in a.get("findings") or [] for i in f.get("evidence") or []}
    every = results.gather(folder)
    return {"collar": collar, "analyses": analyses, "pending": results.pending(folder, collar),
            "timeline": [[r["sent"], r["status"]] for r in rows],
            "applied": results.active_list(folder, collar),
            "counts": results.counts(rows), "not_ready": results.ready(rows, (analyses or [None])[0]),
            "sent_by_collar": {c: sum(r["collar"] == c for r in every) for c in results.COLLARS},
            "writing_score": results.writing_score(folder),
            "applications": {r["id"]: {k: r[k] for k in ("title", "company", "country", "status")}
                             for r in every if r["id"] in cited},
            "models": results.models(folder), "task": dict(last) if last else None}


@app.post("/api/strategy/results")
def results_now(body: dict = Body(default={})):
    from ..writer import results  # noqa: PLC0415

    collar = _collar(body.get("collar"))
    folder = state.folder()
    why = results.ready(results.gather(folder, collar), (results.reviews(folder, collar) or [None])[0])
    if why:
        fail(why)
    host = body.get("host") if body.get("host") in hosts.HOSTS else None
    queued = {"task": tasks.add("results", collar, {"collar": collar, **({"host": host} if host else {})})}
    # the same button reviews the CVs and letters when enough new ones were sent, for the scores
    from ..writer import review  # noqa: PLC0415

    total = tasks.sent_total()
    last = (review.load(folder).get("reviews") or [{}])[-1]
    if total >= 2 and total - int(last.get("sent_total") or 0) >= review.NEW_SENT:
        queued["review"] = tasks.add("review", None, {"sent_total": total})
    return queued


@app.post("/api/strategy/results/keep")
def results_keep(body: dict = Body(default={})):
    """The candidate keeps the current strategy: the new analysis is filed, nothing changes."""
    from ..writer import results  # noqa: PLC0415

    collar = _collar(body.get("collar"))
    try:
        results.keep(state.folder(), collar)
    except ValueError as error:
        fail(str(error), 404)
    return results_view(collar)


@app.post("/api/strategy/results/apply")
def results_apply(body: dict = Body(...)):
    """Implement the chosen suggestions of one kind of work's latest analysis, for the writer the
    candidate picked (white, blue or both): they are the current strategy from now on."""
    from ..writer import results  # noqa: PLC0415

    folder = state.folder()
    collar = _collar(body.get("collar"))
    writer = body.get("writer") if body.get("writer") in results.WRITERS else collar
    try:
        results.apply(folder, [str(i) for i in body.get("ids") or []][:20], collar, writer)
    except ValueError as error:
        fail(str(error))
    return results_view(collar)


@app.post("/api/strategy/results/undo")
def results_undo(body: dict = Body(...)):
    from ..writer import results  # noqa: PLC0415

    try:
        results.undo(state.folder(), str(body.get("id") or ""))
    except ValueError as error:
        fail(str(error), 404)
    return results_view(_collar(body.get("collar")))


@app.post("/api/strategy/build")
def strategy_build():
    from ..writer import strategy  # noqa: PLC0415

    if not strategy.load(state.folder())["can_build"]:
        fail("Confirm what Visaly knows about you first (Documents page), then build the strategy.")
    return {"task": tasks.add("strategy")}


@app.get("/api/library")
def library_list(path: str = ""):
    """One folder of the candidate's Documents folder (their documents and every application's
    files, sorted), for the folder view in the app."""
    try:
        return library.listing(state.folder(), path)
    except ValueError as error:
        fail(str(error), 404)


@app.get("/api/library/file")
def library_file(path: str, download: bool = False):
    try:
        found = library.file_path(state.folder(), path)
    except ValueError as error:
        fail(str(error), 404)
    kinds = {".pdf": "application/pdf", ".txt": "text/plain; charset=utf-8", ".md": "text/plain; charset=utf-8",
             ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
    inline = not download and found.suffix.lower() in (".pdf", ".txt", ".md")
    return FileResponse(found, media_type=kinds.get(found.suffix.lower(), "application/octet-stream"),
                        filename=found.name, content_disposition_type="inline" if inline else "attachment")


@app.post("/api/documents/kind")
def document_kind(body: dict = Body(...)):
    """Put a document under another kind (this one is my CV, that one a degree)."""
    try:
        return vault.set_kind(body.get("name"), str(body.get("kind") or ""))
    except ValueError as error:
        fail(str(error))


@app.get("/api/documents/file")
def documents_file(name: str, download: bool = False):
    """One of the candidate's own documents (the original file, or the text read from it)."""
    from pathlib import PurePath  # noqa: PLC0415

    name = PurePath(name).name
    base = state.folder() / "onboarding"
    found = next((p for p in (base / "sources" / name, base / f"{name}.txt") if name and p.is_file()), None)
    if not found:
        fail("No such document.", 404)
    kinds = {".pdf": "application/pdf", ".txt": "text/plain; charset=utf-8", ".md": "text/plain; charset=utf-8"}
    inline = not download and found.suffix.lower() in kinds
    return FileResponse(found, media_type=kinds.get(found.suffix.lower(), "application/octet-stream"),
                        filename=found.name, content_disposition_type="inline" if inline else "attachment")


@app.post("/api/documents/reveal")
def documents_reveal():
    """Open the candidate's Documents folder (their documents and every application's files,
    sorted) in Finder or File Explorer."""
    root = library.build(state.folder())
    desktop.reveal(root / "About this folder.txt")
    return {"shown": True, "path": str(root)}


@app.post("/api/documents/remove")
def documents_remove(body: dict = Body(...)):
    try:
        return vault.remove(body.get("name"))
    except ValueError as error:
        fail(str(error))


@app.get("/api/knowledge")
def knowledge():
    return vault.knowledge()


@app.post("/api/knowledge/rebuild")
def knowledge_rebuild():
    return {"task": tasks.add("kb", "knowledge-base")}


@app.post("/api/knowledge/confirm")
def knowledge_confirm():
    return vault.confirm()


@app.post("/api/knowledge/edit")
def knowledge_edit(body: dict = Body(...)):
    try:
        return vault.edit(str(body.get("section") or ""), str(body.get("key") or ""),
                          body.get("change") or {}, bool(body.get("delete")))
    except ValueError as error:
        fail(str(error))


@app.post("/api/knowledge/add")
def knowledge_add(body: dict = Body(...)):
    try:
        return vault.add_fact(body.get("type"), body.get("text"))
    except ValueError as error:
        fail(str(error))


@app.post("/api/knowledge/gap")
def knowledge_gap(body: dict = Body(...)):
    try:
        return vault.answer_gap(body.get("question"), body.get("answer"))
    except ValueError as error:
        fail(str(error))


@app.post("/api/applications/{app_id}/write")
def write(app_id: str, body: dict = Body(default={})):
    with state.db() as connection:
        row = connection.execute("SELECT job_id FROM applications WHERE id=?",
                                 (app_id,)).fetchone()
    if not row:
        fail("Unknown application.", 404)
    return {"task": tasks.add("write", row["job_id"], {"preview": bool(body.get("preview")),
                                                       "app_id": app_id})}


@app.get("/api/filler/pending")
def filler_pending(request: Request, home: str = "window", build: str = ""):
    """For Visaly's own form helper: the postings it should fill (addresses only)."""
    found = handoff.pending(home, request.headers.get("x-visaly"), build)
    if found is None:
        fail("Unknown.", 404)
    return found


@app.get("/api/filler/pending/{app_id}")
def filler_answers(request: Request, app_id: str):
    """For the helper: the answers for a form it found."""
    data = handoff.answers(app_id, request.headers.get("x-visaly"))
    if data is None:
        fail("Nothing to fill in.", 404)
    return data


@app.post("/api/filler/done")
def filler_done(request: Request, body: dict = Body(...)):
    if not handoff.done(str(body.get("app")), body.get("result"), request.headers.get("x-visaly")):
        fail("Unknown.", 404)
    return {"ok": True}


@app.post("/api/filler/answer/{app_id}")
def filler_answer(app_id: str, request: Request, body: dict = Body(...)):
    """From the helper: questions on the live form that the saved answers do not cover."""
    found = handoff.more(app_id, body.get("fields"), request.headers.get("x-visaly"),
                          best=body.get("best") is True)
    if found is None:
        fail("Unknown.", 404)
    return found


@app.post("/api/filler/priority/{app_id}")
def filler_priority(app_id: str, request: Request, body: dict = Body(default={})):
    """From the helper: the candidate pressed "Fill with AI": their form goes before other AI work."""
    found = handoff.priority(app_id, request.headers.get("x-visaly"), done=(body or {}).get("done") is True)
    if found is None:
        fail("Unknown.", 404)
    return found


@app.post("/api/filler/suggest/{app_id}")
def filler_suggest(app_id: str, request: Request, body: dict = Body(...)):
    """From the helper: the AI's suggested answers for the questions left to the candidate."""
    found = handoff.suggest(app_id, body, request.headers.get("x-visaly"))
    if found is None:
        fail("Unknown.", 404)
    return found


@app.post("/api/filler/guide/{app_id}")
def filler_guide(app_id: str, request: Request, body: dict = Body(...)):
    """From the helper: no known button opens the form; the AI picks the one that does."""
    found = handoff.guide(app_id, body, request.headers.get("x-visaly"))
    if found is None:
        fail("Unknown.", 404)
    return found


@app.post("/api/filler/choose/{app_id}")
def filler_choose(app_id: str, request: Request, body: dict = Body(...)):
    """From the helper: answers that are none of a list's choices as written; the AI matches."""
    found = handoff.choose(app_id, body.get("fields"), request.headers.get("x-visaly"))
    if found is None:
        fail("Unknown.", 404)
    return found


@app.post("/api/filler/operate/{app_id}")
def filler_operate(app_id: str, request: Request, body: dict = Body(...)):
    """From the helper: a required box it cannot read; the AI plans steps in a fixed language."""
    found = handoff.operate(app_id, body, request.headers.get("x-visaly"))
    if found is None:
        fail("Unknown.", 404)
    return found


@app.post("/api/filler/operated/{app_id}")
def filler_operated(app_id: str, request: Request, body: dict = Body(...)):
    """From the helper: whether a recipe or the AI's plan set the box (kept as a recipe)."""
    found = handoff.operated(app_id, body, request.headers.get("x-visaly"))
    if found is None:
        fail("Unknown.", 404)
    return found


@app.get("/api/filler/panel")
def filler_panel(request: Request):
    """The Visaly panel beside the form in Visaly's browser."""
    found = handoff.panel(request.headers.get("x-visaly"))
    if found is None:
        fail("Not found.", 404)
    return found


@app.post("/api/filler/open/{app_id}")
def filler_open(app_id: str, request: Request):
    """From the Visaly panel: open another waiting form, filled in."""
    if not handoff.known(request.headers.get("x-visaly")) or not handoff.APP_ID.fullmatch(app_id):
        fail("Not found.", 404)
    return handoff_fill(app_id)


@app.post("/api/filler/decline/{app_id}")
def filler_decline(app_id: str, request: Request, body: dict = Body(...)):
    """From the Visaly panel: decline a waiting job, with a reason."""
    if not handoff.known(request.headers.get("x-visaly")) or not handoff.APP_ID.fullmatch(app_id):
        fail("Not found.", 404)
    try:
        return decline.decline(app_id, body.get("reason"), body.get("note"))
    except ValueError as error:
        fail(str(error))


@app.post("/api/filler/typed")
def filler_typed(request: Request, body: dict = Body(...)):
    """From the helper: what the candidate typed in a handed-over form (kept once sent)."""
    if not handoff.typed(body.get("app"), body.get("typed"), request.headers.get("x-visaly"),
                         body.get("kinds")):
        fail("Unknown.", 404)
    return {"ok": True}


@app.post("/api/filler/trace")
def filler_trace(request: Request, body: dict = Body(...)):
    """From the helper: how far it got on a page, for finding where a form stops."""
    if not handoff.trace(body, request.headers.get("x-visaly")):
        fail("Unknown.", 404)
    return {"ok": True}


@app.post("/api/filler/seen")
def filler_seen(request: Request, body: dict = Body(...)):
    """From the helper: the questions one step of a form asked (Visaly's record of forms)."""
    if not handoff.seen(body.get("app"), body.get("url"), body.get("fields"),
                        request.headers.get("x-visaly")):
        fail("Unknown.", 404)
    return {"ok": True}


@app.get("/api/forms/knowledge")
def forms_knowledge():
    """What Visaly knows about forms: questions and their types, sites, visits, and what failed
    and how it was solved. Also rewrites forms-knowledge.md in the candidate's folder."""
    from .. import knowledge  # noqa: PLC0415

    folder = state.folder()
    path = knowledge.write_report(folder)
    return {**knowledge.view(folder), "report": str(path)}


@app.post("/api/filler/sent")
def filler_sent(request: Request, body: dict = Body(...)):
    """From the helper: the employer's page confirmed a form the candidate submitted."""
    if not handoff.sent(body.get("app"), body.get("receipt"), body.get("url"),
                        request.headers.get("x-visaly"), body.get("typed")):
        fail("Unknown.", 404)
    return {"ok": True}


@app.post("/api/filler/hello")
def filler_hello(request: Request, home: str = "window", build: str = ""):
    if not handoff.hello(home, request.headers.get("x-visaly"), build):
        fail("Unknown.", 404)
    return {"ok": True}


@app.post("/api/handoff/{app_id}/fill")
def handoff_fill(app_id: str):
    """Open the application form in Visaly's browser, already filled in, for the
    candidate to check and submit. Shows under 'Working on now' while it fills."""
    with state.db() as connection:
        try:
            tracking.ready_package(connection, state.folder(), app_id)
        except ValueError as error:
            fail(str(error), 404)
    return {"application_id": app_id, "task": tasks.add("handover", app_id)}


@app.post("/api/applications/{app_id}/posting")
def open_posting(app_id: str):
    """Open the job's posting in Visaly's browser, next to the filled forms."""
    from . import handoff  # noqa: PLC0415

    with state.db() as connection:
        try:
            package = tracking.ready_package(connection, state.folder(), app_id)
        except ValueError as error:
            fail(str(error), 404)
    try:
        return {"url": handoff.open_page(package.get("apply_url"))}
    except ValueError as error:
        fail(str(error))


@app.post("/api/applications/{app_id}/reveal")
def reveal_files(app_id: str):
    """Show the CV and cover letter in Finder under their readable names, ready to drag in."""
    folder = state.folder() / "applications" / app_id
    shown = None
    for name in ("letter.pdf", "cv.pdf"):
        if (folder / name).is_file():
            shown = naming.named_copy(folder / name)
    if not shown:
        fail("No CV has been written for this application yet.", 404)
    desktop.reveal(shown)
    return {"shown": True}


@app.get("/api/desk")
def desk_view():
    return desk.view()


@app.post("/api/desk/retry-failed")
def desk_retry_failed(body: dict = Body(default={})):
    """Try again the batch's jobs that failed on Visaly's side (all, or the vacancy IDs given)."""
    try:
        count = campaign.retry_failed([str(i) for i in body.get("ids") or []] or None)
    except ValueError as error:
        fail(str(error), 404)
    return {"retried": count, **desk.view()}


@app.get("/api/decline-reasons")
def decline_reasons():
    return {"reasons": decline.reasons()}


@app.post("/api/applications/{app_id}/decline")
def decline_application(app_id: str, body: dict = Body(...)):
    """The candidate declines this job, with a reason: it leaves the desk and is not sent."""
    try:
        return decline.decline(app_id, body.get("reason"), body.get("note"))
    except ValueError as error:
        fail(str(error))


@app.post("/api/applications/{app_id}/decline/undo")
def undo_decline(app_id: str):
    try:
        return decline.take_back(app_id)
    except ValueError as error:
        fail(str(error))


@app.post("/api/applications/{app_id}/not-sent")
def not_sent(app_id: str):
    """'I marked it sent, but it did not go through': back to the desk, ready to send again."""
    with state.db() as connection:
        try:
            result = tracking.take_back_self_report(connection, app_id)
        except ValueError as error:
            fail(str(error))
        if result["removed"]:
            run.event(connection, "submit_blocked", app_id,
                      "NOT_SENT: you said this application did not go through.")
    return result


@app.post("/api/applications/{app_id}/outcome")
def outcome(app_id: str, body: dict = Body(...)):
    status = body.get("status")
    if status not in tracking.OUTCOMES:
        fail("Unknown status.")
    with state.db() as connection:
        return tracking.record_outcome(connection, state.folder(), app_id, status,
                                       body.get("reference"), state.now())


SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")


@app.get("/api/letters/{job_id}/{folder_name}")
def letter(job_id: str, folder_name: str):
    if not folder_name.startswith(job_id + "-") or "/" in folder_name or ".." in folder_name:
        fail("Unknown letter.", 404)
    path = state.folder() / "writer" / "out" / folder_name / "report.json"
    if not path.is_file():
        fail("Unknown letter.", 404)
    data = state.loads(path.read_text("utf-8"), {})
    final = _finished(data)
    if not final:
        return {"paragraphs": [], "problems": ["No finished letter in this run."]}
    assembled = [final]
    slots = {}
    for d in data["drafts"]:
        slot = str(d.get("slot", ""))
        if slot.count(":") == 2 and d.get("text"):
            if d.get("attempt") == "fallback":
                slots.setdefault(d["text"].strip(), (slot, "backup"))
            elif not d.get("problems") and d.get("score") is not None:
                slots.setdefault(d["text"].strip(), (slot, "model"))
    with state.db() as connection:
        verdicts = {r["text"]: dict(r) for r in connection.execute(
            "SELECT text, verdict, note FROM sentence_feedback WHERE folder=?", (folder_name,))}
    paragraphs = []
    for para in assembled[0]["text"]:
        sentences = []
        for sentence in SENTENCE.split(para):
            sentence = sentence.strip()
            if not sentence:
                continue
            slot, source = slots.get(sentence, ("", "model"))
            parts = slot.split(":")
            sentences.append({"text": sentence, "para": parts[1] if len(parts) == 3 else "",
                              "name": parts[2] if len(parts) == 3 else "", "source": source,
                              "feedback": verdicts.get(sentence)})
        paragraphs.append(sentences)
    return {"paragraphs": paragraphs, "problems": assembled[0].get("problems", []),
            "style": assembled[0].get("style", []), "provider": data.get("provider"),
            "seconds": data.get("seconds"), "job": data.get("job", {})}


@app.post("/api/feedback")
def feedback(body: dict = Body(...)):
    verdict = body.get("verdict")
    if verdict not in ("keep", "edit", "cut", "no"):
        fail("Verdict must be keep, edit, cut or no.")
    text, note = str(body.get("text", ""))[:600], str(body.get("note") or "")[:600]
    folder_name, job_id = str(body.get("folder", "")), str(body.get("job_id", ""))
    if not text or not folder_name.startswith(job_id + "-"):
        fail("Missing sentence.")
    with state.db() as connection:
        connection.execute("DELETE FROM sentence_feedback WHERE folder=? AND text=?",
                           (folder_name, text))
        connection.execute(
            "INSERT INTO sentence_feedback(job_id, folder, para, name, text, verdict, note, at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (job_id, folder_name, body.get("para"), body.get("name"), text, verdict, note,
             state.now()))
    if verdict in ("keep", "edit") and body.get("name") in crystalbank.KINDS:
        report = state.loads((state.folder() / "writer" / "out" / folder_name /
                              "report.json").read_text("utf-8"), {})
        title, _, company = str(report.get("job") or "").partition(" — ")
        crystalbank.save(state.folder(), {"company": company, "title": title},
                         [{"source": "model", "name": body["name"], "story": body.get("story", ""),
                           "text": note if verdict == "edit" and note else text}])
    return {"ok": True}


@app.get("/api/files/{app_id}/{name}")
def file(app_id: str, name: str):
    root = (state.folder() / "applications").resolve()
    path = (root / app_id / name).resolve()
    if not path.is_relative_to(root) or not path.is_file() or path.is_symlink():
        fail("Not found.", 404)
    if path.suffix in (".pdf", ".docx"):  # opens and downloads under a name that says what it is
        return FileResponse(path, filename=naming.display_name(path), content_disposition_type="inline")
    return FileResponse(path)


@app.get("/api/letterfile/{folder_name}/{name}")
def letter_file(folder_name: str, name: str):
    root = (state.folder() / "writer" / "out").resolve()
    path = (root / folder_name / name).resolve()
    if (not path.is_relative_to(root) or not path.is_file() or path.suffix != ".pdf"):
        fail("Not found.", 404)
    return FileResponse(path, media_type="application/pdf")


# --- tasks, settings, profile --------------------------------------------------------------


# --- automatic applying --------------------------------------------------------------------


@app.get("/api/queue")
def queue_status():
    return autopilot.status()


@app.post("/api/queue/auto")
def queue_auto(body: dict = Body(...)):
    try:
        result = autopilot.set_auto(bool(body.get("on")), consent=bool(body.get("consent")))
    except ValueError as error:
        fail(str(error))
    tasks.wake()
    return result


@app.post("/api/queue/{app_id}/retry")
def queue_retry(app_id: str):
    # "Try again" on a send that showed no confirmation means it did not go through: clear that
    # unconfirmed attempt so the duplicate guard lets the new send happen.
    with state.db() as connection:
        connection.execute("DELETE FROM submission_attempts WHERE application_id = ? AND "
                           "state = 'uncertain'", (app_id,))
    try:
        result = autopilot.retry(app_id)
    except ValueError as error:
        fail(str(error))
    campaign.retry_item(app_id)
    return result


@app.get("/api/form-answers")
def form_answers():
    return formanswers.load()


@app.post("/api/form-answers")
def form_answers_save(body: dict = Body(...)):
    if "question" in body:
        return formanswers.save_bank_answer(str(body["question"]), str(body.get("value", "")))
    return formanswers.save(body.get("values") or {})


@app.post("/api/jobbank")
def jobbank_collect(body: dict = Body(default={})):
    """Read Canada's Job Bank for jobs whose employer asked to hire a foreign worker."""
    return {"task": tasks.add("jobbank", "CA", {"provinces": body.get("provinces"),
                                              "pages": body.get("pages") or 1,
                                              "abroad_only": body.get("abroad_only", True)})}


@app.get("/api/email-auto")
def email_auto():
    return policy.load(state.folder()).get("dashboard", {}).get("email_auto", {"on": False})


@app.post("/api/email-auto")
def email_auto_set(body: dict = Body(...)):
    on = bool(body.get("on"))
    current = email_auto()
    fresh.save(state.folder(), email_auto={**current, "on": on, "changed_at": state.now()})
    return email_auto()


@app.get("/api/email/connection")
def email_connection():
    """Whether the candidate's mailbox is connected, and the steps to connect it."""
    from . import emailsetup  # noqa: PLC0415

    return emailsetup.status()


@app.post("/api/email/connection/test")
def email_connection_test():
    """Sign in to the mailbox with the stored app password; changes nothing in it."""
    from . import emailsetup  # noqa: PLC0415

    return emailsetup.test()


@app.post("/api/run/mail")
def run_mail(body: dict = Body(...)):
    """Open the prepared application email for the candidate to read and send: in their
    mailbox's Drafts, in Gmail or Outlook, or in Mail (mailer.open_draft). Nothing is sent
    from here."""
    app_id = str(body.get("app_id", "")).strip()
    root = (state.folder() / "applications").resolve()
    path = (root / app_id / "email.json").resolve()
    if not app_id or not path.is_relative_to(root) or not path.is_file():
        fail("No email is ready for this application.", 404)
    from . import mailer  # noqa: PLC0415

    try:
        email = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        email = None
    if not isinstance(email, dict) or not all(
            isinstance(email.get(k), str) and email[k].strip() for k in ("to", "subject", "body")) \
            or "@" not in email["to"]:
        fail("The email for this application could not be read. Prepare it again from its card.",
             422)
    notes = []
    try:
        opened = mailer.open_draft(email, root, notes)
    except (RuntimeError, OSError, ValueError) as error:
        fail(str(error).removeprefix("Mail: ") or "The email could not be opened.")
    store = None
    if opened == "drafts":  # watched in Sent from now: marked sent once they send it
        from . import emailsent  # noqa: PLC0415

        try:
            emailsent.note_drafted(path, mailer._sender())  # noqa: SLF001
        except (OSError, ValueError):
            notes.append("Visaly could not note the draft, so mark it sent yourself once you "
                         "send it.")
    if opened == "compose":  # the line that stores the app password, for the PDFs next time
        from .. import keystore, mail  # noqa: PLC0415

        own = (mailer._sender() or "").strip().lower()  # noqa: SLF001 - as imap_for looks it up
        store = keystore.store_command(mail.KEYCHAIN_SERVICE, own) if own else None
    attached = len(mailer._files(email, root)) if opened != "compose" else 0  # noqa: SLF001
    return {"ok": True, "opened": opened, "to": email.get("to"), "subject": email.get("subject"),
            "attached": attached, "store": store, "note": " ".join(notes) or None,
            "system": "windows" if sys.platform == "win32" else "other"}


# --- applying runs ---------------------------------------------------------------------------


@app.get("/api/run")
def run_status():
    return campaign.status()


@app.post("/api/run/start")
def run_start(body: dict = Body(default={})):
    try:
        return campaign.start(body.get("per_country") or campaign.DEFAULT_PER_COUNTRY,
                              body.get("countries"), body.get("program"),
                              body.get("per_company") or 2, body.get("any_role", True))
    except PermissionError:
        fail("Turn on automatic sending first.", 409)
    except ValueError as error:
        fail(str(error))


@app.get("/api/batches")
def batch_list(size: int = 0, per_company: int = 0, place: str = "", collar: str = "", routes: str = ""):
    """Every found job, best chance first, in batches that can be run one at a time; `place`
    keeps some countries (CA,IE) or parts of one (GB-SCT), `collar` one kind of work, and
    `routes=only` jobs with a visa route."""
    return campaign.batches(size or None, per_company or None, place=place[:200] or None,
                            collar=collar or None, routes=routes or None)


@app.post("/api/batches/start")
def batch_start(body: dict = Body(default={})):
    try:
        return campaign.start_batch(body.get("ids"), body.get("size"), body.get("per_company"),
                                    place=str(body.get("place") or "")[:200] or None,
                                    collar=body.get("collar") or None, routes=body.get("routes") or None)
    except PermissionError:
        fail("Turn on automatic sending first.", 409)
    except ValueError as error:
        fail(str(error))


@app.post("/api/run/stop")
def run_stop():
    return campaign.stop()


@app.post("/api/run/resume")
def run_resume():
    return campaign.resume()


@app.post("/api/run/answer")
def run_answer(body: dict = Body(...)):
    """Save the candidate's answers to a form's questions, then send that application again."""
    from .. import screening

    app_id = str(body.get("app_id", ""))
    answers = {str(k): str(v) for k, v in (body.get("answers") or {}).items() if str(v).strip()}
    if not app_id or not answers:
        fail("Give at least one answer.")
    for label, value in answers.items():
        screening.remember(state.folder(), label, value)
    try:
        autopilot.retry(app_id)
    except ValueError as error:
        fail(str(error))
    campaign.retry_item(app_id)
    return {"saved": len(answers)}


@app.get("/api/tasks")
def task_list():
    return tasks.listing(60, since=fresh.settings(state.folder())["activity_since"])


@app.post("/api/tasks/{task_id}/cancel")
def task_cancel(task_id: str):
    tasks.cancel(task_id)
    return {"ok": True}


@app.get("/api/settings")
def settings():
    data = policy.load(state.folder())
    from .. import hosts

    return {"submission": data.get("submission", {}), "discovery": data.get("discovery", {}),
            "schedule": data.get("schedule", {}), "sources": source_list(),
            "writer": data.get("writer", "codex"), "writers": hosts.available(),
            "letter_length": letter_length(),
            "places": data.get("targets", {}).get("cities") or [],
            "countries": fresh.settings(state.folder())["countries"],
            "country_choices": [{"code": code, "name": places.COUNTRY_NAMES.get(code, code)}
                                for code in country_choices()],
            "system": "windows" if keystore.windows() else "mac" if sys.platform == "darwin" else "other",
            "key_commands": {name: keystore.store_command("visaly-adzuna", name)
                             for name in ("app_id", "app_key")}}


@app.get("/api/writers")
def writers_view():
    """Codex, Claude and the local writer: found, signed in, ready (checked again each time)."""
    from .. import keystore  # noqa: PLC0415

    folder = firstrun.current()[1]
    return {"writers": firstrun.writer_details(), "chosen": policy.load(folder).get("writer") if folder else None,
            "system": "windows" if keystore.windows() else "mac" if sys.platform == "darwin" else "other"}


@app.post("/api/writers/local/setup")
def writers_local_setup():
    return {"task": tasks.add("local_setup")}


@app.post("/api/settings/writer")
def settings_writer(body: dict = Body(...)):
    choice = body.get("writer")
    if choice not in ("codex", "claude", "local"):
        fail("Writer must be codex, claude or local.")
    folder = state.folder()
    data = policy.load(folder)
    data["writer"] = choice
    policy.save(folder, data)
    return {"writer": choice}


def letter_length():
    from ..writer import tailor  # noqa: PLC0415

    return tailor.letter_length(state.folder())


@app.post("/api/settings/letter-length")
def settings_letter_length(body: dict = Body(...)):
    """Short (about 285 words), standard (about 375) or long (about 590) cover letters."""
    from ..writer import tailor  # noqa: PLC0415

    try:
        return {"letter_length": tailor.set_letter_length(state.folder(), body.get("length"))}
    except ValueError as error:
        fail(str(error))


@app.post("/api/settings/places")
def settings_places(body: dict = Body(...)):
    """Preferred places: cities, or a region such as Scotland. Employers there are checked
    for job boards first."""
    given = body.get("places") or []
    if isinstance(given, str):
        given = given.split(",")
    return {"places": firstrun.set_places(state.folder(), given)}


def country_choices():
    from .. import places as engine_places  # noqa: PLC0415

    return list(engine_places.COUNTRY_NAMES)


@app.post("/api/settings/countries")
def settings_countries(body: dict = Body(...)):
    """The countries to work in, in order: searched, checked for employer boards, shown first."""
    try:
        return {"countries": firstrun.set_countries(state.folder(), body.get("countries") or [])}
    except ValueError as error:
        fail(str(error))


@app.post("/api/settings/discovery")
def settings_discovery(body: dict = Body(...)):
    folder = state.folder()
    data = policy.load(folder)
    allowed = {"remote_only", "roles_only", "allow_unspecified", "countries"}
    data.setdefault("discovery", {}).update({k: v for k, v in body.items() if k in allowed})
    policy.save(folder, data)
    return data["discovery"]


# --- a newer Visaly: shown at the top of every page, put in place with one button -----------


@app.get("/api/update")
def update_status():
    from . import update  # noqa: PLC0415

    return update.status()


@app.post("/api/update")
def update_now():
    from . import update  # noqa: PLC0415

    began, why = update.start(PORT)
    if not began:
        fail(why, 409)
    return {"updating": True}


# --- first-run setup (the same steps as `ja setup`, inside the app) -------------------------


@app.get("/api/setup")
def setup_status():
    return firstrun.status()


@app.post("/api/setup/start")
def setup_start(body: dict = Body(...)):
    return firstrun.start(body.get("name"), body.get("email"))


@app.post("/api/setup/answers")
def setup_answers(body: dict = Body(...)):
    return firstrun.answers(body)


@app.post("/api/setup/profile")
def setup_profile():
    return firstrun.build_profile()


@app.post("/api/setup/confirm")
def setup_confirm(body: dict = Body(...)):
    return firstrun.confirm(str(body.get("digest") or ""))


@app.post("/api/setup/skip")
def setup_skip():
    try:
        return firstrun.skip()
    except ValueError as error:
        fail(str(error))


@app.post("/api/setup/resume")
def setup_resume():
    return firstrun.resume()


@app.post("/api/setup/form")
def setup_form():
    return firstrun.form_checked()


@app.post("/api/setup/sending")
def setup_sending(body: dict = Body(...)):
    return firstrun.sending(bool(body.get("auto")))


@app.get("/api/profile")
def profile():
    from ..workflow import confirmed_profile

    with state.db() as connection:
        revision = confirmed_profile(connection)
    if not revision:
        return {"confirmed": False}
    data = json.loads(revision["profile_json"])
    keep = ("name", "headline", "location", "summary", "experience", "skills",
            "certifications", "education", "languages")
    return {"confirmed": True, "confirmed_at": revision["confirmed_at"],
            **{k: data[k] for k in keep if k in data}}


# --- visa search ---------------------------------------------------------------------------


def _visa(work):
    from . import visa  # noqa: PLC0415

    try:
        return work(visa)
    except visa.Refused as error:
        fail(str(error), 409)


@app.get("/api/visa")
def visa_overview():
    """Countries, their work-visa programmes and requirements, and how the candidate stands."""
    return _visa(lambda v: v.overview())


@app.post("/api/visa/answers")
def visa_answers(body: dict = Body(...)):
    """What only the candidate can say: date of birth, languages, partner, job offers, marks."""
    return _visa(lambda v: v.save_answers(body))


@app.post("/api/visa/{program_id}/check")
def visa_check(program_id: str):
    """The AI reads the candidate's facts against the programme's judgement requirements."""
    return _visa(lambda v: v.check(program_id))


@app.post("/api/visa/{program_id}/documents/{doc_id}/review")
def visa_review(program_id: str, doc_id: str):
    """The strongest model reviews one document against what the programme asks of it."""
    return _visa(lambda v: v.review_document(program_id, doc_id))


# --- assistant -----------------------------------------------------------------------------


@app.get("/api/chat")
def chat_history():
    return assistant.history()


@app.post("/api/chat")
def chat(body: dict = Body(...)):
    message = str(body.get("message", "")).strip()
    if not message:
        fail("Say something first.")
    return assistant.talk(message)


# --- older addresses for opening a form: all go to Visaly's browser now -------------------


@app.post("/api/tabs/{app_id}/open")
def tab_open(app_id: str):
    return handoff_fill(app_id)


@app.post("/api/browser/open")
def browser_open(body: dict = Body(...)):
    if not body.get("app_id"):
        fail("Open an application's form from the Application desk.", 410)
    return handoff_fill(str(body["app_id"]))


# --- the app itself (PWA) ------------------------------------------------------------------


@app.get("/{path:path}")
def spa(path: str):
    target = (STATIC / path).resolve()
    if path and target.is_relative_to(STATIC.resolve()) and target.is_file():
        headers = {"Cache-Control": "no-cache"} if path in ("sw.js", "manifest.webmanifest") \
            else {}
        return FileResponse(target, headers=headers)
    if path.startswith(("assets/", "api/", "flags/")):  # a stale file name must fail, not get the app
        fail("Not found.", 404)
    index = STATIC / "index.html"
    if not index.is_file():
        return JSONResponse({"detail": "The web app isn't built yet: run `npm run build` in "
                                       "web/."}, 503)
    return FileResponse(index, headers={"Cache-Control": "no-cache"})


def _running():
    """True when Visaly already answers on its port (started earlier, or by another window)."""
    return _taken(PORT)


def _taken(port):
    """True when some program listens on this port of this computer."""
    import socket  # noqa: PLC0415

    with socket.socket() as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def _is_visaly(port):
    """True when the program on this port is a Visaly (its set-up answers as Visaly's does)."""
    import urllib.request  # noqa: PLC0415

    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/setup", timeout=5) as reply:  # noqa: S310
            return "step" in json.loads(reply.read().decode("utf-8"))
    except (OSError, ValueError, AttributeError, TypeError):
        return False


PORTS_TRIED = 20


def choose_port(first):
    """(port, already running): a Visaly already running on `first` or the ports after it is
    used again; else the first free port. Another program on the usual port (a second app on
    8765) once showed the candidate its own "404 Not Found" page instead of Visaly."""
    ports = range(first, first + PORTS_TRIED)
    taken = [port for port in ports if _taken(port)]
    for port in taken:
        if _is_visaly(port):
            return port, True
    return next((port for port in ports if port not in taken), first), False


def _use_port(port):
    """Visaly answers on `port` from now on: its own address, the form helper's, and the
    `ja` commands and tasks it starts."""
    global PORT  # noqa: PLW0603
    PORT = handoff.PORT = port
    LOCAL_HOSTS.update({f"127.0.0.1:{port}", f"localhost:{port}"})
    os.environ["VISALY_PORT"] = str(port)


def _open_later(url, seconds=4):
    import webbrowser  # noqa: PLC0415

    threading.Timer(seconds, lambda: webbrowser.open(url)).start()


def main():
    """`visaly`: start the dashboard on this computer and open it in the browser. When it is
    already running, only open it. `--no-browser` starts it without opening a window
    (`python -m ja.web.app` never opens one)."""
    args = sys.argv[1:]
    show = "--open" in args or (Path(sys.argv[0]).stem.lower() == "visaly" and "--no-browser" not in args)
    args = [a for a in args if a not in ("--open", "--no-browser")]
    rerun = desktop.utf8_rerun("ja.web.app", [*args, *(["--open"] if show else ["--no-browser"])])
    if rerun is not None:
        raise SystemExit(rerun)
    port, already = choose_port(PORT)
    if port != PORT and not already:
        print(f"Another program is using port {PORT}, so Visaly uses port {port}.", flush=True)
    _use_port(port)
    url = f"http://127.0.0.1:{PORT}"
    if already:
        print(f"Visaly is already running: {url}", flush=True)
        if show:
            _open_later(url, 0)
        return
    import uvicorn  # noqa: PLC0415

    # at once, not when the buffer fills: the installer reads the address from its log
    print(f"Visaly is starting at {url} (keep this window open while you use it; Ctrl+C stops it).", flush=True)
    if show:
        _open_later(url)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
