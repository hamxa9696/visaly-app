"""Handing an application form to the candidate already filled in, in an ordinary browser.

Some employers' forms check for robots when Submit is pressed and turn away any window that a
program is driving. Visaly never tries to pass such a check, and never hides what a window is.
So for these forms it does not drive a browser at all. The form opens in a plain browser that
carries one small helper, an extension Visaly writes. When the employer's page has loaded,
the helper asks Visaly on this Mac whether that page is a form Visaly just opened; if it is,
it has fill.js write the answers in and attach the CV, and reports what was filled. No
program is connected to the window. The candidate reads the form and presses Submit, and any
check the employer runs then meets a person. The helper never presses Submit. Nothing is
switched on to make a browser look like something else.

Visaly's browser is the one browser the candidate uses with Visaly: every form, posting and
sign-in opens there. It has one lasting profile (`browser/visaly-browser`), so a sign-in the
candidate makes there is kept for the next form on that site. Automatic sending does not use
it: that runs unseen, in a browser of its own, and never where a robot check waits.

The helper is a loader that only relays, plus agent.js and fill.js, which do the work and
which the browser reads from disk every time a page loads. That matters: a browser keeps its
copy of a helper's loader while it runs, and a helper cannot safely reload itself (it stays
dead until the browser restarts), so anything that may change must not live in the loader.
Should the loader itself change (a Visaly update), a running window is asked to be closed
once; it starts again with the new loader and the same profile, sign-ins kept.
"""

import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from .. import desktop, forms, formtypes, hosts, naming, run, screening, tracking
from ..applylinks import eures_how, resolve
from . import state

SCRIPT = Path(__file__).parent / "fill.js"
AGENT = Path(__file__).parent / "agent.js"
MAX_FILE = 900_000  # bytes; a larger CV is attached by hand
APP_ID = re.compile(r"APP-[0-9a-f]{6,40}")
PORT = 8765  # the dashboard's own port; app.py sets it
WAIT = 150  # seconds for the page to load and the helper to fill it
FOLDERS = {"window": "helper"}  # the helper's one home: Visaly's browser
QUIET = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}

LOADER = """// Written by Visaly (handoff.py). A relay and nothing more, so that it never needs
// changing: a browser keeps its copy of this file. When a page has loaded it puts fill.js
// and agent.js into it (read from disk each time); they do the work and reach Visaly on this
// Mac only through here. Nothing in the helper presses Submit. The Visaly panel beside the
// page (panel.html and panel.js, also read from disk) reaches Visaly the same way.
const BASE = "http://127.0.0.1:__PORT__/api/filler", TOKEN = "__TOKEN__", HOME = "__HOME__", BUILD = "__BUILD__";
const mark = (path) => path + (path.includes("?") ? "&" : "?") + "home=" + HOME + "&build=" + BUILD;
const call = (path, more) => fetch(BASE + mark(path), Object.assign({}, more, {
  headers: Object.assign({"X-Visaly": TOKEN}, more && more.headers)}));
// which tab belongs to which application, so a form the posting leads to is filled too
const claims = async (change) => {
  const kept = (await chrome.storage.session.get("claims")).claims || {};
  if (change) { change(kept); await chrome.storage.session.set({claims: kept}); }
  return kept;
};
const place = (tabId, url) => {
  if (!/^https?:/.test(url || "")) return;
  chrome.scripting.executeScript({target: {tabId}, files: ["fill.js", "agent.js"]}).catch(() => {});
};
chrome.tabs.onUpdated.addListener((tabId, change, tab) => {
  if (change.status === "complete") place(tabId, tab.url);
});
chrome.tabs.onCreated.addListener(async (tab) => {  // a form the posting opens in a new tab
  const from = tab.openerTabId !== undefined && (await claims())[tab.openerTabId];
  if (from) await claims((kept) => { kept[tab.id] = from; });
});
chrome.tabs.onRemoved.addListener(async (tabId) => {
  if ((await claims())[tabId]) await claims((kept) => { delete kept[tabId]; });
});
chrome.runtime.onMessage.addListener((message, sender, respond) => {
  const tab = sender.tab && sender.tab.id;
  if (message.op === "call" && typeof message.path === "string" && message.path[0] === "/") {
    const more = message.body === undefined ? {} : {method: "POST", body: JSON.stringify(message.body),
                                                    headers: {"Content-Type": "application/json"}};
    call(message.path, more)
      .then(async (reply) => respond({status: reply.status, json: await reply.json().catch(() => null)}))
      .catch(() => respond(null));  // Visaly is not running
    return true;
  }
  if (message.op === "panel" && sender.tab) {  // the candidate pressed Show Visaly
    chrome.sidePanel.open({windowId: sender.tab.windowId})
      .then(() => respond(true)).catch(() => respond(false));
    return true;
  }
  if (message.op === "claim" && tab !== undefined) {
    claims(message.app ? (kept) => { kept[tab] = message.app; } : null)
      .then((kept) => respond(kept[tab] || null));
    return true;
  }
  return false;
});
// the toolbar's Visaly button opens the panel too
chrome.sidePanel.setPanelBehavior({openPanelOnActionClick: true}).catch(() => {});
const hello = () => call("/hello", {method: "POST"}).catch(() => {});
chrome.runtime.onInstalled.addListener(hello);
chrome.runtime.onStartup.addListener(hello);
chrome.tabs.query({}, (tabs) => tabs.forEach((tab) => tab.status === "complete" && place(tab.id, tab.url)));
"""

# What an employer's page says once an application has arrived. Narrower than the walker's
# list: "thank you for your interest" also stands in many adverts.
RECEIPTS = [
    r"thank(?:s| you) for (?:applying|your application)|"
    r"application (?:has been |was )?(?:successfully )?(?:submitted|sent)|"
    # Workable's own words: "Your application for the ... job was submitted successfully"
    r"application\b[^.!?\n]{0,80}\b(?:was|has been) (?:successfully )?(?:submitted|sent|received)|"
    r"we(?:['’]ve| have)? received your application|application (?:has been )?received",
    forms.MORE_RECEIPTS.pattern,
]
REMEMBER = 86_400  # seconds a filled form is watched for the employer's confirmation

_slots, _lock = {}, threading.Lock()  # app -> the form being opened, until the helper reports
# app -> {at, data}: a form that asked the candidate to sign in. The helper waits on the page and
# fills it once they have, even after the page has loaded again (Workday signs in, then moves on).
_signin = {}
SIGNIN_WAIT = 1800  # seconds a sign-in is waited for
_stale = {}  # home -> when a helper of an earlier build last asked for forms
# app -> {at, data, hosts}: a form filled and handed over. Its later pages (a CV upload
# that loads afresh, in the same tab or a new one) are filled from the same answers.
_followed = {}


def _follow(app_id, data, hosts):
    _followed[app_id] = {"at": time.time(), "data": data, "hosts": list(hosts)}


def script():
    """fill.js with the form walker's own field reader put in."""
    def squeeze(text):  # comment lines out first: one of them names the placeholder
        return "\n".join(line for line in text.splitlines()
                         if line.strip() and not line.lstrip().startswith("//"))

    return squeeze(SCRIPT.read_text("utf-8")).replace("__INSPECT__", forms.INSPECT)


