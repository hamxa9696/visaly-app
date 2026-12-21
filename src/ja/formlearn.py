"""What filling forms teaches Visaly, so the same work needs no AI the next time.

Four parts, each small and conservative:

- **Episodes.** Every form Visaly's browser fills is one run (`form_runs`), and every question
  of it one event (`field_events`): the question's words, a key (a hash of its normalised words
  and kind), where the answer came from, and what happened (filled, kept, left, refused,
  changed). Never the answer itself, a password, a code or a sensitive answer.
- **The operator.** A required box the form reader cannot read (a picker drawn from divs) is
  shown to the AI as a numbered, sanitised snapshot of the nodes around it. The AI answers
  with at most six steps in a fixed language (`click`, `type`, `select_option`, `toggle`,
  `wait_for`, `verify_value`), checked here strictly before the browser runs them. The AI never
  writes the answer: `type` takes the placeholder ANSWER, which the browser replaces.
- **Recipes.** A plan whose result the browser read back is kept by the control's kit (a hash
  of its structure, not its words) in `browser/recipes.json`; the next form with the same kit
  runs it without the AI. A recipe that fails twice in a row is quarantined.
- **The compiler** (`ja forms learn`) turns the record into `learned.json`: label aliases from
  the answer bank, option synonyms from the AI's choices the candidate kept, and per-site
  traits. `ja forms report` sums up the record.
"""

import hashlib
import json
import os
import re
import threading
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from . import desktop, forms, screening
from .db import transaction
from .portal import input_key

RECIPES = ("browser", "recipes.json")
LEARNED = "learned.json"
CHOICES = ("browser", "choices.json")
MAX_NODES = 40
MAX_STEPS = 6
SOURCES = ("bank", "rule", "standing", "model", "candidate", "learned", "none")
OUTCOMES = ("filled", "kept", "left", "refused", "changed")
RUN_KEEP = 4 * 3600  # seconds a form's run takes the steps reported for it

# Questions whose answer the AI never sees and never chooses: the right to work, sponsorship,
# legal and criminal record, salary, diversity questions and "are you a bot" questions.
SENSITIVE = re.compile(
    r"visa|sponsor|work permit|right to work|authori[sz]|eligib|citizen|nationalit|immigra|"
    r"legal|criminal|convict|offen[cs]e|background check|salary|compensation|\bpay\b|wage|"
    r"remuneration|gehalt|salaire", re.IGNORECASE)
# Boxes the operator never touches: passwords, codes, robot checks, files.
NEVER_OPERATE = re.compile(
    r"password|passcode|pass code|\bpin\b|\botp\b|one.time|verification code|security code|"
    r"captcha|robot|human|\bbot\b|sign.?in|log.?in|upload|attach|\bfile\b|resume|\bcv\b",
    re.IGNORECASE)
# Controls never pressed on the AI's word: those that send or move the form on, sign in or
# leave the form (forms.AVOID), and robot checks.
NEVER_PRESS = re.compile(
    r"submit|\bsend\b|\bnext\b|continue|weiter|suivant|volgende|siguiente|review|finish|"
    r"\bapply\b|bewerben|postuler|absenden|senden|envoyer|enviar|captcha|robot|human",
    re.IGNORECASE)
VERBS = {"click": "index", "type": "text", "select_option": "option", "toggle": "index",
         "wait_for": "index", "verify_value": "index"}
ACTING = {"click", "type", "select_option", "toggle"}
CHOICE_ROLES = {"option", "radio", "menuitem", "menuitemradio", "menuitemcheckbox", "checkbox",
                "switch", "tab"}
_lock = threading.Lock()


def now():
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def field_key(label, kind):
    """The key of a question in the record: its normalised words and its kind, hashed."""
    plain = f"{input_key(str(label or ''))}|{str(kind or '')[:20]}"
    return hashlib.sha256(plain.encode("utf-8")).hexdigest()[:16]


def sensitive(label):
    """A question whose answer the AI never sees or picks."""
    key = input_key(str(label or ""))
    return bool(SENSITIVE.search(key) or screening.sensitive_category(key)
                or screening.automation_check(str(label or "")))


