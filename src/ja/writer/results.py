"""python -m ja.writer.results [--host claude|codex]

What the candidate's sent applications are telling them, and what to change. Every sent
application's result (an interview, a rejection, an acknowledgement, or silence) is counted in
code; the best model of the candidate's writer (Claude's top model, or Codex at high effort)
reads the counts, each application's job, CV headline and the employer's own words, and returns
findings and suggestions. Every suggestion is one change Visaly can make by itself. The
candidate applies the ones they agree with, and from then on:

- writing rules and "lead with" lines reach every CV and letter (feedback.guidance), which the
  everyday writer (a lighter model, as CVs are written in bulk) follows;
- roles to stop applying for are left out of every batch, roles to focus on go first
  (web.campaign.batches);
- countries to try first move to the front of the order;
- the strategy is built again with the results in mind (writer.strategy.payload).

White-collar and blue-collar applications (writer.roles.of: the job's title) are analysed apart:
each analysis is for one kind of work, and a change the candidate applies is for the
white-collar writer, the blue-collar one, or both. Every analysis is kept (the newest first on
the Strategy page); a new one can run once enough employers have answered since the last.

Saved in writer/results.json. Nothing here invents facts: suggestions change what is chosen and
how it is said, and the fact checks still stop any claim outside the candidate's facts.
"""

import argparse
import hashlib
import json
import re
import sqlite3
import sys
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from .. import hosts
from ..db import candidate_root, data_root

FILE = "results.json"
QUIET_DAYS = 14  # no answer this long after sending counts as silence
NEED_SENT = 10  # applications sent before a review means anything
NEED_ANSWERED = 3  # and employers who answered (or stayed silent past QUIET_DAYS)
NEW_ANSWERED = 5  # answers (or silences) since the last analysis before another is worth running
COLLARS = ("white", "blue")
WRITERS = ("white", "blue", "both")
KEEP = 12  # analyses kept, of both kinds of work
KINDS = ("writing_rule", "lead_with", "stop_role", "focus_role", "country_first")
RANK = {"offer": 6, "interview": 5, "assessment": 4, "rejected": 3, "acknowledged": 2, "submitted": 1}
SAY = {"offer": "offer", "interview": "interview", "assessment": "test or assessment",
       "rejected": "rejected", "acknowledged": "acknowledged, no decision yet",
       "silent": f"no answer after {QUIET_DAYS} days", "waiting": "sent recently"}


def _moment(at):
    """The instant a stamp names, in seconds. Outcomes are stamped in UTC ("...T10:00:00+00:00"):
    reading only their date as local midnight put them up to a day off, so a count or a date
    changed with the hour and the computer's time zone. A stamp with no zone is local time."""
    text = str(at or "").strip().replace("Z", "+00:00")
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        moment = datetime.strptime(text[:10], "%Y-%m-%d")  # a date only: its local midnight
    if moment.tzinfo is None:
        return time.mktime(moment.timetuple())
    return moment.timestamp()


