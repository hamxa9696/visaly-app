import base64
import contextlib
import functools
import hashlib
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from html import escape
from pathlib import Path
from string import Template
from unicodedata import normalize

from .fit import fit
from .inputs import NUMBER, encode, matches, words
from .market import skill_root

PAPER_MM = {"A4": (210, 297), "Letter": (215.9, 279.4)}
MARGIN_MM = 19
UNBROKEN_TEXT = re.compile(
    r"(?:https?://|[\w.-]+\.[a-z]{2,}/)\S+|[^\W_]+(?:-[^\W_]+)+", re.IGNORECASE
)

CV_STYLES = {
    "name": (18, 0, 2),
    "title_line": (11.5, 0, 4),
    "contact": (9.5, 0, 8),
    "heading": (12, 8, 3),
    "bullet": (11, 0, 1.5),
    "role": (11, 5, 4),
    "paragraph": (11, 0, 4),
    "skills": (11, 5, 4),
    "signoff": (11, 2, 4),
    "signature": (11, 0, 4),
}


INSTALLED_CHROME = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    str(Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
)


def installed_chrome():
    """Where Google Chrome is installed: the fixed places, then on Windows the Program Files
    folders and the per-user install under %LOCALAPPDATA%."""
    found = list(INSTALLED_CHROME)
    if sys.platform == "win32":
        found += [str(Path(os.environ[base]) / "Google" / "Chrome" / "Application" / "chrome.exe")
                  for base in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")
                  if os.environ.get(base)]
    return tuple(found)


def chromium_override():
    """The browser Rolecraft drives: JA_CHROMIUM, a configured path, else the installed Chrome.

    Each portal still gets its own private Rolecraft profile, never the user's Chrome profile.
    Returning None falls back to Playwright's bundled Chromium (`playwright install chromium`).
    """
    configured_path = Path(sys.prefix) / "rolecraft-chromium"
    configured = os.environ.get("JA_CHROMIUM") or (
        configured_path.read_text("utf-8").strip() if configured_path.is_file() else None
    )
    if configured:
        return configured
    if os.environ.get("JA_BUNDLED_CHROMIUM"):
        return None
    return next((path for path in installed_chrome() if Path(path).is_file()), None)


def dependencies():
    override = chromium_override()
    chromium = shutil.which(override) if override else None
    return {
        "docx": importlib.util.find_spec("docx") is not None,
        "pypdf": importlib.util.find_spec("pypdf") is not None,
        "playwright": importlib.util.find_spec("playwright") is not None,
        "chromium_override": bool(chromium),
    }


def html_text(value):
    pieces = []
    end = 0
    for token in UNBROKEN_TEXT.finditer(value):
        pieces.append(escape(value[end : token.start()]))
        pieces.append(f'<span class="unbroken">{escape(token[0])}</span>')
        end = token.end()
    pieces.append(escape(value[end:]))
    return "".join(pieces)


@functools.cache
def font_face():
    """Inter (SIL Open Font License), carried inside the page so the PDF embeds it: the same
    clean text on every machine, and real text for applicant tracking systems to read."""
    rules = []
    spans = {
        "latin": "U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, "
                 "U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD",
        "latin-ext": "U+0100-02BA, U+02BD-02C5, U+02C7-02CC, U+02CE-02D7, U+02DD-02FF, U+0304, "
                     "U+0308, U+0329, U+1E00-1EFF, U+2020, U+20A0-20AB, U+20AD-20C0, U+2113, "
                     "U+2C60-2C7F, U+A720-A7FF",
    }
    # fixed weights, not the variable font: Chromium embeds those as real TrueType text
    for weight in (400, 600, 700):
        for subset, span in spans.items():
            path = skill_root() / "templates/fonts" / f"inter-{subset}-{weight}-normal.woff2"
            if not path.is_file():
                return ""  # the page falls back to Arial
            data = base64.b64encode(path.read_bytes()).decode("ascii")
            rules.append(f"@font-face {{ font-family: Inter; font-style: normal; "
                         f"font-weight: {weight}; src: url(data:font/woff2;base64,{data}) "
                         f"format('woff2'); unicode-range: {span}; }}")
    return "\n".join(rules)