def _plain(text, limit):
    return " ".join(str(text or "").split())[:limit]


def _write_json(path, value):
    """Whole or not at all: a browser or another thread may be reading the file."""
    desktop.write_private(path, json.dumps(value, ensure_ascii=False, indent=1, sort_keys=True))


def _read_json(path, default):
    try:
        value = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return default
    return value if isinstance(value, type(default)) else default


# ------------------------------------------------------------------ the control's snapshot

def _ascii(text, pattern, limit):
    return re.sub(pattern, "", str(text or "").lower())[:limit]


def _prefix(cls):
    """A class name without its generated tail ("pill-3xk9" -> "pill"): the kit's family."""
    first = str(cls or "").lower()
    first = re.sub(r"[0-9].*$", "", first)
    first = re.sub(r"[^a-z_-]", "", first)
    return re.sub(r"[-_]+$", "", first)[:20]


def clean_nodes(raw):
    """The browser's snapshot, kept to what the AI may read: tag, role, type, aria states, a
    short visible text and class names. No values, no scripts. Raises ValueError."""
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_NODES:
        raise ValueError(f"A snapshot is 1 to {MAX_NODES} nodes.")
    nodes = []
    for i, node in enumerate(raw):
        if not isinstance(node, dict):
            raise ValueError("Each node is an object.")
        tag = _ascii(node.get("tag"), r"[^a-z0-9-]", 30)
        if not tag or tag in ("script", "style", "iframe", "object", "embed"):
            raise ValueError(f"Node {i} is not a control the operator works on.")
        parent = node.get("parent")
        parent = parent if isinstance(parent, int) and -1 <= parent < i else -1
        aria = {}
        given = node.get("aria") if isinstance(node.get("aria"), dict) else {}
        for name, value in given.items():
            name = str(name)
            if re.fullmatch(r"aria-[a-z]{2,20}", name) and \
                    name not in ("aria-valuenow", "aria-valuetext"):
                aria[name] = _plain(value, 60)
        nodes.append({
            "i": i, "tag": tag, "role": _ascii(node.get("role"), r"[^a-z]", 20),
            "type": _ascii(node.get("type"), r"[^a-z]", 20), "aria": aria,
            "text": _plain(node.get("text"), 60),
            "cls": [_plain(c, 30) for c in (node.get("cls") or [])[:3] if str(c).strip()]
            if isinstance(node.get("cls"), list) else [],
            "parent": parent, "hidden": bool(node.get("hidden")),
            "target": bool(node.get("target")),
            "readonly": bool(node.get("readonly")),
        })
    if sum(1 for node in nodes if node["target"]) != 1:
        raise ValueError("A snapshot marks exactly one node as the box to fill.")
    return nodes


def _depth(nodes, i):
    depth = 0
    while nodes[i]["parent"] >= 0 and depth < MAX_NODES:
        i, depth = nodes[i]["parent"], depth + 1
    return depth


def _fnv(text, seed):
    value = seed
    for char in text:
        value = ((value ^ ord(char)) * 16777619) & 0xFFFFFFFF
    return value


def kit_of(nodes):
    """The control kit: a stable hash of the snapshot's structure (tags, roles, types, class
    families and nesting), never its words. fill.js works it out the same way (opKit)."""
    signature = ";".join(
        f"{node['tag']}:{node['role']}:{node['type']}:{_prefix((node['cls'] or [''])[0])}:"
        f"{_depth(nodes, i)}" for i, node in enumerate(nodes))
    return f"{_fnv(signature, 0x811C9DC5):08x}{_fnv(signature, 0x9747B28C):08x}"


def _within(nodes, i, root):
    while i >= 0:
        if i == root:
            return True
        i = nodes[i]["parent"]
    return False


def _pressable(node):
    said = " ".join([node["text"], node["aria"].get("aria-label", "")])
    if NEVER_PRESS.search(said) or node["tag"] == "a":
        return False
    if node["type"] in ("submit", "image", "reset", "password", "file"):
        return False
    # sign-in, cookies, uploads, leaving the form: never, unless it is one of a list's choices
    return not (forms.AVOID.search(said) and node["role"] not in CHOICE_ROLES)


