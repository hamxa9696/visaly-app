import hashlib
import json
import re
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

NUMBER = re.compile(r"(?<!\w)\d+(?:[,.]\d+)*(?:%)?")
WORD = re.compile(r"[^\W_]+", re.UNICODE)
MONTH = re.compile(r"\d{4}-(0[1-9]|1[0-2])")
CEFR = {level: index for index, level in enumerate(("A1", "A2", "B1", "B2", "C1", "C2"), 1)}
LANGUAGE = re.compile(r"[a-z]{2}(?:-[a-z0-9]{2,8})*")


def normalize_language(value):
    tag = value.strip().lower().replace("_", "-")
    if not LANGUAGE.fullmatch(tag):
        raise ValueError(f"LANGUAGE_REQUIREMENT: invalid language tag {value!r}.")
    return tag.split("-", 1)[0]


def language_levels(raw, label):
    if not isinstance(raw, dict):
        raise TypeError(f"{label} must map language tags to CEFR levels.")
    result = {}
    for tag, value in raw.items():
        language = normalize_language(tag)
        level = text(value, f"{label} CEFR level", 2).upper()
        if language in result or level not in CEFR:
            raise ValueError(f"{label} must specify one valid CEFR level per language.")
        result[language] = level
    return result


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def read_object(path):
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise TypeError(f"Expected a JSON object in {path}.")
    return value


