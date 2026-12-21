"""python -m ja.writer.strategy

The candidate's job-search strategy: which roles and industries suit them best, and why, from
their confirmed knowledge base and their goals. One strong-model call (Codex or Claude, the
writer they chose), checked in code and saved in writer/strategy.json.
"""

import json
import sys
import time

from .. import hosts, policy
from ..db import candidate_root
from . import kb as kbmod

FITS = {"strong", "good", "stretch"}
GOAL_KEYS = ("target_countries", "target_cities", "role_families", "needs_sponsorship",
             "willing_to_relocate", "languages", "salary_floor", "notice_period", "nationality")
FILE = "strategy.json"


def _kb(folder):
    import yaml  # noqa: PLC0415

    path = folder / "writer" / "kb.yaml"
    return yaml.safe_load(path.read_text("utf-8")) if path.is_file() else None


def goals(folder):
    from ..web import firstrun  # noqa: PLC0415

    answers = firstrun._answers(folder)
    return {key: answers[key] for key in GOAL_KEYS if key in answers}


def payload(folder):
    base = _kb(folder)
    if not base:
        raise ValueError("Organise your documents first: Documents, then Update what Visaly knows.")
    base = kbmod.confirmed_only(base)
    return {
        "current_title": base.get("current_title"),
        "facts": [{"id": f.get("id"), "type": f.get("type"),
                   "text": f.get("text") or f.get("description")} for f in base.get("facts", [])][:160],
        "stories": [" ".join(str(s.get(k) or "") for k in ("situation", "action", "result"))
                    for s in base.get("stories", [])],
        "strengths": [v.get("text") for v in base.get("values", [])],
        "patterns": [i.get("claim") for i in base.get("inferences", [])],
        "goals": goals(folder),
        "results": _results(folder),
    }


def _results(folder):
    """What sent applications got back, from the latest results review, and the changes the
    candidate applied: the strategy is built with them in mind."""
    from . import results  # noqa: PLC0415

    latest = (results.load(folder).get("reviews") or [None])[-1]
    if not latest:
        return None
    return {"verdict": latest.get("verdict"), "counts": (latest.get("counts") or {}).get("total"),
            "findings": [f"{f['title']}: {f['detail']}" for f in latest.get("findings") or []],
            "applied": [item["title"] for item in results.active_list(folder)]}


def check(result, fact_ids, countries):
    problems = []
    if not str(result.get("summary") or "").strip():
        problems.append("summary is missing")
    for key, low, high in (("roles", 3, 8), ("industries", 3, 8)):
        items = result.get(key)
        if not isinstance(items, list) or not low <= len(items) <= high:
            problems.append(f"{key}: give {low}-{high} items")
            continue
        for n, item in enumerate(items):
            where = f"{key}[{n}]"
            if not item.get("title" if key == "roles" else "name"):
                problems.append(f"{where}: needs a {'title' if key == 'roles' else 'name'}")
            if item.get("fit") not in FITS:
                problems.append(f"{where}: fit must be strong, good or stretch")
            if not item.get("why"):
                problems.append(f"{where}: needs why")
            unknown = [i for i in item.get("evidence") or [] if i not in fact_ids]
            if not item.get("evidence") or unknown:
                problems.append(f"{where}: evidence must list known fact IDs (unknown: {unknown[:5]})")
    for item in result.get("countries") or []:
        if item.get("code") not in countries:
            problems.append(f"countries: {item.get('code')} is not one of the target countries")
    for key in ("emphasise", "next_steps"):
        if not result.get(key):
            problems.append(f"{key} is missing")
    if problems:
        raise ValueError("; ".join(problems[:20]))
    return result


def build(candidate=None, *, invoker=hosts.invoke):
    from .build import choose_host  # noqa: PLC0415

    folder = candidate_root(candidate) if candidate else _current()
    data = payload(folder)
    fact_ids = {f["id"] for f in data["facts"]}
    countries = set(data["goals"].get("target_countries") or [])
    host = choose_host(folder) if invoker is hosts.invoke else "claude"
    if host is None:
        raise ValueError("A strategy needs Codex or Claude: sign in to one of them, then try again.")
    result, tier = hosts.ask("career_strategy", data,
                             lambda r: check(r, fact_ids, countries or {c.get("code") for c in r.get("countries") or []}),
                             host=host, ref="career-strategy", invoker=invoker)
    facts = {f["id"]: f["text"] for f in data["facts"]}
    for key in ("roles", "industries"):  # the evidence, readable on the page
        for item in result.get(key, []):
            item["evidence_text"] = [facts[i] for i in item.get("evidence", []) if i in facts][:4]
    saved = {**result, "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "writer": host, "tier": tier,
             "kb_confirmed_at": (_kb(folder).get("confirmed") or {}).get("at")}
    out = folder / "writer" / FILE
    out.write_text(json.dumps(saved, ensure_ascii=False, indent=1), "utf-8")
    out.chmod(0o600)
    return saved


def _current():
    from ..web import state  # noqa: PLC0415

    return state.folder()


def load(folder):
    path = folder / "writer" / FILE
    try:
        saved = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        saved = None
    base = _kb(folder) or {}
    confirmed = (base.get("confirmed") or {}).get("at")
    return {"strategy": saved, "can_build": bool(confirmed),
            "stale": bool(saved and confirmed and saved.get("kb_confirmed_at") != confirmed)}


if __name__ == "__main__":
    try:
        built = build()
    except (ValueError, hosts.HostError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(2)
    print(json.dumps({"roles": len(built.get("roles", [])), "industries": len(built.get("industries", []))}))
