"""Generic application-form walker for portals without a dedicated adapter.

Handles multi-page flows (Workday, SmartRecruiters, Personio, Teamtailor, Recruitee,
Workable, BambooHR and plain employer forms): start buttons, text fields, selects,
checkboxes, radio groups, custom listbox dropdowns and file uploads, step by step.

Safety model (same guarantees as the dedicated adapters):
- every step is answered by the screening resolver; a required field without an answer
  stops the run before anything is sent;
- CAPTCHA, sign-in walls and validation loops park the application with a reason;
- requests that send data (non-GET) or navigate are allowed only to the portal's own site;
- uploads are re-hashed against the generated documents;
- `begin()` persists the attempt immediately before the final click.

Each run writes a learned recipe for the host (labels that worked, step count, last park
reason) to the candidate folder; the next run tries those labels first.
"""

import hashlib
import json
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from . import desktop, naming, stage
from .discovery import safe_url
from .inputs import digest
from .market import skill_root
from .portal import ACCOUNT_GATE, ANTI_BOT, CHECKED, RECEIPT, input_key

MAX_STEPS = 12
FILLABLE = {
    "text",
    "email",
    "tel",
    "url",
    "number",
    "textarea",
    "select",
    "checkbox",
    "radio",
    "listbox",
    "file",
    "date",
}
TWO_LEVEL = {"co", "com", "ac", "org", "net", "gov", "gv", "or", "ne"}
VALIDATION = (
    '[aria-invalid="true"], [role="alert"], .error, .errors, .field-error, '
    '[data-automation-id="errorMessage"]'
)
MORE_RECEIPTS = re.compile(
    r"bewerbung (?:wurde )?(?:erfolgreich )?(?:gesendet|eingegangen)|"
    r"sollicitatie is (?:ontvangen|verzonden)|candidature (?:a bien été )?envoyée|"
    r"thanks for applying|your application has been sent",
    re.IGNORECASE,
)