def _days(at):
    try:
        return int((time.time() - _moment(at)) // 86400)
    except (TypeError, ValueError, OverflowError):
        return 0


def _headline(folder, app_id):
    """The CV's headline line, as sent (what the employer read first)."""
    try:
        model = json.loads((Path(folder) / "applications" / app_id / "doc-model.json").read_text("utf-8"))
    except (OSError, ValueError):
        return ""
    for block in model.get("cv", {}).get("blocks", []):
        if block.get("type") == "title_line":
            return str(block.get("text") or "")[:160]
    return ""


def collar_of(title):
    """'blue' for hands-on work, else 'white': the same split as the two writers."""
    from . import roles  # noqa: PLC0415

    return roles.of({"title": title})


def gather(folder, collar=None):
    """Every sent application with its result so far, newest first; `collar` keeps one kind of
    work ('white' or 'blue')."""
    db = Path(folder) / "profile.db"
    if not db.is_file():
        return []
    rows = {}
    with closing(sqlite3.connect(db)) as connection:
        connection.row_factory = sqlite3.Row
        for row in connection.execute(
                "SELECT o.application_id AS id, o.status, o.at, o.evidence_json, j.job_json "
                "FROM application_outcomes o JOIN applications a ON a.id = o.application_id "
                "JOIN jobs j ON j.id = a.job_id ORDER BY o.at"):
            item = rows.get(row["id"])
            if item is None:
                job = json.loads(row["job_json"])
                item = rows[row["id"]] = {
                    "id": row["id"], "title": str(job.get("title") or "")[:120],
                    "company": str(job.get("company") or "")[:80], "country": job.get("country") or "",
                    "source": job.get("source") or "", "sent": None, "status": "submitted", "said": ""}
            if row["status"] == "submitted" and not item["sent"]:
                item["sent"] = row["at"]
            if RANK.get(row["status"], 0) >= RANK.get(item["status"], 0) and row["status"] != "submitted":
                item["status"] = row["status"]
                if row["status"] in ("rejected", "interview", "assessment", "offer"):
                    observed = (json.loads(row["evidence_json"] or "{}") or {}).get("observed") or ""
                    # the employer's own words, without the mail headers before them
                    words = re.sub(r"[-_=*~]{3,}", " ", str(observed).split(" — ", 1)[-1])
                    item["said"] = re.sub(r"\s+", " ", words).strip()[:400]
    out = []
    for item in rows.values():
        if not item["sent"]:
            continue
        item["days"] = _days(item["sent"])
        if item["status"] == "submitted":
            item["status"] = "silent" if item["days"] >= QUIET_DAYS else "waiting"
        item["collar"] = collar_of(item["title"])
        if collar and item["collar"] != collar:
            continue
        item["headline"] = _headline(folder, item["id"])
        out.append(item)
    return sorted(out, key=lambda r: r["sent"], reverse=True)


def counts(rows):
    """The results counted: in all, and by country, job title and where the job was found."""
    def tally(key):
        out = {}
        for row in rows:
            name = row[key] or "unknown"
            group = out.setdefault(name, {"sent": 0})
            group["sent"] += 1
            group[row["status"]] = group.get(row["status"], 0) + 1
        return dict(sorted(out.items(), key=lambda x: -x[1]["sent"])[:25])

    total = {"sent": len(rows)}
    for row in rows:
        total[row["status"]] = total.get(row["status"], 0) + 1
    positive = sum(total.get(k, 0) for k in ("interview", "assessment", "offer"))
    return {"total": total, "positive": positive,
            "answered": sum(total.get(k, 0) for k in ("rejected", "interview", "assessment", "offer", "silent")),
            "by_country": tally("country"), "by_title": tally("title"), "by_source": tally("source")}


def ready_on(rows, needed):
    """The day `needed` more applications will have an answer or 14 days of silence, if no
    employer answers before: 'about 4 January'. None when too few are waiting."""
    waiting = sorted(r["sent"] for r in rows if r["status"] == "waiting")
    if needed <= 0 or len(waiting) < needed:
        return None
    try:
        day = _moment(waiting[needed - 1]) + QUIET_DAYS * 86400
    except (TypeError, ValueError, OverflowError):
        return None
    when = time.localtime(max(day, time.time()))  # the candidate's own calendar day
    return f"about {when.tm_mday} {time.strftime('%B', when)}"


def ready(rows, last=None):
    """None when there is enough to learn from, else why not, in plain words. With `last`, the
    previous analysis of this kind of work: a new one needs NEW_ANSWERED more answers since."""
    told = counts(rows)
    if told["total"]["sent"] < NEED_SENT:
        return (f"Send at least {NEED_SENT} applications first ({told['total']['sent']} so far): "
                "a review of fewer says nothing reliable.")
    if told["answered"] < NEED_ANSWERED:
        on = ready_on(rows, NEED_ANSWERED - told["answered"])
        return (f"Wait until at least {NEED_ANSWERED} employers have answered, or {QUIET_DAYS} days "
                f"have passed with no answer ({told['answered']} so far)" + (f": {on}." if on else "."))
    if last:
        since = told["answered"] - int(((last.get("counts") or {}).get("answered")) or 0)
        if since < NEW_ANSWERED:
            on = ready_on(rows, NEW_ANSWERED - since)
            return (f"Run it again once {NEW_ANSWERED} more employers have answered or stayed silent "
                    f"{QUIET_DAYS} days ({max(since, 0)} since the last analysis)"
                    + (f", {on}." if on else ". Send more applications meanwhile."))
    return None


def _id(change):
    return hashlib.sha256(json.dumps(change, sort_keys=True).encode("utf-8")).hexdigest()[:12]


def check(result, rows, countries):
    """Findings rest on real applications; every suggestion is one change Visaly can make."""
    known = {r["id"] for r in rows}
    if not str(result.get("verdict") or "").strip():
        raise ValueError("verdict is missing")
    if result.get("confidence") not in ("low", "medium", "high"):
        raise ValueError("confidence must be low, medium or high")
    score = result.get("score")
    if not isinstance(score, (int, float)) or isinstance(score, bool) or not 1 <= score <= 10:
        raise ValueError("score must be a number from 1 to 10")
    findings = []
    for item in result.get("findings") or []:
        evidence = [i for i in item.get("evidence") or [] if i in known]
        if not item.get("title") or not item.get("detail") or not evidence:
            continue  # a finding with no real application behind it is dropped
        findings.append({"title": str(item["title"])[:120], "detail": str(item["detail"])[:500],
                         "kind": item.get("kind") if item.get("kind") in ("working", "not_working", "unclear")
                         else "unclear", "evidence": evidence[:12]})
    if len(findings) < 2:
        raise ValueError("give 2 to 8 findings, each with evidence: IDs of applications in the payload")
    suggestions, problems = [], []
    for n, item in enumerate(result.get("suggestions") or []):
        change = item.get("change") or {}
        kind = change.get("type")
        if kind not in KINDS:
            problems.append(f"suggestions[{n}]: change.type must be one of {', '.join(KINDS)}")
            continue
        if kind == "country_first":
            value = str(change.get("code") or "").upper()
            if value not in countries:
                problems.append(f"suggestions[{n}]: {value} is not one of the target countries")
                continue
        else:
            value = " ".join(str(change.get("text") or change.get("title") or "").split())
            most = 40 if kind in ("writing_rule", "lead_with") else 6
            if not value or len(value.split()) > most:
                problems.append(f"suggestions[{n}]: give the {kind} in 1 to {most} words")
                continue
        clean = {"type": kind, "value": value}
        if not item.get("title") or not item.get("why"):
            problems.append(f"suggestions[{n}]: needs a title and a why")
            continue
        suggestions.append({"id": _id(clean), "title": str(item["title"])[:140], "why": str(item["why"])[:400],
                            "change": clean})
    if problems and len(suggestions) < 2:
        raise ValueError("; ".join(problems[:10]))
    if not 2 <= len(suggestions) <= 10:
        raise ValueError("give 2 to 8 suggestions")
    return {"verdict": str(result["verdict"])[:700], "confidence": result["confidence"],
            "score": round(float(score), 1), "score_why": str(result.get("score_why") or "")[:300],
            "findings": findings[:8], "suggestions": suggestions[:8]}


def payload(folder, rows, collar="white"):
    from . import review, strategy  # noqa: PLC0415

    plan = strategy.load(folder).get("strategy") or {}
    try:
        facts = [f.get("text") for f in strategy.payload(folder)["facts"]][:80]
    except ValueError:
        facts = []
    goals = strategy.goals(folder)
    return {
        "kind_of_work": {"white": "office and professional jobs", "blue": "hands-on jobs"}[collar],
        "counts": counts(rows),
        "applications": [{k: r[k] for k in ("id", "title", "company", "country", "source", "status",
                                             "days", "headline", "said") if r.get(k) not in (None, "")}
                         for r in rows[:80]],
        "goals": goals,
        "strategy": {k: plan.get(k) for k in ("summary", "emphasise", "avoid") if plan.get(k)}
        | {"roles": [r.get("title") for r in plan.get("roles") or []]},
        "writing_rules": review.rules(folder),
        "applied_before": [s["title"] for s in active_list(folder, collar)],
        "facts": facts,
    }


def load(folder):
    try:
        return json.loads((Path(folder) / "writer" / FILE).read_text("utf-8"))
    except (OSError, ValueError, TypeError):  # none yet (or no candidate folder)
        return {"reviews": [], "applied": {}}


def _save(folder, saved):
    out = Path(folder) / "writer" / FILE
    out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    out.write_text(json.dumps(saved, ensure_ascii=False, indent=1), "utf-8")
    out.chmod(0o600)


def reviews(folder, collar="white"):
    """The analyses of one kind of work, newest first (ones from before the split: white)."""
    return [r for r in reversed(load(folder).get("reviews") or [])
            if (r.get("collar") or "white") == collar]


def writing_score(folder):
    """The latest review of the CVs and letters (writer.review): scores out of 10, and when."""
    from . import review  # noqa: PLC0415

    last = (review.load(folder).get("reviews") or [None])[-1]
    if not last or not isinstance(last.get("score"), dict):
        return None
    return {"cv": last["score"].get("cv"), "letter": last["score"].get("letter"), "at": last.get("at")}


def analyse(folder, host=None, *, invoker=hosts.invoke, collar="white"):
    """One call to the best model of the writer, for one kind of work; the analysis is saved,
    nothing is applied."""
    from . import strategy  # noqa: PLC0415
    from .build import choose_host  # noqa: PLC0415

    collar = collar if collar in COLLARS else "white"
    rows = gather(folder, collar)
    why = ready(rows, (reviews(folder, collar) or [None])[0])
    if why:
        raise ValueError(why)
    if host not in hosts.HOSTS:
        host = choose_host(folder) if invoker is hosts.invoke else "claude"
    if host is None:
        raise ValueError("The review uses the best model of Claude or Codex: sign in to one of them first.")
    countries = set(strategy.goals(folder).get("target_countries") or []) or {r["country"] for r in rows}
    result, tier = hosts.ask("results_review", payload(folder, rows, collar),
                             lambda r: check(r, rows, countries),
                             host=host, ref=f"results-review-{collar}", invoker=invoker)
    entry = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "writer": host, "tier": tier, "collar": collar,
             "decided": False,  # awaits the candidate: implement its changes, or keep the strategy
             "counts": counts(rows), "writing_score": writing_score(folder), **result}
    saved = load(folder)
    saved["reviews"] = (saved.get("reviews") or [])[-(KEEP - 1):] + [entry]
    _save(folder, saved)
    return entry