def payload(app_id):
    """What fill.js needs: the answers by field label, the form's address and the files."""
    if not APP_ID.fullmatch(app_id):
        raise ValueError("Unknown application.")
    folder = state.folder()
    with state.db() as connection:
        package = tracking.ready_package(connection, folder, app_id)
        sent = connection.execute("SELECT 1 FROM application_outcomes WHERE application_id = ? "
                                  "LIMIT 1", (app_id,)).fetchone()
    if sent:  # a second filled form would invite a second application
        raise ValueError("This application is already on record as sent, so its form is not "
                         "filled in again.")
    try:
        saved = json.loads((folder / "applications" / app_id / "answers.json").read_text("utf-8"))
    except (OSError, ValueError):
        saved = {}
    url = forms.safe_url(resolve(saved.get("form_url") or package.get("apply_url"),
                                 package.get("company")) or "")
    how = eures_how(url)
    if how is not None:  # still the EURES page: it has no form, so say how to apply instead
        raise ValueError(eures_message(how))
    documents = []
    for kind in ("cv", "letter"):
        path = folder / "applications" / app_id / f"{kind}.pdf"
        if path.is_file() and path.stat().st_size <= MAX_FILE:
            documents.append({"kind": kind, "name": naming.display_name(path),
                              "type": "application/pdf",
                              "b64": base64.b64encode(path.read_bytes()).decode("ascii")})
    return {
        "app": app_id, "company": package.get("company") or "", "url": url,
        "site": forms.site_of(urlsplit(url).hostname),
        # the posting's own button that opens its form, by every name Visaly knows for it
        "start": list(dict.fromkeys([*forms.recipe_for(folder, url)[2]["start"],
                                     *formtypes.starts(url)])),
        "platform": formtypes.of(url)["id"],
        # every platform's own opening buttons by host: a posting found on a job board
        # (s1jobs) leads to the employer's system (SmartRecruiters: "I'm interested")
        "starts_by_site": formtypes.starts_by_site(),
        # whether the AI can answer this form's questions, said on the form when it cannot
        "writer": hosts.ready(),
        "answers": own_first(folder, saved.get("answers") or {}),
        "ai": ai_written(folder, saved),  # answers the AI wrote: marked for the candidate to check
        # answers an earlier, looser rule wrote: taken out of the page if they are still there
        "withdrawn": withdrawn(saved.get("answers") or {}),
        "files": documents,
        **cv_entries(folder / "applications" / app_id / "doc-model.json"),
        # one block each where the form repeats a section (Add another course, job,
        # qualification): only what the confirmed profile says
        "entries": profile_entries(folder, app_id),
        **learned_parts(url),
    }


YEAR_SPAN = re.compile(r"\b((?:19|20)\d{2})\s*(?:[–-]\s*((?:19|20)\d{2}|present))?", re.IGNORECASE)


def _month(value):
    """'2020-06' -> {'y': '2020', 'm': '06'}; '2018' -> {'y': '2018'}; else None."""
    found = re.match(r"\s*((?:19|20)\d{2})(?:-(\d{1,2}))?", str(value or ""))
    if not found:
        return None
    return {"y": found.group(1), **({"m": f"{int(found.group(2)):02d}"} if found.group(2) else {})}


def profile_entries(folder, app_id):
    """The candidate's jobs, education and courses from the profile this application was
    written from, for a form that repeats a section per entry. Jobs newest first, each with
    what the role was (its description: never the achievements list); a date only when the
    profile has it. `gaps`: stretches between education and work, or between jobs, that the
    profile does not cover, for the candidate to fill in themselves."""
    try:
        with state.db() as connection:
            row = connection.execute(
                "SELECT p.profile_json FROM applications a JOIN profile_revisions p "
                "ON p.digest = a.profile_digest WHERE a.id = ?", (app_id,)).fetchone()
        profile = json.loads(row["profile_json"]) if row else {}
    except Exception:  # noqa: BLE001 - no profile: nothing repeated
        profile = {}
    evidence = profile.get("evidence") or {}
    items = list(evidence.values()) if isinstance(evidence, dict) else list(evidence)
    jobs, education, courses = [], [], []
    for item in items:
        kind = item.get("type")
        shown = str(item.get("display") or item.get("title") or "").strip()
        if kind == "role" and item.get("title"):
            jobs.append({"title": item["title"], "company": item.get("company") or "",
                         "city": item.get("city") or "", "from": _month(item.get("start")),
                         "to": _month(item.get("end")), "current": not item.get("end"),
                         "duties": str(item.get("description") or "").strip()})
        elif kind == "education" and shown:
            title = str(item.get("title") or shown)
            head, _, school = title.partition(", ")
            honours = re.match(r"^(.+?\))\s+(.+)$", head)  # "BBA (Hons.) Marketing"
            qualification, subject = (honours.group(1), honours.group(2)) if honours else (head, "")
            years = YEAR_SPAN.search(shown)
            result = re.search(r"\(([^()]*(?:gpa|grade|class|distinction|merit)[^()]*)\)", shown, re.I)
            education.append({"qualification": qualification.strip(), "subject": subject.strip(),
                              "school": school.strip(), "result": result.group(1) if result else "",
                              "from": _month(years.group(1)) if years and years.group(2) else None,
                              "to": _month(years.group(2) or years.group(1)) if years else None})
        elif kind == "certification" and shown:
            name = str(item.get("title") or shown).strip()
            provider = re.search(r"\(([^()]+)\)", shown)
            year = re.search(r",\s*((?:19|20)\d{2})\s*$", shown)
            courses.append({"name": re.sub(r"\s*\([^()]*\)\s*$", "", name),
                            "provider": provider.group(1) if provider else "",
                            "date": _month(year.group(1)) if year else None,
                            "result": "Completed"})
    key = lambda d: (d or {}).get("y", "0") + (d or {}).get("m", "00")  # noqa: E731
    jobs.sort(key=lambda j: key(j["from"]), reverse=True)
    education.sort(key=lambda e: key(e["to"]), reverse=True)
    return {"jobs": jobs, "education": education, "courses": courses,
            "gaps": _gaps(jobs, education)}


def _gaps(jobs, education):
    """Stretches of more than three months the profile does not cover, from the end of
    education to today: '2018 to 06/2020'."""
    def months(d, end=False):
        if not d:
            return None
        return int(d["y"]) * 12 + (int(d["m"]) - 1 if d.get("m") else (11 if end else 0))
    spans = [(months(j["from"]), months(j["to"], True) if j["to"] else 10**6) for j in jobs if j["from"]]
    spans += [(months(e["from"]) or months(e["to"]), months(e["to"], True)) for e in education
              if e["to"] and e.get("from")]
    spans = sorted((a, b) for a, b in spans if a is not None and b is not None)
    out, reach = [], None
    for start, end in spans:
        if reach is not None and start - reach > 3:
            out.append(f"{reach // 12 if (reach % 12) == 11 else f'{reach % 12 + 2:02d}/{reach // 12}'}"
                       f" to {start % 12 + 1:02d}/{start // 12}")
        reach = end if reach is None else max(reach, end)
    return out


def learned_parts(url):
    """What earlier forms taught (formlearn.py): the recipes for controls the reader cannot
    read, by kit, and this site's traits (`upload_wait`: the CV goes in a little later)."""
    from .. import formlearn  # noqa: PLC0415

    folder = state.folder()
    try:
        traits = formlearn.traits_for(folder, urlsplit(str(url or "")).hostname)
        return {"recipes": formlearn.usable_recipes(folder), "upload_wait": "upload_wait" in traits}
    except (OSError, ValueError):
        return {"recipes": {}, "upload_wait": False}


def source_of(label, report, record=None):
    """Who wrote an answer: the resolver's word for it, or, for one written for this form
    before, what was kept with it then."""
    source = (report.get("sources") or {}).get(label) or "rules"
    if source == "earlier":
        source = ((record or {}).get("sources") or {}).get(label) or "rules"
    return source


def ai_written(folder, saved):
    """The prepared answers the AI wrote, by label: marked on the form for the candidate to
    check. Never one the candidate's own saved answer has replaced."""
    answers, sources = saved.get("answers") or {}, saved.get("sources") or {}
    own = own_first(folder, answers)
    return sorted(label for label, value in own.items()
                  if sources.get(label) == "model" and str(answers.get(label)) == value)


def withdrawn(answers):
    """Answers Visaly once wrote that were wrong (the salary looked for, given as the current
    salary): the helper clears them from a page that still shows them."""
    return {label: str(value) for label, value in answers.items()
            if str(value).strip() and screening.misplaced(label, value, answers)}


def own_first(folder, answers):
    """The answers written for this form when it was prepared, with the candidate's own saved
    answers in their place where there is one: they may have answered since, in fewer words
    (a plain "Yes" for a list, not a sentence written for another country)."""
    bank = screening.load_bank(folder)
    out = {}
    for label, value in answers.items():
        if screening.misplaced(label, value, answers):
            continue
        own = bank.get(screening.input_key(label)) or {}
        if own.get("source") == "candidate" and own.get("value") and \
                not screening.misplaced(label, own["value"], answers):
            value = own["value"]
        if str(value).strip():
            out[label] = str(value)
    return out


