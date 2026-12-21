"""python -m ja.writer.build [--candidate ID]

Builds the candidate's knowledge base: code-built, skill-tagged facts from the confirmed profile,
plus a narrative layer (stories, values, motivation, inferences, extra facts, gaps) drafted once by
a strong model and checked in code. Writes writer/kb.yaml and a review page; nothing is confirmed.
"""

import argparse
import json
import os
import sys

from .. import hosts, onboard
from ..db import candidate_root, data_root, transaction
from ..workflow import confirmed_profile
from . import kb

ANSWER_KEYS = (
    "notice_period",
    "salary_floor",
    "needs_sponsorship",
    "willing_to_relocate",
    "languages",
    "target_countries",
    "nationality",
    "earliest_start",
    "work_authorisation",
)


def choose_host(folder):
    """Which AI builds the knowledge base on this computer: the writer the candidate chose in
    set-up (Codex or Claude) when its CLI is here, else the other one, else the local model
    (None). One call to a strong model; the local model reads one document at a time."""
    from .. import policy  # noqa: PLC0415

    if os.environ.get("ROLECRAFT_HOST"):
        return hosts.detect_host("auto")
    chosen = policy.load(folder).get("writer")
    have = hosts.available()
    if chosen in hosts.HOSTS and have.get(chosen):
        return chosen
    try:
        return hosts.detect_host("auto")
    except hosts.HostError:
        return None


LOCAL_FACTS_SCHEMA = {
    "type": "object",
    "properties": {"facts": {"type": "array", "items": {
        "type": "object",
        "properties": {"type": {"type": "string"}, "text": {"type": "string"},
                       "quote": {"type": "string"}},
        "required": ["type", "text", "quote"]}}},
    "required": ["facts"],
}
LOCAL_SYSTEM = (
    "You read one of a job seeker's documents and list facts about them that a CV or cover "
    "letter could use. Each fact: type (one of award, volunteer, duty, initiative, education, "
    "language), text (one plain sentence about the candidate, nothing added), quote (the exact "
    "words from the document that show it, copied character for character). At most 6 facts. "
    "No guesses. Reply with JSON only."
)


def _normal(text):
    return " ".join(str(text).casefold().split())


def local_result(sources, *, ask=None):
    """The knowledge base built without Codex or Claude: the local model reads each document
    in small pieces and lists facts with the exact words that show them; a fact whose words
    are not in the document is dropped. Stories, strengths and motivation need a strong model,
    so they are left for later and the candidate is told."""
    if ask is None:
        from ..web.extract import provider  # noqa: PLC0415
        from . import llm  # noqa: PLC0415

        name, model = provider()

        def ask(text):
            return llm.complete(name, model, LOCAL_SYSTEM, text, temperature=0.1,
                                schema=LOCAL_FACTS_SCHEMA, max_tokens=900)
    facts, seen = [], set()
    for source, content in sources.items():
        if source.endswith(".json") or source.startswith("candidate-"):
            continue
        whole = _normal(content)
        for start in range(0, min(len(content), 12000), 2500):
            piece = content[start:start + 2500]
            try:
                answer = ask(f"Document: {source}\n\n{piece}") or {}
            except Exception:  # noqa: BLE001 - one unreadable piece does not stop the rest
                continue
            for item in answer.get("facts") or []:
                kind, text, quote = item.get("type"), str(item.get("text") or "").strip(), item.get("quote")
                if kind not in kb.EXTRA_TYPES or not text or not quote or _normal(quote) not in whole:
                    continue
                if _normal(text) in seen:
                    continue
                seen.add(_normal(text))
                facts.append({"id": f"local-{len(facts) + 1}", "type": kind, "text": text,
                              "source": source, "source_span": str(quote)[:300]})
    return {"extra_facts": facts, "stories": [], "values": [], "motivation": [], "inferences": [],
            "gaps": ["Visaly organised your documents with the local model, which only lists "
                     "facts. Sign in to Codex or Claude, then update again, for your stories, "
                     "strengths and reasons for applying."]}


def build(candidate, *, invoker=hosts.invoke):
    folder = candidate_root(candidate)
    with transaction(folder) as connection:
        profile = json.loads(confirmed_profile(connection)["profile_json"])
    payload_sources = onboard.compile_payload(folder)
    sources, raw_answers = payload_sources["sources"], payload_sources["answers"]
    answers = {k: raw_answers[k] for k in ANSWER_KEYS if k in raw_answers}
    source_names = set(sources)
    payload = kb.build_payload(profile, sources, answers)
    host = choose_host(folder) if invoker is hosts.invoke else "claude"
    if host is None:
        result, tier = local_result(sources), "local"
        kb.check(result, profile, source_names)
    else:
        result, tier = hosts.ask(
            "compile_kb",
            payload,
            lambda result: kb.check(result, profile, source_names),
            host=host,
            ref="knowledge-base",
            invoker=invoker,
        )
    current = max(
        (e for e in profile["evidence"].values() if e["type"] == "role"),
        key=lambda e: (e["end"] is None, e["end"] or "", e["start"]),
    )["title"]
    base = kb.assemble(result, profile, answers, current)
    score = kb.completeness(base)
    out = folder / "writer"
    base = kb.keep_confirmation(base, out / "kb.yaml")
    kb.save(out / "kb.yaml", base)
    review = out / "kb-review.md"
    review.write_text(kb.review_markdown(base, score), "utf-8")
    review.chmod(0o600)
    return {
        "kb": str(out / "kb.yaml"),
        "review": str(review),
        "tier": tier,
        "writer": host or "local model",
        "confirmed": bool(base.get("confirmed")),
        "completeness": score,
    }


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--candidate")
    args.add_argument(
        "--confirm", action="store_true", help="the candidate confirmed the review page"
    )
    parsed = args.parse_args()
    candidate = parsed.candidate or (data_root() / ".current").read_text("utf-8").strip()
    if parsed.confirm:
        print(json.dumps(kb.confirm(candidate_root(candidate) / "writer" / "kb.yaml")))
        return
    try:
        print(json.dumps(build(candidate), indent=2))
    except hosts.HostPending as pending:
        print(json.dumps({"status": "needs_session", "tasks": pending.tasks}, indent=2))
        sys.exit(6)


if __name__ == "__main__":
    main()
