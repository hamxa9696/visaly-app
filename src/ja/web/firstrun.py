"""First-run setup inside Visaly: the same steps as `ja setup`, for a person who opens the app and
has never used a terminal. Works the same on a Mac and on a Windows PC.

Steps, each skipped once done:
1. who you are (name, email): makes the candidate's private folder and remembers it;
2. your documents (CVs, letters, certificates): uploaded through /api/documents;
3. your answers and goals (languages, countries, roles, sponsorship, notice, salary);
4. your writer: Codex or Claude (your own plan, signed in once in a terminal), or neither;
5. your profile: built from the documents by the writer, shown to you, confirmed by you;
6. automatic sending: your consent, or review first.
Reading replies (an app password the candidate stores themselves) is offered after setup on
the Replies page; Visaly never asks for a password.
"""

import json
import re
import threading
import time
import unicodedata
from pathlib import Path

from .. import hosts, keystore, mail, onboard, policy, workflow
from ..db import candidate_root, data_root, transaction
from ..inputs import language_levels
from . import state

FAMILIES = ("project_delivery", "business_development_sales")
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_build = {"state": "idle", "error": None, "stage": None, "detail": None, "started": None,
          "elapsed": None, "writer": None}
_lock = threading.Lock()


def slug(name):
    """'José Núñez' -> 'jose-nunez': the candidate's folder name."""
    plain = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode()
    value = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")[:48].strip("-")
    return value or "candidate"


def current():
    marker = data_root() / ".current"
    try:
        name = marker.read_text("utf-8").strip()
        folder = candidate_root(name)
    except (OSError, ValueError):
        return None, None
    return name, folder


def writers():
    """Which writers this computer has. Codex and Claude run on the candidate's own plan."""
    found = hosts.available()
    return {"codex": found.get("codex", False), "claude": found.get("claude", False)}


def writer_details():
    """Each writer in full for the set-up and Settings pages: found, where, signed in; and the
    local backup writer's state. The guide on the page follows from these."""
    from . import localmodel  # noqa: PLC0415

    out = {name: {k: v for k, v in item.items() if k != "path"} | {"where": _where(item.get("path"))}
           for name, item in hosts.writer_status().items()}
    try:
        out["local"] = localmodel.status()
    except Exception:  # noqa: BLE001 - never stops the page from showing
        out["local"] = {"state": "needs_app"}
    return out


def _where(path):
    if not path:
        return None
    home = str(Path.home())
    return path.replace(home, "~", 1) if path.startswith(home) else path


def chosen_writer(folder):
    choice = policy.load(folder).get("writer")
    have = writers()
    if choice in have and have[choice]:
        return choice
    return next((name for name, ok in have.items() if ok), None)


def status():
    candidate, folder = current()
    out = {"system": "windows" if keystore.windows() else "mac" if mail.mailapp_available()
           else "other", "writers": writers(), "writer_details": writer_details(), "build": {**_build, "now": time.time()},
           "writer": None}
    if not folder:
        return {**out, "started": False, "done": False, "step": "start"}
    checks = onboard.readiness(folder)["checks"]
    data = policy.load(folder)
    out["writer"] = data.get("writer")
    # a candidate set up earlier with `ja setup` or an agent is not asked again
    wizard = bool(data.get("setup", {}).get("wizard"))
    # the writer first: reading the CV for the goals, pricing the roles and the profile all
    # use it (the goals step read the CV before a writer was picked)
    steps = {
        "writer": not wizard or data.get("writer") in writers() and chosen_writer(folder) is not None
        or data.get("writer") == "local" and out["writer_details"]["local"].get("state") == "ready",
        # documents in, and a CV among them (everything Visaly writes starts from it)
        "documents": checks["documents_ingested"] and (not wizard or _has_cv()),
        "answers": checks["answers_recorded"],
        # the questions forms keep asking (address, right to work, hours): answered once here,
        # so a form does not stop to ask them
        # (someone who finished set-up before this step existed is not asked again)
        "form": not wizard or bool(data.get("setup", {}).get("form_checked"))
        or bool(data.get("setup", {}).get("sending_decided")),
        "profile": checks["profile_confirmed"],
        # what Visaly knows (writer/kb.yaml): organised from the documents, checked by the candidate
        # confirmed once in set-up; a later change is confirmed from the banner, not set-up again
        "knowledge": not wizard or knowledge_state(folder) == "confirmed" or
        (folder / "writer" / "kb-confirmed-items.json").is_file(),
        "sending": not wizard or bool(data.get("setup", {}).get("sending_decided")) or
        policy.auto_submit_enabled(folder),
    }
    step = next((name for name, done in steps.items() if not done), None)
    return {**out, "started": True, "candidate": candidate, "steps": steps, "step": step,
            "done": step is None, "skipped": bool(data.get("setup", {}).get("skipped")) and step is not None,
            "missing": apply_gap(folder), "answers": _answers(folder), "draft": draft(folder),
            "consent_text": policy.CONSENT_TEXT, "knowledge": knowledge_state(folder), **_filling(folder)}