EDUCATION = re.compile(r"^(?P<degree>.+?)\s+[–-]\s+(?P<school>[^,]+),.*?(?P<start>\d{4})\s*[–-]\s*(?P<end>\d{4})")
PROGRAMME = re.compile(r"^(?P<school>.+?)\s+[–-]\s+(?P<field>.+?),\s*(?P<end>\d{4})\s*$")


def cv_entries(path):
    """The work history and education exactly as the CV shows them, for forms that read the CV
    themselves and put things in the wrong place (Workday's My Experience)."""
    try:
        blocks = json.loads(path.read_text("utf-8"))["cv"]["blocks"]
    except (OSError, ValueError, KeyError):
        return {"history": [], "education": []}
    history, education, role = [], [], None
    for block in blocks:
        if block.get("type") == "role":
            title = block.get("title") or ""
            rest = block["text"][len(title):].lstrip(", ") if block["text"].startswith(title) else ""
            company, _, city = rest.rpartition(", ")
            dates = [part.strip() for part in re.split(r"[–-]", block.get("dates") or "", maxsplit=1)]
            role = {"title": title, "company": company or rest, "city": city if company else "",
                    "from": dates[0] if dates else "", "to": dates[1] if len(dates) > 1 else "",
                    "current": len(dates) > 1 and dates[1].lower() == "present", "description": ""}
            history.append(role)
        elif block.get("type") == "bullet" and role is not None and (block.get("fit") or {}).get(
                "role") is not None:
            role["description"] = (role["description"] + "\n" + block["text"]).strip()
        elif block.get("type") == "heading":
            role = None
        if block.get("section") == "education" and block.get("type") == "paragraph":
            text = re.sub(r"\s*\([^()]*\)\s*$", "", block["text"]).strip()
            found = EDUCATION.match(text)
            if found:
                degree, _, field = found["degree"].partition(" ")
                if field.startswith("("):  # "BBA (Hons.) Marketing"
                    honours, _, field = field.partition(") ")
                    degree = f"{degree} {honours})"
                education.append({"school": found["school"].strip(), "degree": degree.strip(),
                                  "field": field.strip(), "from": found["start"], "to": found["end"]})
                continue
            found = PROGRAMME.match(text)
            if found:
                education.append({"school": found["school"].strip(), "degree": "Certificate",
                                  "field": found["field"].strip(), "from": "", "to": found["end"]})
    return {"history": history, "education": education}


def playwright_cache():
    """Where `playwright install chromium` puts its browsers on this computer."""
    if sys.platform == "darwin":
        return Path.home() / "Library/Caches/ms-playwright"
    chosen = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if chosen and chosen != "0":
        return Path(chosen)
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "ms-playwright"
    return Path.home() / ".cache/ms-playwright"


BROWSER_PATTERNS = {
    "darwin": ("chromium-*/chrome-mac*/Google Chrome for Testing.app/Contents/MacOS/"
               "Google Chrome for Testing",
               "chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium"),
    "win32": ("chromium-*/chrome-win*/chrome.exe",),
}


def browser_binary():
    """The plain browser for Visaly's own window: the one installed with Playwright. (Google
    Chrome itself no longer loads a helper from a folder, so it is not used here.)"""
    patterns = BROWSER_PATTERNS.get(sys.platform, ("chromium-*/chrome-linux*/chrome",))
    for pattern in patterns:
        found = sorted(playwright_cache().glob(pattern))
        if found:
            return found[-1]
    if sys.platform == "win32":  # installed into Visaly's own folder, where the installer puts it
        raise ValueError("The browser part that opens filled forms is missing. In the Visaly "
                         "folder run: powershell -ExecutionPolicy Bypass -File .\\install.ps1")
    raise ValueError("The browser part that opens filled forms is missing. In a terminal run: "
                     "playwright install chromium")


def token():
    """The helper's pass for Visaly's own addresses. Kept, so an open browser still works
    after Visaly restarts."""
    path = state.folder() / "browser" / "filler.token"
    try:
        return path.read_text("utf-8").strip()
    except OSError:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        _write(path, secrets.token_urlsafe(24))
        return path.read_text("utf-8").strip()


def known(given):
    """Whether a request carries the helper's pass."""
    return secrets.compare_digest(str(given or ""), token())


def _write(path, text):
    """Whole or not at all, and only when it changed: a browser may be reading the file."""
    try:
        if path.read_text("utf-8") == text:
            return
    except OSError:
        pass
    desktop.write_private(path, text)


def _plan(home):
    """The helper's loader and manifest, and the build mark of the two."""
    hosts = ["http://127.0.0.1/*", "http://localhost/*", "https://*/*"]
    permissions = ["scripting", "sidePanel", "storage", "tabs"]
    manifest = {
        "manifest_version": 3, "name": "Visaly form filler",
        "description": "Fills in the application form Visaly opened, from Visaly on this Mac. "
                       "It never presses Submit.",
        "permissions": permissions, "host_permissions": hosts,
        "background": {"service_worker": "loader.js"},
        "action": {"default_title": "Visaly"},
        "side_panel": {"default_path": "panel.html"},
    }
    loader = (LOADER.replace("__PORT__", str(PORT)).replace("__TOKEN__", token())
              .replace("__HOME__", home))
    build = hashlib.sha256((loader + json.dumps(manifest, sort_keys=True)).encode("utf-8")
                           ).hexdigest()[:12]
    manifest["version"] = f"1.{int(build[:4], 16)}.{int(build[4:8], 16)}"
    return loader.replace("__BUILD__", build), manifest, build


def build_of(home):
    return _plan(home)[2]


def helper(home):
    """Write the helper for one home. Returns its folder and the build mark of its loader.
    agent.js and fill.js are read by the browser each time, so they are current at once."""
    loader, manifest, build = _plan(home)
    # A folder of its own for each build: a browser can keep running a cached copy of an
    # earlier loader from the same folder, even after a restart (seen 2026-12-13). From a
    # new folder it is a new helper to the browser, so the one started is always today's.
    folder = state.folder() / "browser" / f"{FOLDERS[home]}-{build}"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    _write(folder / "manifest.json", json.dumps(manifest, indent=1))
    _write(folder / "loader.js", loader)
    _write(folder / "agent.js", AGENT.read_text("utf-8"))
    _write(folder / "fill.js", "globalThis.visalyFill = " + script() + ";\n")
    for name in ("panel.html", "panel.js"):  # the Visaly panel: read from disk each time too
        _write(folder / name, (Path(__file__).parent / name).read_text("utf-8"))
    return folder, build


def profile():
    """The one lasting profile of Visaly's browser: sign-ins made there are kept."""
    return state.folder() / "browser" / "visaly-browser"


def _started_with():
    """The helper's build mark that the running browser was started with."""
    return state.folder() / "browser" / "visaly-browser.build"


def hello(home, given, build=None):
    """From the helper when its browser starts."""
    return bool(known(given) and home in FOLDERS)


def pending(home, given, build=None):
    """For the helper: the postings Visaly has just opened (addresses only). A helper with
    another loader than today's is given none."""
    if not known(given) or home not in FOLDERS:
        return None
    current = build == build_of(home)
    with _lock:
        live = [{"app": app, "url": slot["data"]["url"], "at": slot["at"]} for app, slot in _slots.items()
                if slot["result"] is None and time.time() - slot["at"] < WAIT]
        live += [{"app": app, "url": kept["data"]["url"]} for app, kept in _signin.items()
                 if app not in _slots and time.time() - kept["at"] < SIGNIN_WAIT]
        if not current:  # an earlier helper is still running: open_filled says so at once
            _stale[home] = time.time()
        # forms filled and handed over, by the sites they are on: a later page there that
        # loads afresh (in the same tab or a new one) is filled too
        later = [{"app": app, "hosts": kept["hosts"]} for app, kept in _followed.items()
                 if time.time() - kept["at"] < REMEMBER and app not in _slots]
    return {"forms": live if current else [], "later": later if current else [], "receipts": RECEIPTS}


_asking = threading.Lock()  # one question to the AI at a time from the helper

