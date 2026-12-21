import hashlib
import re
import time
from pathlib import Path
from unicodedata import combining, normalize
from urllib.parse import urlsplit

from . import naming, stage
from .discovery import safe_url
from .inputs import digest

VENDORS = {
    "greenhouse": {
        "boards.greenhouse.io",
        "job-boards.greenhouse.io",
        "boards.eu.greenhouse.io",
        "job-boards.eu.greenhouse.io",
    },
    "lever": {"jobs.lever.co", "jobs.eu.lever.co"},
    "ashby": {"jobs.ashbyhq.com"},
}
INPUT_TYPES = {
    "text", "email", "tel", "url", "search", "number", "textarea", "select", "checkbox",
    "combobox",  # a typed dropdown (React Select and similar): pick one of its options
    "radio",  # a group of round buttons, one question
}
CHECKED = {"yes", "true", "checked"}
KNOWN_UPLOADS = {
    "resume": "cv",
    "cv": "cv",
    "resume cv": "cv",
    "cv resume": "cv",
    "cover letter": "letter",
    "curriculum vitae": "cv", "your cv": "cv", "your resume": "cv", "upload cv": "cv",
    "upload resume": "cv", "attach cv": "cv", "attach resume": "cv", "upload your cv": "cv",
    "upload your resume": "cv", "resume or cv": "cv", "cv or resume": "cv",
    "cover letter optional": "letter", "cover_letter": "letter", "upload cover letter": "letter",
    "attach cover letter": "letter",
}
LABEL_JUNK = re.compile(r"[^\w ]|\brequired\b", re.IGNORECASE)
ANTI_BOT = re.compile("captcha|verify you are human|security check", re.IGNORECASE)
ACCOUNT_GATE = re.compile(
    "sign in to apply|create an account to apply|authentication required", re.IGNORECASE
)



def open_page(page, url):
    """Open the employer's page; a slow first load gets one more, longer try."""
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=20_000)
    except Exception as error:  # noqa: BLE001 - Playwright's own timeout class
        if "Timeout" not in str(error):
            raise
        page.goto(url, wait_until="domcontentloaded", timeout=60_000)

def portal_vendor(url):
    host = urlsplit(safe_url(url)).hostname
    for vendor, hosts in VENDORS.items():
        if host in hosts:
            return vendor
    raise ValueError("This application portal requires manual review.")


def input_key(label):
    folded = "".join(char for char in normalize("NFKD", label.casefold()) if not combining(char))
    return " ".join(LABEL_JUNK.sub(" ", folded).split())