def _has_cv():
    from . import vault  # noqa: PLC0415

    try:
        return any(d["kind"] == "cv" for d in vault.documents()["documents"])
    except Exception:  # noqa: BLE001 - nothing readable yet
        return False


def _filling(folder):
    """What set-up can fill for the candidate: details read from their documents, the market
    salary for their roles, how those AI jobs went, and every country Visaly can search."""
    from . import autofill, places  # noqa: PLC0415

    try:
        jobs = autofill.job_state()
    except Exception:  # noqa: BLE001 - no database yet: nothing has run
        jobs = {}
    return {"details": autofill.details(folder), "salary": autofill.salary(folder), "fill": jobs,
            "countries": sorted(places.COUNTRY_NAMES.items(), key=lambda item: item[1])}


GAP_WORDS = {
    "documents_ingested": "your documents (at least your CV)",
    "answers_recorded": "your goals and answers (countries, roles, sponsorship, notice, salary)",
    "profile_confirmed": "your profile, built from your documents and checked by you",
    "knowledge_confirmed": "what Visaly knows about you, checked and confirmed (Documents page)",
}


def knowledge_state(folder):
    """'missing' (never organised), 'unconfirmed' (organised, or changed since the candidate last
    confirmed it) or 'confirmed'. Every CV and letter is written only from a confirmed one."""
    path = folder / "writer" / "kb.yaml"
    if not path.is_file():
        return "missing"
    try:
        import yaml  # noqa: PLC0415

        kb = yaml.safe_load(path.read_text("utf-8")) or {}
    except (OSError, ValueError):
        return "missing"
    return "confirmed" if kb.get("confirmed") else "unconfirmed"


def apply_gap(folder):
    """What the candidate still has to give before Visaly may prepare or send an application:
    searching for jobs needs none of it. Empty when everything is there."""
    try:
        checks = onboard.readiness(folder)["checks"]
    except (ValueError, OSError):
        return list(GAP_WORDS.values())
    checks["knowledge_confirmed"] = knowledge_state(folder) == "confirmed"
    return [words for key, words in GAP_WORDS.items() if not checks.get(key)]


def skip():
    """Look around first: the app opens without the remaining set-up steps. Searching works;
    preparing and sending applications waits until set-up is finished."""
    _, folder = current()
    if not folder:
        raise ValueError("Write your name and email first: they make your private folder.")
    data = policy.load(folder)
    data.setdefault("setup", {})["skipped"] = True
    policy.save(folder, data)
    return status()


def resume():
    """Back to the set-up steps from the app."""
    _, folder = current()
    if folder:
        data = policy.load(folder)
        data.setdefault("setup", {})["skipped"] = False
        policy.save(folder, data)
    return status()


def start(name, email):
    name, email = str(name or "").strip(), str(email or "").strip()
    if not 2 <= len(name) <= 100:
        raise ValueError("Write your full name as it is on your CV.")
    if not EMAIL.fullmatch(email):
        raise ValueError("Write the email address you apply with.")
    candidate = slug(name)
    folder = candidate_root(candidate, create=True)
    with transaction(folder, create=True):
        pass  # creates the private database
    onboard.workspace(folder)
    draft_answers = folder / "onboarding" / "setup-answers.json"
    if not draft_answers.is_file():
        _write(draft_answers, {"name": name, "email": email})
    data = policy.load(folder)
    if not data.get("setup") and not onboard.readiness(folder)["checks"]["profile_confirmed"]:
        data["setup"] = {"wizard": True, "started_at": state.now()}
        policy.save(folder, data)
    (data_root() / ".current").write_text(candidate, "utf-8")
    return status()


def _write(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), "utf-8")
    path.chmod(0o600)


def set_places(folder, places):
    """The candidate's preferred places (cities, or a region such as Scotland), changed on
    their own: the job search checks employers there first. Nothing else in the goals moves."""
    places = list(dict.fromkeys(str(p).strip()[:60] for p in places if str(p).strip()))[:20]
    for path in (onboard.workspace(folder) / onboard.ANSWERS_FILE,
                 folder / "onboarding" / "setup-answers.json"):
        try:
            data = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            continue
        data["target_cities"] = places
        _write(path, data)
    data = policy.load(folder)
    data.setdefault("targets", {})["cities"] = places
    policy.save(folder, data)
    return places