# The form's questions to the AI run as jobs: the helper sends them, gets the answer when it
# is ready within a few seconds, or "still working" and asks again with the same questions.
# No request waits minutes (and is given up on while the AI still works), and asking again
# never starts the same work twice.
_jobs = {}  # key -> {"done": Event, "result": ..., "at": started, "seconds": typical}
JOB_INLINE = 6  # seconds a request waits for its job before it says "still working"
JOB_KEEP = 900  # seconds a finished job's answer is kept for the helper to collect


def _job(key, work, typical=60):
    """The answer of `work()` for this key: at once when it is done within JOB_INLINE seconds,
    else {"pending": True, "seconds": about how long is left}. The same key asks for the same
    job, which runs once; its answer is handed out once and then forgotten."""
    now = time.time()
    with _lock:
        for old in [k for k, j in _jobs.items() if now - j["at"] > JOB_KEEP]:
            _jobs.pop(old, None)
        job = _jobs.get(key)
        if job is None:
            job = _jobs[key] = {"done": threading.Event(), "result": None, "at": now, "seconds": typical}

            def run():
                try:
                    job["result"] = work()
                except Exception:  # noqa: BLE001 - the helper is told nothing came, never hangs
                    job["result"] = None
                finally:
                    job["done"].set()

            threading.Thread(target=run, daemon=True, name="visaly-form-ai").start()
    if job["done"].wait(JOB_INLINE):
        with _lock:
            _jobs.pop(key, None)
        return job["result"]
    # whether the AI has started on the form at all, and what else is using it: the form
    # says so at once when the AI has not started (or is far slower than usual)
    calls = hosts.ai_calls()
    return {"pending": True, "seconds": max(5, round(job["seconds"] - (time.time() - job["at"]))),
            "expected": round(job["seconds"]),
            "started": any(c["kind"] == hosts.FORM for c in calls),
            "doing": [c["label"] for c in calls if c["kind"] != hosts.FORM][:2]}


def _key(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode("utf-8")).hexdigest()
TYPES = {"text", "textarea", "email", "tel", "url", "number", "date", "select", "combobox",
         "radio", "checkbox"}


# tasks that call the candidate's writer: only these keep a form's questions from it. A job
# search, or the handover that is filling this very form, never calls it; counting them left
# every unanswered field to the candidate while a long search ran.


def _ai_host():
    """(host, busy): the candidate's cloud writer for the open form. The candidate is waiting
    at the form, so its questions go first: a background call already running is not waited
    for (the form's call runs beside it), and background calls not yet started wait for the
    form's. A writer that reached its usage limit gives way to the other one. `busy` stays
    for the helper's older pages; it is no longer set."""
    from . import extract  # noqa: PLC0415 - extract loads the reading tools

    host = extract.cloud_host()
    if host and hosts.limited(host):
        host = hosts.fallback(host) or host
    if host:
        hosts.form_waiting()
    return host, None


def _ai_log(kind, ref, host_name, tier, est_in, est_out, outcome):
    with screening.transaction(state.folder()) as connection:
        hosts.record(connection, kind, ref, host_name, tier, est_in, est_out, outcome)


def _resolver(app_id):
    """Answers for one application's form: the answer bank, the candidate's standing
    answers and rules, and the AI (the candidate's cloud writer) only when nothing else knows
    and no other Visaly task is using it."""
    host, busy = _ai_host()
    answer = screening.resolver_for(state.folder(), app_id, host=host)
    answer.busy = busy
    return answer


def more(app_id, fields, given, best=False):
    """For the helper: answers to questions on the live form that the saved answers did not
    cover. Only for a form Visaly is filling or has just handed over. `best`: the candidate
    pressed "Fill the rest with the AI", so the AI gives its most reasonable answer to each. New answers are kept
    with the application's answers (and good ones in the answer bank), so the next form
    with the same question is filled at once."""
    if not known(given) or not APP_ID.fullmatch(str(app_id)) or not isinstance(fields, list):
        return None
    # also a form that waited for the candidate's sign-in, email or robot check: its boxes
    # are asked for only once they have finished that step
    if not _live(app_id, given):
        return None
    asked = []
    # every question of the page: a long council form has 50 and more, and the ones cut off
    # (at 40, the equal-opportunities questions at its end) were never answered
    for field in fields[:150]:
        if not isinstance(field, dict) or field.get("type") not in TYPES:
            continue
        label = " ".join(str(field.get("label") or "").split())[:300]
        if not label or PRIVATE.search(label):
            continue
        extra = {name: " ".join(str(field[name]).split())[:300]
                 for name in ("hint", "section", "error") if field.get(name)}
        if field.get("tried"):  # an answer the form refused: whole, so it can be corrected
            extra["tried"] = str(field["tried"])[:8000]
        if str(field.get("max_chars") or "").isdigit():
            extra["max_chars"] = int(field["max_chars"])
        # what the page coded the box as (its autocomplete token, its name or id): letters,
        # digits and separators only
        for name in ("auto", "code"):
            if field.get(name):
                extra[name] = re.sub(r"[^\w\- ]", " ", str(field[name]))[:80].strip()
        if field.get("named"):
            extra["named"] = True
        asked.append({"label": label, "type": field["type"], "required": bool(field.get("required")),
                      # every choice: a list of countries has ~250, and the candidate's may be
                      # far down it (cut at 60, "Pakistan" was never offered)
                      "options": [str(o)[:200] for o in (field.get("options") or [])][:400], **extra})
    if not asked:
        return {"answers": {}, "unanswered": []}

    aliased = _aliased(asked)  # the same question in other words, joined by `ja forms learn`

    def work():
        with _asking, hosts.purpose("answering questions on your open form", hosts.FORM):
            answer = _resolver(app_id)
            rest = [q for q in asked if q["label"] not in aliased]
            asked_now = (answer(rest, best=True) if best else answer(rest)) if rest else {}
            values = {**aliased, **(asked_now or {})}
            report = getattr(answer, "report", None) or {}
            if not getattr(answer, "busy", None):
                hosts.form_waiting(False)
        record = keep_answers(state.folder(), app_id, asked, values, report)
        return {"answers": {label: str(value) for label, value in values.items()},
                "unanswered": [p["label"] for p in report.get("parked", [])],
                # where each answer came from: "model" marks the ones the AI wrote
                "sources": {label: source_of(label, report, record) for label in values},
                # why a question is left to the candidate, where Visaly can say more
                "why": {p["label"]: p["why"] for p in report.get("parked", []) if p.get("why")},
                "busy": getattr(answer, "busy", None) or False,
                **({"ai_failed": True, "writer": {**hosts.ready(), "do": ai_steps(hosts.ready().get("say") or "")}}
                   if report.get("ai_failed") else {})}

    kind = "answer_question_long" if any(q["type"] == "textarea" for q in asked) else "answer_question"
    return _job(_key("answer" + ("-best" if best else ""), app_id, asked), work, hosts.typical_seconds(kind))


def priority(app_id, given, done=False):
    """The candidate pressed "Fill with AI" on their open form: other AI work waits (a call
    already running finishes), and the form is told whether the AI can work now and, if not,
    what to do about it."""
    if not _live(app_id, given):
        return None
    if done:  # the form is filled: other work goes on
        hosts.lift_hold()
        return {"held": 0}
    status = hosts.ready()
    if status.get("ready"):
        hosts.hold_for_form()
    running = [c for c in hosts.ai_calls() if c["kind"] != hosts.FORM]
    return {**status, "held": round(hosts.held()), "running": [c["label"] for c in running][:3],
            "do": [] if status.get("ready") else ai_steps(status.get("say") or "")}


def ai_steps(said):
    """What the candidate can do when the AI cannot work, in their words."""
    said = said.lower()
    if "signed out" in said:
        return ["Open Visaly, Settings, Writer, and sign in to your AI writer again.",
                "Then press Fill with AI here."]
    if "limit" in said:
        return ["Your AI writer has used up its allowance for now; it is free again later.",
                "Fill the boxes yourself now, or press Fill with AI again later."]
    if "set up" in said:
        return ["Open Visaly, Settings, Writer, and set up Claude or Codex.",
                "Then press Fill with AI here."]
    return ["Close other Visaly work that uses the AI (Today: stop writing), or restart Visaly.",
            "Then press Fill with AI here."]


SUGGEST_MAX = 20  # questions a form asks suggestions for at once