INSPECT = r"""() => {
  const out = []; let n = 0; const groups = {};
  // Forms built of web components (SmartRecruiters) keep their boxes inside shadow roots: every
  // search here goes into open shadow roots too, and a walk up leaves a shadow root by its host.
  const deep = (selector, root = document, found = []) => {
    found.push(...root.querySelectorAll(selector));
    for (const node of root.querySelectorAll('*')) {
      if (node.shadowRoot) deep(selector, node.shadowRoot, found);
      // a frame of the same site (a text editor drawn in one: TinyMCE, Froala, CKEditor 4)
      let inner = null;
      try { inner = node.tagName === 'IFRAME' && node.contentDocument; } catch (e) { inner = null; }
      if (inner && inner.body) deep(selector, inner, found);
    }
    return found;
  };
  const up = node => node.parentElement ||
    (node.getRootNode && node.getRootNode() instanceof ShadowRoot ? node.getRootNode().host : null);
  const rootOf = el => (el && el.getRootNode && el.getRootNode().getElementById) ? el.getRootNode() : document;
  const squash = s => (s || '').replace(/\s+/g, ' ').trim();
  const text = el => {
    if (!el) return '';
    if (!el.querySelector || !el.querySelector('style, script')) return squash(el.textContent);
    const copy = el.cloneNode(true);
    copy.querySelectorAll('style, script, noscript').forEach(node => node.remove());
    return squash(copy.textContent);
  };
  const visible = el => {
    const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
  };
  // the words the page ties to a box, not the box's own shown value (Teamtailor's list
  // button names its label and its own "Select an option")
  const byIds = (ids, el) => (ids || '').split(/\s+/).filter(Boolean)
    .map(id => rootOf(el).getElementById(id) || document.getElementById(id))
    .filter(node => node && !(el && el.contains && el.contains(node))).map(text).join(' ');
  // a box inside a web component: the component's own label attribute names it
  const hostLabel = el => {
    const root = el.getRootNode && el.getRootNode();
    const host = root instanceof ShadowRoot ? root.host : null;
    return host ? squash(host.getAttribute('label') || host.getAttribute('aria-label') ||
      [...(host.querySelectorAll(':scope > [slot=label], :scope > label'))].map(x => x.textContent).join(' ')) : '';
  };
  const labelOf = el => {
    let t = [...(el.labels || [])].map(label => {
      const copy = label.cloneNode(true);
      // a page's own style or script text inside a label (Remix: ".remix-css-…{…}") is no word of it
      copy.querySelectorAll('input, select, textarea, option, svg, style, script, noscript').forEach(node => node.remove());
      return copy.textContent;
    }).join(' ');
    t = squash(t) || byIds(el.getAttribute('aria-labelledby'), el);
    // the accessible name's order (WAI-ARIA accname): label, aria-label, then the title a
    // pointer shows, then the placeholder; the coded name only when nothing says more
    return squash(t || el.getAttribute('aria-label') || hostLabel(el) || el.getAttribute('title') ||
      el.getAttribute('placeholder') || el.getAttribute('name') || '');
  };
  // An upload or a list whose own label only says what to do ("Choose file", "Select...")
  // takes its question from the words the page ties to it (Workable: "Resume" in a separate
  // tag), or from the nearest label above it in its own box.
  const GENERIC = /^(choose|select|upload|attach|browse|add|drop)( an?| your)?( files?| documents?| here)?\.{0,3}$|^(or )?drag and drop( here)?$/i;
  const controls = box => [...box.querySelectorAll('input:not([type=hidden]), select, textarea')];
  // The words a person reads in a box: not icons and their fallback text ("SVGs not supported
  // by this browser"), hidden text, a list's own choices or the box's current value.
  const ICONS = /svgs? (are )?not supported( by this browser)?\.?/gi;  // an icon's fallback text
  const JUNK = /svgs? (are )?not supported( by this browser)?\.?|select an option…?|select\.\.\.|choose an option…?|please select…?/gi;
  const wordsOf = (box, el) => {
    const copy = box.cloneNode(true);
    copy.querySelectorAll('svg, img, script, style, noscript, [aria-hidden=true], [hidden], [role=listbox], [role=option], option, input, select, textarea, button')
      .forEach(node => node.remove());
    let words = squash(copy.innerText || copy.textContent).replace(JUNK, ' ');
    const value = el && squash(el.value || el.textContent || '');
    if (value && value.length > 2) words = words.split(value).join(' ');
    return squash(words).replace(/^\*\s*|\s*\*$/g, '').trim();
  };
  // boxes whose question is the words in their own box (a table row, "City <input>"): a real
  // question even when the box itself carries only a coded name
  const asked = new WeakSet();
  const question = el => {
    for (const attr of ['aria-labelledby', 'aria-describedby']) {
      for (const id of (el.getAttribute(attr) || '').split(/\s+/).filter(Boolean)) {
        const t = text(rootOf(el).getElementById(id) || document.getElementById(id));
        if (t && !GENERIC.test(t)) return t;
      }
    }
    const mine = new Set([...(el.labels || [])]);
    // the boxes in a wrapper, also those inside its web components (SmartRecruiters draws
    // each question's box inside an spl-input: counted in its own root, the wrapper holding
    // the question's words would seem to hold no box at all)
    const boxes = box => deep('input:not([type=hidden]), select, textarea', box);
    let box = up(el);
    for (let i = 0; i < 10 && box && box !== document.body; i++, box = up(box)) {
      if (boxes(box).some(other => other !== el && other.type !== el.type)) break;
      // a component that carries its question as an attribute and draws it itself
      const named = box !== el && box.tagName.includes('-') &&
        squash(box.getAttribute('label') || box.getAttribute('question') || box.getAttribute('aria-label') || '');
      if (named && !GENERIC.test(named) && boxes(box).length === 1) return named.replace(/^\*\s*|\s*\*$/g, '').trim();
      const near = [...box.querySelectorAll('label, legend, [id$=_label], [id$=-label], [class*=label i]')]
        .find(node => !mine.has(node) && !node.contains(el) && text(node) && !GENERIC.test(text(node)) &&
          (node.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING));
      if (near) return text(near).replace(/^\*\s*|\s*\*$/g, '').trim();
      if (boxes(box).length === 1) {  // the words in its own box (a heading over the box)
        // the words outside the part that holds the box: its question, not what sits
        // beside the box itself (a unit such as "GBP", a hint)
        let branch = el;
        while (branch && up(branch) !== box) branch = up(branch);
        const at = branch && branch.parentElement === box ? [...box.children].indexOf(branch) : -1;
        let own = '';
        if (at >= 0) {
          const copy = box.cloneNode(true);
          copy.children[at].remove();
          own = wordsOf(copy, null);
        }
        if (!(own.length > 3) || GENERIC.test(own)) own = wordsOf(box, el);
        if (own.length > 3 && !GENERIC.test(own)) { asked.add(el); return own.slice(0, 300); }
      }
    }
    return '';
  };
  // A choice with no legend (Workable): the question is the words in the group's own box that
  // are not its choices. Never the input's name (a code like "CA_34934").
  const groupQuestion = (el, name) => {
    let box = up(el);
    for (let i = 0; i < 7 && box && box !== document.body; i++, box = up(box)) {
      const mine = controls(box).filter(o => o.type === 'radio' && o.name === name);
      if (controls(box).length > mine.length) break;
      let t = ' ' + wordsOf(box, null) + ' ';
      for (const o of mine) {
        const said = labelOf(o);
        if (said) t = t.split(said).join(' ');
      }
      t = squash(t.replace(/\b(yes|no)\b/gi, ' ')).replace(/^\*\s*|\s*\*$/g, '').trim();
      if (t.length > 3) return t.slice(0, 300);
    }
    return '';
  };
  // a box in a frame of the same site (a text editor) asks what the page says around the frame
  const framed = el => el.ownerDocument !== document && el.ownerDocument.defaultView &&
    el.ownerDocument.defaultView.frameElement;
  // the editor's own hidden textarea near the frame keeps the page's label for it
  const frameLabel = frame => {
    for (let box = frame.parentElement, i = 0; box && i < 4; box = box.parentElement, i++) {
      const hidden = [...box.querySelectorAll('textarea, input:not([type=hidden])')].find(b => !visible(b));
      const said = hidden && squash([...(hidden.labels || [])].map(l => l.textContent).join(' '));
      if (said) return said;
    }
    return question(frame) || fieldLabel(frame);
  };
  const fieldLabel = el => {
    const t = squash(labelOf(el).replace(ICONS, ' '));
    if (nameOnly(el)) return question(el) || t;  // its own name is a code, not a question
    return t && !GENERIC.test(t) ? t : (question(el) || t);
  };
  const nameOnly = el => !squash([...(el.labels || [])].map(l => l.textContent).join(' ')) &&
    !byIds(el.getAttribute('aria-labelledby'), el) && !el.getAttribute('aria-label') && !hostLabel(el) &&
    !el.getAttribute('title') && !el.getAttribute('placeholder') && !!el.getAttribute('name');
  deep('[data-rc]').forEach(el => el.removeAttribute('data-rc'));
  const selector = 'input, select, textarea, [role=combobox]:not(input), ' +
    'button[aria-haspopup=listbox], button[aria-haspopup=menu][aria-labelledby], ' +
    '[contenteditable=true], [contenteditable=""]';
  // a list's prompt, not an answer: an empty value, or a value or text that says none was
  // chosen (JazzHR: "-- No answer --" with the value resumator_no_selection)
  const unpicked = o => o.value === '' || /no_?selection|^null$|^none$/i.test(o.value) ||
    /^(--|—|-\s|select\b|choose\b|please (select|choose)|no answer\b|bitte (wählen|auswählen)|sélectionnez|choisissez|kies\b|selecciona|seleziona)/i.test(squash(o.text));
  // the choices of a list drawn as a button and a menu (Teamtailor: role=menuitemradio)
  const menuChoices = el => {
    const box = el.getAttribute('aria-controls') && rootOf(el).getElementById(el.getAttribute('aria-controls'));
    return box ? [...box.querySelectorAll('[role=option], [role=menuitemradio], [role=menuitemcheckbox], [role=menuitem]')]
      .map(text).filter(Boolean).slice(0, 80) : [];
  };
  for (const el of deep(selector)) {
    if (el.closest('header, nav, footer, [role=search], [role=navigation]')) continue;
    if (el.disabled || el.readOnly) continue;
    const tag = el.tagName;
    // a text editor (rich text: Quill, Draft, ProseMirror) is a long text box; its inner
    // paragraphs are part of it
    const rich = el.isContentEditable && !['INPUT', 'TEXTAREA'].includes(tag);
    if (rich && el.parentElement && el.parentElement.isContentEditable) continue;
    const type = rich ? 'textarea' : tag === 'INPUT' ? el.type
      : (tag === 'BUTTON' || el.getAttribute('role') === 'combobox') ? 'listbox'
      : tag.toLowerCase();
    if (type === 'password') { if (visible(el)) out.push({id: -1, type: 'password'}); continue; }
    if (['hidden', 'submit', 'button', 'reset', 'search', 'image'].includes(type)) continue;
    const required = el.required || el.getAttribute('aria-required') === 'true' ||
      !!el.closest('[aria-required=true]');
    if (type === 'radio') {
      if (!visible(el) && !(el.labels && [...el.labels].some(visible))) continue;
      const key = el.name || ('anon-' + n);
      if (!groups[key]) {
        const box = el.closest('fieldset, [role=radiogroup]');
        let question = '';
        if (box) {
          const legend = box.querySelector('legend');
          question = legend ? text(legend)
            : squash(box.getAttribute('aria-label')) || byIds(box.getAttribute('aria-labelledby'), box);
        }
        question = question || groupQuestion(el, el.name);
        groups[key] = {id: n++, type: 'radio', label: question || key, required, options: [],
                       unnamed: !question, accepts: '', value: ''};
        out.push(groups[key]);
      }
      const group = groups[key];
      el.setAttribute('data-rc', group.id + ':' + group.options.length);
      group.options.push(labelOf(el));
      group.required = group.required || required;
      if (el.checked) group.value = labelOf(el);
      continue;
    }
    if (type !== 'file' && !visible(el)) continue;
    const id = n++;
    el.setAttribute('data-rc', String(id));
    out.push({
      id, type, label: framed(el) ? frameLabel(framed(el)) : fieldLabel(el), required, accepts: el.getAttribute('accept') || '',
      // a list a person sees, its question in the words over it (s1jobs: "Your location" over
      // select name=location), is a question, not a coded box
      named: nameOnly(el) && !asked.has(el) && !(tag === 'SELECT' && question(el)),
      // what the page coded the box as, for browsers' autofill: read when its label is weak
      auto: (el.getAttribute('autocomplete') || '').toLowerCase().slice(0, 60),
      code: squash((el.getAttribute('name') || '') + ' ' + (el.id || '')).slice(0, 80),
      options: tag === 'SELECT'
        ? [...el.options].filter(o => !unpicked(o)).map(o => o.text.trim())
        : tag === 'BUTTON' ? menuChoices(el) : [],
      value: type === 'checkbox' ? (el.checked ? 'yes' : '')
        : tag === 'SELECT' ? (el.selectedOptions[0] && !unpicked(el.selectedOptions[0]) ? squash(el.selectedOptions[0].text) : '')
        : type === 'listbox' ? '' : rich ? squash(el.innerText) : (el.value || ''),
      ...(rich ? {rich: true} : {}),
    });
  }
  // Choices drawn without inputs: radio buttons and tick boxes made of divs (role=radio,
  // role=checkbox) and yes/no shown as buttons that stay pressed (aria-pressed). One question
  // each, its choices numbered as a radio group's are.
  const on = o => o.getAttribute('aria-checked') === 'true' || o.getAttribute('aria-pressed') === 'true';
  for (const box of deep('[role=radiogroup], [role=group], fieldset')) {
    if (box.closest('header, nav, footer') || !visible(box)) continue;
    const opts = [...box.querySelectorAll('[role=radio], [role=checkbox], button[aria-pressed]')]
      .filter(o => !o.hasAttribute('data-rc') && o.parentElement.closest('[role=radiogroup], [role=group], fieldset') === box &&
        !o.querySelector('input') && visible(o));
    if (!opts.length) continue;
    const names = opts.map(o => squash(o.getAttribute('aria-label') || o.textContent));
    let label = text(box.querySelector(':scope > legend')) || squash(box.getAttribute('aria-label')) ||
      byIds(box.getAttribute('aria-labelledby'), box);
    if (!label) {
      let t = ' ' + wordsOf(box, null) + ' ';
      for (const said of names) t = t.split(said).join(' ');
      label = squash(t).replace(/^\*\s*|\s*\*$/g, '').slice(0, 300);
    }
    if (!label) continue;
    const id = n++;
    opts.forEach((o, i) => o.setAttribute('data-rc', id + ':' + i));
    out.push({id, type: 'radio', drawn: true, many: opts.every(o => o.getAttribute('role') === 'checkbox'),
              label, options: names, accepts: '',
              required: box.getAttribute('aria-required') === 'true' || /\*\s*$/.test(label),
              value: opts.filter(on).map(o => squash(o.textContent)).join(', ')});
  }
  // an icon's fallback text is never a question (Workable: "SVGs not supported by this browser")
  for (const f of out) if (f.label) f.label = squash(String(f.label).replace(ICONS, ' '));
  return out;
}"""


