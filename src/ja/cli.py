import argparse
import json
import os
import re
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from . import (
    boards,
    desktop,
    digest,
    discovery,
    forms,
    hosts,
    mail,
    onboard,
    policy,
    portal,
    schedule,
    screening,
    setup,
    sponsors,
    tracking,
    workflow,
)
from . import run as runner
from .db import Busy, candidate_root, data_root, exclusive, transaction
from .inputs import read_job, read_object
from .market import load_catalog, resolve_market, skill_root
from .render import chromium_override, dependencies, render_pdf
from .run import DEFAULT_COUNTRIES


def parser():
    cli = argparse.ArgumentParser(prog="ja", description="Rolecraft's local document engine")
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--candidate", default=argparse.SUPPRESS)
    shared.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Emit JSON (also the default in this development build).",
    )
    cli.add_argument("--candidate", default=argparse.SUPPRESS)
    cli.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    commands = cli.add_subparsers(dest="command", required=True)
    doctor = commands.add_parser("doctor", parents=[shared])
    doctor.add_argument(
        "--render", action="store_true", help="Test Chromium and render dependencies."
    )
    candidate = commands.add_parser("candidate", parents=[shared])
    candidates = candidate.add_subparsers(dest="action", required=True)
    stage = candidates.add_parser("stage", parents=[shared])
    stage.add_argument("--profile", type=Path, required=True)
    stage.add_argument("--sources", type=Path, required=True)
    confirm = candidates.add_parser("confirm", parents=[shared])
    confirm.add_argument("--digest", required=True)
    candidates.add_parser("status", parents=[shared])
    run_policy = candidates.add_parser("policy", parents=[shared])
    run_policy.add_argument("--submission", choices=policy.SUBMISSION_MODES)
    run_policy.add_argument("--consent", action="store_true")
    market = commands.add_parser("market", parents=[shared])
    markets = market.add_subparsers(dest="action", required=True)
    markets.add_parser("list", parents=[shared])
    resolve = markets.add_parser("resolve", parents=[shared])
    resolve.add_argument("file", type=Path)
    job = commands.add_parser("job", parents=[shared])
    jobs = job.add_subparsers(dest="action", required=True)
    add = jobs.add_parser("import", parents=[shared])
    add.add_argument("file", type=Path)
    show = jobs.add_parser("vacancy", parents=[shared])
    show.add_argument("vacancy_id")
    enrich = jobs.add_parser("enrich", parents=[shared])
    enrich.add_argument("vacancy_id")
    enrich.add_argument("file", type=Path)
    discover = commands.add_parser("discover", parents=[shared])
    discover.add_argument("--seeds", type=Path, required=True)
    rank = commands.add_parser("rank", parents=[shared])
    rank.add_argument("--allow-unspecified", action="store_true")
    rank.add_argument("--limit", type=int, default=15)
    rank.add_argument("--remote", action="store_true", help="Remote vacancies only; no visa needed")
    rank.add_argument("--remote-market", help="Country code for CV conventions of remote ads")
    rank.add_argument("--all-roles", action="store_true", help="Do not filter by role family")
    app = commands.add_parser("application", parents=[shared])
    application = app.add_subparsers(dest="action", required=True)
    pkg = application.add_parser("package", parents=[shared])
    pkg.add_argument("application_id")
    review = application.add_parser("review", parents=[shared])
    review.add_argument("application_id")
    review.add_argument("--answers", type=Path)
    submit = application.add_parser("submit", parents=[shared])
    submit.add_argument("application_id")
    submit.add_argument("--answers", type=Path)
    submit.add_argument("--approved-review")
    outcome = application.add_parser("record", parents=[shared])
    outcome.add_argument("application_id")
    outcome.add_argument("--status", choices=tracking.OUTCOMES, required=True)
    outcome.add_argument("--reference")
    outcome.add_argument("--observed", required=True)
    email = application.add_parser("email", parents=[shared])
    email.add_argument("application_id")
    email.add_argument("file", type=Path)
    report = commands.add_parser("report", parents=[shared])
    report.add_argument("--markdown", action="store_true", help="status table only, as Markdown")
    report.add_argument("--status", action="store_true", help="status data only, as JSON")
    report.add_argument("--since", help="ISO date/time; default: since the last report")
    prepare = commands.add_parser("prepare", parents=[shared])
    prepare.add_argument("--job", required=True)
    commands.add_parser("next", parents=[shared])
    done = commands.add_parser("done", parents=[shared])
    done.add_argument("task_id")
    done.add_argument("result")
    done.add_argument("--lease", required=True)
    fail = commands.add_parser("fail", parents=[shared])
    fail.add_argument("task_id")
    fail.add_argument("reason")
    fail.add_argument("--lease", required=True)
    commands.add_parser("status", parents=[shared])
    commands.add_parser("ledger", parents=[shared])
    commands.add_parser("setup", parents=[shared], help="guided first-time setup in the terminal")
    digest_cmd = commands.add_parser("digest", parents=[shared])
    digest_cmd.add_argument("--since", help="ISO date/time; default: since the last digest")
    digest_cmd.add_argument("--notify", action="store_true", help="also show a Mac notification")
    answer_cmd = commands.add_parser("answer", parents=[shared])
    answer_cmd.add_argument("--label", required=True, help="the form question, as shown")
    answer_cmd.add_argument("--value", required=True)
    retry_cmd = commands.add_parser("retry", parents=[shared])
    retry_cmd.add_argument("application_ids", nargs="+")
    mail_cmd = commands.add_parser("mail", parents=[shared])
    mail_cmd.add_argument("action", choices=("setup", "check", "status"))
    mail_cmd.add_argument("--host", dest="imap_host")
    mail_cmd.add_argument("--user")
    mail_cmd.add_argument("--folder", dest="imap_folder", default="INBOX")
    mail_cmd.add_argument("--port", type=int, default=993)
    portal_cmd = commands.add_parser("portal", parents=[shared])
    portal_cmd.add_argument("action", choices=("login", "recipes"))
    portal_cmd.add_argument("--url")
    registers = commands.add_parser("registers")
    registers.add_argument(
        "action", choices=("refresh", "status", "lookup", "import", "boards", "workday")
    )
    registers.add_argument("--force", action="store_true")
    registers.add_argument("--company")
    registers.add_argument(
        "--country",
        choices=("GB", "NL", "IE", "CA", "FI", "DK", "DE", "SE", "NO", "LU", "PT",
                 "AE", "SA", "QA", "KW", "OM", "BH"),
    )
    registers.add_argument("--region", help="Province code for programme lists, e.g. NS")
    registers.add_argument("--source", help="List to import: FI-CERT, CA-AIP-NB or CA-AIP-PE")
    registers.add_argument("--file", type=Path, help="File you downloaded (PDF, HTML, CSV, text)")
    registers.add_argument("--url", help="The official page the file came from")
    registers.add_argument("--limit", type=int, default=20, help="Employers to check for boards")
    registers.add_argument("--countries", nargs="+", default=list(DEFAULT_COUNTRIES))
    formcheck = commands.add_parser(
        "formcheck", help="Visaly's form helper on live job forms, with a made-up candidate; nothing sent")
    formcheck.add_argument("--providers", nargs="+", help="only these systems, e.g. greenhouse lever")
    formcheck.add_argument("--per", type=int, default=1, help="open jobs to try from each employer board")
    formcheck.add_argument("--no-pages", action="store_true", help="only jobs found on public boards")
    formcheck.add_argument("--urls", type=Path, help="a JSON list of {name, url} to check instead")
    formcheck.add_argument("--no-ai", action="store_true", help="the rules only, without the AI steps")
    formcheck.add_argument("--headless", action="store_true", help="no visible browser window")
    formcheck.add_argument("--record", action="store_true",
                           help="write each platform's result into form-types.yaml (in a checkout)")
    form_learning = commands.add_parser(
        "forms", parents=[shared], help="What filled forms taught Visaly (formlearn.py)")
    form_steps = form_learning.add_subparsers(dest="action", required=True)
    form_steps.add_parser("learn", parents=[shared],
                          help="write learned.json: label aliases, option synonyms, site traits")
    form_report = form_steps.add_parser(
        "report", parents=[shared], help="reasons fields were left, fill rate, AI calls per form")
    form_report.add_argument("--days", type=int, default=7)
    run = commands.add_parser("run", parents=[shared])
    run.add_argument("--phase", choices=("auto", "daily", "slot", "all"), default="auto")
    run.add_argument("--host", choices=("auto", *hosts.HOSTS))
    commands.add_parser("pause", parents=[shared])
    commands.add_parser("resume", parents=[shared])
    commands.add_parser("usage", parents=[shared])
    sched = commands.add_parser("schedule", parents=[shared])
    sched.add_argument("action", choices=("install", "status", "remove"))
    sched.add_argument("--dry-run", action="store_true")
    onboarding = commands.add_parser("onboard", parents=[shared])
    steps = onboarding.add_subparsers(dest="action", required=True)
    ingest = steps.add_parser("ingest", parents=[shared])
    ingest.add_argument("directory", type=Path)
    answers = steps.add_parser("answers", parents=[shared])
    answers.add_argument("file", type=Path)
    compile_step = steps.add_parser("compile", parents=[shared])
    compile_step.add_argument("--host", choices=("auto", *hosts.HOSTS))
    steps.add_parser("status", parents=[shared])
    return cli