def suggest(app_id, body, given):
    """For questions left to the candidate: the AI's best answer from what Visaly knows about
    them, for them to check and use. Never put in the form by itself. Codes, passwords and
    sensitive questions (health, ethnicity, beliefs) get no suggestion."""
    if not _live(app_id, given) or not isinstance(body, dict):
        return None
    asked = []
    for field in (body.get("fields") or [])[:SUGGEST_MAX]:
        if not isinstance(field, dict):
            continue
        label = _plain(field.get("label"), 300)
        if not label or PRIVATE.search(label) or screening.sensitive_category(screening.input_key(label)):
            continue
        asked.append({"label": label, "type": str(field.get("type") or "text")[:20],
                      "options": [_plain(o, 200) for o in (field.get("options") or [])][:60],
                      "why_left": _plain(field.get("why"), 200)})
    if not asked:
        return {"suggestions": {}}
    host, _busy = _ai_host()
    if not host:
        return {"suggestions": {}, "writer": hosts.ready()}
    by = {q["label"]: q for q in asked}

    def validate(result):
        kept = {}
        for item in (result.get("suggestions") or []):
            label, value = item.get("label"), item.get("value")
            if label not in by or not isinstance(value, str) or not value.strip() or value.strip() == "UNKNOWN":
                continue
            options = by[label]["options"]
            if options and value not in options:
                raise ValueError(f"{value!r} is not one of the options of {label!r}: copy one exactly")
            kept[label] = {"value": value.strip()[:2000], "why": _plain(item.get("why"), 200)}
        return kept

    def work():
        with _asking, hosts.purpose("suggesting answers on your open form", hosts.FORM):
            try:
                facts = screening.facts_for(state.folder(), app_id)
                payload = {"job": {"title": facts.job.get("title"), "company": facts.job.get("company")},
                           "candidate": screening.candidate_brief(facts, letter=False), "questions": asked}
            except Exception:  # noqa: BLE001 - nothing known to suggest from: no suggestions, no alarm
                return {"suggestions": {}}
            try:
                found, _tier = hosts.ask("suggest_answer", payload, validate, host=host, ref=app_id,
                                         log=_ai_log)
            except (hosts.TaskFailed, hosts.HostError, hosts.HostLimit):
                found = None
            hosts.form_waiting(False)
        return {"suggestions": found or {}, **({} if found is not None else {"writer": hosts.ready(),
                                                                              "failed": True})}

    return _job(_key("suggest", app_id, asked), work, hosts.typical_seconds("suggest_answer"))


def _aliased(asked):
    """Answers from the candidate's own answer to the same question in other words (a label
    alias in learned.json), for typed boxes or where the form offers that answer as a choice.
    Never a sensitive question, never where the bank already has this wording."""
    from .. import formlearn  # noqa: PLC0415

    folder = state.folder()
    try:
        bank = screening.load_bank(folder)
        out = {}
        for q in asked:
            if formlearn.sensitive(q["label"]) or screening.input_key(q["label"]) in bank:
                continue
            value = formlearn.alias_answer(folder, q["label"], bank)
            if value and (q["type"] in ("text", "textarea", "email", "tel", "url")
                          or value in q.get("options", [])):
                out[q["label"]] = value
        return out
    except (OSError, ValueError):
        return {}


def _live(app_id, given):
    if not known(given) or not APP_ID.fullmatch(str(app_id)):
        return False
    with _lock:
        return app_id in _slots or app_id in _handed() or app_id in _signin


def _host_of(app_id):
    """The site of the form Visaly opened for this application."""
    with _lock:
        held = _slots.get(app_id) or _signin.get(app_id)
        if held:
            return (urlsplit(held["data"].get("url") or "").hostname or "").lower()
        return ((_handed().get(app_id) or {}).get("hosts") or [""])[0]


def _plain(text, limit):
    return " ".join(str(text or "").split())[:limit]


def guide(app_id, body, given):
    """From the helper: none of the known buttons opens the form on this page. The AI picks
    the visible control that opens it, from their texts only; controls that send, sign in,
    apply through another service or handle cookies are never offered (forms.AVOID), and the
    helper never presses one that sends a form whatever the AI says. Once the pick has opened
    the form it is kept for the site (forms.remember_start), so the AI is asked once."""
    if not _live(app_id, given) or not isinstance(body, dict):
        return None
    controls = [_plain(text, 120) for text in (body.get("controls") or [])[:80]]
    controls = [text for text in dict.fromkeys(controls) if text and not forms.AVOID.search(text)][:50]
    if not controls:
        return {"label": None}
    host, busy = _ai_host()
    if not host:
        return {"label": None, "busy": busy or "none"}
    from .. import guide as model  # noqa: PLC0415

    page = {"title": _plain(body.get("title"), 120), "site": _plain(body.get("site"), 120)}

    def work():
        with _asking, hosts.purpose("finding the button that opens your form", hosts.FORM):
            pick = (model.advisor(host, log=_ai_log)("start", controls, page) or {})
            hosts.form_waiting(False)
        label = pick.get("label")
        return {"label": label if label in controls and pick.get("kind") == "start" else None}

    return _job(_key("guide", app_id, controls, page), work, hosts.typical_seconds("guide_browser"))


def choose(app_id, fields, given):
    """From the helper: answers that are none of a list's choices as written ("Bachelor's"
    against "Bachelor of Science (BSc)"), or a type-and-pick box whose suggestions did not
    start with the answer. The AI picks the choice that says the same, or none: never one
    that says more than the answer. The picks are kept with the application's answers."""
    if not _live(app_id, given) or not isinstance(fields, list):
        return None
    asked = []
    for field in fields[:30]:
        if not isinstance(field, dict):
            continue
        label, want = _plain(field.get("label"), 300), _plain(field.get("answer"), 300)
        options = [o for o in dict.fromkeys(_plain(o, 200) for o in (field.get("options") or [])[:80]) if o]
        if label and want and options and not PRIVATE.search(label):
            asked.append({"label": label, "answer": want, "options": options,
                          "kind": _plain(field.get("kind"), 20)})
    if not asked:
        return {"choices": {}}
    from .. import formlearn  # noqa: PLC0415

    # choices the compiler learnt from earlier forms (`ja forms learn`): no AI for those
    folder = state.folder()
    known_picks = {field["label"]: pick for field in asked
                   if (pick := formlearn.synonym_for(folder, field["answer"], field["options"]))}
    asked = [field for field in asked if field["label"] not in known_picks]
    if not asked:
        keep_answers(folder, app_id, [{"label": label} for label in known_picks], known_picks, {})
        return {"choices": known_picks}
    host, busy = _ai_host()
    if not host:
        return {"choices": known_picks, "busy": busy or "none"}
    by_label = {field["label"]: field for field in asked}

    def validate(result):
        choices = result.get("choices")
        if not isinstance(choices, dict):
            raise ValueError('"choices" must be an object of question label to one option or null')
        kept = {}
        for label, option in choices.items():
            if label not in by_label:
                raise ValueError(f"{label!r} is not one of the questions")
            if option is None:
                continue
            if option not in by_label[label]["options"]:
                raise ValueError(f"{option!r} is not one of the options of {label!r}: copy one exactly")
            kept[label] = option
        return kept

    def work():
        with _asking, hosts.purpose("matching your answers to the form's choices", hosts.FORM):
            try:
                picked, _tier = hosts.ask("choose_option", {"fields": asked}, validate, host=host,
                                          ref=app_id, log=_ai_log)
            except (hosts.TaskFailed, hosts.HostError, hosts.HostLimit):
                picked = {}
            hosts.form_waiting(False)
        if picked:
            try:  # for the compiler: which choice the AI took for which answer
                formlearn.note_choices(state.folder(), app_id, _host_of(app_id),
                                       [(label, by_label[label]["answer"], option)
                                        for label, option in picked.items()])
            except OSError:
                pass
        picked = {**known_picks, **picked}
        if picked:
            keep_answers(state.folder(), app_id, [{"label": label} for label in picked], picked, {})
        return {"choices": picked}

    return _job(_key("choose", app_id, asked), work, hosts.typical_seconds("choose_option"))


_plans = {}  # (app, kit) -> the checked plan the AI gave, kept as a recipe once it worked


