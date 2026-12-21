"""python -m ja.writer.cli --job J-... [--provider ollama --model qwen2.5:1.5b]

Writes a CV and cover letter for a stored job into the candidate's private folder, plus a
report showing the plan, every draft, and which slots the model wrote vs. the fallback.
"""

import argparse
import copy
import json
import shutil
import tempfile
import threading
import time
from datetime import date
from pathlib import Path

import yaml

from .. import policy
from ..db import candidate_root, transaction
from ..fit import fit
from ..models import build_models
from ..render import html, measure_first_look, render_pdf
from ..workflow import confirmed_profile, relocation_line, support_line
from .. import hosts
from . import compose, jd, llm, tailor


def no_model(*_args, **_kwargs):
    raise RuntimeError("no model (fallback-only run)")


def _stance(relocation, data):
    """The relocation line, then the candidate's sentences on helping with sponsorship."""
    return " ".join(filter(None, [relocation, data.get("support")])) or None


def letter_model(cv, profile, job, letter, relocation):
    day = date.today()
    block = lambda kind, text: {"type": kind, "text": text}
    paragraphs = [block("paragraph", item["text"]) for item in letter["paragraphs"]]
    if relocation:
        paragraphs.append(block("paragraph", relocation))
    return {
        **{k: cv[k] for k in ("locale", "market", "paper", "standards_version")},
        "kind": "letter",
        "layout": "letter-anglo",
        "blocks": [
            block("name", profile["name"]),
            block("contact", " · ".join(profile["contact"])),
            block("paragraph", f"{day.day} {day.strftime('%B %Y')}"),
            block("paragraph", job["company"]),
            block("title_line", job["title"]),
            block("paragraph", "Dear Hiring Manager,"),
            *paragraphs,
            block("paragraph", letter["close"]),
            block("signoff", "Yours faithfully,"),
            block("signature", profile["name"]),
        ],
    }


LOCAL_MODELS = "qwen3:4b,qwen3.5:4b"  # best local writer first, the other as its backup
BATCH_MAX = 5  # jobs per cloud call


def load_job(candidate, job_id, *, use_history=True, preview_bridges=False):
    """Everything stored about one job and the candidate that the writers need."""
    from . import bridges as bridgemod
    from . import style as stylecheck

    folder = candidate_root(candidate)
    tailor.ACTIVE_FOLDER = folder  # the candidate's own letter preferences (length) apply
    with transaction(folder) as connection:
        profile = json.loads(confirmed_profile(connection)["profile_json"])
        job = json.loads(
            connection.execute("SELECT job_json FROM jobs WHERE id = ?", (job_id,)).fetchone()[0]
        )
        if job.get("company"):  # letters name the company as it is known, not its legal entity
            from ..naming import trading_name  # noqa: PLC0415

            job["legal_name"], job["company"] = job["company"], trading_name(job["company"])
        vacancy = job["external_id"][:18]
        row = connection.execute(
            "SELECT vacancy_json FROM vacancies WHERE id = ?", (vacancy,)
        ).fetchone()
        relocation = relocation_line(connection, job)
    # the letter (not the CV) also says how the candidate will help with sponsorship
    support = support_line(folder, job) if relocation else None
    ad_text = jd.clean(json.loads(row[0])["description"]) if row else job["hiring_problem"]
    source = folder / "writer" / "kb.yaml"
    bank = compose.load_bank(
        source if source.is_file() else folder / "writer" / "bank.yaml", profile
    )
    links = bridgemod.load(folder, bank)
    if not links and preview_bridges:  # unconfirmed bridges, for a preview the candidate reviews
        draft = folder / "writer" / "bridges.yaml"
        links = yaml.safe_load(draft.read_text("utf-8"))["bridges"] if draft.is_file() else {}
    return {"folder": folder, "profile": profile, "job": job, "job_id": job_id,
            "ad_text": ad_text, "relocation": relocation, "support": support, "bank": bank, "links": links,
            "history": stylecheck.load_history(folder) if use_history else [],
            "banned": stylecheck.banned_phrases(folder)}


def draft_first_enabled(folder, flag):
    """The local-draft-then-fix mode: the --draft-first flag or `writer_draft_first: true` in
    the candidate's policy. Off by default."""
    return bool(flag) or policy.load(folder).get("writer_draft_first") is True