def inspect_controls(page, allow_formless=False):
    from playwright.sync_api import TimeoutError

    if (
        ANTI_BOT.search(page.title())
        or page.locator(
            'iframe[title*="challenge" i], iframe[title*="verification" i]',
        ).first.is_visible()
    ):
        raise ValueError("CAPTCHA: complete the portal's verification in a normal browser session.")
    if ACCOUNT_GATE.search(page.title()):
        raise ValueError("NEEDS_ACCOUNT: sign in through the employer portal.")
    if allow_formless:  # script-built forms (Ashby) can take a while to appear on a busy Mac
        try:
            # any field a person could type in: the first email box on a page can be a
            # hidden one (a newsletter sign-up, a copy of the form for another screen size)
            page.locator(
                'input[type="email"]:visible, input[name*="email" i]:visible, '
                'input[type="text"]:visible, textarea:visible').first.wait_for(
                state="visible", timeout=30_000)
        except TimeoutError as error:
            raise ValueError(
                "FORM_UNAVAILABLE: the application form did not load within 30 seconds."
            ) from error
    candidate = page.locator("form").filter(
        has=page.locator(
            'input[name="email"], input[type="email"], input[type="file"]',
        )
    )
    try:
        candidate.first.wait_for(state="visible", timeout=2_000 if allow_formless else 7_000)
    except TimeoutError as error:
        if not allow_formless:
            raise ValueError(
                "FORM_UNAVAILABLE: open the vacancy's application form manually."
            ) from error
        # Some portals (Ashby) render the application without a <form> element: take the
        # innermost section that holds the email field, a file upload and the Submit button.
        candidate = (
            page.locator("div, section, main")
            .filter(has=page.locator('input[type="email"], input[name*="email" i]'))
            .filter(has=page.locator('input[type="file"]'))
            .filter(has=page.get_by_role("button", name=re.compile(r"^submit", re.I)))
        )
        if candidate.count() == 0:
            raise ValueError(
                "FORM_UNAVAILABLE: the page has no form with an email field, a CV upload and "
                "a Submit button."
            ) from error
        candidate = candidate.last
    if candidate.count() != 1:
        raise ValueError("FORM_AMBIGUOUS: review the application form manually.")
    # Tag the form: it is found by its fields, and some fields (file inputs) disappear once used.
    candidate.first.evaluate("element => element.setAttribute('data-rc-form', '1')")
    form = page.locator('[data-rc-form="1"]').first
    locator = form.locator("input, select, textarea")
    # Number the fields once: opening a dropdown adds inputs and would shift positions.
    count = locator.evaluate_all(
        "els => els.map((e, i) => { e.setAttribute('data-rc-index', String(i)); return i; }).length")
    inputs, radios = [], {}
    for index in range(count):
        field = form.locator(f'[data-rc-index="{index}"]').first
        data = field.evaluate("""element => { const box = element.closest(
                '[data-field-path], fieldset, [role="radiogroup"], [role="group"]');
            const head = box && box.querySelector('label, legend');
            const question = head && !head.contains(element) && !(element.type === 'radio'
                && head.htmlFor === element.id) ? head.textContent : '';
            return {
            question: element.type === 'radio' ? (question
                || (document.getElementById(box && box.getAttribute('aria-labelledby') || '') || {}).textContent || '') : '',
            box: box ? (box.getAttribute('data-field-path') || box.id || '') : '',
            yesno: element.type === 'checkbox' && element.parentElement
                ? [...element.parentElement.querySelectorAll(':scope > button[aria-pressed]')]
                    .map(b => b.textContent.trim()) : [],
            starred: !!(head && (/required/i.test(head.className) || /\\*\\s*$/.test(head.textContent))),
            proxy: element.getAttribute('aria-hidden') === 'true' && element.tabIndex < 0
                && element.type !== 'file' && element.type !== 'radio',
            id: element.id || '',
            group: element.type === 'checkbox' || element.type === 'radio'
                ? (element.name || element.closest('fieldset')?.id || '') : '',
            type: element.getAttribute('role') === 'combobox' ? 'combobox'
                : element.tagName === 'INPUT' ? element.type : element.tagName.toLowerCase(),
            label: [...(element.labels || [])].map(label => {
                const copy = label.cloneNode(true);
                copy.querySelectorAll('input, select, textarea, option, svg').forEach(node => node.remove());
                return copy.textContent;
            }).join(' ') ||
                element.getAttribute('aria-label') ||
                (document.getElementById(element.getAttribute('aria-labelledby') || '') || {}).textContent ||
                (box && box.querySelector('label, legend') || {}).textContent ||
                element.getAttribute('placeholder') ||
                element.getAttribute('name') || '',
            required: element.required || element.getAttribute('aria-required') === 'true',
            disabled: element.disabled,
            maxlength: element.maxLength > 0 ? element.maxLength : null,
            readOnly: element.readOnly || false,
            accepts: element.getAttribute('accept') || '',
            options: element.tagName === 'SELECT'
                ? [...element.options].filter(option => option.value !== '')
                    .map(option => option.text.trim())
                : [],
        }; }""")
        if (
            data.pop("proxy")  # a hidden helper that mirrors a dropdown's choice
            or data["disabled"]
            or data["readOnly"]
            or data["type"] in {"hidden", "submit", "button", "reset"}
        ):
            continue
        question, box, starred = data.pop("question"), data.pop("box"), data.pop("starred")
        yesno = data.pop("yesno")
        if len(yesno) >= 2:  # Yes/No buttons over a hidden checkbox: one choice question
            data.update(type="radio", options=yesno, buttons=True, group="",
                        label=" ".join(data["label"].split()),
                        required=data["required"] or starred)
            inputs.append({"index": index, **data})
            continue
        if data["type"] == "radio":  # one question per group of round buttons
            data["label"] = " ".join(data["label"].split())
            key = box or data["group"] or question
            group = radios.setdefault(key, {
                "index": index, "id": "", "group": "", "type": "radio",
                "label": " ".join(question.split()) or key, "required": False,
                "disabled": False, "readOnly": False, "accepts": "", "options": [],
                "choices": {}})
            group["required"] = group["required"] or data["required"] or starred
            group["options"].append(data["label"])
            group["choices"][data["label"]] = index
            continue
        if starred and data["type"] != "checkbox":
            data["required"] = True
        if data["type"] != "file" and not field.is_visible():
            continue
        data["label"] = " ".join(data["label"].split())
        if data["type"] == "file" and re.fullmatch(
                r"(attach|upload|choose( a)? file|browse|select file|add file)s?", data["label"],
                re.IGNORECASE):
            # the visible label is the button ("Attach"): name the upload by what it is for
            data["label"] = field.evaluate("""el => {
                const group = el.closest('[class*="file-upload"], fieldset, [role="group"], div');
                const named = el.id || el.name || '';
                let n = el, text = '';
                while (n && !text) { n = n.parentElement;
                    const head = n && n.querySelector('label:not([for="' + el.id + '"]), legend, [class*="label"]');
                    text = head && !head.contains(el) ? head.textContent : ''; }
                return (named || text || '').trim();
            }""")
            data["label"] = " ".join(data["label"].replace("_", " ").split())
        if data["type"] == "file" and input_key(data["label"]) not in KNOWN_UPLOADS:
            # forms that name the upload only in an attribute or a separate heading (Workable)
            for hint in field.evaluate("""el => [el.getAttribute('data-ui'),
                    ...(el.getAttribute('aria-labelledby') || '').split(/\\s+/)
                        .map(id => (document.getElementById(id) || {}).textContent),
                    el.getAttribute('aria-label'), el.name].filter(Boolean)"""):
                if input_key(hint.replace("_", " ")) in KNOWN_UPLOADS:
                    data["label"] = " ".join(hint.replace("_", " ").split())
                    break
        if data["type"] == "combobox":
            data["options"] = combobox_options(field)
        inputs.append({"index": index, **data})
    for group in radios.values():
        if group["options"]:
            inputs.append(group)
    inputs.sort(key=lambda item: item["index"])
    return form, inputs