def operate(app_id, body, given):
    """From the helper: a required box the form reader cannot read (a picker drawn from divs),
    with a numbered snapshot of the nodes around it. The AI answers with a plan of at most six
    steps in a fixed language, checked strictly (formlearn.validate_plan); the helper runs it,
    reads the box back and stops at the first step that does not hold. The AI never sees the
    answer to a sensitive question, and never writes an answer: `type` takes ANSWER."""
    from .. import formlearn  # noqa: PLC0415

    if not _live(app_id, given) or not isinstance(body, dict):
        return None
    label, kind = _plain(body.get("label"), 300), str(body.get("kind") or "text")
    if not label or PRIVATE.search(label) or formlearn.NEVER_OPERATE.search(label) or \
            kind not in ("text", "choice"):
        return {"steps": None}
    try:
        nodes = formlearn.clean_nodes(body.get("nodes"))
    except ValueError:
        return {"steps": None}
    kit = str(body.get("kit") or "")
    target = next(node for node in nodes if node["target"])
    if kit != formlearn.kit_of(nodes) or target["type"] in ("password", "file"):
        return {"steps": None}
    private = formlearn.sensitive(label)
    answer = _plain(body.get("answer"), 300)
    host, busy = _ai_host()
    if not host:
        return {"steps": None, "busy": busy or "none"}
    asked = {"question": label, "kind": kind, "answer": None if private else answer or None,
             "answer_withheld": private, "nodes": nodes}

    def validate(result):
        return formlearn.validate_plan(result, nodes, answer=None if private else answer,
                                       private=private)

    def work():
        with _asking, hosts.purpose("working out a box Visaly cannot read", hosts.FORM):
            try:
                steps, _tier = hosts.ask("operate_control", asked, validate, host=host, ref=app_id,
                                         log=_ai_log)
            except (hosts.TaskFailed, hosts.HostError, hosts.HostLimit):
                steps = None
            hosts.form_waiting(False)
        if steps:
            recipe = formlearn.generalise(steps, nodes, answer)
            with _lock:
                _plans[(app_id, kit)] = {"steps": recipe, "kind": kind} if recipe else None
        return {"steps": steps}

    return _job(_key("operate", app_id, label, kind, kit, answer), work,
                hosts.typical_seconds("operate_control"))


def operated(app_id, body, given):
    """From the helper: how a recipe or the AI's plan went on the page (read back or not). A
    plan that worked becomes a recipe for its kit; a recipe that failed twice is quarantined."""
    from .. import formlearn  # noqa: PLC0415

    if not _live(app_id, given) or not isinstance(body, dict):
        return None
    kit, ok, used = str(body.get("kit") or ""), body.get("ok") is True, body.get("used")
    with _lock:
        plan = _plans.pop((app_id, kit), None) if used == "ai" else None
    host = _plain(body.get("host"), 120)
    if used == "ai" and plan and ok:  # a plan that failed is simply not kept
        entry = formlearn.recipe_result(state.folder(), kit, True, steps=plan["steps"], host=host,
                                        kind=plan["kind"])
    elif used == "recipe":
        entry = formlearn.recipe_result(state.folder(), kit, ok)
    else:
        entry = None
    return {"kept": bool(entry and ok), "quarantined": bool(entry and entry.get("quarantined"))}


def keep_answers(folder, app_id, asked, values, report, **extra):
    """Answers found for an application's form questions, kept with the application, so the
    form fills from them when it opens (and is never asked the same again)."""
    path = folder / "applications" / app_id / "answers.json"
    try:
        record = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        record = {}
    record["answers"] = {**(record.get("answers") or {}), **values}
    # who wrote each answer ("model": the AI), so the form can mark the AI's for checking
    given = {label: source for label, source in (report.get("sources") or {}).items()
             if label in values and source != "earlier"}
    record["sources"] = {**(record.get("sources") or {}), **given}
    record["fields"] = sorted({*(record.get("fields") or []), *(f["label"] for f in asked)})
    record["unknown"] = sorted({*(record.get("unknown") or []), *(report.get("unknown") or [])}
                               - set(record["answers"]))
    record["brief"] = report.get("brief") or record.get("brief")
    record["at"] = state.now()
    record.update(extra)
    if path.parent.is_dir():
        _write(path, json.dumps(record, ensure_ascii=False, indent=1))
    return record


def panel(given):
    """For the Visaly panel beside the form: the forms waiting for the candidate, the one
    being filled and the latest sent. Only to the helper, with its pass."""
    if not known(given):
        return None
    from . import desk  # noqa: PLC0415 - desk reads the campaign

    view = desk.view()
    keep = ("app_id", "company", "title", "country", "code", "headline", "todo", "actions")
    forms = []
    for row in view["now"]:
        if row.get("app_id") and row.get("step") == "send":
            forms.append({**{k: row.get(k) for k in keep}, "state": "filling",
                          "progress": row.get("progress")})
    busy = {form["app_id"] for form in forms}
    for row in view["needs_you"]:
        if row["app_id"] in busy:
            continue
        tab = row.get("tab") or {}
        forms.append({**{k: row.get(k) for k in keep},
                      "state": tab.get("state") or "waiting", "filled": tab.get("filled") or 0,
                      "missing": tab.get("missing") or [], "reasons": tab.get("reasons") or {},
                      "note": tab.get("note") or "",
                      "own": "own" in (row.get("actions") or []),
                      "attach": "files" in (row.get("actions") or [])})
    sent = [{k: row.get(k) for k in ("app_id", "company", "title", "at", "status", "code")}
            for row in view["sent"][:4]]
    from .decline import reasons  # noqa: PLC0415

    return {"forms": forms, "sent": sent, "reasons": reasons()}


def answers(app_id, given):
    """For the helper: the answers and files for a form it found."""
    if not known(given):
        return None
    with _lock:
        slot = _slots.get(app_id)
        if not slot or slot["result"] is not None or time.time() - slot["at"] >= WAIT:
            kept = _signin.get(app_id)
            if kept and time.time() - kept["at"] < SIGNIN_WAIT:
                return kept["data"]
            later = _followed.get(app_id)  # a later page of a form already filled
            return later["data"] if later and time.time() - later["at"] < REMEMBER else None
        slot["asked"] = True
        return slot["data"]


def done(app_id, result, given):
    """From the helper: what it filled in."""
    if not known(given):
        return False
    with _lock:
        slot = _slots.get(app_id)
        if not slot or slot["result"] is not None:
            kept = _signin.get(app_id)
            if not kept or time.time() - kept["at"] >= SIGNIN_WAIT or not isinstance(result, dict):
                return False
            if result.get("ok"):  # filled once the candidate signed in: handed over as usual
                hosts = sorted({h for h in (urlsplit(kept["data"]["url"]).hostname, result.get("host")) if h})
                _handed(lambda handed: handed.update({app_id: {"at": time.time(), "hosts": hosts}}))
                _follow(app_id, kept["data"], [result.get("host") or urlsplit(kept["data"]["url"]).hostname])
                _signin.pop(app_id, None)
        else:
            slot["result"] = result if isinstance(result, dict) else {"ok": False}
    _episode_end(app_id, result)
    return True


TRACE_KEEP = 2000  # lines of the helper's progress kept (browser/fill-trace.log)


def trace(body, given):
    """From the helper: how far it got on a page (a stage name and a count, never an answer),
    so a form that stops part-way shows where. Kept in browser/fill-trace.log."""
    if not known(given) or not isinstance(body, dict):
        return False
    line = " ".join([state.now()[11:19], _plain(body.get("host"), 60), _plain(body.get("app"), 30),
                     _plain(body.get("stage"), 40), _plain(body.get("more"), 1500)])
    path = state.folder() / "browser" / "fill-trace.log"
    with _lock:
        try:
            old = path.read_text("utf-8").splitlines()[-TRACE_KEEP:] if path.is_file() else []
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("\n".join(old + [line]) + "\n", "utf-8")
        except OSError:
            return False
    return True