def validate_plan(result, nodes, *, answer=None, private=False):
    """The AI's plan, checked: fixed verbs only, indices within the snapshot, no control that
    sends, moves on, signs in or leaves, and no text of its own (`type` takes ANSWER).
    Returns the steps, or None when the AI said it cannot. Raises ValueError."""
    if not isinstance(result, dict):
        raise ValueError('Reply with {"steps": [...]} or {"steps": null}.')
    steps = result.get("steps")
    if steps is None or steps == []:
        return None
    if not isinstance(steps, list) or len(steps) > MAX_STEPS:
        raise ValueError(f'"steps" is a list of at most {MAX_STEPS} steps.')
    texts = {node["text"] for node in nodes if node["text"]}
    checked = []
    for n, step in enumerate(steps):
        if not isinstance(step, dict):
            raise ValueError(f"Step {n} is not an object.")
        verb = step.get("do")
        if verb not in VERBS:
            raise ValueError(f"Step {n}: {verb!r} is not one of {sorted(VERBS)}.")
        index = step.get("index")
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(nodes):
            raise ValueError(f"Step {n}: index {index!r} is not a node of the snapshot.")
        node = nodes[index]
        out = {"do": verb, "index": index}
        if verb == "type":
            if step.get("text") != "ANSWER":
                raise ValueError(f'Step {n}: type takes the text "ANSWER" only, never words '
                                 "of its own.")
            if node["tag"] not in ("input", "textarea") and \
                    node["role"] not in ("textbox", "combobox", "searchbox"):
                raise ValueError(f"Step {n}: node {index} is not a box to type in.")
            if node["type"] in ("password", "file", "hidden") or node["readonly"]:
                raise ValueError(f"Step {n}: node {index} is never typed in (read-only, hidden, "
                                 "a password or a file).")
            out["text"] = "ANSWER"
        if verb == "select_option":
            option = step.get("option")
            if option != "ANSWER":
                if private:
                    raise ValueError(f'Step {n}: for this question choose with "ANSWER" only.')
                if option not in texts:
                    raise ValueError(f"Step {n}: {option!r} is not a visible text of the snapshot.")
                if not any(other["text"] == option and _within(nodes, other["i"], index)
                           for other in nodes):
                    raise ValueError(f"Step {n}: {option!r} is not inside node {index}.")
                if NEVER_PRESS.search(option):
                    raise ValueError(f"Step {n}: {option!r} is a control Visaly never presses.")
            out["option"] = option
        if verb in ("click", "toggle"):
            if not _pressable(node):
                raise ValueError(f"Step {n}: node {index} ({node['text'] or node['tag']!r}) is a "
                                 "control Visaly never presses (send, next, sign in, a link, a "
                                 "file or password).")
            if private and node["text"] and not node["target"] and (
                    node["role"] in CHOICE_ROLES or answer is None):
                raise ValueError(f"Step {n}: for this question pick with select_option and "
                                 '"ANSWER", never by clicking a choice.')
        checked.append(out)
    if not any(step["do"] in ACTING for step in checked):
        raise ValueError("A plan does something: click, type, select_option or toggle.")
    return checked


def generalise(steps, nodes, answer):
    """The plan as a recipe for any answer: a choice named by this answer becomes ANSWER. None
    when a step still depends on this answer (a click on the answer's own choice)."""
    want = input_key(str(answer or ""))
    out = []
    for step in steps:
        step = dict(step)
        if step["do"] == "select_option" and step["option"] != "ANSWER":
            if want and input_key(step["option"]) == want:
                step["option"] = "ANSWER"
            else:
                return None
        if step["do"] in ("click", "toggle") and want and nodes[step["index"]]["text"] and \
                input_key(nodes[step["index"]]["text"]) == want:
            return None
        out.append(step)
    return out


# ------------------------------------------------------------------ recipes

def recipes(folder):
    return _read_json(folder.joinpath(*RECIPES), {})