OWN_OPTIONS = """(el, mark) => {
    const id = el.getAttribute('aria-controls');
    const root = id && document.getElementById(id);
    const options = root ? [...root.querySelectorAll('[role=option]')] : [];
    document.querySelectorAll('[data-rc-option]').forEach(o => o.removeAttribute('data-rc-option'));
    return options.map((o, i) => { if (mark) o.setAttribute('data-rc-option', String(i));
                                   return o.innerText.replace(/\\s+/g, ' ').trim(); });
}"""


def _close(field):
    field.page.keyboard.press("Escape")
    field.evaluate("el => el.blur()")
    field.page.wait_for_timeout(150)


def _open(field):
    """Open a typed dropdown with a real click on its outer box (React Select ignores
    synthetic events and opens on the box, not the inner input)."""
    page = field.page
    field.scroll_into_view_if_needed(timeout=5000)
    box = page.locator('[class*="select__control"]').filter(has=field)
    target = box.first if box.count() == 1 else field
    for _ in range(10):  # the page ignores clicks until its scripts have started
        target.click(timeout=5000)
        page.wait_for_timeout(350)
        if field.get_attribute("aria-expanded") == "true":
            return True
        page.keyboard.press("Escape")
        page.wait_for_timeout(700)
    return False


def combobox_options(field):
    """The choices of a typed dropdown, read from its own menu. Search-as-you-type dropdowns
    (a city lookup) show none until something is typed: those return []."""
    try:
        _open(field)
        options = field.evaluate(OWN_OPTIONS, False)[:300] if field.get_attribute(
            "aria-expanded") == "true" else []
        _close(field)
        return [o for o in options if o and not o.casefold().startswith("no options")]
    except Exception:  # noqa: BLE001 - an unreadable dropdown is answered as free text
        return []