# ---------------------------------------------------------------- recipes


def builtin():
    return json.loads((skill_root() / "standards/portals.json").read_text("utf-8"))["portals"]


def site_of(host):
    labels = host.split(".")
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in TWO_LEVEL:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def portal_for(url):
    host = urlsplit(safe_url(url)).hostname
    for name, recipe in builtin().items():
        if any(host == s or host.endswith("." + s) for s in recipe["host_suffixes"]):
            return name, host, recipe
    return "generic", host, builtin()["generic"]


def recipe_path(folder, host):
    return Path(folder) / "portal_recipes" / f"{host}.json"


def load_learned(folder, host):
    if not folder:
        return {}
    path = recipe_path(folder, host)
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def shared_path(folder):
    return Path(folder) / "portal_recipes" / "_shared.json"


def load_shared(folder):
    """Button names the model taught on any site: tried on every site after the built-in ones."""
    try:
        return json.loads(shared_path(folder).read_text("utf-8")) if folder else {}
    except (OSError, ValueError):
        return {}


def merged(recipe, learned, shared=None):
    combined = dict(recipe)
    for key in ("start", "next", "submit"):
        seen = learned.get(key, [])
        combined[key] = list(dict.fromkeys(
            [*seen, *recipe[key], *((shared or {}).get(key) or [])]))
    return combined


def recipe_for(folder, url):
    """(portal, host, recipe) with everything learned so far folded in."""
    from . import formtypes  # noqa: PLC0415 - the platform database's buttons, after these

    portal, host, base = portal_for(url)
    recipe = merged(base, load_learned(folder, host), load_shared(folder))
    recipe["start"] = list(dict.fromkeys([*recipe["start"], *formtypes.starts(url)]))
    return portal, host, recipe


def _write_private(path, data):
    desktop.write_private(path, json.dumps(data, indent=2, sort_keys=True) + "\n")


def learn(folder, host, portal, trace, outcome):
    if not folder:
        return
    path = recipe_path(folder, host)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    data = load_learned(folder, host) or {"host": host, "portal": portal, "runs": 0, "successes": 0}
    data["runs"] += 1
    data["last_outcome"] = outcome
    data["updated"] = datetime.now(UTC).isoformat(timespec="seconds")
    if outcome == "submitted":
        data["successes"] += 1
        for key in ("start", "next", "submit"):
            labels = [label for label in trace.get(key, []) if label]
            data[key] = list(dict.fromkeys([*labels, *data.get(key, [])]))[:6]
        data["steps"] = trace.get("steps", [])
    # a button the model picked and that then did its job: from now on code finds it, here
    # (first in line) and on every other site (after the built-in names)
    shared = None
    for key in trace.get("proved", []):
        label = (trace.get("guided") or {}).get(key)
        if not label:
            continue
        data[key] = list(dict.fromkeys([label, *data.get(key, [])]))[:6]
        data.setdefault("taught", {})[key] = label
        shared = shared if shared is not None else load_shared(folder)
        shared[key] = list(dict.fromkeys([*(shared.get(key) or []), label]))[-40:]
    _write_private(path, data)
    if shared is not None:
        _write_private(shared_path(folder), shared)