def html(model):
    parts = []
    in_list = False
    for block in model["blocks"]:
        kind = block["type"]
        content = html_text(block["text"])
        if kind == "bullet":
            if not in_list:
                parts.append("<ul>")
                in_list = True
            metric = NUMBER.search(block["text"])
            if metric:
                start, end = metric.span()
                content = (
                    html_text(block["text"][:start])
                    + "<strong>"
                    + escape(metric[0])
                    + "</strong>"
                    + html_text(block["text"][end:])
                )
            parts.append(f"<li>{content}</li>")
            continue
        if in_list:
            parts.append("</ul>")
            in_list = False
        if kind == "role":
            title = html_text(block["title"])
            suffix = html_text(block["text"][len(block["title"]) :])
            dates = escape(block["dates"])
            parts.append(
                f'<p class="role"><span><strong>{title}</strong>{suffix}</span>'
                f'<span class="dates">{dates}</span></p>'
            )
        else:
            tag = "h2" if kind == "heading" else "p"
            parts.append(f'<{tag} class="{kind}">{content}</{tag}>')
    if in_list:
        parts.append("</ul>")
    template = Template((skill_root() / "templates/standard.html").read_text("utf-8"))
    return template.substitute(
        font_face=font_face(),
        locale=model["locale"],
        kind=model["kind"],
        paper=model["paper"],
        title=escape(model["blocks"][0]["text"]),
        body_pt=model.get("body_pt", 11),
        content="\n".join(parts),
    )


PDF_TIMEOUT_SECONDS = 90
PDF_ATTEMPTS = 3
PDF_WORKER = "ja.pdfworker"