def run_batch(candidate, job_ids, provider, *, packages=None, preview_bridges=False,
              use_history=True, remember=True, draft_first=False,
              draft_model="mlx-community/Qwen3-4B-4bit"):
    """Claude or Codex writes several jobs in one call; each job is checked, rendered, packaged,
    remembered and kept as a lesson on its own. Returns one result per job, in order."""
    from . import cloud

    packages = list(packages or [None] * len(job_ids))
    started = time.time()
    loaded = [load_job(candidate, j, use_history=use_history,
                       preview_bridges=preview_bridges) for j in job_ids]
    folder = loaded[0]["folder"]
    items = []
    for data in loaded:
        profile = ({**data["profile"], "relocation_line": data["relocation"]}
                   if data["relocation"] else data["profile"])
        models, _ = build_models(profile, data["job"])
        earlier = [cloud.planned(i) for i in items]  # stories rotate per employer, openings for all
        items.append(cloud.prepare(
            folder, data["bank"], data["profile"], data["job"], data["ad_text"], models["cv"],
            links=data["links"], banned=data["banned"], history=data["history"],
            job_id=data["job_id"], measure=measure_first_look, earlier=earlier))
    draft_log, drafts = [], {}
    if draft_first_enabled(folder, draft_first):
        drafts = cloud.local_drafts(items, draft_model, log=draft_log)

    def record(kind, ref, host, tier, est_in, est_out, outcome):
        with transaction(folder) as connection:
            hosts.record(connection, kind, ref, host, tier, est_in, est_out, outcome)

    calls, unavailable = [], []
    order = [provider, *[h for h in hosts.HOSTS if h != provider and hosts.binary(h)]]
    for n, host in enumerate(order):  # the other tool takes over on a limit or sign-in error
        try:
            results = cloud.write_side_by_side(items, host=host, record=record, drafts=drafts,
                                               calls=calls)
            break
        except (hosts.HostLimit, hosts.HostError) as error:
            unavailable.append({"slot": f"cloud:{host}", "attempt": "unavailable",
                                "problems": [str(error)[:200]]})
            if n == len(order) - 1:
                # say why the chosen writer failed, not only why its stand-in did
                first = unavailable[0]["problems"][0]
                if len(unavailable) > 1:
                    raise hosts.HostError(
                        f"{provider}: {first[:150]} (and {host} could not take over: "
                        f"{str(error)[:90]})") from error
                raise
    seconds = round((time.time() - started) / len(items), 1)  # each job's share of the time

    def documents(data, item, package):  # each PDF is a process of its own: jobs side by side
        result = results[item["job_id"]]
        log = [*draft_log, *unavailable, *result["log"]]
        if "error" in result:
            return {"job": item["job_id"], "error": result["error"],
                    "tokens": result["usage"], "calls": calls}
        job, profile, relocation = data["job"], data["profile"], data["relocation"]
        paragraphs = result["paragraphs"]
        letter = {"paragraphs": [{"text": text} for text in paragraphs],
                  "close": compose.template()["close"]}
        candidate_profile = {**profile, "relocation_line": relocation} if relocation else profile
        models, _brief = build_models(candidate_profile, job)
        cv = result["cv"]
        origins = {"letter": "model", "model": host, "cv_profile": host, "cv_bullets": host,
                   "cv_first_look": "passes", "tokens": result["usage"],
                   "batch": len(items), "calls": calls,
                   **({"draft": "local"} if item["job_id"] in drafts else {})}
        heading = next(i for i, b in enumerate(cv["blocks"]) if b["type"] == "heading")
        letter_doc = letter_model(cv, profile, job, letter, _stance(relocation, data))
        return {"job": item["job_id"], **finish(folder, job, item["job_id"], host, host, cv, letter_doc,
                      copy.deepcopy(models["cv"]), cv["blocks"][heading + 1]["text"],
                      paragraphs, result["context"], log, origins, seconds, data["links"],
                      preview_bridges, remember, package, data["bank"])}

    from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415

    with ThreadPoolExecutor(max_workers=min(DOCUMENTS_AT_ONCE, len(items))) as pool:
        return list(pool.map(documents, loaded, items, packages))


DOCUMENTS_AT_ONCE = 3  # jobs whose PDFs are made at once (each Chromium ~150 MB)
_SHARED_FILES = threading.Lock()


