import re
from functools import lru_cache

import yaml
from rapidfuzz import fuzz

from .inputs import CEFR, matches, normalize_language, words
from .market import skill_root

SOURCE_TAG = re.compile(r"\s*\[(?:S|J|D)\b[^\]]*\]")
UNQUOTED_TAG = re.compile(r"\[(?:S|J|D)\b[^\]]*$")

SALES_LOCAL_MARKETS = {
    "netherlands",
    "france",
    "italy",
    "quebec",
    "finland",
    "finland_sv",
    "switzerland_fr",
    "switzerland_it",
}
WEAK_PHRASES = ("was involved in", "assisted", "helped with")
PERSONAL_GAIN = re.compile(
    r"\b(?:my salary|higher salary|shorter commute|my career growth|"
    r"advance my career|my own career progression)\b",
    re.IGNORECASE,
)


@lru_cache(maxsize=8)
def role_catalog(root):
    path = root / "standards/role-playbooks.yaml"
    try:
        data = yaml.safe_load(path.read_text("utf-8"))
    except yaml.YAMLError as error:
        raise ValueError("Invalid role-playbook YAML.") from error
    if not isinstance(data, dict) or not isinstance(data.get("families"), dict):
        raise TypeError("Role playbooks require a families mapping.")
    if set(data["families"]) != {"project_delivery", "business_development_sales"}:
        raise ValueError("Role playbooks must define the project-delivery and sales families.")
    for profile in data["families"].values():
        if not isinstance(profile, dict) or not phrases(profile.get("titles", [])):
            raise ValueError("Each role playbook requires at least one title.")
    return data


def phrases(field):
    if isinstance(field, dict):
        result = []
        for key, subset in field.items():
            if isinstance(key, str) and UNQUOTED_TAG.search(key):
                # In the supplied YAML an unquoted "[S: ...]" creates a one-item map.
                result.extend(phrases(UNQUOTED_TAG.sub("", key)))
            elif key not in {"tag", "source", "sources", "evidence", "status"}:
                result.extend(phrases(subset))
        return result
    if isinstance(field, list):
        return [item for value in field for item in phrases(value)]
    content = SOURCE_TAG.sub("", field).strip() if isinstance(field, str) else ""
    return [content] if content else []


def resolve_family(title):
    normalized = " ".join(words(title))
    if not normalized:
        return None, {}
    candidates = []
    for key, profile in role_catalog(skill_root())["families"].items():
        for label in phrases(profile.get("titles", [])):
            alias = " ".join(words(label))
            overlap = set(normalized.split()) & set(alias.split())
            if len(overlap) < 2 and alias != normalized:
                continue
            score = fuzz.token_set_ratio(normalized, alias)
            if score >= 80:
                candidates.append((score, alias == normalized, len(alias.split()), key, profile))
    if not candidates:
        return None, {}
    candidates.sort(reverse=True, key=lambda item: item[:4])
    best = candidates[0]
    if len(candidates) > 1 and best[:3] == candidates[1][:3] and best[3] != candidates[1][3]:
        return None, {}
    return best[3], best[4]


def title_bridge_bonus(title, candidate):
    normalized = " ".join(words(title))
    skills = [
        skill
        for evidence in candidate.get("evidence", {}).values()
        for skill in evidence.get("skills", [])
    ]
    positioned = [
        label
        for positioning in candidate.get("positionings", [])
        for label in positioning["titles"]
    ]
    vocabulary = " ".join([*skills, *positioned])
    for bridge in role_catalog(skill_root()).get("title_bridges", []):
        targets = {" ".join(words(item)) for item in phrases(bridge.get("strongest_targets", []))}
        if normalized in targets and any(
            matches(term, vocabulary) for term in phrases(bridge.get("candidate_evidence", []))
        ):
            return 5
    return 0


def sales_language_gate(job, market, levels, family):
    if (
        family != "business_development_sales"
        or market.id not in SALES_LOCAL_MARKETS
        or job.get("english_only")
        or not job.get("client_facing", True)
    ):
        return
    local = normalize_language(market.rules["standard"]["locale"])
    minimum = job.get("languages_required", {}).get(local, "B2")
    if CEFR.get(levels.get(local), 0) < CEFR[minimum]:
        raise ValueError(
            f"LANGUAGE_REQUIREMENT_SALES: client-facing sales requires {local} {minimum}."
        )


def enforce_letter(brief, blocks):
    family = brief.get("role_family")
    if not family:
        return
    text = " ".join(block["text"] for block in blocks)
    for phrase in WEAK_PHRASES:
        if matches(phrase, text):
            raise ValueError(f"LT_PLAYBOOK: revise the weak verb phrase '{phrase}'.")
    if family == "project_delivery" and PERSONAL_GAIN.search(text):
        raise ValueError("LT_PLAYBOOK: focus the letter on the employer's delivery needs.")
    if family == "business_development_sales":
        scope = set(brief.get("commercial_evidence_ids", []))
        supported = any(scope.intersection(block.get("evidence_ids", [])) for block in blocks)
        if not supported:
            raise ValueError("LT_PLAYBOOK: cite evidence for the commercial contribution.")
