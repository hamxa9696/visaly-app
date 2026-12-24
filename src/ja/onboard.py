"""One-time onboarding: ingest documents, record answers, compile the profile, check readiness."""

import json
import re
import shutil
from pathlib import Path

from . import hosts, policy, workflow
from .db import transaction
from .inputs import compile_profile, language_levels, text
from .market import skill_root

SUPPORTED = {".pdf", ".docx", ".txt", ".md"}
PER_SOURCE_CHARS = 12_000
TOTAL_CHARS = 80_000
ANSWERS_FILE = "onboarding-answers.json"
REQUIRED_ANSWERS = ("name", "email", "city", "languages", "target_countries", "role_families")
SCHEDULE_KEYS = {"daily_at", "slots", "max_per_day", "per_slot"}


def workspace(folder: Path) -> Path:
    path = folder / "onboarding" / "sources"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


BULLET = re.compile(r"^\s*[\u2022\u25aa\u25cf\u25e6\u2023\u2043\u2219\u00b7\u27a2\uf0b7\uf0a7*\u2013-]\s+")
PAGE_NUMBER = re.compile(r"^\s*(page\s*)?\d{1,3}(\s*(of|/)\s*\d{1,3})?\s*$", re.I)


def tidy(text: str) -> str:
    """Plain Markdown-like text a model reads easily: one bullet style ("- "), words split
    across lines joined, page numbers and runs of empty lines dropped."""
    lines = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ").split("\n"):
        line = raw.rstrip()
        if PAGE_NUMBER.match(line):
            continue
        line = BULLET.sub("- ", line)
        if lines and lines[-1].endswith("-") and not lines[-1].endswith(" -") and line[:1].islower():
            lines[-1] = lines[-1][:-1] + line.lstrip()  # "manage-\nment" -> "management"
            continue
        lines.append(line)
    out = "\n".join(lines)
    out = re.sub(r"[ \t]{2,}", " ", out)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def _docx_text(path: Path) -> str:
    """Headings as #, list items as -, and tables as rows: the layout a model needs to tell a
    job title from a duty, which plain paragraphs lose."""
    from docx import Document

    document = Document(path)
    body = document.element.body
    paragraphs = {id(p._p): p for p in document.paragraphs}
    tables = {id(t._tbl): t for t in document.tables}
    out = []
    for child in body.iterchildren():
        if id(child) in paragraphs:
            p = paragraphs[id(child)]
            text = p.text.strip()
            if not text:
                out.append("")
                continue
            style = (p.style.name if p.style is not None else "") or ""
            level = re.search(r"Heading\s*(\d)", style)
            if style == "Title":
                out.append(f"# {text}")
            elif level:
                out.append("#" * min(int(level.group(1)) + 1, 4) + " " + text)
            elif "List" in style:
                out.append(f"- {text}")
            else:
                out.append(text)
        elif id(child) in tables:
            for row in tables[id(child)].rows:
                cells = []
                for cell in row.cells:
                    value = " ".join(cell.text.split())
                    if value and (not cells or cells[-1] != value):  # merged cells repeat
                        cells.append(value)
                if cells:
                    out.append(" | ".join(cells))
            out.append("")
    return "\n".join(out)


def extract_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        from pypdf import PdfReader

        return tidy("\n\n".join(page.extract_text() or "" for page in PdfReader(path).pages))
    if suffix == ".docx":
        return tidy(_docx_text(path))
    return tidy(path.read_text("utf-8", errors="replace"))


