import os
import re
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from unicodedata import combining, normalize

import yaml

from .inputs import CEFR, normalize_language, read_object


def skill_root():
    override = os.environ.get("JA_SKILL_HOME")
    return (
        Path(override).expanduser().resolve()
        if override
        else Path(__file__).resolve().parents[2] / "skill"
    )


def normalize_place(value):
    folded = normalize("NFKD", value.casefold())
    folded = "".join(char for char in folded if not combining(char))
    return " ".join(re.findall(r"[a-z0-9]+", folded))


@dataclass(frozen=True)
class Market:
    id: str
    locale: str
    standards_version: str
    rules: dict
    route: str

    @property
    def documents_available(self):
        return (
            self.route == "documents"
            and "letter" in self.rules
            and self.locale in self.available_locales
        )

    @property
    def available_locales(self):
        return tuple(self.rules["document_locales"])

    def summary(self):
        return {
            "market": self.id,
            "locale": self.locale,
            "paper": self.rules["paper"],
            "cv_layout": self.rules["cv_layout"],
            "letter_layout": self.rules["letter_layout"],
            "route": self.route,
            "templates_available": self.documents_available,
            "standards_version": self.standards_version,
        }


def deep_merge(parent, child):
    merged = deepcopy(parent)
    for key, value in child.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = deepcopy(value)
    return merged


def load_locked_standards(root):
    path = root / "standards/market-standards.yaml"
    try:
        locked = yaml.safe_load(path.read_text("utf-8"))
    except yaml.YAMLError as error:
        raise ValueError("Invalid locked market standards YAML.") from error
    if not isinstance(locked, dict) or not isinstance(locked.get("markets"), dict):
        raise TypeError("Locked market standards must provide a version and market rules.")
    if not isinstance(locked.get("version"), str) or not isinstance(locked.get("global"), dict):
        raise TypeError("Locked market standards lack versioned global rules.")
    raw = locked["markets"]
    resolved = {}

    def derive(key, stack=()):
        if key not in raw or key in stack:
            raise ValueError(f"Invalid locked market inheritance for {key}.")
        if key not in resolved:
            item = raw[key]
            base = derive(item["extends"], (*stack, key)) if "extends" in item else {}
            market = deep_merge(
                base, {name: value for name, value in item.items() if name != "extends"}
            )
            cv = market["cv"]
            if "extends" in cv:
                parent_cv = derive(cv["extends"], (*stack, key))["cv"]
                market["cv"] = deep_merge(
                    parent_cv, {k: v for k, v in cv.items() if k != "extends"}
                )
            resolved[key] = market
        return resolved[key]

    return locked, {key: derive(key) for key in raw}


@lru_cache(maxsize=8)
def load_catalog(root):
    standards = read_object(root / "standards/development-profiles.json")
    raw_profiles = standards["profiles"]
    profiles = {}

    def derive(market, ancestors):
        if market in ancestors or market not in raw_profiles:
            raise ValueError(f"Invalid standards inheritance for {market}.")
        if market not in profiles:
            entry = raw_profiles[market]
            parent = entry.get("extends")
            base = derive(parent, (*ancestors, market)) if parent else {}
            profile = deep_merge(base, {key: val for key, val in entry.items() if key != "extends"})
            validate_profile(market, profile)
            profiles[market] = profile
        return profiles[market]

    for market in raw_profiles:
        derive(market, ())
    locked, market_standards = load_locked_standards(root)
    if market_standards.keys() != profiles.keys():
        raise ValueError("The locked standards and market resolver disagree.")
    locale_render = read_object(root / "standards/locale-rendering.json")
    for key, standard in market_standards.items():
        profile = profiles[key]
        profile["standard"] = standard
        if standard["locale"] in locale_render:
            profile["locale_render"] = locale_render[standard["locale"]]

        profile["global_standard"] = locked["global"]
        profile["paper"] = standard["cv"]["paper"]
        profile["document_locales"] = [profile["english_locale"]] if "letter" in profile else []
        if "letter" in profile and "locale_render" in profile:
            profile["document_locales"].append(standard["locale"])
        if standard["cv"].get("references") in {"omit", "omit_entirely"}:
            profile["references"] = None
        letter = profile.get("letter")
        if letter:
            reference = standard["letter"]
            if profile["english_locale"] == standard["locale"]:
                letter["closing_named"] = reference.get(
                    "closing_named",
                    reference.get("closing", letter["closing_named"]),
                )
                letter["closing_unknown"] = reference.get(
                    "closing_unknown",
                    reference.get("closing", letter["closing_unknown"]),
                )
                letter["salutation_unknown"] = reference.get(
                    "salutation_unknown", "Dear Hiring Manager,"
                )
            elif "english_closing" in reference:
                letter["closing_named"] = letter["closing_unknown"] = reference["english_closing"]
    resolver = read_object(root / "standards/market-resolver.json")
    targets = set(resolver["countries"].values()) | {
        "scotland",
        "quebec",
        "finland_sv",
        *resolver["swiss_cantons"],
    }
    if targets != profiles.keys():
        raise ValueError("Market route definitions and development standards disagree.")
    resolver["swiss_locations"] = {
        normalize_place(place): canton for place, canton in resolver["swiss_locations"].items()
    }
    for key in ("scotland_regions", "scotland_cities", "quebec_regions", "quebec_cities"):
        resolver[key] = {normalize_place(place) for place in resolver[key]}
    return locked["version"], profiles, resolver


