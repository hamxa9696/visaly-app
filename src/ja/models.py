import re
from datetime import date
from difflib import SequenceMatcher

from .inputs import CEFR, NUMBER, matches, normalize_language, text, words
from .market import resolve_market
from .roles import enforce_letter, phrases, resolve_family, sales_language_gate

BANNED = (
    "thrilled",
    "excited to apply",
    "passionate",
    "leverage",
    "dynamic",
    "synergy",
    "proven track record",
    "game-changing",
    "I am writing to express my interest",
)
ENGLISH_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
LANGUAGE_NAMES = {
    "de": "German",
    "en": "English",
    "fi": "Finnish",
    "fr": "French",
    "it": "Italian",
    "nl": "Dutch",
    "sv": "Swedish",
}
CONTACT_PATTERN = re.compile(r"https?://|www\.|\b[^\s@]+@[^\s@]+\.[^\s@]+", re.IGNORECASE)


CLOSING = re.compile(
    r"\b(?:I would welcome|I'd welcome|thank you for (?:your )?(?:time|considering|consideration)|"
    r"I look forward|look forward to hearing)\b",
    re.IGNORECASE,
)


def framed_title(role, job_title):
    """The role's official title, or the candidate-approved framing closest to the job."""
    wanted = set(words(job_title))
    options = [role["title"], *role.get("framings", [])]
    best = max(options, key=lambda option: len(set(words(option)) & wanted))
    return best if set(words(best)) & wanted else role["title"]


def held_title(evidence, job_title, fallback):
    """The CV headline: the held role title (or an approved framing of it) closest to the
    vacancy, never an unheld title."""
    roles = sorted(
        (item for item in evidence.values() if item["type"] == "role"),
        key=lambda item: (item["end"] is None, item["end"] or "", item["start"]),
        reverse=True,
    )
    if not roles:
        return fallback
    wanted = set(words(job_title))
    best = max(roles, key=lambda item: len(set(words(framed_title(item, job_title))) & wanted))
    title = framed_title(best, job_title)
    return title if set(words(title)) & wanted else framed_title(roles[0], job_title)


def spread(candidates, ordered, variants, count):
    """Pick first-look achievements, at most two per role, leaving each role a bullet of its own."""
    per_role, chosen = {}, []
    remaining = {}
    for item in ordered:
        if variants.get(item["id"]):
            remaining[item["parent_id"]] = remaining.get(item["parent_id"], 0) + 1
    for item in candidates:
        role = item["parent_id"]
        if len(chosen) == count:
            break
        if per_role.get(role, 0) >= 2 or (
            remaining[role] - per_role.get(role, 0) <= 1 and remaining[role] > 1
        ):
            continue
        per_role[role] = per_role.get(role, 0) + 1
        chosen.append(item)
    # Gaps: a quantified result from another role keeps the experience section balanced;
    # only then fall back to plain ranking.
    others = [
        item
        for item in ordered
        if variants.get(item["id"])
        and per_role.get(item["parent_id"], 0) == 0
        and NUMBER.search(variants[item["id"]])
    ]
    for item in others + list(candidates):
        if len(chosen) == count:
            break
        if item not in chosen:
            per_role[item["parent_id"]] = per_role.get(item["parent_id"], 0) + 1
            chosen.append(item)
    return chosen


def evidence_score(item, requirements, synonyms, priority=()):
    """How many of the job's requirements an evidence item supports: its skill (or an approved
    alias) appears in the requirement, or both map to the same skill in the shared dictionary
    ('negotiating commercial agreements' ~ 'Negotiation')."""
    from .writer.kb import tag

    own = {canonical for skill in item["skills"] for canonical in tag(skill)}
    return sum(
        (1.5 if any(matches(term, requirement) for term in priority) else 1)
        for requirement in requirements
        if any(
            matches(alias, requirement)
            for skill in item["skills"]
            for alias in [skill, *synonyms.get(skill.casefold(), [])]
        )
        or own & set(tag(requirement))
    )


def claim_block(kind, claim, **kwargs):
    return {"type": kind, "text": claim["text"], "evidence_ids": claim["evidence_ids"], **kwargs}