def ingest(folder: Path, directory: Path) -> dict:
    """Copy supported documents into the onboarding workspace and extract their text (0 tokens)."""
    directory = Path(directory).expanduser().resolve()
    if not directory.is_dir():
        raise ValueError("Point onboarding at a folder of CVs, letters and certificates.")
    target = workspace(folder)
    added, skipped = [], []
    for path in sorted(directory.iterdir()):
        if path.is_symlink() or not path.is_file() or path.name.startswith("."):
            continue
        if path.suffix.lower() not in SUPPORTED or path.stat().st_size > 20_000_000:
            skipped.append(path.name)
            continue
        shutil.copyfile(path, target / path.name)
        content = extract_text(target / path.name).strip()
        (target.parent / f"{path.name}.txt").write_text(content, "utf-8")
        added.append({"file": path.name, "characters": len(content)})
    if not added:
        raise ValueError("No supported documents found (PDF, DOCX, TXT or MD).")
    return {"added": added, "skipped": skipped, "next": "ja onboard answers FILE"}


def record_answers(folder: Path, path: Path) -> dict:
    """Validate the questionnaire, store profile facts as a citable source, settings in policy."""
    raw = json.loads(Path(path).read_text("utf-8"))
    if not isinstance(raw, dict):
        raise TypeError("Onboarding answers must be a JSON object.")
    missing = [key for key in REQUIRED_ANSWERS if not raw.get(key)]
    if missing:
        raise ValueError(f"Onboarding answers are missing: {', '.join(missing)}.")
    text(raw["name"], "Name", 100)
    text(raw["email"], "Email", 200)
    text(raw["city"], "City", 100)
    language_levels(raw["languages"], "Languages")
    families = set(raw["role_families"]) - {"project_delivery", "business_development_sales"}
    if families:
        raise ValueError(f"Unknown role families: {', '.join(sorted(families))}.")
    schedule = raw.get("schedule", {})
    if set(schedule) - SCHEDULE_KEYS:
        raise ValueError(f"Schedule accepts only: {', '.join(sorted(SCHEDULE_KEYS))}.")
    (workspace(folder) / ANSWERS_FILE).write_text(
        json.dumps(raw, ensure_ascii=False, indent=2) + "\n", "utf-8"
    )
    data = policy.load(folder)
    data.update(
        host=raw.get("host", data.get("host", "auto")),
        schedule={**data.get("schedule", {}), **schedule},
        targets={
            "countries": raw["target_countries"],
            "cities": raw.get("target_cities", []),
            "role_families": raw["role_families"],
            "salary_floor": raw.get("salary_floor"),
        },
        discovery={**data.get("discovery", {}), **raw.get("discovery", {})},
        accept_privacy_notices=bool(raw.get("accept_privacy_notices", False)),
        relocation={
            "needs_sponsorship": bool((raw.get("needs_sponsorship") or {}).get("default", False))
            if isinstance(raw.get("needs_sponsorship"), dict)
            else bool(raw.get("needs_sponsorship", False)),
            "willing_to_relocate": bool(raw.get("willing_to_relocate", True)),
        },
    )
    policy.save(folder, data)
    answers = {
        key: raw[key]
        for key in ("notice_period", "earliest_start", "sensitive_answers", "work_authorisation")
        if key in raw
    }
    if answers:  # merged into the standing answers, never over the others already given
        standing = folder / "answers.json"
        try:
            kept = json.loads(standing.read_text("utf-8")) if standing.is_file() else {}
        except ValueError:
            kept = {}
        standing.write_text(json.dumps({**kept, **answers}, indent=2) + "\n", "utf-8")
    return {"saved": True, "next": "ja onboard compile"}


def source_priority(path):
    """Interview answers, CVs and the LinkedIn profile first, then letters, then the rest."""
    name = path.name.casefold()
    if name.startswith("candidate-interview") or re.search(
        r"linkedin|profile|resume|\bcv\b|_cv|cv_", name
    ):
        rank = 0
    elif re.search(r"letter|\bcl\b|_cl\.", name):
        rank = 1
    else:
        rank = 2
    return rank, name