def run(
    candidate,
    job_id,
    provider,
    model,
    drafts,
    letter_file=None,
    *,
    preview_bridges=False,
    use_history=True,
    remember=True,
    package=None,
    draft_first=False,
):
    if provider in hosts.HOSTS and not letter_file:  # Claude or Codex writes; Visaly does the rest
        result = run_batch(candidate, [job_id], provider, packages=[package],
                           preview_bridges=preview_bridges, use_history=use_history,
                           remember=remember, draft_first=draft_first)[0]
        if "error" in result:
            raise ValueError(result["error"])
        return result
    data = load_job(candidate, job_id, use_history=use_history, preview_bridges=preview_bridges)
    folder, profile, job, ad_text = data["folder"], data["profile"], data["job"], data["ad_text"]
    relocation, bank, links = data["relocation"], data["bank"], data["links"]
    history, banned = data["history"], data["banned"]
    if provider == "none":
        llm.complete = no_model
    started = time.time()
    log = []

    if letter_file:  # a finished letter (e.g. the candidate's own): same checks, no model
        paragraphs = [p.strip() for p in Path(letter_file).read_text("utf-8").split("\n\n")]
        paragraphs = [p for p in paragraphs if p]
        context = tailor.letter_context(bank, profile, job, ad_text, bridges=links)
        context["stories"] = []
        truth = tailor.truth_source(bank, profile, context["experience"])
        problems = tailor.letter_problems(
            paragraphs, truth, ad_text, job["company"], context["details"]
        )
        log.append({"slot": "letter", "attempt": "given", "text": paragraphs, "problems": problems})
        if problems:
            raise ValueError(f"LETTER_CHECKS: {problems}")
    else:
        # "qwen3:4b,qwen3.5:4b": the next model is tried only if the one before could not write
        # a letter that passes. Only one is ever in memory: the previous one is unloaded first.
        chain = [m.strip() for m in model.split(",") if m.strip()]
        for i, name in enumerate(chain):
            if i:
                llm.unload(provider, chain[i - 1])
            paragraphs, context = tailor.write_letter(
                bank,
                profile,
                job,
                ad_text,
                provider=provider,
                model=name,
                drafts=drafts,
                log=log,
                bridges=links,
                history=history,
                banned=banned,
                folder=folder,
            )
            model = name  # the CV is written by the same model, still loaded
            if paragraphs:
                break
    origins = {"letter": ("given" if letter_file else "model") if paragraphs else "fallback"}
    origins["model"] = model
    if not paragraphs:  # the slot-by-slot writer, then its deterministic fallback
        old = compose.write_letter(
            bank,
            job["title"],
            job["company"],
            ad_text,
            provider=provider,
            model=model,
            drafts=drafts,
        )
        paragraphs = [item["text"] for item in old["paragraphs"]]
        log += old["log"]
    letter = {
        "paragraphs": [{"text": text} for text in paragraphs],
        "close": compose.template()["close"],
    }

    candidate_profile = {**profile, "relocation_line": relocation} if relocation else profile
    models, _brief = build_models(candidate_profile, job)
    confirmed_cv = copy.deepcopy(models["cv"])  # the checked, untailored CV: packaging fallback
    cv = local_cv(models, bank, profile, job, ad_text, context, provider, model, drafts, log,
                  origins)
    heading = next(i for i, b in enumerate(cv["blocks"]) if b["type"] == "heading")
    summary = cv["blocks"][heading + 1]["text"]
    seconds = round(time.time() - started, 1)
    letter_doc = letter_model(cv, profile, job, letter, _stance(relocation, data))
    return finish(folder, job, job_id, provider, model, cv, letter_doc, confirmed_cv, summary,
                  paragraphs, context, log, origins, seconds, links, preview_bridges, remember,
                  package, bank)


def local_cv(models, bank, profile, job, ad_text, context, provider, model, drafts, log, origins):
    cv = tailor.tailor_cv(
        models["cv"], bank, profile, job, ad_text, context, provider=provider, model=model, log=log
    )
    summary = tailor.write_profile(
        bank,
        profile,
        context,
        provider=provider,
        model=model,
        drafts=drafts,
        log=log,
    )
    origins["cv_profile"] = "model" if summary else "confirmed profile"
    origins["cv_bullets"] = (
        f"{sum(1 for d in log if d['slot'] == 'cv_bullet' and not d['problems'])} reworded"
    )
    heading = next(i for i, b in enumerate(cv["blocks"]) if b["type"] == "heading")
    if summary:
        cv["blocks"][heading + 1] = {"type": "paragraph", "text": summary}
    # the model rearranges the top third until the recruiter's first-look scan passes
    cv, look = tailor.compose_first_look(
        cv, bank, profile, job, ad_text, context,
        provider=provider, model=model, measure=measure_first_look, log=log,
    )
    origins["cv_first_look"] = (
        "passes" if look["ok"]
        else f"fails ({len(look['matched'])}/5 phrases, {len(look['numbers'])} figures"
        + ("" if look["title"] else ", target title missing") + ")"
    )
    return cv


