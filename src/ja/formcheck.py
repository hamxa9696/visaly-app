"""`ja formcheck`: Visaly's own form helper (web/fill.js) on live job forms, with a made-up
candidate, nothing sent.

It finds open jobs afresh from employers' public job boards (skill/standards/formcheck.yaml),
opens each in a visible Chromium window, and runs the helper exactly as Visaly's browser does:
the same buttons, cookie handling, field reading and filling, and the same AI steps (which
button opens the form, which of a list's choices fits) through the candidate's own writer.
A stand-in answers the questions for a made-up candidate (Alex Testcase).

It never presses Submit (the helper never does) and blocks every request that could send an
application or upload a file. Each form gets a screenshot and a verdict; `--record` writes the
verdict per platform into the platform database (form-types.yaml) of a checkout, so what was
learned stays with Visaly.
"""

import base64
import json
import random
import re
import time
import traceback
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from . import formtypes
from .market import skill_root

SEEDS = "standards/formcheck.yaml"
AGENT = {"User-Agent": "Mozilla/5.0 (Visaly form check)", "Accept": "application/json, text/xml, */*"}

# ------------------------------------------------------------------ finding open jobs


def _get(url, limit=3_000_000, timeout=15):
    request = urllib.request.Request(url, headers=AGENT)
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - https only
        return response.read(limit).decode("utf-8", "replace")


def _json(url, fetch):
    return json.loads(fetch(url))