def compile_payload(folder: Path) -> dict:
    target = workspace(folder)
    answers_path = target / ANSWERS_FILE
    if not answers_path.is_file():
        raise ValueError("Record onboarding answers first: ja onboard answers FILE.")
    sources, budget = {}, TOTAL_CHARS
    for extracted in sorted(target.parent.glob("*.txt"), key=source_priority):
        name = extracted.name[: -len(".txt")]
        content = extracted.read_text("utf-8")[: min(PER_SOURCE_CHARS, budget)]
        if content:
            sources[name] = content
            budget -= len(content)
        if budget <= 0:
            break
    if not sources:
        raise ValueError("Ingest the candidate's documents first: ja onboard ingest DIR.")
    sources[ANSWERS_FILE] = answers_path.read_text("utf-8")
    example = json.loads((skill_root() / "references/profile-example.json").read_text("utf-8"))
    return {"sources": sources, "answers": json.loads(sources[ANSWERS_FILE]), "example": example}


def compile_and_stage(folder: Path, *, host=None, invoker=hosts.invoke, progress=None) -> dict:
    """Ask the top tier to draft the profile once, validate it in code, and stage it for review.

    `progress(stage, detail)` hears each step, so the app can show what is happening."""
    progress = progress or (lambda stage, detail: None)
    progress("reading", "Gathering your documents")
    payload = compile_payload(folder)
    documents = [name for name in payload["sources"] if name != ANSWERS_FILE]
    words = sum(len(payload["sources"][name].split()) for name in documents)
    progress("writing", f"Your writer is reading {len(documents)} document"
             f"{'' if len(documents) == 1 else 's'} (about {words:,} words) and drafting your profile")
    source_dir = workspace(folder)
    settings = policy.load(folder)
    host = host or settings.get("host", "auto")
    host = (
        hosts.detect_host(host)
        if invoker is hosts.invoke
        else ("claude" if host == "auto" else host)
    )

    def validate(result):
        compile_profile(result, source_dir.resolve())
        return result

    tries = []

    def log(kind, ref, host_name, tier, est_in, est_out, outcome):
        with transaction(folder, create=True) as connection:
            hosts.record(connection, kind, ref, host_name, tier, est_in, est_out, outcome)
        if outcome == "invalid":
            tries.append(outcome)
            progress("retrying", f"The draft had something to fix; your writer is correcting it "
                     f"(try {len(tries) + 1} of 3)")

    draft, tier = hosts.ask(
        "compile_profile", payload, validate, host=host, ref="onboarding", log=log, invoker=invoker
    )
    progress("checking", "Checking every claim against your documents")
    draft_path = folder / "onboarding" / "profile-draft.json"
    draft_path.write_text(json.dumps(draft, ensure_ascii=False, indent=2) + "\n", "utf-8")
    with transaction(folder, create=True) as connection:
        staged = workflow.stage(connection, folder, draft_path, source_dir)
    return {**staged, "tier": tier, "next": "Review the file, then: ja candidate confirm --digest"}


def readiness(folder: Path) -> dict:
    checks = {}
    with transaction(folder, create=True) as connection:
        revision = workflow.confirmed_profile(connection)
    profile = json.loads(revision["profile_json"]) if revision else {}
    settings = policy.load(folder)
    checks["documents_ingested"] = any((folder / "onboarding").glob("*.txt"))
    checks["answers_recorded"] = (workspace(folder) / ANSWERS_FILE).is_file()
    checks["profile_confirmed"] = bool(revision)
    checks["positioning_available"] = bool(profile.get("positionings"))
    checks["languages_recorded"] = bool(profile.get("languages"))
    checks["auto_submit_consented"] = policy.auto_submit_enabled(folder)
    discovery = settings.get("discovery", {})
    # Job sources: a seeds file, or the employer lists Rolecraft turns into sources (default on).
    checks["discovery_seeds"] = bool(
        discovery.get("seeds") or discovery.get("employer_boards", True)
    )
    missing = [key for key, value in checks.items() if not value]
    return {"ready": not missing, "checks": checks, "missing": missing}