def finish(folder, job, job_id, provider, model, cv, letter_doc, confirmed_cv, summary,
           paragraphs, context, log, origins, seconds, links, preview_bridges, remember, package,
           bank):
    from . import bridges as bridgemod
    from . import style as stylecheck

    stamp = time.strftime("%Y%m%d-%H%M%S")  # every run keeps its own folder; nothing is overwritten
    tag = model.split("/")[-1].replace(":", "_")
    out = folder / "writer" / "out" / f"{job_id}-{provider}-{tag}-{stamp}"
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    llm.unload(provider, model)  # a local model frees its memory before the browser starts
    with tempfile.TemporaryDirectory() as scratch:  # same page-fitting as real applications
        for name, model_doc in (("cv", cv), ("letter", letter_doc)):
            _fitted, pdf, _report = fit(
                model_doc, lambda m, path: render_pdf(html(m), path), Path(scratch)
            )
            shutil.move(pdf, out / f"{name}.pdf")
            (out / f"{name}.pdf").chmod(0o600)
    report = {
        "job": f"{job['title']} — {job['company']}",
        "provider": provider,
        "model": model,
        "bridges": (
            "confirmed" if bridgemod.load(folder, bank) else ("preview" if links else "none")
        ),
        "ad_details": context.get("details", []),
        "outline": context.get("stories", []),
        "seconds": seconds,
        "written_by": origins,
        "requirements": [
            {"requirement": r["requirement"], "proofs": [p["id"] for p in r["proofs"]]}
            for r in context["map"]["rows"]
        ],
        "gaps": context["map"]["gaps"],
        "drafts": log,
    }
    (out / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), "utf-8")
    text = "\n\n".join([summary, *paragraphs])
    (out / "text.md").write_text(text + "\n", "utf-8")
    if remember and not preview_bridges:  # previews are not sent, so they do not count
        from . import crystalbank  # kept letters feed the crystal bank (model sentences only)

        with _SHARED_FILES:  # files every job updates: one job at a time
            stylecheck.remember(folder, {**job, "id": job_id}, paragraphs,
                                context.get("stories", []))
            crystalbank.save(folder, job, context.get("chosen", []))
    packaged = None
    if package and origins["letter"] == "model" and not preview_bridges:
        packaged = publish_package(folder, package, cv, letter_doc, confirmed_cv)
    return {"out": str(out), "seconds": seconds, "written_by": origins, "packaged": packaged}


def cv_versions(cv, confirmed_cv):
    """Most tailored first. The quality gate (first look: target title, two numbers, five
    keywords in the top third) decides; a model summary that dropped the figures falls back to
    the confirmed summary, then to the confirmed CV."""
    yield "tailored", cv
    heading = next(i for i, b in enumerate(cv["blocks"]) if b["type"] == "heading")
    original = next(i for i, b in enumerate(confirmed_cv["blocks"]) if b["type"] == "heading")
    mixed = copy.deepcopy(cv)
    mixed["blocks"][heading + 1] = copy.deepcopy(confirmed_cv["blocks"][original + 1])
    yield "tailored, confirmed summary", mixed
    yield "confirmed", confirmed_cv