def remember_start(folder, host, label, taught=False):
    """The button that opened a form in Visaly's browser: tried first on this site from now
    on. One the AI picked (`taught`) is also tried on every other site, after the built-in
    names, as the automatic sender's own picks are (learn)."""
    if not folder or not host or not label:
        return
    data = load_learned(folder, host) or {"host": host, "portal": portal_for(f"https://{host}/")[0],
                                          "runs": 0, "successes": 0}
    data["start"] = list(dict.fromkeys([label, *data.get("start", [])]))[:6]
    data["opened"] = data.get("opened", 0) + 1
    data["updated"] = datetime.now(UTC).isoformat(timespec="seconds")
    if taught:
        data.setdefault("taught", {})["start"] = label
        shared = load_shared(folder)
        shared["start"] = list(dict.fromkeys([*(shared.get("start") or []), label]))[-40:]
        _write_private(shared_path(folder), shared)
    _write_private(recipe_path(folder, host), data)


# ---------------------------------------------------------------- page helpers


def blockers(page, fields=None):
    title = page.title()
    if (
        ANTI_BOT.search(title)
        or page.locator(
            'iframe[title*="challenge" i], iframe[title*="verification" i], '
            'iframe[src*="recaptcha"], iframe[src*="hcaptcha"]'
        ).first.is_visible()
    ):
        raise ValueError("CAPTCHA: the portal asks for human verification.")
    if ACCOUNT_GATE.search(title) or any(f["type"] == "password" for f in fields or []):
        raise ValueError(
            "NEEDS_ACCOUNT: sign in once with `ja portal login --url <apply url>`; "
            "later runs reuse that browser session."
        )


DECLINE_COOKIES = """(accept) => {
  const sure = /^(decline all|reject all|refuse all|deny all|decline optional cookies|reject optional cookies|only necessary|necessary only|use necessary cookies only|reject non-essential|decline non-essential|reject all cookies|decline all cookies|accept only essential cookies|accept only necessary cookies|accept essential cookies|accept necessary cookies|allow necessary cookies only|allow essential cookies only|only accept necessary cookies|necessary cookies only|essential cookies only|continue without accepting|alle ablehnen|nur notwendige( cookies)?|nur essenzielle cookies|nur erforderliche cookies|tout refuser|refuser tout|continuer sans accepter|alles weigeren|alleen noodzakelijke? cookies|alleen noodzakelijk|rifiuta tutti|rechazar todo|rechazar todas)$/i;
  const maybe = /^(decline|reject|refuse|deny|ablehnen|refuser|weigeren|rifiuta|rechazar|recusar|rejeitar)$/i;
  const yes = /^(accept|accept all|accept all cookies|accept cookies|allow all|allow all cookies|allow cookies|i accept|agree|i agree|agree and close|accept (and|&) close|ok|okay|got it|i understand|understood|alle akzeptieren|akzeptieren|zustimmen|alle zulassen|einverstanden|tout accepter|accepter|j'accepte|accepter et fermer|alles accepteren|accepteren|akkoord|accetta|accetta tutti|accetto|aceptar|aceptar todo|aceptar todas|aceitar|aceitar todos)[.!]?$/i;
  const shown = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const about = (e) => { for (let n = e, i = 0; n && i < 7; n = n.parentElement, i++) {
      if (/cookie/i.test((n.innerText || '').slice(0, 1500) + n.id + n.className)) return true; } return false; };
  const all = (root, out = []) => { out.push(...root.querySelectorAll('button, [role=button], a'));
    for (const n of root.querySelectorAll('*')) if (n.shadowRoot) all(n.shadowRoot, out); return out; };
  const buttons = all(document).filter((e) => { const text = (e.innerText || '').trim();
    return text && text.length <= 45 && shown(e) && getComputedStyle(e).pointerEvents !== 'none'; });
  for (const e of buttons) {
    const text = (e.innerText || '').trim();
    if ((sure.test(text) || maybe.test(text)) && about(e)) { e.click(); return text; }
  }
  // a banner with no way to decline blocks the page until it is answered: accept it then,
  // after a few seconds in which a decline button could still have appeared ('' = wait)
  for (const e of buttons) {
    const text = (e.innerText || '').trim();
    if (yes.test(text) && about(e)) { if (!accept) return ''; e.click(); return text; }
  }
  // a banner that is still sliding in: its decline button exists but has no size yet
  for (const e of document.querySelectorAll('button, [role=button]')) {
    if (sure.test((e.textContent || '').trim()) && !shown(e)) return '';
  }
  return null;
}"""


COOKIE_BANNER = ("[data-ui^='cookie-consent'], #onetrust-banner-sdk, #CybotCookiebotDialog, "
                 "[id*='cookie-banner' i], [class*='cookie-banner' i], [aria-label*='cookie' i]")


def decline_cookies(page):
    """Answer a cookie banner, which left open covers the Apply button: its decline button
    when it has one; a banner that offers no way to decline is accepted, once it has had a
    few seconds to show a decline button. Returns the label pressed, or None."""
    try:
        for attempt in range(6):
            pressed = page.evaluate(DECLINE_COOKIES, attempt >= 2)
            if pressed:
                page.wait_for_timeout(500)
                return pressed
            if pressed is None and not page.locator(COOKIE_BANNER).count():
                return None
            page.wait_for_timeout(1000)  # the banner is there but not ready to be pressed
    except Exception:  # noqa: BLE001, S110 - no banner, or the page is still loading
        pass
    return None


WRITTEN = {"text", "email", "tel", "textarea", "file", "url"}
ROBOT_CHECK = re.compile(r"challenges\.cloudflare\.com|turnstile|hcaptcha|recaptcha|arkoselabs",
                         re.IGNORECASE)


def is_form(fields):
    """An application form has something to type or upload. A lone group of round buttons
    or a tick box (a feedback widget, a cookie choice) on a posting page is not one."""
    return any(field["type"] in WRITTEN for field in fields)


LOADING = ('[data-ui*="loader" i], [class*="loader" i], [class*="spinner" i], '
           '[aria-busy="true"], [role="progressbar"]')


def await_fields(page, seconds=12, loading=45):
    """After 'Apply now' a form can take a while to draw: wait until it has fields. While
    the page shows a loading sign the wait goes on, up to `loading` seconds in all."""
    for second in range(loading):
        try:
            if is_form(inspect(page)):
                return True
            busy = page.locator(LOADING).first.is_visible()
        except Exception:  # noqa: BLE001 - the page is still changing
            busy = True
        if second >= seconds and not busy:
            return False
        page.wait_for_timeout(1000)
    return False