def choose_option(field, value):
    """Pick `value` in a typed dropdown, typing it first so long lists and lookups narrow."""
    page = field.page
    _open(field)
    field.type(value[:60], delay=30, timeout=10_000)
    texts = []
    for _ in range(40):  # lookups answer over the network (up to 12 s)
        page.wait_for_timeout(300)
        texts = field.evaluate(OWN_OPTIONS, True)
        if texts and not texts[0].casefold().startswith(("no options", "loading")):
            break
    texts = [t for t in texts if t]
    if not texts or texts[0].casefold().startswith(("no options", "loading")):
        _close(field)
        raise ValueError(f"The dropdown has no option for “{value}”.")
    wanted = value.casefold()
    pick = next((i for i, t in enumerate(texts) if t.casefold() == wanted), None)
    if pick is None:
        pick = next((i for i, t in enumerate(texts) if t.casefold().startswith(wanted)), 0)
    page.locator(f'[data-rc-option="{pick}"]').click(timeout=5000)
    page.wait_for_timeout(300)
    page.keyboard.press("Escape")  # leave no menu open over the next field


def proposed_fields(fields, answers, documents):
    if not isinstance(answers, dict):
        raise TypeError("Reviewed answers must map exact form labels to text values.")
    indexed = {}
    for label, value in answers.items():
        key = input_key(label)
        if not key or key in indexed or not isinstance(value, str) or not value.strip():
            raise ValueError("Form answers require unique labels and nonempty text values.")
        indexed[key] = value.strip()
    repeated = {}
    for field in fields:
        key = input_key(field["label"])
        repeated[key] = repeated.get(key, 0) + 1
    reviewed = []
    for field in fields:
        key, kind = input_key(field["label"]), field["type"]
        item = {**field, "status": "unanswered"}
        if repeated[key] > 1 or kind not in INPUT_TYPES | {"file"}:
            item["status"] = "manual"
        elif kind == "file":
            name = KNOWN_UPLOADS.get(key)
            if name:
                accepted = field["accepts"].casefold()
                permits_pdf = not accepted or "pdf" in accepted or "*" in accepted
                permits_docx = "docx" in accepted or "word" in accepted
                suffix = ".pdf" if permits_pdf else ".docx"
                if permits_pdf or permits_docx:
                    record = documents.get(name + suffix)
                    if record:
                        item.update(status="upload", document=record)
        elif key in indexed:
            if kind == "checkbox" and indexed[key].casefold() not in CHECKED:
                item["status"] = "unanswered"
            else:
                item.update(status="answer", value=indexed[key])
        reviewed.append(item)
    return reviewed


def prepare_review(page, package, answers, allow_formless=False):
    """`answers` is a {label: value} dict, or a callable that builds one from the live fields."""
    form, fields = inspect_controls(page, allow_formless)
    if callable(answers):
        answers = answers(fields)
    documents = {record["file"].rsplit("/", 1)[-1]: record for record in package["documents"]}
    review = proposed_fields(fields, answers, documents)
    # a group of checkboxes counts as answered once any one of them is ticked
    ticked = {f.get("group") for f in review if f.get("group") and f["status"] == "answer"}
    missing = [
        field["label"]
        for field in review
        if field["required"] and field["status"] not in {"answer", "upload"}
        and not (field.get("group") and field["group"] in ticked)
    ]
    record = {
        "application_id": package["application_id"],
        "portal": page.url,
        "fields": review,
        "missing_required_fields": missing,
    }
    return form, record


def review_application(package, answers, executable):
    url = package.get("apply_url")
    if not url:
        raise ValueError("Import and verify the employer's application URL first.")
    vendor = portal_vendor(url)
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError as error:
        raise ValueError(
            "Install Rolecraft's render dependencies before reviewing portal forms."
        ) from error
    try:
        with sync_playwright() as driver:
            driver_args = {
                "chromium_sandbox": True,
                "executable_path": executable,
                "timeout": 20_000,
            }
            with driver.chromium.launch(**driver_args) as browser:
                page = browser.new_page()
                open_page(page, url)
                if portal_vendor(page.url) != vendor:
                    raise ValueError("The vacancy redirected outside its application provider.")
                _, reviewed = prepare_review(page, package, answers, allow_formless=vendor == "ashby")
    except Error as error:
        raise ValueError(f"Portal review could not finish: {str(error).splitlines()[0]}") from error
    return {**reviewed, "vendor": vendor, "review_digest": digest(reviewed)}


