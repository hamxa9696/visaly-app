"""Page fitting and visual checks.

A document that renders too long is trimmed in a fixed order, re-rendered and measured
again, instead of failing. The first-look zone (title, summary, selected achievements)
is never trimmed. Visual problems (stranded headings, an almost empty last page) are
fixed with the same trims when possible and otherwise reported, never fatal.

Trim order for a CV:
 1. drop the Tools section            5. trim older roles to 2 bullets (oldest first)
 2. drop the Projects section         6. body text 10 pt
 3. body text 10.5 pt                 7. trim older roles to 1 bullet, latest role to 2
 4. skills line to 8, certifications to 3
A letter can only shrink its body text (10.5 pt, then 10 pt).
"""

import copy

BODY_PT = (11, 10.5, 10)
MIN_LAST_PAGE_FILL = 0.15


def drop_section(model, kind):
    before = len(model["blocks"])
    model["blocks"] = [block for block in model["blocks"] if block.get("section") != kind]
    return len(model["blocks"]) != before


def cap_section(model, kind, keep):
    items = [b for b in model["blocks"] if b.get("section") == kind and b["type"] != "heading"]
    if len(items) <= keep:
        return False
    extra = {id(block) for block in items[keep:]}
    model["blocks"] = [block for block in model["blocks"] if id(block) not in extra]
    return True


def cap_skills(model, keep):
    for block in model["blocks"]:
        if block["type"] == "skills":
            names = block["text"].split(" | ")
            if len(names) > keep:
                block["text"] = " | ".join(names[:keep])
                return True
    return False


def set_body(model, size):
    if model.get("body_pt", 11) <= size:
        return False
    model["body_pt"] = size
    return True


def trim_bullets(model, older_min, latest_min):
    """Remove the lowest-ranked bullet from the oldest role still above its minimum."""
    bullets = [b for b in model["blocks"] if b["type"] == "bullet" and b.get("fit")]
    roles = sorted({b["fit"]["role"] for b in bullets}, reverse=True)
    for role in roles:
        own = [b for b in bullets if b["fit"]["role"] == role]
        minimum = latest_min if role == 0 else older_min
        if len(own) > minimum:
            victim = max(own, key=lambda block: block["fit"]["rank"])
            model["blocks"] = [block for block in model["blocks"] if block is not victim]
            return True
    return False


def steps(model):
    """Yield (name, function) trims in order. A function returns False when it changes nothing."""
    if model["kind"] == "letter":
        yield "body_10.5", lambda m: set_body(m, 10.5)
        yield "body_10", lambda m: set_body(m, 10)
        return
    yield "drop_tools", lambda m: drop_section(m, "tool")
    yield "drop_projects", lambda m: drop_section(m, "project")
    yield "body_10.5", lambda m: set_body(m, 10.5)
    yield "skills_8", lambda m: cap_skills(m, 8)
    yield "certifications_3", lambda m: cap_section(m, "certification", 3)
    while True:
        yield "older_roles_2", lambda m: trim_bullets(m, 2, 3)
        if not trim_bullets(copy.deepcopy(model), 2, 3):
            break
    yield "body_10", lambda m: set_body(m, 10)
    while True:
        yield "older_roles_1", lambda m: trim_bullets(m, 1, 2)
        if not trim_bullets(copy.deepcopy(model), 1, 2):
            break


def measure(pdf_path, model):
    """Return page count, last-page fill (0-1) and stranded headings, from the PDF itself."""
    from pypdf import PdfReader

    reader = PdfReader(pdf_path)
    pages = reader.pages
    height = float(pages[-1].mediabox.height)
    margin = 19 * 72 / 25.4
    lowest = [height]

    def collect(fragment, cm, tm, _font, _size):
        if fragment.strip():
            lowest[0] = min(lowest[0], tm[4] * cm[1] + tm[5] * cm[3] + cm[5])

    pages[-1].extract_text(visitor_text=collect)
    content_height = height - 2 * margin
    fill = max(0.0, min(1.0, (height - margin - lowest[0]) / content_height))
    keep_with_next = {
        " ".join(block["text"].split())
        for block in model["blocks"]
        if block["type"] in ("heading", "role")
    }
    stranded = []
    for number, page in enumerate(pages[:-1], start=1):
        lines = [line for line in page.extract_text().splitlines() if line.strip()]
        if lines:
            last = " ".join(lines[-1].split())
            if any(last == text or last.startswith(text) for text in keep_with_next):
                stranded.append({"page": number, "line": last[:80]})
    return {"pages": len(pages), "last_page_fill": round(fill, 3), "stranded": stranded}


def acceptable(report, model):
    maximum = model.get("max_pages", 2) if model["kind"] == "cv" else 1
    return report["pages"] <= maximum


def tidy(report):
    return not report["stranded"] and (
        report["pages"] == 1 or report["last_page_fill"] >= MIN_LAST_PAGE_FILL
    )


def fit(model, render, scratch):
    """Render, measure and trim until the document fits and looks tidy.

    `render(model, pdf_path)` writes a PDF. Returns (fitted_model, pdf_path, report).
    Raises ValueError when no trim makes the document fit its page budget.
    """
    current = copy.deepcopy(model)
    applied, best = [], None
    attempt = 0

    def try_render(candidate):
        nonlocal attempt
        attempt += 1
        path = scratch / f"fit-{attempt}.pdf"
        render(candidate, path)
        return path, measure(path, candidate)

    path, report = try_render(current)
    if acceptable(report, current):
        best = (copy.deepcopy(current), path, report, list(applied))
        if tidy(report):
            return finish(best)
    for name, trim in steps(current):
        if not trim(current):
            continue
        applied.append(name)
        path, report = try_render(current)
        if acceptable(report, current):
            candidate = (copy.deepcopy(current), path, report, list(applied))
            if tidy(report):
                return finish(candidate)
            if best is None:
                best = candidate
    if best is None:
        maximum = model.get("max_pages", 2) if model["kind"] == "cv" else 1
        raise ValueError(f"Document exceeds the {maximum}-page budget after every trim.")
    return finish(best)


def finish(result):
    fitted, path, report, applied = result
    fitted["fit_report"] = {**report, "trims": applied, "tidy": tidy(report)}
    return fitted, path, fitted["fit_report"]