def open_form(page, labels):
    """On a posting page whose form only appears after 'Apply now': press that button (it
    opens the form; nothing is sent). True when fillable fields are on the page."""
    for _ in range(2):
        try:
            if is_form(inspect(page)):
                return True
            decline_cookies(page)
            _label, control = button(page, labels, roles=("button", "link"), same_ok=True)
            if not control:
                return False
            try:
                control.click(timeout=10_000)
            except Exception:  # noqa: BLE001 - the form is already opening over the button
                pass
            settle(page)
            if await_fields(page):
                return True
        except Exception as error:  # noqa: BLE001 - leave the page as it is for the candidate
            open_form.why = f"{type(error).__name__}: {str(error)[:200]}"
            return False
    return is_form(inspect(page))


open_form.why = ""


def settle(page):
    try:
        page.wait_for_load_state("domcontentloaded", timeout=15_000)
        page.wait_for_load_state("networkidle", timeout=5_000)
    except Exception:  # noqa: BLE001, S110 - a busy page is still usable
        pass
    decline_cookies(page)


def button(page, labels, roles=("button",), same_ok=False):
    """Return (label, locator) for the first label with a visible control. Pages often show
    the same button twice (in the page and in a sticky bar): of several with one label, the
    only one inside a form or dialog is taken; `same_ok` (buttons that only open the form)
    takes the first. Otherwise several identical controls stop the run."""
    for label in labels:
        pattern = re.compile(rf"^\s*{re.escape(label)}\s*$", re.IGNORECASE)
        found = []
        for role in roles:
            found += [
                item for item in page.get_by_role(role, name=pattern).all() if item.is_visible()
            ]
        if len(found) == 1:
            return label, found[0]
        if len(found) > 1:
            for scope in ("form", "[role=dialog], dialog"):  # the form's own button first
                inside = [item for item in found
                          if item.evaluate(f"e => !!e.closest('{scope}')")]
                if len(inside) == 1:
                    return label, inside[0]
            if same_ok:
                return label, found[0]
            raise ValueError(f"FORM_AMBIGUOUS: several '{label}' controls are visible.")
    return None, None


def inspect(page):
    fields = page.evaluate(INSPECT)
    for field in fields:
        if field["type"] == "listbox":
            control = page.locator(f'[data-rc="{field["id"]}"]')
            control.click(timeout=5000)
            options = page.get_by_role("option")
            try:
                options.first.wait_for(state="visible", timeout=3000)
            except Exception:  # noqa: BLE001, S110 - an empty list stays empty
                pass
            field["options"] = [
                " ".join(item.inner_text().split()) for item in options.all() if item.is_visible()
            ]
            field["options"] = [
                o for o in field["options"] if o and not o.lower().startswith("select")
            ]
            page.keyboard.press("Escape")
        elif field["type"] == "file" and not re.search(
                r"resume|\bcv\b|cover|lebenslauf|curriculum|letter", field["label"], re.I):
            # the visible text is only the button ("Choose file"): the form names the upload
            # in an attribute or a separate heading (Workable)
            try:
                hints = page.locator(f'[data-rc="{field["id"]}"]').first.evaluate(
                    """el => [el.getAttribute('data-ui'),
                        ...(el.getAttribute('aria-labelledby') || '').split(/\\s+/)
                            .map(id => (document.getElementById(id) || {}).textContent),
                        el.getAttribute('aria-label'), el.name].filter(Boolean)""")
            except Exception:  # noqa: BLE001 - the label stays as it is
                hints = []
            for hint in hints:
                if re.search(r"resume|\bcv\b|cover|lebenslauf|curriculum", hint, re.I):
                    field["label"] = " ".join(hint.replace("_", " ").split())[:80]
                    break
    return fields


def upload_kind(field, fields, page_text):
    key = input_key(field["label"])
    if "cover" in key:
        return "letter"
    if re.search(r"\b(?:resume|cv|lebenslauf|curriculum)\b", key):
        return "cv"
    files = [f for f in fields if f["type"] == "file"]
    if len(files) == 1 and re.search(r"resume|\bcv\b|lebenslauf", page_text, re.IGNORECASE):
        return "cv"
    return None


def pick_document(field, kind, documents):
    accepted = field["accepts"].casefold()
    permits_pdf = not accepted or "pdf" in accepted or "*" in accepted
    permits_docx = "docx" in accepted or "word" in accepted
    if permits_pdf and f"{kind}.pdf" in documents:
        return documents[f"{kind}.pdf"]
    if permits_docx and f"{kind}.docx" in documents:
        return documents[f"{kind}.docx"]
    return None


def inner(field):
    """An optional input with no label of its own, only a name: the inside of a widget (an
    address box keeps 'city' and 'country' this way). The widget fills it; writing to it
    garbles what the widget shows, so it is left alone."""
    return bool(field.get("named")) and not field.get("required") and field["type"] != "file"


# Choices that say the same as an answer written another way. fill.js keeps the same lists
# (bestOption): change both together.
SAME = (
    ("yes", "y", "yes i do", "yes i am", "yes i will", "yes i have", "yes i can", "i do", "i am",
     "true"),
    ("no", "n", "no i do not", "no i don t", "no i am not", "no i will not", "no i won t",
     "no i have not", "no i cannot", "i do not", "i don t", "i am not", "false"),
    ("uk", "u k", "united kingdom", "great britain", "gb"),
    ("us", "u s", "usa", "u s a", "united states", "united states of america"),
    ("uae", "u a e", "united arab emirates"),
    ("prefer not to say", "prefer not to answer", "i prefer not to say", "i prefer not to answer",
     "decline to self identify", "i decline to self identify", "i don t wish to answer",
     "i do not wish to answer", "rather not say", "i d rather not say", "i would rather not say",
     "prefer not to disclose", "decline to answer", "i choose not to disclose"),
)
PLACEHOLDER = re.compile(
    r"^(please )?(select|choose|pick)\b|^no answer$|^none selected$|^bitte (wahlen|auswahlen)$"
    r"|^selectionnez|^choisissez|^selecciona|^seleziona|^kies\b"
)
NEGATION = {"not", "no", "never", "don", "doesn", "didn", "won", "wont", "cannot", "isn", "aren",
            "haven", "without", "nicht", "kein", "keine", "pas"}
LITTLE = {"the", "a", "an", "of", "and", "or", "to", "in", "i", "my", "for", "with", "is", "am",
          "are", "be", "s"}


def _placeholder(option):
    raw = str(option or "").strip()
    folded = input_key(raw)
    return not folded or raw[:2] in ("--", "—") or bool(PLACEHOLDER.search(folded))


def _same_group(text):
    return next((group for group in SAME if text in group), None)