def build_models(profile, job):
    levels = profile.get("languages", {})
    resolved = resolve_market(job, levels)
    family, playbook = resolve_family(job["title"])
    sales_language_gate(job, resolved, levels, family)
    playbook_keywords = playbook.get("keywords", {})
    priority = phrases(playbook_keywords.get("must_rank_high", []))
    if not resolved.documents_available:
        raise ValueError(
            f"MARKET_TEMPLATE_PENDING: {resolved.id} ({resolved.locale}) needs {resolved.rules['cv_layout']} and {resolved.route}."
        )
    market, version, rules = resolved.id, resolved.standards_version, resolved.rules
    standard = rules["standard"]
    cv_rules = standard["cv"]
    original_locale = resolved.locale == standard["locale"]
    locale_data = rules.get("locale_render", {}) if original_locale else {}
    headings = cv_rules["headings"] if original_locale else {}
    keywords = job["requirements"]
    evidence = profile["evidence"]
    language = normalize_language(resolved.locale)
    pack = profile.get("translations", {}).get(language) if language != "en" else None
    if language != "en" and not pack:
        raise ValueError(f"CV_LOCALE_EVIDENCE: confirm a {language} translation pack at intake.")
    approved_positionings = pack["positionings"] if pack else profile["positionings"]
    translated_items = pack["evidence"] if pack else {}
    paragraphs = pack["role_paragraphs"] if pack else profile.get("role_paragraphs", {})
    achievements = [item for item in evidence.values() if item["type"] == "achievement"]
    if pack:
        achievements = [
            {
                **item,
                **translated_items[item["id"]],
                "variants": translated_items[item["id"]].get("variants", {}),
                "bullet": translated_items[item["id"]].get("bullet"),
            }
            for item in achievements
            if item["id"] in translated_items and translated_items[item["id"]].get("skills")
        ]
    if not achievements:
        raise ValueError(
            "CV_LOCALE_EVIDENCE: no confirmed achievements are available for the locale."
        )
    synonyms = {} if pack else profile["synonyms"]
    scores = {
        item["id"]: evidence_score(item, keywords, synonyms, priority) for item in achievements
    }
    ordered = sorted(achievements, key=lambda item: (-scores[item["id"]], item["id"]))
    layout = rules["cv_layout"]
    mixed = layout == "cv-quebec"
    narrative = layout == "cv-france"
    swiss = layout == "cv-swiss"
    style = cv_rules["bullet_style"]
    target_count = 0 if mixed or narrative else (3 if layout == "cv-standard" else 2)
    variants = {
        item["id"]: item["bullet"] if style == "harvard" else item.get("variants", {}).get(style)
        for item in ordered
    }
    relevant = [item for item in ordered if scores[item["id"]] and variants[item["id"]]]
    selected = spread(
        sorted(relevant, key=lambda item: not bool(NUMBER.search(variants[item["id"]]))),
        ordered,
        variants,
        target_count,
    )
    if len(selected) != target_count:
        raise ValueError(
            f"CV_FIRST_LOOK: {target_count} relevant, approved {style} achievements are required."
        )
    if rules["letter_layout"] != "letter-anglo" and not profile.get("city"):
        raise ValueError("The market letter needs a confirmed sender city.")
    if swiss and not profile.get("personal"):
        raise ValueError(
            "CV_PERSONAL_FIELDS: Swiss documents need confirmed date of birth, nationality and work permit."
        )

    titles = [
        (title, positioning)
        for positioning in approved_positionings
        for title in positioning["titles"]
    ]
    target, positioning = max(
        titles,
        key=lambda pair: (
            pair[0].casefold() == job["title"].casefold(),
            len(set(words(pair[0])) & set(words(job["title"]))),
        ),
    )
    if not set(words(target)) & set(words(job["title"])):
        raise ValueError("No approved positioning overlaps the job title.")
    headline = held_title(evidence, job["title"], target)
    summary = max(
        positioning["summaries"],
        key=lambda item: (
            sum(matches(keyword, item["text"]) for keyword in keywords),
            sum(scores.get(key, 0) for key in item["evidence_ids"]),
        ),
    )

    skills = {}
    for item in ordered:
        for skill in item["skills"]:
            entry = skills.setdefault(skill.casefold(), {"name": skill, "evidence_ids": []})
            entry["evidence_ids"].append(item["id"])
    for skill in skills.values():
        skill["score"] = evidence_score(
            {"skills": [skill["name"]]},
            keywords,
            synonyms,
            priority,
        )
    top_skills = sorted(skills.values(), key=lambda item: -item["score"])[: 10 if mixed else 12]

    def simple(kind, content):
        return {"type": kind, "text": content}

    contact = " · ".join(profile["contact"])

    def bullet(item):
        return claim_block("bullet", {"text": variants[item["id"]], "evidence_ids": [item["id"]]})

    blocks = [
        simple("name", profile["name"]),
        simple("title_line", headline),
        simple("contact", contact),
    ]
    if profile.get("relocation_line"):
        blocks.append(simple("paragraph", profile["relocation_line"]))
    if swiss:
        labels = locale_data.get("personal_labels", ("Date of birth", "Nationality", "Work permit"))
        values = (
            profile["personal"][key] for key in ("date_of_birth", "nationality", "work_permit")
        )
        blocks.append(
            simple(
                "paragraph",
                " · ".join(f"{label} {value}" for label, value in zip(labels, values, strict=True)),
            )
        )
    profile_heading = next(
        (
            headings[key]
            for key in ("objective", "accroche", "profile", "summary")
            if key in headings
        ),
        "Career Objective" if mixed else "Professional Profile",
    )
    blocks.extend([simple("heading", profile_heading), claim_block("paragraph", summary)])
    if selected:
        heading = "Selected Achievements" if layout == "cv-standard" else "Key Results"
        if pack:
            heading = headings.get("skills", "Compétences")
        blocks.extend([simple("heading", heading), *[bullet(item) for item in selected]])
    blocks.extend(
        [
            {
                "type": "skills",
                "text": " | ".join(item["name"] for item in top_skills),
                "evidence_ids": sorted(
                    {key for item in top_skills for key in item["evidence_ids"]}
                ),
            },
            simple("heading", headings.get("experience", "Work Experience")),
        ]
    )
    roles = sorted(
        (item for item in evidence.values() if item["type"] == "role"),
        key=lambda item: (item["start"], item["id"]),
        reverse=True,
    )
    letter_day = date.fromisoformat(job["letter_date"]) if job["letter_date"] else date.today()
    history_years = cv_rules.get("history_window_years")
    if history_years:
        cutoff = f"{letter_day.year - history_years:04d}-{letter_day.month:02d}"
        roles = [item for item in roles if not item["end"] or item["end"] >= cutoff]
    if swiss:
        verify_timeline(roles, letter_day)
    for role_index, role in enumerate(roles):
        dates = " – ".join(
            format_month(value, locale_data.get("present", "Present"))
            for value in (role["start"], role["end"])
        )
        blocks.append(
            {
                "type": "role",
                "text": f"{framed_title(role, job['title'])}, {role['company']}, {role['city']}",
                "title": framed_title(role, job["title"]),
                "dates": dates,
                "evidence_ids": [role["id"]],
            }
        )
        if narrative:
            if role["id"] not in paragraphs:
                raise ValueError(
                    f"CV_ROLE_PARAGRAPH: supply an approved paragraph for {role['id']}."
                )
            blocks.append(claim_block("paragraph", paragraphs[role["id"]]))
            continue
        for item in evidence.values():
            if item["type"] == "promotion" and item["parent_id"] == role["id"]:
                display = (
                    translated_items.get(item["id"], {}).get("display") if pack else item["display"]
                )
                if display and display.casefold() != role["title"].casefold():
                    blocks.append(
                        claim_block("paragraph", {"text": display, "evidence_ids": [item["id"]]})
                    )
        other = [
            item
            for item in ordered
            if item["parent_id"] == role["id"] and item not in selected and variants[item["id"]]
        ]
        cap = cv_rules.get("bullets_per_role", {})
        limit = cap.get("max") or int(str(cap.get("recent", "4")).split("-")[-1])
        blocks.extend(
            {**bullet(item), "fit": {"role": role_index, "rank": rank}}
            for rank, item in enumerate(other[:limit])
        )
    for kind, heading, maximum in (
        ("education", "Education", 4),
        ("certification", "Certifications", 5),
        ("project", "Selected Projects", 3),
        ("tool", "Tools", 6),
    ):
        if layout in {"cv-quebec", "cv-swiss", "cv-france"} and kind in {"project", "tool"}:
            continue
        facts = [item for item in evidence.values() if item["type"] == kind]
        if pack:
            facts = [
                {**item, **translated_items[item["id"]]}
                for item in facts
                if item["id"] in translated_items and translated_items[item["id"]].get("display")
            ]
        if kind == "certification":
            policy = playbook.get("certifications", {})
            region = (
                "canada"
                if market in {"canada_en", "quebec"}
                else "switzerland"
                if market.startswith("switzerland_")
                else "finland"
                if market == "finland_sv"
                else "uk"
                if market == "scotland"
                else market
            )
            valued = phrases(policy.get(region, {}).get("valued", []))
            facts = sorted(
                facts,
                key=lambda item: next(
                    (i for i, name in enumerate(valued) if matches(name, item["title"])),
                    len(valued),
                ),
            )
        if kind == "tool":
            facts = sorted(
                facts, key=lambda item: not any(matches(k, item["title"]) for k in keywords)
            )
        facts = facts[:maximum]
        if facts and kind == "tool":
            blocks.extend(
                [
                    {**simple("heading", headings.get("tools", heading)), "section": kind},
                    {
                        **claim_block(
                            "paragraph",
                            {
                                "text": " · ".join(item["display"] for item in facts),
                                "evidence_ids": [item["id"] for item in facts],
                            },
                        ),
                        "section": kind,
                    },
                ]
            )
        elif facts:
            blocks.append(
                {
                    **simple(
                        "heading",
                        headings.get("projects" if kind == "project" else heading.lower(), heading),
                    ),
                    "section": kind,
                }
            )
            blocks.extend(
                {
                    **claim_block(
                        "paragraph", {"text": item["display"], "evidence_ids": [item["id"]]}
                    ),
                    "section": kind,
                }
                for item in facts
            )
    confirmed_levels = profile.get("languages", {})
    language_evidence = sorted(
        (
            item
            for item in evidence.values()
            if item["type"] == "language"
            and ("level" not in item or confirmed_levels.get(item["language"]) == item["level"])
            and (not pack or translated_items.get(item["id"], {}).get("display"))
        ),
        key=lambda item: (
            item["language"] != job.get("language", "en")[:2],
            -CEFR.get(item.get("level"), 0),
            item["language"],
            item["id"],
        ),
    )
    language_rows = {}
    for item in language_evidence:
        language_rows.setdefault(item["language"], item)
    if language_rows:
        labels = [
            translated_items[item["id"]]["display"]
            if pack
            else f"{item.get('label', LANGUAGE_NAMES.get(code, code))} {item.get('level', item.get('proficiency'))}"
            for code, item in language_rows.items()
        ]
        blocks.extend(
            [
                simple("heading", headings.get("languages", "Languages")),
                claim_block(
                    "paragraph",
                    {
                        "text": " · ".join(labels),
                        "evidence_ids": [item["id"] for item in language_rows.values()],
                    },
                ),
            ]
        )
    reference = cv_rules.get("references") if original_locale else rules["references"]
    if reference and reference not in {"omit", "omit_entirely"}:
        blocks.append(simple("paragraph", reference))
    privacy = cv_rules.get("privacy_clause", {})
    if privacy.get("enabled"):
        if profile.get("privacy_consent") is not True:
            raise ValueError(
                "CV_PRIVACY_CLAUSE: confirm the candidate's Italy consent preference first."
            )
        blocks.extend(
            [
                simple("paragraph", privacy["text"]),
                simple("paragraph", f"{profile['city']}, {letter_day.isoformat()}"),
                simple("signature", profile["name"]),
            ]
        )
    if cv_rules.get("sharp_s") == "forbidden" and resolved.locale == "de-CH":
        for block in blocks:
            for field in ("text", "title"):
                if field in block:
                    block[field] = block[field].replace("ß", "ss")

    document = {
        "kind": "cv",
        "layout": rules["cv_layout"],
        "market": market,
        "locale": resolved.locale,
        "paper": rules["paper"],
        "standards_version": version,
        "blocks": blocks,
        "target": target.replace("ß", "ss") if resolved.locale == "de-CH" else target,
        "requirements": keywords,
        "max_pages": cv_rules["max_pages"],
        "size_hard_max_kb": rules["global_standard"]["files"]["size_hard_max_kb"],
    }
    letter_evidence = [item for item in ordered if scores[item["id"]]][:3]
    if not letter_evidence:
        raise ValueError("LT_CLAIMS: no candidate evidence matches the vacancy requirements.")
    commercial_evidence = [
        item["id"]
        for item in letter_evidence
        if any(
            matches(term, " ".join(item["skills"]) + " " + item["description"]) for term in priority
        )
    ]
    brief = {
        "market": market,
        "role_family": family,
        "role_angles": phrases(playbook.get("letter_angle", []))[:4],
        "role_mistakes": phrases(playbook.get("mistakes", []))[:5],
        "commercial_evidence_ids": commercial_evidence
        if family == "business_development_sales"
        else [],
        "letter_layout": rules["letter_layout"],
        "locale": resolved.locale,
        "role": job["title"],
        "company": job["company"],
        "hiring_problem": job["hiring_problem"],
        "requirements": keywords[:6],
        "matches": [{"id": item["id"], "text": item["description"]} for item in letter_evidence],
        "company_fact": job["company_fact"],
        "avoid_repeating": [variants[item["id"]] for item in selected],
        "relocation": profile.get("relocation_line"),
        "evidence_slot": rules["letter"].get("evidence_slot", "evidence"),
        "slots": [{"id": key, "words": bounds} for key, bounds in rules["letter"]["slots"].items()],
    }
    return {"cv": document, "rules": rules}, brief