RECEIPT = re.compile(
    r"thank(?:s| you) for (?:applying|your application|your interest)|"
    r"application (?:has been |was )?(?:successfully )?(?:submitted|sent)|"
    r"we (?:have )?received your application|application (?:has been )?received",
    re.IGNORECASE,
)
SUBMIT_LABEL = re.compile(
    r"^(?:submit(?: my)? application|apply|send application|submit)$", re.IGNORECASE
)
VENDOR_POST_HOSTS = {
    "greenhouse": {
        *VENDORS["greenhouse"],
        "boards-api.greenhouse.io",
        "boards-api.eu.greenhouse.io",
    },
    "lever": {*VENDORS["lever"], "api.lever.co", "api.eu.lever.co"},
    "ashby": {*VENDORS["ashby"], "api.ashbyhq.com"},
}


# Where a vendor's form uploads the CV before sending (Greenhouse: its own S3 buckets).
UPLOAD_HOSTS = {
    "greenhouse": re.compile(r"grnhse-[a-z0-9-]+\.s3[.-][a-z0-9.-]*\.amazonaws\.com"),
    "ashby": re.compile(r"ashbyhq-[a-z0-9-]+\.s3[.-][a-z0-9.-]*\.amazonaws\.com"),
}
# The invisible score check (reCAPTCHA) these forms run when Submit is pressed. It is the site's
# own check, run as in any browser; a visible challenge still stops the send for the candidate.
SCORE_CHECK = re.compile(r"www\.recaptcha\.net|www\.google\.com|www\.gstatic\.com")


def uploads_shown(form, reviewed, wait=15_000):
    """Every uploaded document's file name shows on the form, so it was accepted. Forms that
    upload in the background show it once the upload is done."""
    names = [naming.display_name(item["document"]["file"]) for item in reviewed["fields"]
             if item["status"] == "upload"]
    page = form.page
    deadline = time.time() + wait / 1000
    while names and time.time() < deadline:
        text = form.inner_text(timeout=5000)
        names = [name for name in names if name not in text]
        if names:
            page.wait_for_timeout(500)
    return names


def submit_control(form):
    matches = form.get_by_role("button", name=SUBMIT_LABEL)
    visible = [button for button in matches.all() if button.is_visible()]
    if len(visible) > 1:  # an 'Apply' tab next to 'Submit application': the submit wins
        submits = [b for b in visible if re.match(r"\s*submit", b.inner_text(), re.I)]
        visible = submits if len(submits) == 1 else visible
    if len(visible) != 1:
        raise ValueError("FORM_AMBIGUOUS: a single final submission control is required.")
    return visible[0]


def choose_radio(form, item):
    """Tick the round button whose own label is the answer. Styled Yes/No buttons hide the real
    input, so the click goes to its label (what the candidate would click)."""
    wanted = item["value"].casefold().strip()
    if item.get("buttons"):
        hidden = form.locator(f'[data-rc-index="{item["index"]}"]').first
        buttons = hidden.locator("xpath=..").locator(":scope > button[aria-pressed]")
        for button in buttons.all():
            if button.inner_text().casefold().strip() == wanted:
                button.click(timeout=5000)
                form.page.wait_for_timeout(200)
                if button.get_attribute("aria-pressed") != "true":
                    raise ValueError(f"the “{item['value']}” button did not stay selected")
                return
        raise ValueError(f"no button “{item['value']}”")
    choices = item.get("choices") or {}
    name = next((o for o in choices if o.casefold().strip() == wanted), None) or next(
        (o for o in choices if o.casefold().startswith(wanted) or wanted.startswith(o.casefold())), None)
    if name is None:
        raise ValueError(f"no choice “{item['value']}” (choices: {', '.join(choices)})")
    from playwright.sync_api import Error

    radio = form.locator(f'[data-rc-index="{choices[name]}"]').first
    if radio.is_visible():
        try:
            radio.check(timeout=5000)
            return
        except Error:  # a styled button over the real input: click what the candidate sees
            if radio.is_checked():
                return
    label = radio.evaluate_handle(
        "el => (el.id && document.querySelector('label[for=\"' + el.id + '\"]')) || el.closest('label') || el.parentElement")
    label.as_element().click(timeout=5000)
    form.page.wait_for_timeout(200)
    if not radio.is_checked():
        try:
            radio.check(force=True, timeout=5000)
        except Error:
            radio.evaluate("el => el.click()")  # the input itself, as a keyboard user reaches it
            form.page.wait_for_timeout(150)
            if not radio.is_checked():
                raise ValueError(f"the “{name}” choice did not stay selected") from None