def doctor(smoke_test):
    report = {
        "python": sys.version.split()[0],
        "data_root": str(data_root()),
        "skill": str(skill_root()),
        "skill_present": (skill_root() / "SKILL.md").is_file(),
        "hosts_on_path": {name: shutil.which(name) for name in ("codex", "claude")},
        "model_work": "this Claude Code / Codex session"
        if hosts.in_session()
        else "the signed-in claude/codex CLI",
        "billing": hosts.routing().get("billing", "plan"),
        "api_keys_ignored": [name for name in hosts.API_KEY_VARIABLES if name in os.environ]
        if hosts.routing().get("billing", "plan") != "api"
        else [],
        "render_dependencies": dependencies(),
    }
    if not smoke_test:
        return (0 if report["skill_present"] else 2), report
    import tempfile

    try:
        if not all(report["render_dependencies"][key] for key in ("docx", "pypdf")):
            raise ValueError("Install the render extra before testing Chromium.")
        with tempfile.TemporaryDirectory(prefix="rolecraft-doctor-") as temporary:
            render_pdf("<!doctype html><p>Rolecraft</p>", Path(temporary) / "doctor.pdf")
        report["render_ready"] = True
        return 0, report
    except (ValueError, OSError) as error:
        report.update(render_ready=False, render_error=str(error))
        return 2, report