def _postings(provider, board, fetch):
    """(url, title) of the open jobs on one public board."""
    if provider == "greenhouse":
        jobs = _json(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs", fetch).get("jobs") or []
        return [(j["absolute_url"], j.get("title", "")) for j in jobs if j.get("absolute_url")]
    if provider == "lever":
        for api in ("https://api.lever.co", "https://api.eu.lever.co"):
            try:
                jobs = _json(f"{api}/v0/postings/{board}?mode=json", fetch)
            except Exception:  # noqa: BLE001 - not on this region
                continue
            if isinstance(jobs, list) and jobs:
                return [(j["hostedUrl"], j.get("text", "")) for j in jobs if j.get("hostedUrl")]
        return []
    if provider == "ashby":
        jobs = _json(f"https://api.ashbyhq.com/posting-api/job-board/{board}", fetch).get("jobs") or []
        return [(j["jobUrl"], j.get("title", "")) for j in jobs if j.get("jobUrl")]
    if provider == "recruitee":
        offers = _json(f"https://{board}.recruitee.com/api/offers/", fetch).get("offers") or []
        return [(o["careers_url"], o.get("title", "")) for o in offers if o.get("careers_url")]
    if provider == "smartrecruiters":
        data = _json(f"https://api.smartrecruiters.com/v1/companies/{board}/postings?limit=100", fetch)
        return [(f"https://jobs.smartrecruiters.com/{board}/{p['id']}", p.get("name", ""))
                for p in data.get("content") or [] if p.get("id")]
    if provider == "workable":
        data = _json(f"https://apply.workable.com/api/v1/widget/accounts/{board}", fetch)
        return [(j.get("url") or f"https://apply.workable.com/{board}/j/{j['shortcode']}/", j.get("title", ""))
                for j in data.get("jobs") or [] if j.get("url") or j.get("shortcode")]
    if provider == "breezy":
        jobs = _json(f"https://{board}.breezy.hr/json", fetch)
        return [(j["url"], j.get("name", "")) for j in jobs if j.get("url")]
    if provider == "personio":
        text = fetch(f"https://{board}.jobs.personio.de/xml")
        found = re.findall(r"<position>.*?<id>(\d+)</id>.*?<name>(.*?)</name>", text, re.S)
        return [(f"https://{board}.jobs.personio.de/job/{job}", name) for job, name in found]
    if provider == "bamboohr":
        data = _json(f"https://{board}.bamboohr.com/careers/list", fetch)
        return [(f"https://{board}.bamboohr.com/careers/{j['id']}", j.get("jobOpeningName", ""))
                for j in data.get("result") or [] if j.get("id")]
    raise ValueError(f"no public job list known for {provider}")


def seeds(path=None):
    return yaml.safe_load(Path(path or skill_root() / SEEDS).read_text("utf-8"))


def discover(providers=None, per=1, pages=True, fetch=_get, pick=random.Random(), say=lambda _t: None):
    """The forms to check: `per` open jobs from each board (chosen at random, so each run meets
    other forms), then the single pages. Boards that answer nothing are reported, not fatal."""
    data, items, quiet = seeds(), [], []
    wanted = {p.lower() for p in providers} if providers else None
    for provider, boards in (data.get("boards") or {}).items():
        if wanted and provider not in wanted:
            continue
        for board in boards:
            try:
                jobs = _postings(provider, board, fetch)
            except Exception as error:  # noqa: BLE001 - a board moved or closed
                quiet.append(f"{provider}/{board}: {type(error).__name__}")
                continue
            if not jobs:
                quiet.append(f"{provider}/{board}: no open jobs")
                continue
            for url, title in pick.sample(jobs, min(per, len(jobs))):
                items.append({"name": f"{provider}-{board}", "url": url, "title": title[:120], "provider": provider})
        say(f"{provider}: {sum(1 for i in items if i['provider'] == provider)} forms")
    if pages:
        for url in data.get("pages") or []:
            platform = formtypes.of(url)["id"]
            if wanted and platform not in wanted:
                continue
            host = (urlsplit(url).hostname or "page").removeprefix("www.")
            items.append({"name": f"{platform}-{host.split('.')[0]}", "url": url, "provider": platform})
    return items, quiet


# ------------------------------------------------------------------ the made-up candidate

PDF = (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj 2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>"
       b"endobj 3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R/Resources<<"
       b"/Font<</F1 5 0 R>>>>>>endobj 4 0 obj<</Length 44>>stream\nBT /F1 18 Tf 72 720 Td (Alex Testcase CV) Tj ET\n"
       b"endstream endobj 5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF")

# answers as a person would write them, not as a list words them: the AI matches them to a
# list's choices ("Bachelor's degree" to "Bachelor of Science (BSc)")
ANSWERS = {
    "First name": "Alex", "Last name": "Testcase", "Full name": "Alex Testcase", "Name": "Alex Testcase",
    "Email": "alex.testcase@example.com", "Email address": "alex.testcase@example.com",
    "Phone": "+44 20 7946 0123", "Phone number": "+44 20 7946 0123", "Mobile": "+44 20 7946 0123",
    "City": "Manchester", "Location": "Manchester, United Kingdom", "Current location": "Manchester",
    "Country": "United Kingdom", "Address": "1 Test Street", "Postal code": "M1 1AA", "Zip code": "M1 1AA",
    "LinkedIn": "https://www.linkedin.com/in/alex-testcase", "LinkedIn profile": "https://www.linkedin.com/in/alex-testcase",
    "Website": "https://example.com", "Portfolio": "https://example.com",
    "Current company": "Northwind Ltd", "Current title": "Project Coordinator",
    "Do you require visa sponsorship?": "Yes", "Notice period": "1 month",
    "Salary expectations": "45000", "How did you hear about us?": "Job board",
}

# the same questions as other languages ask them (German, French, Dutch, Spanish, Italian,
# Portuguese, the Nordic languages)
WORDS = [
    (r"first|vorname|pr[ée]nom|voornaam|nombre(?! completo)|nome(?! completo)|fornavn|f[öo]rnamn|etunimi", "Alex"),
    (r"last|surname|family|nachname|familienname|\bnom\b|achternaam|apellido|cognome|sobrenome|efternavn|efternamn|etternavn|sukunimi", "Testcase"),
    (r"e-?mail|courriel|correo|sähköposti|epost", "alex.testcase@example.com"),
    (r"phone|mobile|telefon|t[ée]l[ée]phone|telefoon|tel[ée]fono|cellulare|telem[óo]vel|puhelin|mobil", "+44 20 7946 0123"),
    (r"linkedin|website|portfolio|github|\burl\b|webseite|site web", "https://www.linkedin.com/in/alex-testcase"),
    (r"salary|gehalt|lohn|salaire|salaris|salario|stipendio|sal[áa]rio|l[öo]n|palkka|bruttolohn", "45000"),
    (r"notice|k[üu]ndigungsfrist|pr[ée]avis|opzegtermijn|preaviso|preavviso|upps[äa]gningstid|oppsigelse", "1 month"),
    (r"start|eintritt|antreten|verf[üu]gbar|disponib|beschikbaar|incorpor|tilltr[äa]de|oppstart", "2027-02-01"),
    (r"years|jahre|ann[ée]es|jaren|a[ñn]os|anni|anos|[åa]r(s)? erfaren", "5"),
    (r"city|town|stadt|wohnort|ville|stad|ciudad|citt[àa]|cidade|kaupunki|location|standort|lieu|plaats|ubicaci", "Manchester"),
    (r"country|land|pays|pa[íi]s|paese|maa\b", "United Kingdom"),
    (r"degree|abschluss|dipl[ôo]me|opleiding|titulaci|laurea|education|ausbildung|studium", "Bachelor's degree"),
    (r"name|navn|namn|nimi", "Alex Testcase"),
]
YES = re.compile(r"sponsor|visa|relocat|willing|bereit|pr[êe]t|bereid|dispuest|disposto|open to|offen", re.I)
NO = re.compile(r"authori[sz]ed|berechtigt|autoris|citizen|criminal|convict|disab|veteran|worked for|previously", re.I)
ASKS = re.compile(r"^(do|does|are|is|will|would|have|has|can|could|did)\b|^(haben|sind|bist|hast|kannst|êtes|avez|heb|ben)\b", re.I)
QUIET = re.compile(r"gender|geschlecht|genre|geslacht|race|ethnic|veteran|disab|orientation|pronoun", re.I)


def fake(field):
    """A plausible answer for any question, in place of Visaly's answer service."""
    label = (field.get("label") or "").lower()
    kind = field.get("type")
    options = [o for o in field.get("options") or [] if o and not re.match(r"^(select|choose|please|--|—|\s*$)", o, re.I)]
    if options:
        wants = (["prefer not", "decline", "not to", "keine angabe"] if QUIET.search(label) else []) + \
                (["yes", "ja", "oui", "sí", "si", "sim", "kyllä"] if YES.search(label) else []) + \
                (["no", "nein", "non", "nee", "nej", "ei"] if NO.search(label) else []) + \
                ["united kingdom", "england", "english", "linkedin", "job board", "bachelor"]
        for want in wants:
            hit = next((o for o in options if want == o.lower() or o.lower().startswith(want + " ")
                        or (len(want) > 3 and want in o.lower())), None)
            if hit:
                return hit
        return options[0]
    if kind == "email":
        return "alex.testcase@example.com"
    if kind == "tel":
        return "+44 20 7946 0123"
    if kind == "url":
        return "https://www.linkedin.com/in/alex-testcase"
    if kind == "date":
        return "2027-02-01"
    if ASKS.search(label):  # a yes/no question asked as a sentence
        return "No" if NO.search(label) and not YES.search(label) else "Yes"
    for pattern, value in WORDS:
        if re.search(pattern, label):
            return value
    if kind == "number":
        return "45000"
    if kind == "textarea":
        text = ("This is made-up test data, written to check that the form can be filled. It answers the "
                "question in a few sentences and is never sent.")
        return text[: int(field.get("max_chars") or 10_000)]
    return "Test answer"


# ------------------------------------------------------------------ running the helper

SHIM = """() => {
  window.chrome = window.chrome || {};
  window.chrome.runtime = {lastError: undefined, sendMessage: (msg, cb) => {
    window.visalyAsk(msg).then((reply) => cb(reply), () => cb(null)); }};
}"""

# what a person would see as still empty once the helper is done
AUDIT = r"""() => {
  const deep = (root, out) => { out.push(...root.querySelectorAll('input:not([type=hidden]):not([type=submit]):not([type=button]):not([type=search]), textarea, select'));
    root.querySelectorAll('*').forEach(e => { if (e.shadowRoot) deep(e.shadowRoot, out); }); return out; };
  const vis = (e) => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const near = (e) => String((e.labels && e.labels[0] && e.labels[0].innerText) || e.getAttribute('aria-label') ||
      (e.closest('fieldset') && (e.closest('fieldset').querySelector('legend') || {}).innerText) ||
      e.placeholder || e.name || e.id || '').replace(/\s+/g, ' ').trim().slice(0, 90);
  const required = (e, label) => e.required || e.getAttribute('aria-required') === 'true' || /\*/.test(label);
  const groups = {}, out = {fields: 0, filled: 0, emptyRequired: [], files: []};
  for (const e of deep(document, [])) {
    if (e.type === 'file') { out.files.push({label: near(e), n: e.files.length}); continue; }
    if (!vis(e) || e.getAttribute('aria-hidden') === 'true') continue;  // not a box a person sees
    if (e.type === 'radio' || e.type === 'checkbox') {
      const k = e.name || near(e); const g = groups[k] = groups[k] || {label: near(e), any: false, req: false, el: e};
      g.any = g.any || e.checked; g.req = g.req || required(e, near(e)); continue; }
    const label = near(e); out.fields += 1;
    // a typing box of a drawn list (react-select): its choice is shown beside it, not in it
    const drawn = e.getAttribute('role') === 'combobox' || e.closest('[class*="select__"], [class*="-control"]');
    if (drawn) {
      const box = e.closest('[class*="control"]') || (e.parentElement && e.parentElement.parentElement) || e;
      const shown = box.querySelector('[class*="singleValue"], [class*="single-value"], [class*="multiValue"], [class*="multi-value"]');
      if (shown && shown.innerText.trim()) { out.filled += 1; continue; }
    }
    const empty = e.tagName === 'SELECT' ? (!e.value || /^(select|choose|please|--)/i.test(e.options[e.selectedIndex] ? e.options[e.selectedIndex].text : '')) : !String(e.value).trim();
    if (!empty) out.filled += 1; else if (required(e, label)) out.emptyRequired.push(label || e.type);
  }
  for (const g of Object.values(groups)) {
    out.fields += 1; if (g.any) out.filled += 1;
    else if (g.req && !/consent|agree|privacy|terms|personal data|confirm|datenschutz|einwillig|rechtlich|overeenkomst|bekreft|retningslinj|samtyck|accept/i.test(g.label)) out.emptyRequired.push(g.label); }
  out.captcha = !!document.querySelector('iframe[src*=recaptcha], iframe[src*=hcaptcha], iframe[src*=turnstile], .g-recaptcha, .h-captcha');
  return out;
}"""

# requests that could send an application or a file: never let through
RISKY = re.compile(r"submit|createapplication|applytojob|apply_?job|/apply\b|/applications?\b|/candidates?\b|upload|"
                   r"presign|attachment|resume|parse|s3[.-]|amazonaws|blob\.core|storage\.googleapis", re.I)


UPLOAD = re.compile(r"upload|presign|attachment|resume|s3[.-]|amazonaws|blob\.core|storage\.googleapis", re.I)


def risky(method, kind, content_type, url, body):
    return method in ("POST", "PUT", "PATCH") and (
        kind == "document" or "multipart" in (content_type or "") or body == "<binary>"
        or bool(RISKY.search(url)) or bool(RISKY.search(body or "")))


def _answerer(ai_host, log):
    """The helper's calls to Visaly: made-up answers, and the real AI steps."""
    from . import forms, guide, hosts  # noqa: PLC0415

    def ask(_source, message):
        path = (message or {}).get("path", "")
        body = (message or {}).get("body") or {}
        if path.startswith("/answer/"):
            fields = body.get("fields") or []
            log["asked"].extend(str(f.get("label", ""))[:120] for f in fields)
            return {"status": 200, "json": {"answers": {f.get("label", ""): fake(f) for f in fields},
                                            "unanswered": [], "busy": False}}
        if path.startswith("/guide/"):
            controls = [c for c in dict.fromkeys(" ".join(str(t).split())[:120] for t in body.get("controls") or [])
                        if c and not forms.AVOID.search(c)][:50]
            pick = {}
            if controls and ai_host:
                pick = guide.advisor(ai_host)("start", controls, {"title": str(body.get("title"))[:120],
                                                                  "site": str(body.get("site"))[:120]}) or {}
            label = pick.get("label") if pick.get("label") in controls and pick.get("kind") == "start" else None
            log["ai"].append({"step": "guide", "offered": len(controls), "label": label})
            return {"status": 200, "json": {"label": label}}
        if path.startswith("/choose/"):
            fields = [f for f in body.get("fields") or [] if f.get("options")]
            by = {f["label"]: f for f in fields}

            def validate(result):
                kept = {}
                for label, option in (result.get("choices") or {}).items():
                    if label not in by:
                        raise ValueError(f"{label!r} is not one of the questions")
                    if option is not None and option not in by[label]["options"]:
                        raise ValueError(f"{option!r} is not one of the options of {label!r}: copy one exactly")
                    if option is not None:
                        kept[label] = option
                return kept

            picked = {}
            if fields and ai_host:
                try:
                    picked = hosts.ask("choose_option", {"fields": fields}, validate, host=ai_host)[0]
                except Exception as error:  # noqa: BLE001 - the AI step failed: as in Visaly, left
                    log["ai"].append({"step": "choose", "error": str(error)[:200]})
            log["ai"].append({"step": "choose", "asked": [(f["label"][:60], f["answer"]) for f in fields],
                              "picked": picked})
            return {"status": 200, "json": {"choices": picked}}
        if path.startswith("/operate/"):
            return {"status": 200, "json": {"steps": operate(body)}}
        return {"status": 200, "json": {"ok": True}}

    def operate(body):
        """The AI's plan for a box the reader cannot read, checked as Visaly checks it; not kept
        as a recipe (the answers are made up)."""
        from . import formlearn  # noqa: PLC0415
        from .web.handoff import PRIVATE  # noqa: PLC0415

        label, kind = " ".join(str(body.get("label") or "").split())[:300], str(body.get("kind") or "text")
        if not ai_host or not label or PRIVATE.search(label) or formlearn.NEVER_OPERATE.search(label) \
                or kind not in ("text", "choice"):
            return None
        try:
            nodes = formlearn.clean_nodes(body.get("nodes"))
        except ValueError:
            return None
        private = formlearn.sensitive(label)
        answer = str(body.get("answer") or "")[:300]
        asked = {"question": label, "kind": kind, "answer": None if private else answer or None,
                 "answer_withheld": private, "nodes": nodes}
        try:
            steps = hosts.ask("operate_control", asked, lambda result: formlearn.validate_plan(
                result, nodes, answer=None if private else answer, private=private), host=ai_host)[0]
        except Exception as error:  # noqa: BLE001 - as in Visaly: the box is left
            log["ai"].append({"step": "operate", "error": str(error)[:200]})
            return None
        log["ai"].append({"step": "operate", "label": label[:60] if steps else None})
        return steps

    return ask


def verdict(record):
    """One word for a form's outcome, for counting: filled, partly, yours (left for the
    candidate on purpose: sign-in, robot check, consent, email first), blocked (the site refused
    the browser), not_opened, gone,
    nothing, error."""
    result = record.get("result") or {}
    audit = record.get("audit") or {}
    if record.get("gone"):
        return "gone"
    if record.get("error") and not result:
        return "error"
    if result.get("signin"):
        return "yours"
    if result.get("blocked"):
        return "blocked"
    if result.get("ok"):
        left = len(set(result.get("left") or [])) + len(audit.get("emptyRequired") or [])
        return "filled" if not left else "partly"
    if result.get("filled") == 0 and "could not fill" in str(result.get("why")):
        return "nothing"
    return "not_opened"


def gate_of(record):
    result = record.get("result") or {}
    return result.get("gate") or ("sign-in" if result.get("signin") else "")


def run(items, out, *, ai=True, headless=False, say=print, patience=45):
    """Open each form and let the helper fill it. Results and screenshots go to `out`."""
    from playwright.sync_api import sync_playwright  # noqa: PLC0415

    from .applylinks import resolve  # noqa: PLC0415
    from .render import chromium_override  # noqa: PLC0415
    from .web import handoff  # noqa: PLC0415

    ai_host = None
    if ai:
        from .web import extract  # noqa: PLC0415

        ai_host = extract.cloud_host()
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    results, log = [], {"asked": [], "ai": [], "blocked": []}
    code = handoff.script()
    files = [{"kind": kind, "name": f"Alex Testcase {name}.pdf", "type": "application/pdf",
              "b64": base64.b64encode(PDF).decode()} for kind, name in (("cv", "CV"), ("letter", "Cover Letter"))]
    with sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=chromium_override(), headless=headless,
                                         args=["--window-size=1400,950"])
        context = browser.new_context(viewport={"width": 1366, "height": 860}, locale="en-GB")

        def guard(route):
            request = route.request
            try:
                body = (request.post_data or "")[:4000]
            except Exception:  # noqa: BLE001 - a binary body
                body = "<binary>"
            if risky(request.method, request.resource_type, request.headers.get("content-type"), request.url, body):
                log["blocked"].append({"method": request.method, "url": request.url[:200]})
                if UPLOAD.search(request.url) or "multipart" in (request.headers.get("content-type") or "") \
                        or body == "<binary>":
                    # a file the page sends as soon as it is attached (Workable): answered here as
                    # if stored, so the page goes on; the file never leaves this computer
                    return route.fulfill(status=200, content_type="application/json",
                                         body='{"id": "test", "url": "https://example.com/test.pdf", "status": "ok"}')
                return route.abort()
            return route.continue_()

        context.route("**/*", guard)
        context.expose_binding("visalyAsk", _answerer(ai_host, log))
        previous = None
        for number, item in enumerate(items, 1):
            for key in log:
                log[key] = []
            record = {"n": number, **item}
            say(f"[{number}/{len(items)}] {item['name']}: {item['url'][:100]}")
            page = context.new_page()
            if previous:
                previous.close()
            previous = page
            started = time.time()
            try:
                target = resolve(item["url"], item.get("company")) or item["url"]
                record["opened"] = target
                response = page.goto(target, wait_until="domcontentloaded", timeout=45_000)
                if response is not None and response.status in (404, 410):
                    record["gone"] = True
                    raise StopIteration
                data = {"app": f"APP-{number:06x}", "company": item.get("company", "Northwind Ltd"), "url": target,
                        "site": "", "start": list(dict.fromkeys([*handoff.forms.recipe_for(None, target)[2]["start"],
                                                                  *formtypes.starts(target)])),
                        "platform": formtypes.of(target)["id"], "starts_by_site": formtypes.starts_by_site(),
                        "writer": True,
                        "answers": ANSWERS, "withdrawn": [], "patience": patience, "signin_wait": 15, "files": files}
                for _hop in range(4):
                    try:
                        page.wait_for_load_state("domcontentloaded", timeout=30_000)
                        page.evaluate(SHIM)
                        record["result"] = page.evaluate(code, data)
                        break
                    except Exception as error:  # noqa: BLE001 - the helper moved the page on
                        if "context was destroyed" in str(error) or "navigat" in str(error).lower():
                            record.setdefault("hops", []).append(page.url[:150])
                            time.sleep(3)
                            continue
                        raise
                time.sleep(4)  # questions that appear later are filled by the helper's watcher
                record["audit"] = page.evaluate(AUDIT)
            except StopIteration:
                pass
            except Exception as error:  # noqa: BLE001
                record["error"] = f"{type(error).__name__}: {str(error)[:300]}"
                record["trace"] = traceback.format_exc()[-600:]
            record.update(final_url=page.url[:200], asked=log["asked"][:60], blocked=list(log["blocked"]),
                          ai=list(log["ai"]), seconds=round(time.time() - started))
            record["verdict"] = verdict(record)
            try:
                page.screenshot(path=str(out / f"{number:03d}-{_safe(item['name'])}.png"), full_page=True, timeout=20_000)
            except Exception:  # noqa: BLE001 - a page that will not be drawn whole
                pass
            results.append(record)
            (out / "results.json").write_text(json.dumps(results, indent=1, ensure_ascii=False), "utf-8")
            result = record.get("result") or {}
            say(f"    {record['verdict']}: filled {result.get('filled')}, left {len(result.get('left') or [])}"
                f"{', ' + gate_of(record) if gate_of(record) else ''}"
                f"{', AI ' + ', '.join(str(a.get('label') or a.get('picked') or '-') for a in record['ai']) if record['ai'] else ''}"
                f"{' — ' + str(result.get('why') or record.get('error') or '')[:100] if record['verdict'] not in ('filled', 'partly') else ''}")
        browser.close()
    return results