def apply_approved_values(form, reviewed):
    fill_values(form, reviewed)
    return submit_control(form)


def fill_values(form, reviewed):
    """Put the reviewed answers and documents into the form. Presses nothing."""
    from playwright.sync_api import Error

    fields = form.locator("input, select, textarea")
    for item in reviewed["fields"]:
        # by id when it has one: dropdowns add and remove inputs, which shifts positions
        field = (form.locator(f'[id="{item["id"]}"]').first if item.get("id")
                 else form.locator(f'[data-rc-index="{item["index"]}"]').first)
        if item["status"] == "answer":
          try:
            if item["type"] == "select":
                field.select_option(label=item["value"], timeout=5000)
            elif item["type"] == "combobox":
                choose_option(field, item["value"])
            elif item["type"] == "checkbox":
                field.check(timeout=5000)
            elif item["type"] == "radio":
                choose_radio(form, item)
            else:
                try:
                    field.fill(item["value"], timeout=5000)
                except Error:  # a menu or re-render in the way: clear it and try once more
                    form.page.keyboard.press("Escape")
                    form.page.mouse.click(5, 5)
                    field.scroll_into_view_if_needed(timeout=5000)
                    field.fill(item["value"], timeout=10_000)
          except Error as error:  # say which field, not just that one failed
            raise ValueError(f"FORM_FIELD: could not fill “{item['label'][:80]}” "
                             f"({item['type']}): {str(error).splitlines()[0][:120]}") from error
        elif item["status"] == "upload":
            document = item["document"]
            path = Path(document["file"])
            if (
                not path.is_file()
                or path.is_symlink()
                or hashlib.sha256(path.read_bytes()).hexdigest() != document["sha256"]
            ):
                raise ValueError("APP_DOCS_MATCH: a reviewed document changed.")
            field.set_input_files(naming.upload(path), timeout=5000)


def snapshot(page, package):
    """Save a picture of the form as it was when sending stopped, for the candidate to see."""
    target = package.get("screenshot")
    if not target:
        return
    try:
        page.screenshot(path=target, full_page=True, timeout=5_000)
        Path(target).chmod(0o600)
    except Exception:  # noqa: BLE001, S110 - a missing picture never hides the real reason
        pass