def execute(args):
    if args.command == "doctor":
        return doctor(args.render)
    if args.command == "formcheck":
        from . import formcheck as checker  # noqa: PLC0415 - loads the browser only when asked

        found = checker.main(args.providers, per=args.per, pages=not args.no_pages, urls=args.urls,
                             ai=not args.no_ai, headless=args.headless, record=args.record,
                             say=lambda text: print(text, file=sys.stderr, flush=True))
        return 0, found
    if args.command == "registers":
        if args.action == "refresh":
            results = sponsors.refresh(force=args.force)
            return (2 if any(r["status"] == "error" for r in results) else 0), {
                "registers": results
            }
        if args.action == "status":
            return 0, {"registers": sponsors.status(), "boards": boards.status()}
        if args.action == "import":
            if not (args.source and args.file and args.url):
                raise ValueError("Import needs --source, --file and --url.")
            return 0, sponsors.import_file(args.source, args.file, args.url)
        if args.action == "workday":
            if not (args.url and args.company and args.country):
                raise ValueError("Adding a Workday site needs --url, --company and --country.")
            return 0, boards.add(args.url, args.company, args.country)
        if args.action == "boards":
            if not 1 <= args.limit <= 500:
                raise ValueError("Choose a limit between 1 and 500.")
            found = boards.build(args.countries, limit=args.limit)
            return 0, {**found, "total": boards.status()}
        if not args.company or not args.country:
            raise ValueError("Lookup needs --company and --country.")
        return 0, {"match": sponsors.signals(args.company, args.country, args.region)}
    if args.command == "market":
        if args.action == "list":
            version, markets, _ = load_catalog(skill_root())
            return 0, {
                "standards_version": version,
                "markets": [
                    {
                        "id": key,
                        "locale": rule.get("local_locale", rule["english_locale"]),
                        "paper": rule["paper"],
                        "document_locales": rule["document_locales"],
                    }
                    for key, rule in sorted(markets.items())
                ],
            }
        job = read_job(read_object(args.file))
        candidate = getattr(args, "candidate", None)
        if not candidate:
            return 0, resolve_market(job).summary()
        with transaction(candidate_root(candidate)) as connection:
            revision = workflow.confirmed_profile(connection)
            if not revision:
                raise ValueError(
                    "Confirm the candidate profile before checking language eligibility."
                )
            languages = json.loads(revision["profile_json"]).get("languages", {})
        return 0, resolve_market(job, languages).summary()
    default_candidate = os.environ.get("JA_CANDIDATE")
    current = data_root() / ".current"
    if not default_candidate and current.is_file():
        default_candidate = current.read_text("utf-8").strip()
    candidate = getattr(args, "candidate", None) or default_candidate
    create = (
        args.command == "setup"
        or (args.command == "candidate" and args.action == "stage")
        or (args.command == "onboard" and args.action in ("ingest", "answers"))
    )
    folder = candidate_root(candidate, create=create)
    if args.command == "setup":
        return 0, setup.run(folder, candidate)
    if args.command == "onboard":
        if args.action == "ingest":
            return 0, onboard.ingest(folder, args.directory)
        if args.action == "answers":
            return 0, onboard.record_answers(folder, args.file)
        if args.action == "compile":
            return 0, onboard.compile_and_stage(folder, host=args.host)
        report = onboard.readiness(folder)
        return (0 if report["ready"] else 2), report
    if args.command == "run":
        return 0, runner.run(folder, phase=args.phase, host=args.host)
    if args.command == "forms":
        from . import formlearn  # noqa: PLC0415

        if args.action == "learn":
            return 0, formlearn.learn(folder)
        if not 1 <= args.days <= 365:
            raise ValueError("Choose between 1 and 365 days.")
        return 0, formlearn.report(folder, days=args.days)
    if args.command == "digest":
        since = datetime.fromisoformat(args.since) if args.since else None
        return 0, digest.build(folder, since=since, send_notification=args.notify)
    if args.command == "report" and not (args.markdown or args.status):
        since = datetime.fromisoformat(args.since) if args.since else None
        built = digest.build(folder, since=since)
        return 0, {**built, "text": Path(built["markdown"]).read_text("utf-8")}
    if args.command == "answer":
        return 0, screening.remember(folder, args.label, args.value)
    if args.command == "retry":
        return 0, {"retried": [runner.retry(folder, item) for item in args.application_ids]}
    if args.command == "mail":
        if args.action == "setup":
            return 0, mail.configure(
                folder,
                host=args.imap_host,
                user=args.user,
                mailbox=args.imap_folder,
                port=args.port,
            )
        if args.action == "check":
            settings = policy.load(folder)
            host = hosts.detect_host(settings.get("host"))
            return 0, mail.check(folder, host=host)
        with transaction(folder) as connection:
            rows = connection.execute(
                "SELECT action, COUNT(*) AS n FROM mail_seen GROUP BY action"
            ).fetchall()
            cursor = [dict(r) for r in connection.execute("SELECT * FROM mail_cursor")]
        return 0, {"messages": {r["action"]: r["n"] for r in rows}, "cursor": cursor}
    if args.command == "portal":
        if args.action == "login":
            if not args.url:
                raise ValueError("Login needs --url with the vacancy's apply link.")
            return 0, forms.login(folder, args.url, chromium_override())
        recipes = sorted((folder / "portal_recipes").glob("*.json"))
        return 0, {"recipes": [json.loads(path.read_text("utf-8")) for path in recipes]}
    if args.command in ("pause", "resume"):
        return 0, runner.set_paused(folder, args.command == "pause")
    if args.command == "schedule":
        settings = policy.load(folder)
        if args.action == "install":
            return 0, schedule.install(candidate, folder, settings, dry_run=args.dry_run)
        if args.action == "remove":
            return 0, schedule.uninstall(candidate)
        return 0, schedule.status(candidate, settings)
    if args.command == "discover":
        seeds = read_object(args.seeds).get("boards")
        with transaction(folder) as connection:
            state = discovery.states(connection)
        batches = list(discovery.fetch_batches(seeds, state))
        with transaction(folder) as connection:
            return 0, {"boards": discovery.persist(connection, batches)}
    if args.command == "application" and args.action in {"review", "submit"}:
        with transaction(folder) as connection:
            package = tracking.ready_package(connection, folder, args.application_id)
        answers = read_object(args.answers) if args.answers else {}
        if args.action == "review":
            return 0, portal.review_application(package, answers, chromium_override())

        def begin(approved):
            with transaction(folder) as connection:
                tracking.begin_submission(connection, args.application_id, approved)

        def finish(observation):
            with transaction(folder) as connection:
                return tracking.finish_submission(
                    connection,
                    folder,
                    args.application_id,
                    observation,
                )

        approved = args.approved_review
        if approved is None and not policy.auto_submit_enabled(folder):
            raise ValueError(
                "Automatic submission is off for this candidate. Enable it once at onboarding "
                "with `ja candidate policy --submission auto --consent`, or pass --approved-review."
            )
        result = portal.route_application(
            package,
            answers,
            approved,
            chromium_override(),
            begin,
            finish,
        )
        return (0 if result["state"] == "submitted" else 5), result
    with transaction(folder, create=create) as connection:
        if args.command == "candidate" and args.action == "policy":
            if args.submission:
                return 0, policy.set_submission(folder, args.submission, consent=args.consent)
            return 0, policy.load(folder)
        if args.command == "candidate":
            if args.action == "stage":
                return 0, workflow.stage(connection, folder, args.profile, args.sources)
            if args.action == "confirm":
                return 0, workflow.confirm(connection, args.digest)
            return 0, workflow.status(connection)
        if args.command == "job":
            if args.action == "vacancy":
                row, vacancy = discovery.vacancy(connection, args.vacancy_id)
                return 0, {"vacancy_id": row["id"], "expired": row["missed_runs"] >= 2, **vacancy}
            if args.action == "enrich":
                job = discovery.enrich(connection, args.vacancy_id, read_object(args.file))
                return 0, workflow.store_job(connection, job)
            return 0, workflow.import_job(connection, args.file)
        if args.command == "rank":
            if not 1 <= args.limit <= 200:
                raise ValueError("Shortlist limit must be between 1 and 200.")
            revision = workflow.confirmed_profile(connection)
            profile = json.loads(revision["profile_json"]) if revision else None
            return 0, discovery.shortlist(
                connection,
                args.allow_unspecified,
                args.limit,
                profile,
                remote_only=args.remote,
                roles_only=not args.all_roles,
                remote_market=args.remote_market,
            )
        if args.command == "application":
            if args.action == "package":
                return 0, tracking.ready_package(connection, folder, args.application_id)
            if args.action == "email":
                return 0, mail.import_email(connection, folder, args.application_id, args.file)
            return 0, tracking.record_outcome(
                connection, folder, args.application_id, args.status, args.reference, args.observed
            )
        if args.command == "report":
            if args.markdown:
                return 0, tracking.report_markdown(connection)
            return 0, tracking.report(connection)
        if args.command == "prepare":
            return 0, workflow.prepare(connection, args.job)
        if args.command == "next":
            return workflow.lease(connection)
        if args.command == "done":
            if args.result == "-":
                result = json.load(sys.stdin)
                if not isinstance(result, dict):
                    raise ValueError("A task result must be a JSON object.")
            else:
                result = read_object(args.result)
            return workflow.complete(connection, folder, args.task_id, args.lease, result)
        if args.command == "fail":
            return 5, workflow.fail(connection, args.task_id, args.lease, args.reason)
        if args.command == "ledger":
            return 0, workflow.ledger(connection)
        if args.command == "usage":
            return 0, {"calls": runner.usage(connection), "letters": workflow.ledger(connection)}
        return 0, workflow.status(connection)