def kill_tree(process):
    """Stop a child and everything it started (its browser too)."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)],  # noqa: S607
                       capture_output=True, check=False)
        with contextlib.suppress(OSError):
            process.kill()
        return
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)


def render_pdf(markup, output):
    """Print HTML to PDF in a child process with a hard timeout and one retry.

    A hung browser is killed with its whole process group instead of blocking the run.
    """
    override = chromium_override()
    executable = shutil.which(override) if override else None
    if override and not executable:
        raise ValueError("JA_CHROMIUM must name an executable Chromium browser.")
    if importlib.util.find_spec("playwright") is None:
        raise ValueError("Install the render extra and Playwright Chromium.")
    output = Path(output)
    last_error = "unknown error"
    with tempfile.TemporaryDirectory(prefix="rolecraft-print-") as scratch:
        source = Path(scratch) / "document.html"
        source.write_text(markup, "utf-8")
        for _attempt in range(PDF_ATTEMPTS):
            output.unlink(missing_ok=True)
            process = subprocess.Popen(
                [sys.executable, "-m", PDF_WORKER, str(source), str(output), executable or ""],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
                env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)},
            )
            try:
                _, stderr = process.communicate(timeout=PDF_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired:
                kill_tree(process)
                process.communicate()
                last_error = f"timed out after {PDF_TIMEOUT_SECONDS}s"
                continue
            if process.returncode == 0 and output.is_file() and output.stat().st_size:
                return
            last_error = (stderr or "").strip().splitlines()[-1:] or ["no output"]
            last_error = last_error[0]
    raise ValueError(f"Chromium print failed: {last_error}")


def render_docx(model, output):
    from docx import Document
    from docx.enum.style import WD_STYLE_TYPE
    from docx.enum.text import WD_TAB_ALIGNMENT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Mm, Pt, RGBColor

    document = Document()
    section = document.sections[0]
    width, height = PAPER_MM[model["paper"]]
    section.page_width, section.page_height = Mm(width), Mm(height)
    section.left_margin = section.right_margin = Mm(MARGIN_MM)
    section.top_margin = section.bottom_margin = Mm(MARGIN_MM)
    styles = {}
    body = model.get("body_pt", 11)
    for kind, (size, before, after) in CV_STYLES.items():
        size = body if size == 11 else size
        style = document.styles.add_style(
            f"JA {kind.replace('_', ' ').title()}", WD_STYLE_TYPE.PARAGRAPH
        )
        style.base_style = document.styles["List Bullet" if kind == "bullet" else "Normal"]
        style.font.name, style.font.size = "Arial", Pt(size)
        style.font.color.rgb = RGBColor.from_string("1F3864" if kind == "heading" else "000000")
        style.font.bold = kind in {"name", "title_line", "heading"}
        paragraph = style.paragraph_format
        paragraph.line_spacing = 1.1
        paragraph.space_before = Pt(before)
        paragraph.space_after = Pt(
            8 if model["kind"] == "letter" and kind == "paragraph" else after
        )
        paragraph.keep_with_next = kind in {"heading", "role"}
        paragraph.keep_together = True
        if kind == "role":
            paragraph.tab_stops.add_tab_stop(Mm(width - MARGIN_MM * 2), WD_TAB_ALIGNMENT.RIGHT)
        elif kind == "heading":
            borders = OxmlElement("w:pBdr")
            bottom = OxmlElement("w:bottom")
            for attribute, value in {
                "val": "single",
                "sz": "4",
                "space": "1",
                "color": "1F3864",
            }.items():
                bottom.set(qn(f"w:{attribute}"), value)
            borders.append(bottom)
            properties = style.element.get_or_add_pPr()
            properties.insert_element_before(
                borders,
                "w:shd",
                "w:tabs",
                "w:spacing",
                "w:ind",
                "w:contextualSpacing",
            )
        styles[kind] = style

    for block in model["blocks"]:
        kind = block["type"]
        content = block["text"]
        paragraph = document.add_paragraph(style=styles[kind])
        if kind == "role":
            title = block["title"]
            paragraph.add_run(title).bold = True
            paragraph.add_run(content[len(title) :] + "\t" + block["dates"])
        elif kind == "bullet" and (metric := NUMBER.search(content)):
            paragraph.add_run(content[: metric.start()])
            paragraph.add_run(metric[0]).bold = True
            paragraph.add_run(content[metric.end() :])
        else:
            paragraph.add_run(content)
    document.save(output)


def verify_document(model, pdf_path, docx_path):
    from docx import Document
    from pypdf import PdfReader

    limit = model.get("size_hard_max_kb", 1000) * 1024
    if any(path.stat().st_size > limit for path in (pdf_path, docx_path)):
        raise ValueError("Document exceeds its locked file-size limit.")
    pdf = PdfReader(pdf_path)
    expected_width, expected_height = (value * 72 / 25.4 for value in PAPER_MM[model["paper"]])
    maximum = model.get("max_pages", 2) if model["kind"] == "cv" else 1
    if not 1 <= len(pdf.pages) <= maximum:
        raise ValueError(f"Document exceeds the {maximum}-page budget.")
    for page in pdf.pages:
        if (
            abs(float(page.mediabox.width) - expected_width) > 2
            or abs(float(page.mediabox.height) - expected_height) > 2
        ):
            raise ValueError("Document paper size differs from the market standard.")
    document = Document(docx_path)
    if document.tables or document.inline_shapes:
        raise ValueError("Document contains a table or image.")
    for section in document.sections:
        if any(
            paragraph.text
            for area in (section.header, section.footer)
            for paragraph in area.paragraphs
        ):
            raise ValueError("Document contains a page header or footer.")
        if (
            abs(section.page_width.pt - expected_width) > 2
            or abs(section.page_height.pt - expected_height) > 2
        ):
            raise ValueError("DOCX paper size differs from the market standard.")
    expected = [
        block["text"] + (" " + block["dates"] if block["type"] == "role" else "")
        for block in model["blocks"]
    ]
    pdf_text = "\n".join(page.extract_text() for page in pdf.pages)
    docx_text = "\n".join(paragraph.text for paragraph in document.paragraphs)

    def visible_text(content):
        return " ".join(normalize("NFKC", content).translate(PLAIN).replace("•", "").split())

    wanted, in_pdf, in_docx = (visible_text(" ".join(expected)), visible_text(pdf_text),
                               visible_text(docx_text))
    if in_pdf != wanted or in_docx != in_pdf:
        left, right = (wanted, in_pdf) if in_pdf != wanted else (in_pdf, in_docx)
        at = next((i for i, (a, b) in enumerate(zip(left, right)) if a != b),
                  min(len(left), len(right)))
        raise ValueError("PDF and DOCX content must match the source model in reading order. "
                         f"First difference: {left[max(0, at - 25):at + 25]!r} against "
                         f"{right[max(0, at - 25):at + 25]!r}.")
    if model["kind"] != "cv":
        return

    roles = [block for block in model["blocks"] if block["type"] == "role"]
    lines = pdf_text.splitlines()
    for role in roles:
        # a long title with the employer can wrap, so the role and its dates may span up to
        # three lines of the PDF; they still read as one entry, in order
        acceptable = (" ".join(lines[i:i + 3]) for i in range(len(lines)))
        role_words = " ".join(words(f"{role['text']} {role['dates']}"))
        if not any(role_words in " ".join(words(line)) for line in acceptable):
            near = next((" ".join(lines[i:i + 3]) for i, line in enumerate(lines) if i > 2
                         and words(role["text"])[:2] == words(line)[:2]), "")
            raise ValueError("CV_ROLE_LINE: roles and dates must extract together. Role "
                             f"{role['text'][:60]!r} {role['dates']!r}; the PDF has {near[:160]!r}.")

    report = first_look(model, pdf)
    if not report["ok"]:
        gaps = []
        if not report["title"]:
            gaps.append(f"target title '{model['target']}' not visible")
        if len(report["numbers"]) < 2:
            gaps.append(f"{len(report['numbers'])} figures")
        if len(report["matched"]) < phrases_needed(model):
            gaps.append(f"{len(report['matched'])} of {phrases_needed(model)} keywords")
        raise ValueError(
            "CV_FIRST_LOOK: top 35% needs the target title, two numbers and five keywords ("
            + "; ".join(gaps)
            + ")."
        )


def phrases_needed(model):
    """Ad phrases the top third must show: five, or what the writer found the candidate can show
    honestly (`first_look_phrases`, set for career changers), but always at least one."""
    return max(1, min(5, int(model.get("first_look_phrases") or 5)))


def first_look(model, pdf):
    """What a recruiter's six-second scan sees: the top 35% of page one of a rendered CV."""
    if isinstance(pdf, (str, Path)):
        from pypdf import PdfReader

        pdf = PdfReader(pdf)
    top = []

    def collect(fragment, cm, tm, _font, _size):
        y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
        if y >= float(pdf.pages[0].mediabox.height) * 0.65:
            top.append(fragment)

    pdf.pages[0].extract_text(visitor_text=collect)
    seen = " ".join(top)
    # Exclude phone and address numerals when counting metrics in the first look.
    contact = next(block["text"] for block in model["blocks"] if block["type"] == "contact")
    experience = next(
        (
            block["text"]
            for index, block in enumerate(model["blocks"][:-1])
            if block["type"] == "heading" and model["blocks"][index + 1]["type"] == "role"
        ),
        "Work Experience",
    )
    metrics_text = re.sub(r"\s+", " ", seen).replace(contact, "").split(experience, 1)[0]
    numbers = sorted(set(NUMBER.findall(metrics_text)))
    matched = [k for k in model["requirements"] if matches(k, seen)]
    title = matches(model["target"], seen)
    return {
        "ok": title and len(numbers) >= 2 and len(matched) >= phrases_needed(model),
        "title": title,
        "numbers": numbers,
        "matched": matched,
        "missing": [k for k in model["requirements"] if k not in matched],
    }