def usable_recipes(folder):
    """For the form's payload: kit -> {"steps"}, only recipes not quarantined."""
    return {kit: {"steps": entry["steps"]} for kit, entry in recipes(folder).items()
            if isinstance(entry, dict) and entry.get("steps") and not entry.get("quarantined")}


def recipe_result(folder, kit, ok, *, steps=None, host="", kind=""):
    """A recipe or an AI plan was run on a form. A plan that worked (`steps` given) is kept
    by its kit; a recipe that failed twice in a row is quarantined. Returns the entry."""
    if not re.fullmatch(r"[0-9a-f]{16}", str(kit or "")):
        return None
    with _lock:
        kept = recipes(folder)
        entry = kept.get(kit) if isinstance(kept.get(kit), dict) else None
        if steps is not None and ok:
            entry = {**(entry or {"ok": 0, "failed": 0}), "steps": steps, "streak": 0,
                     "quarantined": False, "provenance": "ai", "kind": _plain(kind, 20),
                     "host": _plain(host, 120)}
        if entry is None:
            return None
        if ok:
            entry["ok"] = entry.get("ok", 0) + 1
            entry["streak"] = 0
            entry["last_verified"] = now()[:10]
        else:
            entry["failed"] = entry.get("failed", 0) + 1
            entry["streak"] = entry.get("streak", 0) + 1
            if entry["streak"] >= 2:
                entry["quarantined"] = True
        kept[kit] = entry
        _write_json(folder.joinpath(*RECIPES), kept)
        return entry


# ------------------------------------------------------------------ episodes

def _run(connection, app_id, host):
    """The run of this form on this site: the latest started within RUN_KEEP, else a new one."""
    since = (datetime.now(UTC) - timedelta(seconds=RUN_KEEP)).replace(microsecond=0).isoformat()
    row = connection.execute(
        "SELECT id FROM form_runs WHERE app_id=? AND host=? AND started_at>=? ORDER BY id DESC "
        "LIMIT 1", (app_id, host, since)).fetchone()
    if row:
        return row[0]
    return connection.execute("INSERT INTO form_runs(app_id, host, started_at) VALUES (?,?,?)",
                              (app_id, host, now())).lastrowid


def source_of(bank, label, said):
    """Where an answer came from, in the record's words: the browser says `saved` (the
    answers prepared with the application), `asked` (answered while the form was open),
    `learned`, `model` (the operator's AI) or `candidate`; the bank tells the rest."""
    if said in ("learned", "model", "candidate", "none"):
        return said
    key = input_key(str(label or ""))
    entry = bank.get(key) or {}
    origin = str(entry.get("source") or "")
    if entry and origin == "candidate":
        return "candidate"
    if entry and origin.startswith("model"):
        return "model"
    if entry:
        return "bank"
    if screening.sensitive_category(key):
        return "standing"
    if any(re.search(pattern, key) for _category, pattern in screening.RULES):
        return "rule"  # Visaly's own rules (names, email, notice, salary...), not the AI
    return "model" if said == "asked" else "bank"


def record_fields(folder, app_id, url, fields):
    """One step's questions as events of this form's run. Never an answer value."""
    host = (urlsplit(str(url or "")).hostname or "").lower()
    if not host or not isinstance(fields, list):
        return 0
    bank = screening.load_bank(folder)
    counted = 0
    with transaction(folder) as connection:
        run_id = _run(connection, str(app_id), host)
        for field in fields[:120]:
            if not isinstance(field, dict) or field.get("type") == "password":
                continue
            label = _plain(field.get("label"), 300).strip(" *")
            kind = _ascii(field.get("type") or "text", r"[^a-z]", 20) or "text"
            if not input_key(label):
                continue
            said = str(field.get("source") or "saved")
            outcome = field.get("outcome") or ("left" if field.get("left") else "filled")
            if outcome not in OUTCOMES:
                continue
            if outcome == "changed":  # the candidate put their own answer in
                source = "candidate"
            elif outcome in ("left", "kept") and said not in ("learned", "model", "candidate"):
                source = "none"  # nothing of Visaly's went in
            else:
                source = source_of(bank, label, said)
            kit = str(field.get("kit") or "")
            reason = _ascii(field.get("reason"), r"[^a-z_]", 30) or None
            attempts = field.get("attempts") if isinstance(field.get("attempts"), int) else 1
            connection.execute(
                "INSERT INTO field_events(run_id, at, field_key, label, kind, kit, source, "
                "outcome, reason, attempts) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (run_id, now(), field_key(label, kind), label, kind,
                 kit if re.fullmatch(r"[0-9a-f]{16}", kit) else None, source, outcome, reason,
                 max(1, min(attempts, 20))))
            counted += 1
    return counted