def apply(folder, ids, collar="white", writer=None):
    """Apply suggestions with these IDs from the latest analysis of `collar`, for `writer`
    ('white', 'blue' or 'both'; that kind of work's own writer when not given); returns the
    changes now in force."""
    collar = collar if collar in COLLARS else "white"
    writer = writer if writer in WRITERS else collar
    saved = load(folder)
    latest = (reviews(folder, collar) or [{}])[0]
    chosen = [s for s in latest.get("suggestions") or [] if s["id"] in set(ids)]
    if not chosen:
        raise ValueError("Choose at least one suggestion of the latest analysis.")
    applied = saved.setdefault("applied", {})
    for item in chosen:
        applied[item["id"]] = {"title": item["title"], "why": item["why"], **item["change"],
                               "collar": writer, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    _mark_decided(saved, latest)
    _save(folder, saved)
    return active_list(folder)


def _mark_decided(saved, entry):
    for review in saved.get("reviews") or []:
        if review.get("at") == entry.get("at") and (review.get("collar") or "white") == (entry.get("collar") or "white"):
            review["decided"] = True


def pending(folder, collar="white"):
    """The latest analysis of `collar` while it awaits the candidate's decision, else None (an
    analysis from before decisions were asked for counts as decided)."""
    latest = (reviews(folder, collar) or [None])[0]
    return latest if latest and latest.get("decided") is False else None


def keep(folder, collar="white"):
    """The candidate keeps the current strategy: the latest analysis is decided, nothing applied."""
    latest = pending(folder, collar)
    if not latest:
        raise ValueError("There is no new analysis waiting for a decision.")
    saved = load(folder)
    _mark_decided(saved, latest)
    _save(folder, saved)


def undo(folder, change_id):
    saved = load(folder)
    if not (saved.get("applied") or {}).pop(change_id, None):
        raise ValueError("That change is not in force.")
    _save(folder, saved)
    return active_list(folder)


def active_list(folder, collar=None):
    """The changes in force; with `collar`, those for that kind of work's writer (a change
    applied before the split counts for both)."""
    return [{"id": k, **v} for k, v in (load(folder).get("applied") or {}).items()
            if collar is None or v.get("collar", "both") in (collar, "both")]


def active(folder, collar=None):
    """The changes in force, by kind: {'writing_rule': [...], 'stop_role': [...], ...}; with
    `collar`, only those for that kind of work's writer."""
    out = {kind: [] for kind in KINDS}
    for item in active_list(folder, collar):
        if item.get("type") in out and item.get("value") not in out[item["type"]]:
            out[item["type"]].append(item["value"])
    return out


JOBS = (("results_review", "Analysing your results and suggesting changes", "A few times a week"),
        ("write_letter", "White-collar CVs and cover letters", "Many a day"),
        ("write_letter", "Blue-collar CVs and cover letters", "Many a day"),
        ("answer_question", "Answering form questions", "Every form"))


def _model_name(host, setting):
    setting = setting or {}
    if host == "claude":
        return "Claude " + str(setting.get("model") or "default").capitalize()
    name = "Codex" + (f" {setting['model']}" if setting.get("model") else "")
    return name + (f", {setting['effort']} effort" if setting.get("effort") else "")


def models(folder, host=None):
    """Which model does which job for this candidate: the strongest for reviews and the
    strategy (a few calls a week), a lighter one for the CVs and letters written in bulk."""
    from .build import choose_host  # noqa: PLC0415

    config = hosts.routing()
    have = [h for h, ok in hosts.available().items() if ok]
    host = host if host in have else choose_host(folder)
    if host is None:
        return {"host": None, "hosts": have, "jobs": []}
    tiers = config.get("hosts", {}).get(host, {})
    return {"host": host, "hosts": have, "jobs": [
        {"kind": kind, "job": label, "often": often, "tier": config["tasks"][kind],
         "model": _model_name(host, tiers.get(config["tasks"][kind]))} for kind, label, often in JOBS]}


def _words(text):
    return set(re.findall(r"[a-z0-9]+", str(text).casefold())) - {"and", "of", "the", "a", "an", "for", "in"}


def matches(title, roles):
    """True when a job title is one of these roles: every word of the role is in the title."""
    words = _words(title)
    return any(_words(role) and _words(role) <= words for role in roles)


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--candidate")
    args.add_argument("--host", choices=hosts.HOSTS)
    args.add_argument("--collar", choices=COLLARS, default="white")
    parsed = args.parse_args()
    candidate = parsed.candidate or (data_root() / ".current").read_text("utf-8").strip()
    try:
        entry = analyse(candidate_root(candidate), parsed.host, collar=parsed.collar)
    except (ValueError, hosts.HostError, hosts.TaskFailed) as error:
        print(str(error), file=sys.stderr)
        sys.exit(2)
    print(json.dumps({"findings": len(entry["findings"]), "suggestions": len(entry["suggestions"])}))


if __name__ == "__main__":
    main()