def validate_profile(market, profile):
    layouts = {"cv-standard", "cv-understated", "cv-swiss", "cv-quebec", "cv-france"}
    letters = {
        "letter-anglo",
        "letter-french",
        "letter-nordic-dutch",
        "letter-swiss-de",
        "letter-italian",
    }
    if (
        profile.get("paper") not in {"A4", "Letter"}
        or profile.get("cv_layout") not in layouts
        or profile.get("letter_layout") not in letters
        or normalize_language(profile.get("english_locale", "")) != "en"
    ):
        raise ValueError(f"Invalid development standards for {market}.")
    if "local_locale" in profile:
        normalize_language(profile["local_locale"])
    if "letter" in profile:
        letter = profile["letter"]
        windows = [letter["total"], *letter["slots"].values()]
        if (
            any(len(pair) != 2 or not 0 < pair[0] <= pair[1] for pair in windows)
            or letter.get("evidence_slot", "evidence") not in letter["slots"]
            or any(
                not letter.get(key) for key in ("letter_date", "closing_named", "closing_unknown")
            )
        ):
            raise ValueError(f"Invalid letter development standards for {market}.")


def resolve_swiss(resolver, region, city, ad_language, locality_language):
    code = region.upper().removeprefix("CH ")
    resolved_region = resolver["swiss_locations"].get(region, code)
    canton = resolved_region if region else resolver["swiss_locations"].get(city)
    for profile, cantons in resolver["swiss_cantons"].items():
        if canton in cantons:
            return profile
    if canton in resolver["swiss_multilingual_cantons"]:
        language = ad_language if ad_language != "en" else locality_language
        if language in resolver["swiss_multilingual_cantons"][canton]:
            return f"switzerland_{language}"
        raise ValueError(
            "MARKET_UNRESOLVED: a multilingual Swiss canton requires a matching ad language "
            "or locality_language for an English ad."
        )
    raise ValueError("MARKET_UNRESOLVED: Swiss jobs require a recognized canton or city.")


def resolve_market(job, languages=None):
    version, profiles, locations = load_catalog(skill_root())
    country = job["country"].upper()
    city, region = (normalize_place(job.get(key, "")) for key in ("city", "region"))
    ad_language = normalize_language(job["language"])

    if country == "CH":
        locality = job.get("locality_language")
        market = resolve_swiss(
            locations, region, city, ad_language, normalize_language(locality) if locality else None
        )
    elif country not in locations["countries"]:
        raise ValueError("MARKET_UNRESOLVED: supply a target country for this vacancy.")
    elif country == "GB" and (
        region in locations["scotland_regions"] or city in locations["scotland_cities"]
    ):
        market = "scotland"
    elif (
        country == "CA"
        and ad_language == "fr"
        and (region in locations["quebec_regions"] or city in locations["quebec_cities"])
    ):
        market = "quebec"
    elif country == "FI" and ad_language == "sv":
        market = "finland_sv"
    else:
        market = locations["countries"][country]

    profile = profiles[market]
    locale = profile["english_locale"]
    local = profile.get("local_locale")
    if languages is not None:
        for language, minimum in job.get("languages_required", {}).items():
            if CEFR.get(languages.get(language), 0) < CEFR[minimum]:
                raise ValueError(
                    f"LANGUAGE_REQUIREMENT: the vacancy requires {language} at {minimum}."
                )
        if ad_language != "en":
            if (
                local
                and normalize_language(local) == ad_language
                and CEFR.get(languages.get(ad_language), 0) >= CEFR["B2"]
            ):
                locale = local
            elif not job.get("accepts_english"):
                raise ValueError(
                    f"LANGUAGE_BELOW_LEVEL: this development market needs confirmed {ad_language} "
                    "at B2 or a vacancy that explicitly accepts English."
                )
    elif local and normalize_language(local) == ad_language:
        locale = local
    route = (
        "supporting_statement" if country == "GB" and job.get("public_sector_form") else "documents"
    )
    return Market(market, locale, version, profile, route)