def finish(folder, app_id, host, outcome):
    """The browser said how filling the form ended (filled, needs_cv, signin, blocked...)."""
    host = str(host or "").lower()
    outcome = _ascii(outcome, r"[^a-z_]", 30) or "unknown"
    with transaction(folder) as connection:
        run_id = _run(connection, str(app_id), host) if host else None
        if run_id is None:
            return None
        connection.execute("UPDATE form_runs SET finished_at=?, outcome=? WHERE id=?",
                           (now(), outcome, run_id))
        if outcome == "needs_cv":  # the CV did not go in: a per-site trait may come of it
            connection.execute(
                "INSERT INTO field_events(run_id, at, field_key, label, kind, source, outcome, "
                "reason) VALUES (?,?,?,?,?,?,?,?)",
                (run_id, now(), field_key("CV", "file"), "CV", "file", "none", "left",
                 "cv_not_attached"))
        return run_id


def sent(folder, app_id):
    """The employer confirmed the application: its runs end as sent."""
    with transaction(folder) as connection:
        connection.execute("UPDATE form_runs SET outcome='sent', "
                           "finished_at=COALESCE(finished_at, ?) WHERE app_id=?",
                           (now(), str(app_id)))


def note_choices(folder, app_id, host, picks):
    """The AI's picks of a list's choice for an answer ("Bachelor's" -> "Bachelor of Science"),
    for the compiler. Never for sensitive questions."""
    rows = [{"at": now(), "app": str(app_id), "host": _plain(host, 120),
             "key": input_key(label), "answer": _plain(answer, 200), "option": _plain(option, 200)}
            for label, answer, option in picks
            if input_key(label) and answer and option and not sensitive(label)]
    if not rows:
        return 0
    with _lock:
        kept = _read_json(folder.joinpath(*CHOICES), [])
        _write_json(folder.joinpath(*CHOICES), (kept + rows)[-2000:])
    return len(rows)


# ------------------------------------------------------------------ the compiler

def learned(folder):
    return _read_json(folder / LEARNED, {})


def _rule(scope, counts, provenance, since=None, **more):
    good, bad = counts
    return {"scope": scope, "ok": good, "failed": bad, "provenance": provenance,
            "last_verified": now()[:10], "quarantined": bad > 0,
            **({"since": since} if since else {}), **more}


YESNO = re.compile(r"^(yes|no|true|false|y|n|ja|nein|oui|non|si|sí|none|n/?a|-)$", re.IGNORECASE)


def _aliases(bank):
    """(a) Labels the candidate answered with the same value, from the bank alone: the
    candidate's own answers (source "candidate"), the value at least 4 characters and not a
    yes/no, at least two labels, and the labels share a word of 4 letters or more. A group with
    the same label also answered otherwise is quarantined."""
    by_value = defaultdict(set)
    for key, entry in bank.items():
        value = " ".join(str((entry or {}).get("value") or "").split())
        if (entry or {}).get("source") != "candidate" or len(value) < 4 or YESNO.match(value) or \
                sensitive(key) or len(value) > 200:
            continue
        by_value[value.casefold()].add(key)
    rules = []
    for _value, keys in by_value.items():
        if len(keys) < 2:
            continue
        words = [set(w for w in key.split() if len(w) >= 4) for key in keys]
        if not set.intersection(*words):
            continue
        rules.append(_rule("global", (len(keys), 0), "bank", labels=sorted(keys)))
    return rules