def set_countries(folder, countries):
    """The countries the candidate wants to work in, in their order: the job search, the board
    lookup and the dashboard follow them. Only countries Visaly has standards for are kept."""
    from .. import places  # noqa: PLC0415

    known = places.COUNTRY_NAMES
    countries = list(dict.fromkeys(str(c).strip().upper() for c in countries))
    countries = [c for c in countries if c in known]
    if not countries:
        raise ValueError("Pick at least one country you want to work in.")
    for path in (onboard.workspace(folder) / onboard.ANSWERS_FILE,
                 folder / "onboarding" / "setup-answers.json"):
        try:
            data = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            continue
        data["target_countries"] = countries
        _write(path, data)
    data = policy.load(folder)
    data.setdefault("dashboard", {})["countries"] = countries
    data.setdefault("discovery", {})["countries"] = countries
    if isinstance(data.get("targets"), dict):  # the goals stay in step with the search
        data["targets"]["countries"] = countries
    policy.save(folder, data)
    return countries


def _answers(folder):
    for path in (onboard.workspace(folder) / onboard.ANSWERS_FILE,
                 folder / "onboarding" / "setup-answers.json"):
        try:
            return json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            continue
    return {}


def _list(value):
    if isinstance(value, str):
        value = re.split(r"[,\n]", value)
    return [str(v).strip() for v in value or [] if str(v).strip()]


def answers(body):
    """The questionnaire of `ja setup`, from the form. Saved as the candidate's own answers."""
    _, folder = current()
    if not folder:
        raise ValueError("Start with your name and email.")
    known = _answers(folder)
    languages = {}
    for item in body.get("languages") or []:
        code = str(item.get("code", "")).strip().lower()
        level = str(item.get("level", "")).strip().upper()
        if code and level:
            languages[code] = level
    if not languages:
        raise ValueError("Add at least one language with its level (A1 to C2).")
    try:
        language_levels(languages, "Languages")
    except (TypeError, ValueError) as error:
        raise ValueError("Add at least one language with its level (A1 to C2).") from error
    countries = [c.upper() for c in _list(body.get("target_countries"))]
    if not countries:
        raise ValueError("Pick at least one country you want to work in.")
    families = [f for f in _list(body.get("role_families")) if f in FAMILIES]
    if not families:
        raise ValueError("Pick the kind of roles you want.")
    city = str(body.get("city") or "").strip()
    if not city:
        raise ValueError("Write the city you live in now.")
    result = {
        "name": known.get("name") or str(body.get("name") or "").strip(),
        "email": known.get("email") or str(body.get("email") or "").strip(),
        "phone": str(body.get("phone") or "").strip(),
        "city": city,
        "linkedin": str(body.get("linkedin") or "").strip(),
        "languages": languages,
        "target_countries": countries,
        "target_cities": _list(body.get("target_cities")),
        "role_families": families,
        "needs_sponsorship": {"default": bool(body.get("needs_sponsorship", True))},
        "willing_to_relocate": bool(body.get("willing_to_relocate", True)),
        "notice_period": str(body.get("notice_period") or "1 month").strip(),
        "accept_privacy_notices": bool(body.get("accept_privacy_notices", True)),
        "sensitive_answers": {k: "Prefer not to say" for k in ("gender", "ethnicity", "disability")},
    }
    if body.get("earliest_start"):
        result["earliest_start"] = str(body["earliest_start"]).strip()
    floor = body.get("salary_floor") or {}
    if isinstance(floor, dict) and "amount" in floor:  # the older form: one currency
        floor = {str(floor.get("currency") or "EUR"): floor.get("amount")}
    amounts = {str(currency).upper()[:3]: int(str(amount).replace(",", "").strip())
               for currency, amount in (floor.items() if isinstance(floor, dict) else [])
               if re.fullmatch(r"[A-Za-z]{3}", str(currency)) and str(amount).replace(",", "").strip().isdigit()}
    if amounts:
        result["salary_floor"] = amounts
    path = folder / "onboarding" / "setup-answers.json"
    _write(path, result)
    onboard.record_answers(folder, path)
    from . import autofill, fresh  # noqa: PLC0415

    fresh.save(folder, countries=countries)  # the job search covers the countries they chose
    if "hands_on" in body:  # hands-on (blue-collar) jobs too, after their own kind of role
        fresh.save(folder, any_role=bool(body.get("hands_on")))
    autofill.apply_standing(folder)  # standing form answers from these goals and the documents
    return status()