def verify_timeline(roles, day):
    def months(value):
        year, month = map(int, value.split("-"))
        return year * 12 + month

    covered = None
    for item in reversed(roles):
        start = months(item["start"])
        end = months(item["end"] or f"{day.year:04d}-{day.month:02d}")
        if covered is not None and start - covered > 4:
            raise ValueError(
                "CV_TIMELINE_REVIEW: Swiss documents require an evidence-backed explanation for a gap longer than three months."
            )
        covered = end if covered is None else max(covered, end)


def format_month(value, present="Present"):
    if not value:
        return present
    year, month = value.split("-")
    return f"{month}/{year}"


def build_letter(model, job, profile, brief, result):
    expected = brief["slots"]
    if result.keys() != {"slots"}:
        raise ValueError("Letter result must contain only the slots field.")
    paragraphs = result["slots"]
    if not isinstance(paragraphs, dict) or set(paragraphs) != {item["id"] for item in expected}:
        raise ValueError("LT_WORDS: provide exactly the requested slot IDs.")
    evidence = {item["id"]: {"description": item["text"]} for item in brief["matches"]}
    evidence_slot = brief.get("evidence_slot", "evidence")
    blocks = []
    for item in expected:
        key = item["id"]
        paragraph = paragraphs[key]
        if not isinstance(paragraph, dict) or set(paragraph) != {"text", "evidence_ids"}:
            raise ValueError(f"LT_CLAIMS: {key} requires text and evidence_ids.")
        content = text(paragraph["text"], key, 1400)
        ids = paragraph["evidence_ids"]
        if not isinstance(ids, list):
            raise TypeError(f"LT_CLAIMS: {key} evidence_ids must be a list.")
        if any(not isinstance(eid, str) or eid not in evidence for eid in ids):
            raise ValueError(f"LT_CLAIMS: {key} cites evidence outside the brief.")
        if key == evidence_slot and not ids:
            raise ValueError("LT_CLAIMS: the evidence slot requires citations.")
        low, high = item["words"]
        if not low <= word_count(content) <= high:
            raise ValueError(f"LT_WORDS: {key} must contain {low}–{high} words.")
        for phrase in BANNED:
            if matches(phrase, content):
                raise ValueError(f"LT_BANNED: {key} uses '{phrase}'.")
        if CONTACT_PATTERN.search(content):
            raise ValueError(f"LT_INJECTION: {key} must not contain contact details or URLs.")
        fact = brief.get("company_fact")
        source_content = " ".join(evidence[eid]["description"] for eid in ids)
        source_content += f" {brief['role']} {brief['company']}"
        if fact and key != evidence_slot and fact["text"] in content:
            source_content += f" {fact['text']}"
        if set(NUMBER.findall(content)) - set(NUMBER.findall(source_content)):
            raise ValueError(f"LT_CLAIMS: {key} includes a number outside its evidence.")
        for sentence in re.split(r"(?<=[.!?])\s+", content):
            for bullet in brief["avoid_repeating"]:
                similarity = SequenceMatcher(None, words(sentence), words(bullet), autojunk=False)
                if similarity.ratio() >= 0.70:
                    raise ValueError(f"LT_NO_CV_COPY: {key} repeats a selected CV bullet.")
        figures = NUMBER.search(" ".join(m["text"] for m in brief["matches"]))
        if key == evidence_slot and figures and not NUMBER.search(content):
            raise ValueError(
                f"LT_FIGURE: {key} must use at least one figure from the cited evidence."
            )
        if CLOSING.search(content):
            raise ValueError(
                f"LT_CLOSING: {key} must not close the letter; the closing paragraph is added for you."
            )
        blocks.append({"type": "paragraph", "text": content, "evidence_ids": ids})

    enforce_letter(brief, blocks)
    rules = model["rules"]["letter"] if "letter" in model["rules"] else model["rules"]
    standard = model["rules"].get("standard", {})
    cv_locale = model["cv"]["locale"]
    locale_data = (
        model["rules"].get("locale_render", {}) if cv_locale == standard.get("locale") else {}
    )
    close = locale_data.get("close", rules["close"])
    count = sum(word_count(block["text"]) for block in blocks) + word_count(close)
    if not rules["total"][0] <= count <= rules["total"][1]:
        raise ValueError(f"LT_WORDS: letter body has {count} words, outside the market range.")
    day = date.fromisoformat(job["letter_date"]) if job["letter_date"] else date.today()
    months = locale_data["months"].split() if locale_data else ENGLISH_MONTHS
    date_text = locale_data.get("date", rules["letter_date"]).format(
        day=day.day, month=months[day.month - 1], year=day.year
    )
    subject = locale_data.get("subject", rules.get("subject", "{role}")).format(role=job["title"])
    if job["reference"]:
        subject += f" · {job['reference']}"
    salutation = (
        f"Dear {job['recipient']},"
        if job["recipient"]
        else rules.get("salutation_unknown", "Dear Hiring Manager,")
    )
    closing = rules["closing_named"] if job["recipient"] else rules["closing_unknown"]
    official_letter = standard.get("letter", {})
    if locale_data:
        salutation = official_letter.get("salutation_unknown", salutation)
        if job["recipient"] and cv_locale in {"fi-FI", "sv-FI"}:
            salutation = (
                "Hei" if cv_locale == "fi-FI" else "Hej"
            ) + f" {job['recipient'].split()[0]},"
        closing = official_letter.get("closing", closing)
    footer = (
        official_letter.get("footer")
        if locale_data
        else ("CV enclosed." if model["cv"]["market"] == "ireland" else None)
    )

    def block(kind, content):
        return {"type": kind, "text": content}

    cv = model["cv"]
    layout = model["rules"].get("letter_layout", "letter-anglo")
    recipient_and_date = (
        [
            block("paragraph", job["company"]),
            block("paragraph", f"{profile['city']}, {date_text}"),
        ]
        if layout != "letter-anglo"
        else [
            block("paragraph", date_text),
            block("paragraph", job["company"]),
        ]
    )
    return {
        "kind": "letter",
        "layout": layout,
        "locale": cv["locale"],
        "market": cv["market"],
        "paper": cv["paper"],
        "standards_version": cv["standards_version"],
        "blocks": [
            block("name", profile["name"]),
            block("contact", " · ".join(profile["contact"])),
            *recipient_and_date,
            block("title_line", subject),
            block("paragraph", salutation),
            *blocks,
            *([block("paragraph", brief["relocation"])] if brief.get("relocation") else []),
            *([block("paragraph", close)] if close else []),
            block("signoff", closing),
            block("signature", profile["name"]),
            *([block("paragraph", footer)] if footer else []),
        ],
    }


def word_count(content):
    return len(re.findall(r"[^\W_]+(?:[’'-][^\W_]+)*", content))