def route_application(package, answers, approved, executable, begin, finish):
    """Submit a supported form after every automated check passes.

    `approved` is an optional review digest. When given (review mode), the live form must match
    it exactly. When None (auto mode, enabled once at onboarding), the review and the submission
    happen in the same browser session, so the checked form is the form that is sent.
    The caller persists the attempt before clicking.
    """
    url = package.get("apply_url")
    if not url:
        raise ValueError("A reviewed application URL is required.")
    vendor = portal_vendor(url)
    from playwright.sync_api import Error, TimeoutError, sync_playwright

    attempted = False
    observation = None
    try:
        with (
            sync_playwright() as driver,
            driver.chromium.launch(
                executable_path=executable,
                chromium_sandbox=True,
                timeout=20_000,
            ) as browser,
        ):
            page = browser.new_page()

            def enforce_origin(route):
                request = route.request
                host = urlsplit(request.url).hostname or ""
                if host in VENDOR_POST_HOSTS[vendor] or (
                    vendor in UPLOAD_HOSTS and UPLOAD_HOSTS[vendor].fullmatch(host)
                    and request.method in ("POST", "PUT") and not request.is_navigation_request()
                ) or (
                    # the site's own robot check, loaded in a small frame inside the form
                    SCORE_CHECK.fullmatch(host) and "/recaptcha/" in request.url
                    and (not request.is_navigation_request() or request.frame.parent_frame)
                ) or (
                    request.method == "GET" and not request.is_navigation_request()
                ):
                    route.continue_()
                else:
                    blocked.append(f"{request.method} {request.url[:160]}")
                    route.abort()

            blocked = []
            try:
                page.route("**/*", enforce_origin)
                open_page(page, url)
                if portal_vendor(page.url) != vendor:
                    raise ValueError("The vacancy redirected outside its application provider.")
                # Ashby renders its application without a <form>; every request it can send is
                # still held to Ashby's own hosts by enforce_origin above.
                stage.say("Reading the form and working out the answers")
                form, reviewed = prepare_review(page, package, answers, allow_formless=vendor == "ashby")
                action = None if vendor == "ashby" else form.evaluate("element => element.action")
                if vendor != "ashby" and urlsplit(action).hostname not in VENDOR_POST_HOSTS[vendor]:
                    raise ValueError("The application form sends to an unrecognized destination.")
                observed_digest = digest(reviewed)
                if approved is not None and (
                    not re.fullmatch(r"[a-f0-9]{64}", approved) or observed_digest != approved
                ):
                    raise ValueError("The reviewed application changed. Review the exact form again.")
                if reviewed["missing_required_fields"]:
                    stop = ValueError("Complete the unresolved required fields before submitting: "
                                      + "; ".join(reviewed["missing_required_fields"])[:200])
                    stop.questions = list(reviewed["missing_required_fields"])
                    raise stop
                if page.get_by_text(RECEIPT).first.is_visible():
                    raise ValueError(
                        "A confirmation message is already visible. Reconcile this manually."
                    )
                stage.say("Filling in the form and attaching your CV")
                button = apply_approved_values(form, reviewed)
                if vendor in UPLOAD_HOSTS:
                    missing_files = uploads_shown(form, reviewed)
                    if missing_files:
                        raise ValueError("UPLOAD_NOT_ACCEPTED: the form did not take "
                                         + ", ".join(missing_files) + ".")
                if not button.is_enabled():
                    raise ValueError("The employer form still requires manual input.")
            except (ValueError, Error):  # keep what the page showed when it stopped
                snapshot(page, package)
                raise
            begin(observed_digest)
            attempted = True
            page.on("requestfailed", lambda r: blocked.append(
                f"FAILED {r.method} {r.url[:160]} {r.failure}"))
            replies = []
            page.on("response", lambda r: replies.append(r) if r.request.method in (
                "POST", "PUT") and "recaptcha" not in r.url else None)
            stage.say("Pressing Submit and waiting for the employer's confirmation")
            button.click(timeout=10_000)
            receipt = page.get_by_text(RECEIPT).first
            try:  # sending with a CV over a slow line can take a while: wait for the answer
                receipt.wait_for(state="visible", timeout=60_000)
                if portal_vendor(page.url) == vendor:
                    observation = " ".join(receipt.inner_text().split())[:500]
            except (TimeoutError, ValueError):
                pass
            # keep the page as it was after sending: the receipt, or what the employer showed
            snapshot(page, {"screenshot": package.get("after_screenshot")})
            if not observation and vendor == "ashby" and not any(
                    re.search(r"submit", reply.url, re.I) for reply in replies):
                # Ashby's button waits on its robot check and never sent the application
                raise ValueError("CAPTCHA_REFUSED: the employer's robot check held the send "
                                 "back. Nothing was sent.")
            if not observation:  # the employer's robot check turned the automatic send away
                for reply in replies[-6:]:
                    try:
                        body = reply.text()[:2000]
                    except Error:
                        continue
                    if re.search(r"captcha[\w\s\"':-]{0,60}(fail|unable|invalid|error)|"
                                 r"(fail|unable|invalid)[\w\s\"':-]{0,60}captcha", body, re.I):
                        raise ValueError("CAPTCHA_REFUSED: the employer's robot check refused "
                                         "the automatic send. Nothing was sent.")
            if not observation and package.get("after_text"):
                try:
                    text = " ".join(page.inner_text("body", timeout=3_000).split())[:2000]
                    for reply in replies[-6:]:  # the employer's answers to the send
                        try:
                            body = " ".join(reply.text().split())[:400]
                        except Error:
                            body = "(no body)"
                        blocked.append(f"REPLY {reply.status} {reply.url[:120]} {body}")
                    if blocked:  # what the guard stopped: the first thing to check
                        text += "\n\nBLOCKED BY VISALY:\n" + "\n".join(blocked[-30:])
                    Path(package["after_text"]).write_text(text, "utf-8")
                except Error:
                    pass
    except Error as error:
        if not attempted:
            raise ValueError(
                f"Application setup could not finish: {str(error).splitlines()[0]}"
            ) from error
    if not observation and not attempted:
        raise ValueError("No submission was attempted.")
    return finish(observation)