def _polarity(text):
    group = _same_group(text)
    if group in (SAME[0], SAME[1]):
        return group[0]
    first = text.split(" ")[0] if text else ""
    return "yes" if first in ("yes", "y") else "no" if first in ("no", "n") else ""


def _negated(text):
    return bool(NEGATION & set(text.split())) or " can t" in f" {text}"


def _agree(answer, option):
    """Neither choice says the opposite of the answer: a "No" never picks "Yes, ...", and
    "I am authorised" never picks "I am not authorised"."""
    a, o = _polarity(answer), _polarity(option)
    return (not a or not o or a == o) and _negated(answer) == _negated(option)


def option_match(options, answer):
    """The choice that answers `answer`, as the form writes it, or None. In order: the same
    words; a synonym (Yes/"Yes, I do", UK/United Kingdom, the ways of preferring not to
    say); a choice that begins with the answer ("Yes" -> "Yes, I will require sponsorship")
    or that the answer begins with; most words in common. A one-word answer other than yes or
    no is never found inside a longer choice ("Male" never becomes "Female"), and a choice that
    says the opposite is never taken. Ties are left to the AI (None)."""
    want = input_key(str(answer or ""))
    if not want:
        return None
    choices = [(o, input_key(str(o))) for o in options or [] if not _placeholder(o)]
    for option, k in choices:
        if k == want:
            return option
    group = _same_group(want)
    if group:
        for option, k in choices:
            if k in group:
                return option
    variants = [want] + [v for v in (group or ()) if group not in (SAME[0], SAME[1]) and v != want]

    def unique(hits):
        hits = list(dict.fromkeys(hits))
        return hits[0] if len(hits) == 1 else None

    starts = [option for option, k in choices for v in variants
              if k.startswith(v + " ") and _agree(want, k)]
    if starts:
        return unique(starts)
    within = [option for option, k in choices
              if len(k.split()) <= 3 and want.startswith(k + " ") and _agree(want, k)]
    if within:
        return unique(within)
    if len(want.split()) < 2:
        return None
    mine = set(want.split()) - LITTLE
    if not mine:
        return None
    scored = []
    for option, k in choices:
        theirs = set(k.split()) - LITTLE
        common = len(mine & theirs)
        if not common or not _agree(want, k):
            continue
        score = common / len(mine | theirs)
        if mine <= theirs or score >= 0.6:
            scored.append((score, option))
    if not scored:
        return None
    scored.sort(key=lambda pair: -pair[0])
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        return None
    return scored[0][1]


def plan_step(fields, answers, documents, page_text):
    """Decide what to do with each control. Returns (items, missing_required_labels)."""
    if callable(answers):
        visible = [
            {**f, "type": "select" if f["type"] in ("radio", "listbox") else f["type"]}
            for f in fields
            if f["type"] in FILLABLE - {"file"} and not inner(f)
        ]
        answers = answers(visible) if visible else {}
    indexed = {input_key(label): str(value).strip() for label, value in (answers or {}).items()}
    items, missing = [], []
    for field in fields:
        kind, key = field["type"], input_key(field["label"])
        item = {**field, "status": "unanswered"}
        if kind == "file":
            wanted = upload_kind(field, fields, page_text)
            record = pick_document(field, wanted, documents) if wanted else None
            if record:
                item.update(status="upload", document=record)
        elif kind in FILLABLE and key in indexed and indexed[key] and not inner(field):
            value = indexed[key]
            if kind in ("radio", "listbox", "select") and field["options"]:
                value = option_match(field["options"], value)  # the form's own words
            if not value or kind == "checkbox" and value.casefold() not in CHECKED:
                pass
            else:
                item.update(status="answer", value=value)
        elif field.get("value"):
            item["status"] = "prefilled"
        if field.get("required") and item["status"] == "unanswered":
            missing.append(field["label"] or kind)
        items.append(item)
    return items, missing


def verify_file(document):
    path = Path(document["file"])
    if (
        not path.is_file()
        or path.is_symlink()
        or hashlib.sha256(path.read_bytes()).hexdigest() != document["sha256"]
    ):
        raise ValueError("APP_DOCS_MATCH: a generated document changed.")
    return path


def fill(page, items):
    for item in items:
        status, kind = item["status"], item["type"]
        if status not in ("answer", "upload"):
            continue
        if kind == "radio":
            index = next(
                i
                for i, option in enumerate(item["options"])
                if input_key(option) == input_key(item["value"])
            )
            target = page.locator(f'[data-rc="{item["id"]}:{index}"]')
            try:
                target.check(timeout=5000)
            except Exception:  # noqa: BLE001 - styled radios hide the input; click its label
                target.check(timeout=5000, force=True)
            continue
        control = page.locator(f'[data-rc="{item["id"]}"]')
        if status == "upload":
            control.set_input_files(naming.upload(verify_file(item["document"])), timeout=10_000)
        elif kind == "select":
            option = next(o for o in item["options"] if input_key(o) == input_key(item["value"]))
            control.select_option(label=option, timeout=5000)
        elif kind == "checkbox":
            control.check(timeout=5000)
        elif kind == "listbox":
            control.click(timeout=5000)
            option = next(o for o in item["options"] if input_key(o) == input_key(item["value"]))
            page.get_by_role("option", name=option, exact=True).first.click(timeout=5000)
        else:
            control.fill(item["value"], timeout=5000)


def fingerprint(page, fields):
    return (page.url, tuple(sorted((f["type"], f.get("label", "")) for f in fields)))


def receipt(page):
    for pattern in (RECEIPT, MORE_RECEIPTS):
        found = page.get_by_text(pattern).first
        if found.is_visible():
            return " ".join(found.inner_text().split())[:500]
    return None


def validation_message(page):
    texts = []
    for node in page.locator(VALIDATION).all()[:6]:
        try:
            if node.is_visible():
                value = " ".join(node.inner_text().split())
                if value:
                    texts.append(value)
        except Exception:  # noqa: BLE001, S112
            continue
    return "; ".join(dict.fromkeys(texts))[:200]


# ---------------------------------------------------------------- the walk


found = {"form_url": None}  # set by a walk: the address at which the form itself was found


advisor = None  # set by the caller: (looking_for, controls, context) -> {"label", "kind"} or None
AVOID = re.compile(  # never offered to the model, so never pressed on its word
    r"sign.?in|log.?in|sign.?up|register|account|linkedin|indeed|google|facebook|apple|seek|"
    r"xing|draft|save for|share|refer|back|previous|cancel|close|delete|remove|withdraw|"
    r"cookie|accept|decline|reject|privacy|terms|upload|attach|browse|choose|add another|"
    r"search|menu|language|"
    r"inlog|anmeld|einlog|registrier|connexion|connecter|inscri|iniciar ses|acceder|accedi|"
    r"zur.ck|terug|retour|volver|indietro|abbrechen|annuler|annuleren|cancelar", re.IGNORECASE)