READ_ONLY = {"report", "status", "rank", "doctor", "usage", "ledger", "digest", "market"}
READ_ONLY_ACTIONS = {"status", "lookup", "list", "resolve", "vacancy", "package", "report"}


def writes(args):
    """Commands that change candidate data take the single-writer lock."""
    if args.command in READ_ONLY:
        return False
    action = next(
        (
            getattr(args, name)
            for name in ("action", "step", "candidate_action")
            if getattr(args, name, None)
        ),
        None,
    )
    return action not in READ_ONLY_ACTIONS


def main(argv=None):
    if argv is None:  # the `ja` command itself (not a call from Python)
        rerun = desktop.utf8_rerun("ja", sys.argv[1:])
        if rerun is not None:
            return rerun
    args = parser().parse_args(argv)
    try:
        if writes(args):
            with exclusive():
                code, result = execute(args)
        else:
            code, result = execute(args)
    except Busy as error:
        code, result = 7, {"status": "busy", "error": str(error)}
    except hosts.HostPending as pending:
        code, result = (
            6,
            {
                "status": "needs_session",
                "tasks": pending.tasks,
                "next": "Do each task yourself: read the prompt file and write only the requested "
                "JSON to the answer file. Then run the same command again.",
            },
        )
    except hosts.HostLimit as error:
        code, result = (
            4,
            {
                "error": f"Your Claude/Codex plan limit was reached: {error}",
                "next": "Try again after the limit resets; scheduled runs continue on their own.",
            },
        )
    except (hosts.HostError, hosts.TaskFailed) as error:
        message = str(error)
        result = {"error": message}
        if re.search(r"log ?in|logged in|auth", message, re.IGNORECASE):
            result["next"] = (
                "Sign in once: run `claude` and type /login (or `codex login`), then rerun. "
                "This uses your plan; no API key is needed."
            )
        code = 3
    except (ValueError, TypeError, OSError, sqlite3.Error) as error:
        code, result = 2, {"error": str(error)}
    except KeyboardInterrupt:
        code, result = 130, {"stopped": True, "next": "Run the same command again to continue."}
    print(result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, indent=2))
    return code