def _synonyms(connection, folder):
    """(b) The AI's picks of a choice for an answer (choose_option) that the candidate kept:
    a pick counts as a success when its application was sent and the candidate did not change
    that question, as a failure when they changed it. Promoted after 2 successes, none failed."""
    picks = _read_json(folder.joinpath(*CHOICES), [])
    sent_apps = {row[0] for row in connection.execute(
        "SELECT app_id FROM form_runs WHERE outcome='sent' UNION "
        "SELECT application_id FROM application_outcomes WHERE status='submitted'")}
    changed = {(row[0], row[1]) for row in connection.execute(
        "SELECT r.app_id, e.label FROM field_events e JOIN form_runs r ON r.id=e.run_id "
        "WHERE e.outcome='changed'")}
    counts = defaultdict(lambda: [0, 0])
    for pick in picks:
        if not isinstance(pick, dict) or not pick.get("answer") or not pick.get("option"):
            continue
        pair = (input_key(pick["answer"]), pick["option"])
        if any(app == pick["app"] and input_key(label) == pick["key"] for app, label in changed):
            counts[pair][1] += 1
        elif pick["app"] in sent_apps:
            counts[pair][0] += 1
    return [_rule("global", (good, bad), "ai", answer=answer, option=option)
            for (answer, option), (good, bad) in sorted(counts.items())
            if (good >= 2 and not bad) or bad]


def _traits(connection, before):
    """(c) Per site: `upload_wait` when at least two runs there ended with the CV not attached.
    Once in force (`since`), two more such runs mean the wait did not help: quarantined."""
    rows = connection.execute(
        "SELECT r.host, r.started_at FROM field_events e JOIN form_runs r ON r.id=e.run_id "
        "WHERE e.reason='cv_not_attached'").fetchall()
    by_host = defaultdict(list)
    for host, at in rows:
        by_host[host].append(at)
    earlier = {rule.get("host"): rule for rule in before.get("traits") or []
               if rule.get("trait") == "upload_wait"}
    rules = []
    for host, times in sorted(by_host.items()):
        if len(times) < 2:
            continue
        since = (earlier.get(host) or {}).get("since") or now()
        after = sum(1 for at in times if at > since)
        good = connection.execute(
            "SELECT COUNT(*) FROM form_runs WHERE host=? AND started_at>? AND "
            "outcome IN ('filled', 'sent')", (host, since)).fetchone()[0]
        rules.append(_rule("host", (len(times) + good, 1 if after >= 2 else 0), "record", since,
                           host=host, trait="upload_wait"))
    return rules


def learn(folder):
    """`ja forms learn`: write learned.json from the record and the answer bank."""
    before = learned(folder)
    bank = screening.load_bank(folder)
    with transaction(folder) as connection:
        synonyms = _synonyms(connection, folder)
        traits = _traits(connection, before)
    out = {"made": now(), "aliases": _aliases(bank), "synonyms": synonyms, "traits": traits,
           "mined": "aliases: the answer bank's own answers; synonyms: the AI's choices kept on "
                    "forms that were sent; traits: runs where the CV did not go in"}
    _write_json(folder / LEARNED, out)
    live = lambda rules: sum(1 for rule in rules if not rule["quarantined"])  # noqa: E731
    return {"file": str(folder / LEARNED), "aliases": live(out["aliases"]),
            "synonyms": live(synonyms), "traits": live(traits),
            "quarantined": sum(1 for rules in (out["aliases"], synonyms, traits) for rule in rules
                               if rule["quarantined"])}


def synonym_for(folder, answer, options):
    """A choice the compiler promoted for this answer, when the form offers it."""
    want = input_key(str(answer or ""))
    for rule in learned(folder).get("synonyms") or []:
        if not rule.get("quarantined") and rule.get("answer") == want and \
                rule.get("option") in options:
            return rule["option"]
    return None


def alias_answer(folder, label, bank=None):
    """The candidate's answer to a question in another wording the compiler joined to this one."""
    key = input_key(str(label or ""))
    bank = bank if bank is not None else screening.load_bank(folder)
    for rule in learned(folder).get("aliases") or []:
        if rule.get("quarantined") or key not in (rule.get("labels") or []):
            continue
        for other in rule["labels"]:
            value = (bank.get(other) or {}).get("value")
            if other != key and value:
                return value
    return None