def build_profile(*, runner=threading.Thread, invoker=None):
    """Ask the writer to draft the profile from the documents (one call, a minute or two)."""
    _, folder = current()
    if not folder:
        raise ValueError("Start with your name and email.")
    host = chosen_writer(folder)
    if not host:
        raise ValueError("Install Codex or Claude and sign in to it first (see the writer step).")
    with _lock:
        if _build["state"] == "running":
            return status()
        _build.update(state="running", error=None, stage="reading", detail="Starting",
                      started=time.time(), elapsed=None, writer=host)

    def progress(stage, detail):
        _build.update(stage=stage, detail=detail)

    def finish(**values):
        _build.update(elapsed=round(time.time() - (_build["started"] or time.time())), **values)

    def work():
        try:
            kwargs = {"invoker": invoker} if invoker else {}
            staged = onboard.compile_and_stage(folder, host=host, progress=progress, **kwargs)
            _write(folder / "onboarding" / "staged.json", {"digest": staged["digest"]})
            finish(state="done", error=None, stage="done", detail=None)
        except Exception as error:  # noqa: BLE001 - shown to the candidate, who can try again
            finish(state="error", error=_plain(error))

    runner(target=work, daemon=True).start()
    return status()


def _plain(error):
    text = str(error)
    if isinstance(error, hosts.HostLimit):
        return "Your writer's plan has reached its limit. Try again later or pick the other writer."
    if isinstance(error, hosts.HostError) and ("login" in text.lower() or "auth" in text.lower()):
        return "Your writer is not signed in. Sign in once in a terminal, then try again."
    return text[:300] or "The profile could not be built. Try again."


def draft(folder):
    """The profile the writer drafted, in a form a person can check, or None."""
    try:
        digest = json.loads((folder / "onboarding" / "staged.json").read_text("utf-8"))["digest"]
        profile = json.loads((folder / "confirm" / f"{digest}.json").read_text("utf-8"))
    except (OSError, ValueError, KeyError):
        return None
    evidence = profile.get("evidence") or {}
    evidence = list(evidence.values()) if isinstance(evidence, dict) else list(evidence)
    roles = {e["id"]: e for e in evidence if e.get("type") == "role"}
    return {
        "digest": digest,
        "name": profile.get("name"),
        "city": profile.get("city"),
        "languages": profile.get("languages", {}),
        "roles": [{"title": r.get("title"), "company": r.get("company"), "start": r.get("start"),
                   "end": r.get("end"),
                   "achievements": [a.get("bullet") or a.get("description")
                                    for a in evidence
                                    if a.get("parent_id") == r["id"]][:6]}
                  for r in roles.values()],
        "other": [e.get("description") for e in evidence
                  if e.get("type") not in ("role", "achievement")][:12],
        "titles": [t for p in profile.get("positionings", [])
                   for t in (p.get("titles", []) if isinstance(p, dict) else [p])][:8],
    }


def confirm(digest):
    _, folder = current()
    if not folder:
        raise ValueError("Start with your name and email.")
    shown = draft(folder)
    if not shown or shown["digest"] != digest:
        raise ValueError("The profile changed since it was shown. Look at it again.")
    with transaction(folder) as connection:
        workflow.confirm(connection, digest)
    start_knowledge(folder)
    return status()


def start_knowledge(folder=None):
    """Organise the documents into what Visaly knows (one strong-model call, a few minutes),
    unless that is done or already under way."""
    folder = folder or current()[1]
    if knowledge_state(folder) != "missing":
        return None
    from . import tasks  # noqa: PLC0415

    try:
        return tasks.add("kb", "knowledge-base")
    except Exception:  # noqa: BLE001 - no task queue (a test, the command line): the page starts it
        return None


def form_checked():
    """The candidate has looked at the form answers set-up filled in from their documents."""
    _, folder = current()
    if not folder:
        raise ValueError("Start with your name and email.")
    data = policy.load(folder)
    data.setdefault("setup", {})["form_checked"] = state.now()
    policy.save(folder, data)
    return status()


def sending(auto):
    _, folder = current()
    if not folder:
        raise ValueError("Start with your name and email.")
    if auto:
        policy.set_submission(folder, "auto", consent=True)
    else:
        policy.set_submission(folder, "review")
    data = policy.load(folder)
    data.setdefault("setup", {})["sending_decided"] = state.now()
    policy.save(folder, data)
    from . import daily, tasks  # noqa: PLC0415

    if not daily.settings(folder)["last"]:  # set-up done: the first job search starts by itself
        tasks.find_jobs()
    return status()