def seen(app_id, url, fields, given):
    """From the helper: the questions one step of a form asked, for Visaly's record of forms
    (knowledge.py). Only for a form Visaly opened."""
    if not known(given) or not isinstance(fields, list):
        return False
    app_id = str(app_id)
    with _lock:
        ours = app_id in _slots or app_id in _signin or app_id in _handed()
    if not ours:
        return False
    from .. import formlearn, knowledge  # noqa: PLC0415

    try:  # the step-by-step record: each question's source and outcome, never its answer
        formlearn.record_fields(state.folder(), app_id, url, fields)
    except Exception:  # noqa: BLE001 - the record never stops a form being filled
        pass
    # a later change by the candidate, or a box the operator worked: the record only
    fields = [f for f in fields if isinstance(f, dict) and f.get("outcome") != "changed"]
    try:
        knowledge.record(state.folder(), app_id, url, fields)
    except Exception:  # noqa: BLE001 - the record never stops a form being filled
        return False
    return True


def _episode_end(app_id, result):
    """How filling the form ended, for the step-by-step record (formlearn.finish)."""
    from .. import formlearn  # noqa: PLC0415

    if not isinstance(result, dict):
        return
    if result.get("blocked"):
        outcome = "blocked"
    elif result.get("signin"):  # a sign-in, robot check, consent or email step first
        outcome = result.get("gate") or "signin"
    elif result.get("ok"):
        outcome = "needs_cv" if result.get("needs_cv") else "filled"
    else:
        outcome = "unfilled"
    try:
        formlearn.finish(state.folder(), app_id, result.get("host"), outcome)
    except Exception:  # noqa: BLE001 - the record never stops a form being filled
        pass


def _handed(change=None):
    """The forms handed to the candidate filled in, and where: app -> {at, hosts}."""
    path = state.folder() / "browser" / "handed.json"
    try:
        kept = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        kept = {}
    kept = {app: entry for app, entry in kept.items() if time.time() - entry["at"] < REMEMBER}
    if change:
        change(kept)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        _write(path, json.dumps(kept))
    return kept


def _record(app_id, said):
    """Mark the application as sent by the candidate."""
    from . import campaign  # noqa: PLC0415 - campaign imports this module's siblings

    with state.db() as connection:
        tracking.record_outcome(connection, state.folder(), app_id, "submitted", None,
                                f"You submitted it in the filled form. The site said: {said}")
        run.event(connection, "submitted", app_id,
                  "You pressed Submit in the filled form; the employer's page confirmed it.")
    campaign.note_sent(app_id)


# Labels whose answers are never kept: codes, passwords and the like.
PRIVATE = re.compile(r"code|password|passcode|otp|verif|captcha|token|ssn|social security|"
                     r"passport|iban|card number", re.IGNORECASE)


def keep_typed(typed, kinds=None):
    """Save what the candidate typed into fields Visaly left empty, for every later form.
    Never codes, passwords or the protected questions (gender, health and the like), never
    long text. Returns how many answers were kept."""
    kept = 0
    for label, value in list((typed or {}).items())[:40] if isinstance(typed, dict) else []:
        label, value = " ".join(str(label).split()), " ".join(str(value).split())
        key = screening.input_key(label)
        if (not key or not value or len(value) > 600 or PRIVATE.search(label)
                or screening.sensitive_category(key) or screening.another_person(label)):
            continue
        try:
            how = (kinds or {}).get(label) if isinstance(kinds, dict) else None
            how = how if isinstance(how, dict) else {}
            screening.remember(state.folder(), label, value, how.get("kind"), how.get("options"))
            kept += 1
        except ValueError:
            continue
    return kept


_typed = {}  # app -> what the candidate typed in its form, kept only once it is confirmed
_kinds = {}  # app -> {question: {kind, options}} for those answers


def typed(app_id, values, given, kinds=None):
    """From the helper: the candidate's answers in fields Visaly left empty, as they type, and
    only for a form Visaly handed over. Kept at once for every later form (the latest words
    win), so an answer the candidate gave is never asked again, also when Visaly restarts or
    this application is never sent."""
    if not known(given) or not isinstance(values, dict):
        return False
    with _lock:
        if str(app_id) not in _slots and str(app_id) not in _handed():
            return False
        _typed[str(app_id)] = {str(k)[:300]: str(v)[:600] for k, v in list(values.items())[:40]}
        if isinstance(kinds, dict):
            _kinds[str(app_id)] = {str(k)[:300]: v for k, v in list(kinds.items())[:40]
                                   if isinstance(v, dict)}
        given_now = dict(_typed[str(app_id)])
    _keep_typed(given_now)
    return True


def _keep_typed(values):
    """The candidate's own answers, kept where every later form looks for them: what they
    earn now and their equal-opportunity answers with their standing answers, the rest in
    the answer bank."""
    from . import formanswers  # noqa: PLC0415

    known_keys = {field["key"] for field in formanswers.FIELDS}
    for label, value in values.items():
        value = " ".join(str(value).split())
        key = screening.input_key(label)
        if not key or not value or PRIVATE.search(label) or screening.another_person(label):
            continue  # a referee's details are never kept as the candidate's own
        category = screening.sensitive_category(key)
        try:
            if category:
                if f"sensitive_answers.{category}" in known_keys:
                    formanswers.save({f"sensitive_answers.{category}": value})
            elif screening.rule_category(key) == "current_salary":
                formanswers.save({"current_salary": value})
            else:
                screening.remember(state.folder(), label, value)
        except (OSError, ValueError):
            continue


def sent(app_id, receipt, url, given, typed=None):
    """From the helper: the employer's page confirmed an application the candidate submitted
    in a form Visaly filled. Checked again here before anything is marked as sent; then the
    answers the candidate typed themselves are kept for later forms."""
    if not known(given):
        return False
    said = " ".join(str(receipt or "").split())[:300]
    host = urlsplit(str(url or "")).hostname or ""
    with _lock:
        entry = _handed().get(str(app_id))
        if not entry or not any(re.search(pattern, said, re.I) for pattern in RECEIPTS) or not any(
                host == known_host or forms.site_of(host) == forms.site_of(known_host)
                for known_host in entry["hosts"]):
            return False
        try:
            _record(str(app_id), said)
        except ValueError:
            return False  # already recorded, or no longer an application that can be sent
        _handed(lambda kept: kept.pop(str(app_id), None))
        held = _typed.pop(str(app_id), {})
        kinds = _kinds.pop(str(app_id), {})
    keep_typed({**held, **(typed if isinstance(typed, dict) else {})}, kinds)
    from .. import formlearn  # noqa: PLC0415

    try:
        formlearn.sent(state.folder(), str(app_id))
    except Exception:  # noqa: BLE001 - the record never stops an application being marked sent
        pass
    return True


def _processes():
    """(pid, command line) of every running process."""
    if sys.platform == "win32":
        script = ("Get-CimInstance Win32_Process -Filter \"Name LIKE '%chrom%'\" | "
                  "ForEach-Object { \"$($_.ProcessId) $($_.CommandLine)\" }")
        shell = desktop.powershell()
        if not shell:
            return []
        try:
            listing = subprocess.run(
                [shell, "-NoProfile", "-NonInteractive", "-Command", script],  # noqa: S603
                check=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=30, **desktop.quiet_flags()).stdout
        except (OSError, subprocess.SubprocessError):
            return []
    else:
        listing = subprocess.run(["/bin/ps", "-axo", "pid=,command="], check=False,  # noqa: S603
                                 capture_output=True, text=True).stdout
    out = []
    for line in listing.splitlines():
        pid, _, command = line.strip().partition(" ")
        if pid.isdigit():
            out.append((int(pid), command))
    return out


def _main_pid(binary, profile):
    """The process of the browser that owns the windows of this profile."""
    binary, profile = str(binary), str(profile)
    for pid, command in _processes():
        if sys.platform == "win32":  # Windows quotes paths with spaces and ignores case
            command = command.replace('"', "").lower()
            binary, profile = binary.lower(), profile.lower()
        if not command.startswith(binary) or " --type=" in command:
            continue
        if f"--user-data-dir={profile} " in command + " ":
            return pid
    return None


def _front(binary, profile):
    """Bring that browser in front of the candidate. A window nobody can see draws its page
    slowly or not at all."""
    pid = _main_pid(binary, profile)
    if not pid:
        return
    if sys.platform == "win32":
        shell = desktop.powershell()
        if not shell:
            return
        subprocess.run(  # noqa: S603
            [shell, "-NoProfile", "-NonInteractive", "-Command",
             f"(New-Object -ComObject WScript.Shell).AppActivate({int(pid)}) | Out-Null"],
            check=False, timeout=15, **QUIET, **desktop.quiet_flags())
    elif sys.platform == "darwin":
        subprocess.run(  # noqa: S603
            ["/usr/bin/osascript", "-l", "JavaScript", "-e",
             "ObjC.import('AppKit'); $.NSRunningApplication"
             f".runningApplicationWithProcessIdentifier({pid}).activateWithOptions(3)"],
            check=False, timeout=15, **QUIET)