def text(value, label, limit=1000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{label} must be nonempty text of at most {limit} characters.")
    if any(ord(char) < 32 for char in value):
        raise ValueError(f"{label} must be on one line.")
    return value.strip()


def strings(value, label, *, limit=32):
    if not isinstance(value, list) or not 0 < len(value) <= limit:
        raise ValueError(f"{label} must contain 1–{limit} entries.")
    items = [text(item, label, 100) for item in value]
    if len({item.casefold() for item in items}) != len(items):
        raise ValueError(f"{label} contains duplicate entries.")
    return items


def records(value, label, *, limit=100):
    if not isinstance(value, list) or not 0 < len(value) <= limit:
        raise ValueError(f"{label} must contain 1–{limit} records.")
    result = {}
    for item in value:
        if not isinstance(item, dict):
            raise TypeError(f"{label} must contain objects.")
        key = text(item.get("id"), f"{label} ID", 64)
        if key in result:
            raise ValueError(f"{label} contains duplicate ID {key}.")
        result[key] = item
    return result


def words(value):
    return WORD.findall(value.casefold())


def matches(phrase, value):
    normalized = " ".join(words(phrase))
    return bool(normalized) and f" {normalized} " in f" {' '.join(words(value))} "


def validate_claim(claim, evidence, *, where):
    ids = strings(claim.get("evidence_ids"), f"{where} evidence IDs", limit=12)
    if set(ids) - evidence.keys():
        raise ValueError(f"{where} cites unknown or ineligible evidence.")
    claim_text = text(claim.get("text"), where, 400)
    supported_numbers = {
        number for key in ids for number in NUMBER.findall(evidence[key]["description"])
    }
    if set(NUMBER.findall(claim_text)) - supported_numbers:
        raise ValueError(f"{where} contains a number outside its cited evidence.")
    return {"text": claim_text, "evidence_ids": ids}


def locator(value, fallback, limit=160):
    """A source span only helps the candidate find the passage: tidy it rather than fail."""
    span = " ".join(value.split()) if isinstance(value, str) else ""
    span = span or " ".join(fallback.split())
    if len(span) > limit:
        cut = span[: limit - 1].rsplit(" ", 1)[0] or span[: limit - 1]
        span = cut.rstrip(" ,;:.") + "…"
    return span


def compile_profile(raw, source_dir):
    evidence = {}
    source_files = {}
    for key, item in records(raw.get("evidence"), "Evidence").items():
        if item.get("inferred", False) is not False:
            raise ValueError("The current profile format accepts direct evidence only.")
        filename = text(item.get("source"), f"{key} source path", 300)
        path = (source_dir / filename).resolve()
        if not path.is_relative_to(source_dir) or not path.is_file():
            raise ValueError(f"{key} source must be a file inside the source directory.")
        if filename not in source_files:
            if path.stat().st_size > 20_000_000:
                raise ValueError(f"{key} source exceeds the 20 MB intake limit.")
            content = path.read_bytes()
            if not content:
                raise ValueError(f"{key} source file is empty.")
            source_files[filename] = (hashlib.sha256(content).hexdigest(), content)
        description = text(item.get("description"), f"{key} description", 350)
        kind = item.get("type")
        entry = {
            "id": key,
            "type": kind,
            "description": description,
            "source": filename,
            "source_digest": source_files[filename][0],
            "source_span": locator(item.get("source_span"), description),
        }
        if kind == "role":
            entry.update(
                {
                    field: text(item.get(field), f"{key} {field}", 100)
                    for field in ("title", "company", "city", "start")
                }
            )
            end = item.get("end")
            if not MONTH.fullmatch(entry["start"]) or (
                end is not None
                and (not isinstance(end, str) or not MONTH.fullmatch(end) or end < entry["start"])
            ):
                raise ValueError(f"{key} has an invalid date range. Use YYYY-MM.")
            entry["end"] = end
            # candidate-approved ways to name the same role for a given job (same dates, same work)
            if item.get("framings"):
                entry["framings"] = strings(item["framings"], f"{key} framings", limit=6)
        elif kind == "achievement":
            bullet = validate_claim(
                {"text": item.get("bullet"), "evidence_ids": [key]},
                {key: entry},
                where=f"{key} bullet",
            )
            entry.update(
                bullet=bullet["text"],
                parent_id=text(item.get("parent_id"), f"{key} role ID", 64),
                skills=strings(item.get("skills"), f"{key} skills"),
            )
            variants = item.get("variants", {})
            if not isinstance(variants, dict) or variants.keys() - {
                "understated",
                "swiss_task",
                "quebec_duties",
            }:
                raise ValueError(f"{key} has an unknown bullet writing style.")
            if variants:
                entry["variants"] = {
                    style: validate_claim(
                        {"text": content, "evidence_ids": [key]},
                        {key: entry},
                        where=f"{key} {style} bullet",
                    )["text"]
                    for style, content in variants.items()
                }
        elif kind == "language":
            raw_language = text(item.get("language"), f"{key} language", 15)
            entry["language"] = normalize_language(raw_language)
            entry["label"] = text(item.get("label", raw_language), f"{key} language name", 60)
            if item.get("level"):
                raw_level = text(item["level"], f"{key} CEFR level", 2)
                levels = language_levels({raw_language: raw_level}, f"{key} language evidence")
                entry["level"] = next(iter(levels.values()))
            else:
                entry["proficiency"] = text(item.get("proficiency"), f"{key} proficiency", 80)
        elif kind in {"education", "certification", "project", "tool", "promotion"}:
            entry["title"] = text(item.get("title"), f"{key} title", 160)
            display = item.get("display", entry["title"])
            entry["display"] = validate_claim(
                {"text": display, "evidence_ids": [key]},
                {key: entry},
                where=f"{key} display",
            )["text"]
            if kind == "promotion":
                entry["parent_id"] = text(item.get("parent_id"), f"{key} role ID", 64)
        else:
            raise ValueError(f"{key} has an unsupported evidence type.")
        evidence[key] = entry

    roles = {key for key, entry in evidence.items() if entry["type"] == "role"}
    achievements = {key: entry for key, entry in evidence.items() if entry["type"] == "achievement"}
    if not roles or not achievements:
        raise ValueError("A profile needs a role and at least one achievement.")
    if any(
        item["parent_id"] not in roles
        for item in evidence.values()
        if item["type"] in {"achievement", "promotion"}
    ):
        raise ValueError("Every achievement or promotion must reference a role.")

    positionings = []
    for key, item in records(raw.get("positionings"), "Positionings").items():
        titles = strings(item.get("titles"), f"{key} titles", limit=8)
        summaries = [
            validate_claim(summary, evidence, where=f"{key} summary")
            for summary in records(item.get("summaries"), f"{key} summaries", limit=4).values()
        ]
        positionings.append({"id": key, "titles": titles, "summaries": summaries})

    synonyms = raw.get("synonyms", {})
    if not isinstance(synonyms, dict):
        raise TypeError("Synonyms must be an object mapping a skill to approved aliases.")
    evidenced_skills = {
        skill.casefold() for item in achievements.values() for skill in item["skills"]
    }
    normalized_synonyms = {}
    for skill, aliases in synonyms.items():
        canonical = text(skill, "Synonym skill", 100).casefold()
        if canonical not in evidenced_skills:
            raise ValueError("Synonyms must reference an evidenced skill.")
        normalized_synonyms[canonical] = strings(aliases, "Skill aliases", limit=12)

    profile = {
        "name": text(raw.get("name"), "Candidate name", 100),
        "contact": strings(raw.get("contact"), "Contact details", limit=5),
        "evidence": evidence,
        "positionings": positionings,
        "synonyms": normalized_synonyms,
    }
    if "city" in raw:
        profile["city"] = text(raw["city"], "Candidate city", 100)
    if "languages" in raw:
        profile["languages"] = language_levels(raw["languages"], "Profile languages")
    if "personal" in raw:
        personal = raw["personal"]
        fields = {"date_of_birth", "nationality", "work_permit"}
        if not isinstance(personal, dict) or personal.keys() != fields:
            raise ValueError(
                "Swiss personal details require date_of_birth, nationality and work_permit."
            )
        profile["personal"] = {key: text(personal[key], key, 100) for key in sorted(fields)}
        date.fromisoformat(profile["personal"]["date_of_birth"])
    if "privacy_consent" in raw:
        if not isinstance(raw["privacy_consent"], bool):
            raise TypeError("The privacy consent preference must be a boolean.")
        profile["privacy_consent"] = raw["privacy_consent"]
    if raw.get("role_paragraphs"):
        profile["role_paragraphs"] = compile_paragraphs(raw["role_paragraphs"], evidence)
    if raw.get("translations"):
        profile["translations"] = compile_translations(raw["translations"], evidence, positionings)
    return profile, source_files


def compile_paragraphs(raw, evidence):
    if not isinstance(raw, dict):
        raise TypeError("Role paragraphs must be an object keyed by role ID.")
    output = {}
    for role_id, item in raw.items():
        if role_id not in evidence or evidence[role_id]["type"] != "role":
            raise ValueError("A role paragraph must reference a known role.")
        claim = validate_claim(item, evidence, where=f"{role_id} role paragraph")
        eligible = {key for key, value in evidence.items() if value.get("parent_id") == role_id}
        if set(claim["evidence_ids"]) - (eligible | {role_id}):
            raise ValueError("A role paragraph must cite its role or evidence attached to it.")
        output[role_id] = claim
    return output


def compile_translations(raw, evidence, positionings):
    if not isinstance(raw, dict):
        raise TypeError("Translations must be an object keyed by language.")
    output = {}
    approved_positionings = {item["id"] for item in positionings}
    for locale, pack in raw.items():
        lang = normalize_language(locale)
        if lang == "en" or lang in output or not isinstance(pack, dict):
            raise ValueError("Supply exactly one translation pack per non-English language.")
        translated = {"positionings": [], "evidence": {}}
        for key, item in records(pack.get("positionings"), "Translated positionings").items():
            if key not in approved_positionings:
                raise ValueError("A translated positioning must match a confirmed positioning ID.")
            summaries = records(item.get("summaries"), f"{key} translated summaries", limit=4)
            translated["positionings"].append(
                {
                    "id": key,
                    "titles": strings(item.get("titles"), f"{key} translated titles", limit=8),
                    "summaries": [
                        validate_claim(value, evidence, where=f"{key} translation")
                        for value in summaries.values()
                    ],
                }
            )
        localized_items = pack.get("evidence", {})
        if not isinstance(localized_items, dict) or localized_items.keys() - evidence.keys():
            raise ValueError("Translated evidence must use known evidence IDs.")
        for key, item in localized_items.items():
            if not isinstance(item, dict) or item.keys() - {
                "bullet",
                "variants",
                "skills",
                "display",
            }:
                raise ValueError(f"Unsupported translation fields for {key}.")
            fields = {}
            for field in ("bullet", "display"):
                if field in item:
                    fields[field] = validate_claim(
                        {"text": item[field], "evidence_ids": [key]},
                        evidence,
                        where=f"{key} translated {field}",
                    )["text"]
            if "skills" in item:
                fields["skills"] = strings(item["skills"], f"{key} translated skills")
            if "variants" in item:
                variants = item["variants"]
                if not isinstance(variants, dict) or variants.keys() - {
                    "understated",
                    "swiss_task",
                    "quebec_duties",
                }:
                    raise ValueError(f"{key} has an unsupported translated style.")
                fields["variants"] = {
                    style: validate_claim(
                        {"text": value, "evidence_ids": [key]},
                        evidence,
                        where=f"{key} translated {style}",
                    )["text"]
                    for style, value in variants.items()
                }
            translated["evidence"][key] = fields
        translated["role_paragraphs"] = compile_paragraphs(
            pack.get("role_paragraphs", {}), evidence
        )
        output[lang] = translated
    return output


TITLE_LANGUAGES = {
    "german": "de", "french": "fr", "dutch": "nl", "spanish": "es", "italian": "it",
    "swedish": "sv", "finnish": "fi", "norwegian": "no", "danish": "da", "polish": "pl",
    "portuguese": "pt", "japanese": "ja", "arabic": "ar", "mandarin": "zh", "korean": "ko",
    "turkish": "tr", "czech": "cs", "hebrew": "he", "greek": "el", "hungarian": "hu",
}
_NAMES = "|".join(TITLE_LANGUAGES)
TITLE_LANGUAGE = re.compile(
    rf"\b({_NAMES})[- ]?(?:speaking|speaker)s?\b|\b(?:fluent|native)[- ]({_NAMES})\b"
    rf"|\b(?:with|and)\s+({_NAMES})\b", re.IGNORECASE)


def title_languages(title):
    """Languages a job title itself demands, as language codes."""
    found = []
    for match in TITLE_LANGUAGE.finditer(title or ""):
        name = next(group for group in match.groups() if group).casefold()
        found.append(TITLE_LANGUAGES[name])
    return found


def read_job(raw):
    fields = {
        "source": 100,
        "external_id": 120,
        "title": 180,  # the same limit vacancies have
        "company": 120,
        "country": 2,
        "city": 100,
        "language": 15,
    }
    job = {field: text(raw.get(field), f"Job {field}", limit) for field, limit in fields.items()}
    job.update(country=job["country"].upper(), language=job["language"].lower())
    normalize_language(job["language"])
    for flag in ("accepts_english", "public_sector_form", "english_only", "client_facing"):
        if flag in raw and not isinstance(raw[flag], bool):
            raise TypeError(f"Job {flag} must be a boolean.")
        if flag == "client_facing" and flag in raw:
            job[flag] = raw[flag]
        elif raw.get(flag):
            job[flag] = True
    if raw.get("locality_language"):
        job["locality_language"] = normalize_language(
            text(raw["locality_language"], "Job locality language", 15)
        )
    if "languages_required" in raw:
        levels = language_levels(raw["languages_required"], "Job language requirements")
        if levels:
            job["languages_required"] = levels
    for code in title_languages(job["title"]):  # "German Speaking", "French speaker"
        job.setdefault("languages_required", {}).setdefault(code, "C1")
    job["region"] = text(raw["region"], "Job region", 80) if raw.get("region") else ""
    job["requirements"] = strings(raw.get("requirements"), "Job requirements", limit=16)
    problem = raw.get("hiring_problem")
    problem = " ".join(problem.split()) if isinstance(problem, str) else ""
    if not problem:  # the ad did not say why they hire: a plain line, never a failed application
        problem = f"{job.get('company') or raw.get('company') or 'The employer'} is hiring a {job['title']}."
    if isinstance(problem, str) and len(problem) > 300:  # a long summary is cut, not refused
        problem = problem[:297].rsplit(" ", 1)[0] + "..."
    job["hiring_problem"] = text(problem, "Hiring problem", 300)
    job["recipient"] = text(raw["recipient"], "Recipient", 100) if raw.get("recipient") else None
    job["reference"] = text(raw["reference"], "Job reference", 80) if raw.get("reference") else None
    letter_date = raw.get("letter_date")
    job["letter_date"] = (
        date.fromisoformat(text(letter_date, "Letter date", 10)).isoformat()
        if letter_date is not None
        else None
    )
    if raw.get("apply_url"):
        url = urlsplit(text(raw["apply_url"], "Apply URL", 1500))
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username is not None
            or url.password is not None
            or url.port not in (None, 443)
        ):
            raise ValueError("An application URL must be HTTPS.")
        job["apply_url"] = url.geturl()
    fact = raw.get("company_fact")
    if fact is not None:
        if not isinstance(fact, dict):
            raise ValueError("Company fact must include text and its source URL.")
        source = text(fact.get("source"), "Company fact source", 300)
        address = urlsplit(source)
        if address.scheme != "https" or not address.hostname or address.username:
            raise ValueError("Company facts require an HTTPS source URL.")
        fact = {"text": text(fact.get("text"), "Company fact", 300), "source": source}
    job["company_fact"] = fact
    return job