def _safe(name):
    return re.sub(r"[^\w.-]+", "-", name)[:60]


# ------------------------------------------------------------------ what was learned


def summary(results):
    """Per platform: how many forms and their verdicts; and the whole run."""
    per = defaultdict(Counter)
    gates = defaultdict(Counter)
    for record in results:
        platform = formtypes.of(record.get("opened") or record["url"])["id"]
        per[platform][record["verdict"]] += 1
        if gate_of(record):
            gates[platform][gate_of(record)] += 1
    total = Counter(record["verdict"] for record in results)
    ai = Counter()
    for record in results:
        for step in record.get("ai") or []:
            ai[f"{step['step']}:{'found' if step.get('label') or step.get('picked') else 'none'}"] += 1
    return {"total": dict(total), "forms": len(results), "ai": dict(ai),
            "platforms": {p: {"verdicts": dict(c), "gates": dict(gates[p])} for p, c in sorted(per.items())}}


def _said(verdicts, gates):
    words = {"filled": "filled", "partly": "partly filled", "yours": "left for you", "blocked": "site refused the browser", "not_opened": "did not open",
             "nothing": "opened, nothing filled", "gone": "closed", "error": "could not load"}
    parts = [f"{n} {words[v]}" for v, n in sorted(verdicts.items(), key=lambda kv: -kv[1])]
    said = ", ".join(parts)
    if gates:
        said += " (" + ", ".join(f"{g}: {n}" for g, n in gates.items()) + ")"
    total = sum(verdicts.values())
    return f"{total} {'form' if total == 1 else 'forms'}: {said}"