def measure_first_look(model):
    """Render a CV model once (no page fitting) and report its first look."""
    with tempfile.TemporaryDirectory(prefix=".look-") as temp:
        path = Path(temp) / "cv.pdf"
        render_pdf(html(model), path)
        return first_look(model, path)


PLAIN = str.maketrans({"\u2019": "'", "\u2018": "'", "\u02bc": "'", "\u201c": '"', "\u201d": '"',
                       "\u00a0": " ", "\u2011": "-"})


def plain_quotes(value):
    """Typed quotes and apostrophes instead of curly ones, through a whole model. A curly
    apostrophe comes back out of the PDF as another character, so the file would fail its own
    check, and applicant tracking systems read the typed ones most reliably."""
    if isinstance(value, str):
        return value.translate(PLAIN)
    if isinstance(value, list):
        return [plain_quotes(item) for item in value]
    if isinstance(value, dict):
        return {key: plain_quotes(item) for key, item in value.items()}
    return value


def publish(folder, application, models):
    if not all(dependencies()[key] for key in ("docx", "pypdf")):
        raise ValueError("Install the render extra to generate PDF and DOCX.")
    models = plain_quotes(models)
    parent = folder / "applications"
    parent.mkdir(mode=0o700, exist_ok=True)
    destination = parent / application
    serialized = encode(models) + "\n"
    source_digest = hashlib.sha256(serialized.encode()).hexdigest()
    if destination.exists():
        marker = destination / "doc-source.sha256"
        stored = json.loads((destination / "doc-model.json").read_text("utf-8"))
        if marker.is_file():
            if marker.read_text("utf-8") != source_digest:
                raise ValueError("An existing document set has a different model.")
        elif encode(stored) + "\n" != serialized:
            raise ValueError("An existing document set has a different model.")
        for kind in ("cv", "letter"):
            verify_document(stored[kind], destination / f"{kind}.pdf", destination / f"{kind}.docx")
        return destination
    with tempfile.TemporaryDirectory(prefix=".render-", dir=parent) as temp:
        scratch = Path(temp) / "documents"
        scratch.mkdir(mode=0o700)
        attempts = Path(temp) / "attempts"
        attempts.mkdir(mode=0o700)
        fitted = {}
        for kind in ("cv", "letter"):
            model, pdf_attempt, _report = fit(
                models[kind], lambda m, path: render_pdf(html(m), path), attempts
            )
            pdf = scratch / f"{kind}.pdf"
            docx = scratch / f"{kind}.docx"
            pdf_attempt.rename(pdf)
            render_docx(model, docx)
            verify_document(model, pdf, docx)
            fitted[kind] = model
        (scratch / "doc-model.json").write_text(encode(fitted) + "\n", encoding="utf-8")
        (scratch / "doc-source.sha256").write_text(source_digest, encoding="utf-8")
        scratch.rename(destination)
    return destination