def traits_for(folder, host):
    host = str(host or "").lower()
    return sorted({rule["trait"] for rule in learned(folder).get("traits") or []
                   if not rule.get("quarantined") and rule.get("host") == host})


# ------------------------------------------------------------------ the report

FORM_KINDS = ("answer_question", "answer_question_long", "choose_option", "guide_browser",
              "operate_control")


def report(folder, days=7):
    """`ja forms report`: the last `days` days of forms."""
    since = (datetime.now(UTC) - timedelta(days=days)).replace(microsecond=0)
    with transaction(folder) as connection:
        runs = connection.execute(
            "SELECT id, app_id, host, outcome FROM form_runs WHERE started_at>=?",
            (since.isoformat(),)).fetchall()
        ids = [row["id"] for row in runs] or [-1]
        marks = ",".join("?" * len(ids))
        among = f"run_id IN ({marks})"
        outcomes = Counter(dict(connection.execute(
            f"SELECT outcome, COUNT(*) FROM field_events WHERE {among} GROUP BY outcome",  # noqa: S608
            ids).fetchall()))
        reasons = connection.execute(
            f"SELECT COALESCE(reason, 'none'), COUNT(*) n FROM field_events WHERE {among} "  # noqa: S608
            "AND outcome='left' GROUP BY 1 ORDER BY n DESC, 1 LIMIT 8", ids).fetchall()
        # every call of the kinds a form makes in the same days (answers written ahead of a
        # form count too: they are the form's questions)
        kinds = ",".join("?" * len(FORM_KINDS))
        calls = connection.execute(
            f"SELECT COUNT(*) FROM agent_calls WHERE at>=? AND kind IN ({kinds})",  # noqa: S608
            (int(since.timestamp()), *FORM_KINDS)).fetchone()[0]
        left_by_run = dict(connection.execute(
            f"SELECT run_id, SUM(outcome='left') FROM field_events WHERE {among} "  # noqa: S608
            "GROUP BY run_id", ids).fetchall())
        first = dict(connection.execute(
            "SELECT host, MIN(id) FROM form_runs GROUP BY host").fetchall())
    done = outcomes["filled"] + outcomes["kept"]
    asked = done + outcomes["left"]
    repeat = [row for row in runs if row["id"] != first.get(row["host"])]  # a site seen before
    clean = sum(1 for row in repeat if not left_by_run.get(row["id"]))
    out = {
        "days": days, "forms": len(runs), "fields": asked,
        "fill_rate": round(done / asked, 3) if asked else None,
        "left_reasons": [{"reason": reason, "count": n} for reason, n in reasons],
        "ai_calls_per_form": round(calls / len(runs), 2) if runs else None,
        "repeat_sites": {"forms": len(repeat), "nothing_left": clean,
                         "success": round(clean / len(repeat), 3) if repeat else None},
        "recipes": {"kept": len(usable_recipes(folder)),
                    "quarantined": sum(1 for entry in recipes(folder).values()
                                       if entry.get("quarantined"))},
    }
    out["summary"] = summary_lines(out)
    return out


def summary_lines(out):
    rate = ("no fields yet" if out["fill_rate"] is None
            else f"{out['fill_rate']:.0%} of fields filled")
    lines = [f"Forms in the last {out['days']} days: {out['forms']} ({rate})."]
    if out["left_reasons"]:
        lines.append("Fields left most often because: " + ", ".join(
            f"{r['reason']} ({r['count']})" for r in out["left_reasons"][:5]) + ".")
    if out["ai_calls_per_form"] is not None:
        lines.append(f"AI calls per form: {out['ai_calls_per_form']}.")
    repeat = out["repeat_sites"]
    if repeat["forms"]:
        lines.append(f"Sites seen before: {repeat['nothing_left']} of {repeat['forms']} forms "
                     "with nothing left for you.")
    lines.append(f"Recipes for unknown controls: {out['recipes']['kept']} in use, "
                 f"{out['recipes']['quarantined']} quarantined.")
    return lines