def record_in(found, path=None, today=None):
    """Write each platform's verdicts into the platform database (`checked`). Only in a
    checkout, where the database is the project's own file."""
    path = Path(path or skill_root() / "standards" / "form-types.yaml")
    text = path.read_text("utf-8")
    today = today or datetime.now().strftime("%Y-%m-%d")
    for platform, seen in found["platforms"].items():
        line = yaml.safe_dump({"date": today, "result": "form check: " + _said(seen["verdicts"], seen["gates"])},
                              default_flow_style=True, allow_unicode=True, width=1000).strip()
        pattern = re.compile(rf"(  - id: {re.escape(platform)}\n(?:    .*\n)*?    checked: ).*\n")
        if pattern.search(text):
            text = pattern.sub(lambda m: m.group(1) + line + "\n", text, count=1)
    yaml.safe_load(text)  # still a valid database
    path.write_text(text, "utf-8")
    return path


def report(results, found):
    """A short Markdown report: totals, per platform, and each form that did not fill."""
    lines = [f"# Form check, {datetime.now():%d %b %Y %H:%M}", "",
             f"{found['forms']} live forms. " + ", ".join(f"{k}: {v}" for k, v in found["total"].items()), ""]
    if found["ai"]:
        lines += ["AI steps: " + ", ".join(f"{k} {v}" for k, v in found["ai"].items()), ""]
    lines += ["| Platform | Result |", "|---|---|"]
    lines += [f"| {p} | {_said(s['verdicts'], s['gates'])} |" for p, s in found["platforms"].items()]
    lines += ["", "## Forms that did not fill", ""]
    for record in results:
        if record["verdict"] in ("filled", "gone"):
            continue
        result = record.get("result") or {}
        audit = record.get("audit") or {}
        lines.append(f"- **{record['name']}** ({record['verdict']}{', ' + gate_of(record) if gate_of(record) else ''}): "
                     f"{record['url']}  ")
        detail = result.get("why") or record.get("error") or ""
        empty = audit.get("emptyRequired") or []
        left = result.get("left") or []
        if detail:
            lines.append(f"  {detail[:200]}  ")
        if left or empty:
            lines.append(f"  left: {', '.join(map(str, left[:8]))}; still empty: {', '.join(map(str, empty[:8]))}")
    return "\n".join(lines) + "\n"


def main(providers=None, per=1, pages=True, urls=None, ai=True, headless=False, record=False, say=print):
    from .db import data_root  # noqa: PLC0415

    if urls:
        items = json.loads(Path(urls).read_text("utf-8"))
        quiet = []
    else:
        items, quiet = discover(providers, per=per, pages=pages, say=say)
    out = data_root() / "form-checks" / datetime.now().strftime("%Y-%m-%d-%H%M")
    say(f"Checking {len(items)} live forms with a made-up candidate; nothing is sent. Results: {out}")
    results = run(items, out, ai=ai, headless=headless, say=say)
    found = summary(results)
    (out / "report.md").write_text(report(results, found), "utf-8")
    written = str(record_in(found)) if record else None
    return {**found, "quiet_boards": quiet, "folder": str(out), "recorded_in": written}