def republish(folder, application, models, kinds=("cv", "letter")):
    """One application's documents again after the candidate changed them in the browser: each
    changed one is fitted, rendered and checked in a scratch folder first, then put in place of
    its old files. The other files (answers, pictures, the unchanged document) stay as they are.
    Returns the fitted models."""
    if not all(dependencies()[key] for key in ("docx", "pypdf")):
        raise ValueError("Install the render extra to generate PDF and DOCX.")
    models = plain_quotes(models)
    destination = Path(folder) / "applications" / application
    fitted = dict(models)
    with tempfile.TemporaryDirectory(prefix=".render-", dir=destination.parent) as temp:
        scratch = Path(temp)
        attempts = scratch / "attempts"
        attempts.mkdir(mode=0o700)
        for kind in kinds:
            model, pdf_attempt, _report = fit(
                models[kind], lambda m, path: render_pdf(html(m), path), attempts)
            pdf_attempt.rename(scratch / f"{kind}.pdf")
            render_docx(model, scratch / f"{kind}.docx")
            verify_document(model, scratch / f"{kind}.pdf", scratch / f"{kind}.docx")
            fitted[kind] = model
        serialized = encode(fitted) + "\n"
        (scratch / "doc-model.json").write_text(serialized, encoding="utf-8")
        (scratch / "doc-source.sha256").write_text(
            hashlib.sha256(serialized.encode()).hexdigest(), encoding="utf-8")
        names = [f"{kind}.{ext}" for kind in kinds for ext in ("pdf", "docx")]
        for name in [*names, "doc-model.json", "doc-source.sha256"]:
            os.replace(scratch / name, destination / name)
    return fitted