def publish_package(folder, app_id, cv, letter_doc, confirmed_cv):
    """Make a checked local letter the application's real document set (docs_ready).

    Only for an application that hasn't been sent: an earlier unsent set is kept aside, never
    deleted. The old cloud letter task is closed so it doesn't write a second set."""
    from ..render import publish

    with transaction(folder) as connection:
        if connection.execute(
            "SELECT 1 FROM application_outcomes WHERE application_id=?", (app_id,)
        ).fetchone():
            raise ValueError("This application was already sent; its documents stay as sent.")
    target = folder / "applications" / app_id
    aside = target.with_name(f".{app_id}-replaced-{time.strftime('%Y%m%d-%H%M%S')}")
    if target.exists():
        target.rename(aside)
    path, used, errors = None, None, []
    for used, version in cv_versions(cv, confirmed_cv):
        try:
            path = publish(folder, app_id, {"cv": version, "letter": letter_doc})
            break
        except ValueError as error:
            errors.append(f"{used}: {str(error)[:300]}")
    if path is None:
        if aside.exists():
            aside.rename(target)  # nothing passed: the earlier set stays as it was
        raise ValueError("No document version passed the checks. " + " | ".join(errors))
    with transaction(folder) as connection:
        connection.execute("UPDATE applications SET state='docs_ready' WHERE id=?", (app_id,))
        connection.execute(
            "UPDATE tasks SET status='done', lease_id=NULL, leased_until=NULL, "
            "result_json=? WHERE application_id=? AND status!='done'",
            (json.dumps({"written_locally": True}), app_id),
        )
    return {"folder": str(path), "cv": used, "rejected": errors}


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--candidate", default=None)
    args.add_argument("--job", action="append", required=True)
    args.add_argument(
        "--provider",
        default=None,
        choices=["none", "mlx", "ollama", "claude", "codex", *llm.OPENAI_COMPATIBLE],
        help="default: mlx on Apple Silicon (in-process, fastest), otherwise ollama",
    )
    args.add_argument(
        "--model",
        default=None,
        help="model, or models in order separated by commas (default for ollama: "
        "qwen3:4b,qwen3.5:4b)",
    )
    args.add_argument("--reasoning", default="medium", choices=["none", "low", "medium", "high"])
    args.add_argument("--drafts", type=int, default=3)
    args.add_argument(
        "--letter", help="a finished letter to render and check instead of writing one"
    )
    args.add_argument(
        "--preview-bridges", action="store_true", help="use unconfirmed bridge lines (preview only)"
    )
    args.add_argument("--no-history", action="store_true", help="skip the earlier-letters checks")
    args.add_argument("--package", action="append",
                      help="application ID: publish passing documents as its set (one per "
                      "--job, in the same order)")
    args.add_argument("--draft-first", action="store_true",
                      help="cloud writers: the local MLX model drafts first, the cloud model "
                      "fixes the draft (also: writer_draft_first in the policy)")
    args.add_argument(
        "--no-remember", action="store_true", help="do not add this letter to history"
    )
    parsed = args.parse_args()
    if parsed.provider is None:
        from . import mlxengine

        parsed.provider = "mlx" if mlxengine.available() else "ollama"
    if parsed.model is None:
        parsed.model = {"ollama": LOCAL_MODELS, "mlx": "mlx-community/Qwen3-4B-4bit"}.get(
            parsed.provider, "gemini-3.5-flash-lite"
        )
    llm.REASONING = None if parsed.reasoning == "none" else parsed.reasoning
    candidate = parsed.candidate or (Path(policy.__file__) and None)
    if candidate is None:
        from ..db import data_root

        candidate = (data_root() / ".current").read_text("utf-8").strip()
    packages = parsed.package or []
    if packages and len(packages) != len(parsed.job):
        args.error("give one --package per --job, in the same order")
    packages = packages or [None] * len(parsed.job)
    if parsed.provider in hosts.HOSTS and not parsed.letter:  # several jobs per call
        jobs = list(zip(parsed.job, packages, strict=True))
        groups = -(-len(jobs) // BATCH_MAX)
        size = -(-len(jobs) // groups)  # even groups of at most BATCH_MAX
        for start in range(0, len(jobs), size):
            chunk = jobs[start:start + size]
            for result in run_batch(
                candidate, [j for j, _ in chunk], parsed.provider,
                packages=[p for _, p in chunk], preview_bridges=parsed.preview_bridges,
                use_history=not parsed.no_history, remember=not parsed.no_remember,
                draft_first=parsed.draft_first,
            ):
                print(json.dumps(result))
        return
    for job_id, package in zip(parsed.job, packages, strict=True):
        print(
            json.dumps(
                run(
                    candidate,
                    job_id,
                    parsed.provider,
                    parsed.model,
                    parsed.drafts,
                    parsed.letter,
                    preview_bridges=parsed.preview_bridges,
                    use_history=not parsed.no_history,
                    remember=not parsed.no_remember,
                    package=package,
                )
            )
        )

if __name__ == "__main__":
    main()