CONTROLS = r"""(links) => {
  const squash = s => (s || '').replace(/\s+/g, ' ').trim();
  const seen = new Set(); const out = [];
  const selector = 'button, [role=button], input[type=submit], input[type=button]' +
    (links ? ', a[href], [role=link]' : '');
  for (const el of document.querySelectorAll(selector)) {
    const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    if (!(r.width > 0 && r.height > 0) || s.visibility === 'hidden' || s.display === 'none') continue;
    const t = squash(el.getAttribute('aria-label') || el.innerText || el.value);
    if (!t || t.length > 60 || seen.has(t.toLowerCase())) continue;
    seen.add(t.toLowerCase()); out.push(t);
    if (out.length >= 120) break;
  }
  return out;
}"""


def guided(page, looking_for, trace):
    """No known button name matched: ask the model, once, which visible control it is.

    `looking_for` is "start" (opens the form) or "advance" (next step or the final send).
    Returns (label, control, kind) or None. The choice is kept in trace["guided"]; once the
    click has proved right it is saved by learn(), so the next run needs no model at all."""
    limit = 1 if looking_for == "start" else 2
    if not advisor or trace["asked"].count(looking_for) >= limit:
        return None
    trace["asked"].append(looking_for)
    try:
        controls = [text for text in page.evaluate(CONTROLS, looking_for == "start")
                    if not AVOID.search(text)][:50]
    except Exception:  # noqa: BLE001 - the page is mid-navigation
        return None
    if not controls:
        return None
    stage.say("Asking the AI which button to press")
    pick = advisor(looking_for, controls,
                   {"title": page.title()[:120], "site": urlsplit(page.url).hostname}) or {}
    label = pick.get("label")
    if label not in controls:
        return None
    kind = "start" if looking_for == "start" else "next" if pick.get("kind") == "next" else "submit"
    _, control = button(page, [label], roles=("button", "link") if kind == "start" else ("button",),
                        same_ok=kind == "start")
    if not control:
        return None
    trace["guided"][kind] = label
    return label, control, kind


def walk(page, package, answers, begin, recipe, *, permitted=None, wait_receipt=30_000,
         trace=None):
    """Fill and submit a multi-step form on an already opened page.

    Returns (observation, trace). Raises ValueError with a REASON: prefix to park.
    """
    documents = {record["file"].rsplit("/", 1)[-1]: record for record in package["documents"]}
    found["form_url"] = None
    trace = {} if trace is None else trace  # the caller's dict: kept even when the walk stops
    trace.update(start=[], next=[], submit=[], steps=[], guided={}, proved=[], asked=[])
    stage.say("Finding the application form")
    blockers(page)
    for _ in range(3):
        fields = inspect(page)
        blockers(page, fields)
        if is_form(fields):
            break
        label, control = button(page, recipe["start"], roles=("button", "link"), same_ok=True)
        for _wait in range(20):  # a slow page draws its Apply button late: look for a while
            if control:
                break
            page.wait_for_timeout(1000)
            fields = inspect(page)
            if is_form(fields):
                break
            label, control = button(page, recipe["start"], roles=("button", "link"),
                                    same_ok=True)
        if is_form(fields):
            break
        if not control:
            pick = guided(page, "start", trace)
            if not pick:
                raise ValueError("FORM_UNAVAILABLE: no application form or Apply button found.")
            label, control = pick[:2]
        trace["start"].append(label)
        decline_cookies(page)  # a banner that came late would cover the button
        try:
            control.click(timeout=10_000)
        except Exception as error:  # noqa: BLE001 - only a browser timeout is expected here
            if isinstance(error, ValueError) or not await_fields(page):
                raise  # not the form opening over the button
        settle(page)
        await_fields(page)
    else:
        raise ValueError("FORM_UNAVAILABLE: the Apply buttons did not open a form.")
    if trace["guided"].get("start"):
        trace["proved"].append("start")  # the button the model picked did open the form
    found["form_url"] = page.url  # where the form itself is, for opening it directly later

    reviewed = []
    for _step in range(MAX_STEPS):
        blockers(page, fields)
        if receipt(page):
            raise ValueError("RECONCILE: a confirmation is visible before submitting.")
        page_text = page.locator("body").inner_text()[:20_000]
        stage.say("Working out the answers")
        items, missing = plan_step(fields, answers, documents, page_text)
        if missing:
            raise ValueError("FORM_INCOMPLETE: " + "; ".join(missing)[:200])
        stage.say("Filling in the form and attaching your CV")
        fill(page, items)
        reviewed.append(
            {
                "url": page.url,
                "fields": [{k: v for k, v in item.items() if k not in ("id",)} for item in items],
            }
        )
        trace["steps"].append([item.get("label", "") for item in items][:40])
        next_label, next_control = button(page, recipe["next"])
        submit_label = submit_control = None
        if not next_control:
            submit_label, submit_control = button(page, recipe["submit"])
            if not submit_control:
                pick = guided(page, "advance", trace)
                if pick and pick[2] == "next":
                    next_label, next_control = pick[:2]
                elif pick:
                    submit_label, submit_control = pick[:2]
        if next_control:
            before = fingerprint(page, fields)
            trace["next"].append(next_label)
            next_control.click(timeout=10_000)
            settle(page)
            fields = inspect(page)
            if fingerprint(page, fields) == before:
                message = validation_message(page)
                raise ValueError(
                    "FORM_VALIDATION: " + (message or "the step did not advance after Next.")
                )
            if next_label == trace["guided"].get("next") and "next" not in trace["proved"]:
                trace["proved"].append("next")
                recipe = {**recipe, "next": [next_label, *recipe["next"]]}  # later steps: by code
            continue
        if not submit_control:
            raise ValueError("FORM_AMBIGUOUS: no Next or Submit control on this step.")
        for _ in range(20):  # an upload still being read keeps Submit greyed out for a while
            if submit_control.is_enabled():
                break
            page.wait_for_timeout(1000)
        else:
            message = validation_message(page)
            raise ValueError("FORM_INCOMPLETE: the Submit control is disabled"
                             + (f" ({message})." if message else "."))
        action = submit_control.evaluate("b => (b.form && b.form.action) || ''")
        if permitted and action and not permitted(action):
            raise ValueError("FORM_DESTINATION: the form sends to another site.")
        if recipe.get("robot_check"):
            if submit_label == trace["guided"].get("submit"):
                trace["proved"].append("submit")  # found and ready; a person presses it
            # the form is filled and every answer is kept; a person presses Submit
            raise ValueError(
                "CAPTCHA_REFUSED_OWN: this employer's form checks for robots when Submit is "
                "pressed, so Visaly filled it in and did not press it. Nothing was sent.")
        trace["submit"].append(submit_label)
        begin(digest({"application_id": package["application_id"], "steps": reviewed}))
        stage.say("Pressing Submit and waiting for the employer's confirmation")
        replies, said = [], ""
        page.on("response", lambda r: replies.append(r) if r.request.method in (
            "POST", "PUT") else None)
        submit_control.click(timeout=10_000)
        deadline = time.monotonic() + wait_receipt / 1000
        while time.monotonic() < deadline:
            settle(page)
            observed = receipt(page)
            if observed:
                if submit_label == trace["guided"].get("submit"):
                    trace["proved"].append("submit")
                return observed, trace
            try:  # a message that shows only for a moment (a toast, an error line)
                said = validation_message(page) or " ".join(
                    page.locator('[role="alert"], [role="status"], [class*="toast" i]')
                    .first.inner_text(timeout=300).split())[:300] or said
            except Exception:  # noqa: BLE001, S110 - nothing is showing
                pass
            page.wait_for_timeout(500)
        stopped = getattr(permitted, "blocked", None) or []
        if not replies and any(ROBOT_CHECK.search(target) for target in stopped):
            # the page asked for a robot check instead of sending anything
            raise ValueError("CAPTCHA_REFUSED_OWN: the form asked for a robot check when Submit was "
                             "pressed. Nothing was sent.")
        # no confirmation seen: keep what the page shows, so the stop can be read afterwards
        try:
            if package.get("after_screenshot"):
                page.screenshot(path=package["after_screenshot"], full_page=True, timeout=8_000)
                Path(package["after_screenshot"]).chmod(0o600)
            if package.get("after_text"):
                text = " ".join(page.locator("body").inner_text(timeout=3_000).split())[:1500]
                message = validation_message(page) or said
                lines = []
                for reply in replies[-8:]:  # the site's own answers to the send
                    try:
                        body = " ".join(reply.text().split())[:300]
                    except Exception:  # noqa: BLE001
                        body = "(no body)"
                    lines.append(f"REPLY {reply.status} {reply.url[:120]} {body}")
                stopped = getattr(permitted, "blocked", None) or []
                if stopped:
                    lines.append("STOPPED BY VISALY'S GUARD: " + "; ".join(stopped[-12:]))
                Path(package["after_text"]).write_text(
                    (f"THE FORM SAID: {message}\n\n" if message else "")
                    + ("\n".join(lines) + "\n\n" if lines else "") + text, "utf-8")
                Path(package["after_text"]).chmod(0o600)
        except Exception:  # noqa: BLE001, S110 - evidence, not a condition
            pass
        return None, trace
    raise ValueError(f"FORM_TOO_LONG: more than {MAX_STEPS} steps.")