def browser_args(own, folder, url):
    # A window that is covered, or on another desktop, keeps drawing its pages and running
    # them at full pace. Without these a hidden window draws so slowly that the form is not
    # there to fill, and its timers wait up to a minute each, so filling one step takes half
    # an hour.
    return [f"--user-data-dir={own}", f"--load-extension={folder}",
            "--disable-backgrounding-occluded-windows", "--disable-background-timer-throttling",
            "--disable-renderer-backgrounding",
            "--no-first-run", "--no-default-browser-check", url]


def launch(home, url, folder):
    """Open the posting in Visaly's browser."""
    binary, own = browser_binary(), profile()
    own.mkdir(mode=0o700, parents=True, exist_ok=True)
    if sys.platform == "darwin":
        # opened the way a person opens an app, so a new window comes to the front; when this
        # browser is already open it only gains a tab
        subprocess.run(["/usr/bin/open", "-na", str(binary.parents[2]), "--args",  # noqa: S603
                        *browser_args(own, folder, url)], check=False, **QUIET)
    else:
        # started on its own, so it stays open when Visaly stops; when this browser is already
        # open with the same profile, it passes the page to that window and exits
        detached = ({"creationflags": 0x00000008 | 0x00000200}  # DETACHED, NEW_PROCESS_GROUP
                    if sys.platform == "win32" else {"start_new_session": True})
        subprocess.Popen([str(binary), *browser_args(own, folder, url)],  # noqa: S603
                         close_fds=True, **QUIET, **detached)
    time.sleep(2)
    _front(binary, own)


def close_hint():
    """How the candidate closes Visaly's browser on this computer."""
    if sys.platform == "darwin":
        return "click it, then press ⌘Q"
    return "close all its windows"


def tidy():
    """Remove browser folders Visaly no longer uses, once no browser has them open: the
    windows before Visaly's browser had one lasting profile (2026-12-13), the Chrome helper
    and the program-driven tabs window."""
    root, binary = state.folder() / "browser", browser_binary()
    old = [root / "filled-forms", root / "ready-tabs", *root.glob("visaly-window-*")]
    if not _main_pid(binary, profile()):  # the helpers of earlier builds, once nothing runs them
        today = f"{FOLDERS['window']}-{build_of('window')}"
        shutil.rmtree(root / "filler", ignore_errors=True)
        for folder in root.glob(f"{FOLDERS['window']}-*"):
            if folder.name != today:
                shutil.rmtree(folder, ignore_errors=True)
    for folder in old:
        if folder.is_dir() and not _main_pid(binary, folder):
            shutil.rmtree(folder, ignore_errors=True)
    if not (root / "filled-forms").exists():
        shutil.rmtree(root / "form-helper", ignore_errors=True)
        (root / "form-helper.token").unlink(missing_ok=True)
    shutil.rmtree(root / "visaly-chrome-helper", ignore_errors=True)
    (root / "chrome-helper.seen").unlink(missing_ok=True)


def eures_message(how):
    """What to do for a EURES posting that names no web page to apply on."""
    if how.get("emails"):
        return (f"This job is applied for by email, not on a form: send your CV and cover letter "
                f"to {', '.join(how['emails'][:2])}. EURES says: {how.get('text') or 'no more'}")
    return ("EURES only lists this job and names no form to fill. How to apply, as the "
            f"posting says: {how.get('text') or 'not stated. Open the posting on EURES to see.'}")


def open_page(url, opener=None):
    """Open a page (a posting, an employer's site) in Visaly's browser, where the filled forms
    open and the candidate's sign-ins are kept, rather than in their everyday browser."""
    try:
        url = forms.safe_url(url or "")
    except ValueError:
        url = ""
    if not url.startswith("https://"):
        raise ValueError("This posting has no web address to open.")
    folder, build = helper("window")
    if not _main_pid(browser_binary(), profile()):
        _write(_started_with(), build)
    (opener or launch)("window", url, folder)
    return url


def open_filled(app_id, say=lambda text: None):
    """Open the form in a plain browser whose helper fills it in. Returns what the helper
    did. No program drives the browser: nothing here can press Submit."""
    data = payload(app_id)
    home, name = "window", "Visaly's browser"
    folder, build = helper(home)
    try:
        tidy()
    except (OSError, ValueError):
        pass
    if _main_pid(browser_binary(), profile()):
        try:
            running = _started_with().read_text("utf-8").strip()
        except OSError:
            running = ""
        if running != build:  # it still runs the helper from before an update
            raise ValueError(
                f"Visaly was updated. Close Visaly's browser once ({close_hint()}) "
                "and press Open the filled form again. Your sign-ins there are kept.")
    else:
        _write(_started_with(), build)
    with _lock:
        _slots[app_id] = {"data": data, "at": time.time(), "result": None, "home": home}
    say(f"Opening the employer's form in {name}")
    started, again = time.time(), False
    try:
        launch(home, data["url"], folder)
        while True:
            with _lock:
                slot = dict(_slots[app_id])
            result = slot["result"]
            if result is not None:
                break
            waited = time.time() - started
            if waited > 20 and not slot.get("asked") and not again:
                # nobody picked the page up: a browser that has just started (or updated its
                # helper) can miss its first page. Open it once more; it is filled there.
                again = True
                launch(home, data["url"], folder)
            if _stale.get(home, 0) > started and waited > 4:
                raise ValueError(
                    f"Visaly was updated. Close Visaly's browser once ({close_hint()}) "
                    "and press Open the filled form again. Your sign-ins there are kept.")
            if waited > WAIT:
                raise ValueError(
                    f"The form is open in {name}, but it was not filled in within two "
                    "minutes. Keep that window in front where you can see it, and press "
                    "Open the filled form once more.")
            say("Filling in the form and attaching your CV" if waited < 25 else
                f"Waiting for the form in {name}. If you cannot see it, click that window")
            time.sleep(1)
    finally:
        with _lock:
            _slots.pop(app_id, None)
    if result.get("signin"):
        with _lock:  # the helper fills it there once the candidate has signed in
            _signin[app_id] = {"at": time.time(), "data": data}
        gate = result.get("gate")
        if gate == "robot":
            raise ValueError("The employer's site shows a robot check. Complete it yourself in "
                             "that window: Visaly then fills in the form by itself.")
        if gate == "consent":
            raise ValueError("The employer's site asks for your consent before its form. Give "
                             "it there yourself if you agree: Visaly then fills in the form.")
        if gate:
            raise ValueError("The employer's site asks for your email first, to make you an "
                             "account there. Enter it and continue yourself: Visaly then fills "
                             "in the form by itself.")
        raise ValueError("The employer's page asks you to sign in. Sign in there with your own "
                         "account: Visaly then fills in the form by itself.")
    opened = result.get("opened") if isinstance(result.get("opened"), dict) else {}
    if opened.get("label"):  # the button that opened the form: tried first here from now on
        forms.remember_start(state.folder(), urlsplit(data["url"]).hostname, _plain(opened["label"], 120),
                             taught=bool(opened.get("ai")))
    if result.get("closed"):  # the employer's page says the job is no longer open
        from . import decline  # noqa: PLC0415

        try:
            decline.decline(app_id, "expired", "the employer's page said the job has closed")
        except ValueError:
            pass
    if not result.get("ok"):
        raise ValueError(result.get("why") or "The form could not be filled in.")
    hosts = sorted({host for host in (urlsplit(data["url"]).hostname, result.get("host")) if host})
    with _lock:  # from now the helper may report the employer's confirmation for this form
        _handed(lambda kept: kept.update({app_id: {"at": time.time(), "hosts": hosts}}))
        # its later pages are on the site where the form was (never the job board it came from)
        _follow(app_id, data, [result.get("host") or urlsplit(data["url"]).hostname])
    _front(browser_binary(), profile())
    return {**result, "home": home}