# ---------------------------------------------------------------- browser session


def profile_dir(folder, portal, host):
    return Path(folder) / "browser" / (portal if portal != "generic" else host)


def guard(url, recipe):
    host = urlsplit(url).hostname
    allowed = {site_of(host), *recipe["post_suffixes"]}

    def permitted(target):
        name = urlsplit(target).hostname or ""
        return any(name == s or name.endswith("." + s) for s in allowed)

    def enforce(route):
        request = route.request
        if permitted(request.url) or (
            request.method == "GET" and not request.is_navigation_request()
        ):
            route.fallback()
        else:
            enforce.blocked.append(f"{request.method} {request.url[:140]}")
            if os.environ.get("VISALY_FORM_DEBUG"):
                print("guard blocked", enforce.blocked[-1], flush=True)
            route.abort()

    enforce.blocked = []  # what the guard stopped: the first thing to check after a stop
    permitted.blocked = enforce.blocked
    return enforce, permitted


def route_generic(package, answers, approved, executable, begin, finish, *, setup=None):
    """Submit through the generic walker. Auto mode only (review digests cover one page)."""
    if approved is not None:
        raise ValueError("REVIEW_ONLY: multi-step portals submit only in auto mode.")
    url = package.get("apply_url")
    if not url:
        raise ValueError("A verified application URL is required.")
    folder = package.get("candidate_folder")
    portal, host, recipe = recipe_for(folder, url)
    from playwright.sync_api import Error, sync_playwright

    attempted = {"value": False}

    def mark(review_digest):
        begin(review_digest)
        attempted["value"] = True

    observation, trace, outcome = None, {}, "parked"
    try:
        with sync_playwright() as driver:
            session = profile_dir(folder, portal, host) if folder else None
            options = {"executable_path": executable, "chromium_sandbox": True, "timeout": 20_000}
            if session and session.is_dir():
                context = driver.chromium.launch_persistent_context(session, **options)
                browser = None
            else:
                browser = driver.chromium.launch(**options)
                context = browser.new_context()
            try:
                if setup:
                    setup(context)  # tests serve a fake portal; registered before the guard
                enforce, permitted = guard(url, recipe)
                context.route("**/*", enforce)
                page = context.new_page()
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=30_000)
                except Error as error:  # a heavy job page on a busy Mac: one longer try
                    if "Timeout" not in str(error):
                        raise
                    try:
                        page.goto(url, wait_until="domcontentloaded", timeout=75_000)
                    except Error as slow:  # still loading: carry on once the page has begun
                        if "Timeout" not in str(slow) or not page.url.startswith("https://"):
                            raise
                if not permitted(page.url):
                    raise ValueError("The vacancy redirected outside its application site.")
                settle(page)
                observation, _ = walk(page, package, answers, mark, recipe, permitted=permitted,
                                      trace=trace)
                outcome = "submitted" if observation else "uncertain"
            finally:
                context.close()
                if browser:
                    browser.close()
    except ValueError as error:
        learn(folder, host, portal, trace, str(error).split(":", 1)[0])
        if not attempted["value"] or str(error).startswith("CAPTCHA_REFUSED"):
            raise  # nothing was sent: this is a stop, not an unconfirmed send
    except Error as error:
        learn(folder, host, portal, trace, "BROWSER_ERROR")
        if not attempted["value"]:
            raise ValueError(
                f"Portal run could not finish: {str(error).splitlines()[0]}"
            ) from error
    else:
        learn(folder, host, portal, trace, outcome)
    return finish(observation)


def login(folder, url, executable=None):
    """Open a visible browser with the portal's saved session so the candidate can sign in.

    Rolecraft never sees or stores the password; it only reuses the browser profile.
    """
    portal, host, _ = portal_for(url)
    session = profile_dir(folder, portal, host)
    session.mkdir(mode=0o700, parents=True, exist_ok=True)
    from playwright.sync_api import sync_playwright

    with sync_playwright() as driver:
        context = driver.chromium.launch_persistent_context(
            session, headless=False, executable_path=executable, chromium_sandbox=True
        )
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(safe_url(url), wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_event("close", timeout=0)
        context.close()
    return {"portal": portal, "host": host, "session": str(session)}
