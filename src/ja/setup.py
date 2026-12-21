"""Guided terminal setup: `ja setup --candidate ID`.

The same steps the skill runs in Claude Code or Codex, asked one question at a time.
Resumable: each step is skipped when it is already done. Model work goes through the
signed-in claude/codex CLI (your plan), never an API key.
"""

import json
from pathlib import Path

from . import mail, onboard, policy, schedule, workflow
from .db import data_root, transaction
from .inputs import language_levels

FAMILIES = {"1": "project_delivery", "2": "business_development_sales"}
COUNTRIES = "GB IE NL DE CH FR IT CA FI"


def ask_text(ask, question, *, required=False, default=None):
    suffix = f" [{default}]" if default else ""
    while True:
        value = ask(f"{question}{suffix}: ").strip() or (default or "")
        if value or not required:
            return value


def ask_yes(ask, question, default=False):
    hint = "Y/n" if default else "y/N"
    value = ask(f"{question} ({hint}): ").strip().lower()
    return default if not value else value in ("y", "yes")


def languages(value):
    """'en C1, fr A2' -> {'en': 'C1', 'fr': 'A2'}"""
    result = {}
    for part in value.split(","):
        bits = part.split()
        if len(bits) == 2:
            result[bits[0].lower()] = bits[1].upper()
    return result


def questionnaire(ask, say):
    say("\nA few questions. Press Enter to skip optional ones.")
    answers = {
        "name": ask_text(ask, "Full name as on your CV", required=True),
        "email": ask_text(ask, "Email for applications", required=True),
        "phone": ask_text(ask, "Phone (with country code)"),
        "city": ask_text(ask, "Current city", required=True),
        "linkedin": ask_text(ask, "LinkedIn URL"),
    }
    while True:
        parsed = languages(
            ask_text(ask, "Languages with CEFR level, e.g. 'en C1, fr A2'", required=True)
        )
        try:
            if parsed:
                language_levels(parsed, "Languages")
                answers["languages"] = parsed
                break
        except (ValueError, TypeError):
            pass
        say("Use two-letter language codes and CEFR levels, e.g. 'en C1, fr A2'.")
    countries = ask_text(ask, f"Target countries ({COUNTRIES})", required=True)
    answers["target_countries"] = [c.upper() for c in countries.replace(",", " ").split()]
    cities = ask_text(ask, "Preferred cities (comma separated)")
    answers["target_cities"] = [c.strip() for c in cities.split(",") if c.strip()]
    say("Role families: 1 = project delivery / coordination, 2 = business development / sales")
    picked = ask_text(ask, "Which (e.g. '1 2')", required=True, default="1 2")
    answers["role_families"] = [FAMILIES[k] for k in picked.split() if k in FAMILIES] or list(
        FAMILIES.values()
    )
    answers["needs_sponsorship"] = {
        "default": ask_yes(ask, "Do you need visa sponsorship to work in these countries?", True)
    }
    answers["willing_to_relocate"] = ask_yes(ask, "Willing to relocate?", True)
    answers["notice_period"] = ask_text(ask, "Notice period", default="1 month")
    earliest = ask_text(ask, "Earliest start date (YYYY-MM-DD)")
    if earliest:
        answers["earliest_start"] = earliest
    floor = ask_text(ask, "Minimum salary, e.g. 'GBP 40000' (Enter to skip)")
    if len(floor.split()) == 2 and floor.split()[1].isdigit():
        answers["salary_floor"] = {floor.split()[0].upper(): int(floor.split()[1])}
    answers["accept_privacy_notices"] = ask_yes(
        ask, "May Rolecraft tick employers' privacy-notice checkboxes for you?", True
    )
    answers["sensitive_answers"] = {
        key: "Prefer not to say" for key in ("gender", "ethnicity", "disability")
    }
    return answers


def run(folder: Path, candidate: str, *, ask=input, say=print, invoker=None):
    report = {"candidate": candidate, "steps": []}

    def done(step, **extra):
        report["steps"].append({"step": step, **extra})

    status = onboard.readiness(folder)["checks"]
    say(f"Rolecraft setup for '{candidate}'. Data stays in {folder}.")

    if not status["documents_ingested"]:
        while True:
            directory = Path(
                ask_text(ask, "Folder with your CVs, cover letters, certificates", required=True)
            ).expanduser()
            if directory.is_dir():
                break
            say("That folder does not exist.")
        result = onboard.ingest(folder, directory)
        done("documents", added=len(result["added"]))

    if not status["answers_recorded"]:
        answers = questionnaire(ask, say)
        scratch = folder / "onboarding" / "setup-answers.json"
        scratch.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        scratch.write_text(json.dumps(answers, ensure_ascii=False, indent=2), "utf-8")
        scratch.chmod(0o600)
        onboard.record_answers(folder, scratch)
        done("answers")

    if not status["profile_confirmed"]:
        say("\nBuilding your profile from the documents (one call on your Claude/Codex plan)...")
        kwargs = {"invoker": invoker} if invoker else {}
        staged = onboard.compile_and_stage(folder, **kwargs)
        say(f"Review it here: {staged['review_file']}")
        if ask_yes(ask, "Is the profile correct? Confirm it", False):
            with transaction(folder) as connection:
                workflow.confirm(connection, staged["digest"])
            done("profile", confirmed=True)
        else:
            say(
                "Edit onboarding/profile-draft.json (or ask Claude/Codex to fix it), "
                "then run `ja setup` again."
            )
            done("profile", confirmed=False)
            return report

    if not policy.auto_submit_enabled(folder):
        say("\n" + policy.CONSENT_TEXT)
        if ask_yes(ask, "Allow automatic submission on these terms?", False):
            policy.set_submission(folder, "auto", consent=True)
            done("auto_submit", enabled=True)
        else:
            policy.set_submission(folder, "review")
            done("auto_submit", enabled=False)

    settings = policy.load(folder)
    if not settings.get("discovery", {}).get("seeds"):
        seeds = ask_text(ask, "Path to your job-board list (seeds.json), Enter to add later")
        if seeds:
            settings.setdefault("discovery", {})["seeds"] = str(Path(seeds).expanduser())
            policy.save(folder, settings)
            done("seeds")

    if not settings.get("mailbox") and ask_yes(ask, "Track employer replies from your inbox?"):
        host = ask_text(ask, "IMAP server", default="imap.gmail.com")
        user = ask_text(
            ask,
            "Mailbox user",
            default=json.loads(
                (folder / "onboarding" / "setup-answers.json").read_text("utf-8")
            ).get("email")
            if (folder / "onboarding" / "setup-answers.json").is_file()
            else None,
        )
        configured = mail.configure(folder, host=host, user=user)
        say("Store an app password (Rolecraft never sees it). Run this and paste it:")
        say("  " + configured["store_password"])
        done("mailbox")

    settings = policy.load(folder)
    settings.setdefault("digest", {}).setdefault("notify", False)
    policy.save(folder, settings)
    if ask_yes(ask, "Run automatically every day in the background?", True):
        result = schedule.install(candidate, folder, settings)
        done("schedule", installed=True, detail=result)
        say("Installed. Ask for a report any time: `ja report` (or ask Claude/Codex).")
    else:
        done("schedule", installed=False)
        say("On demand only: `ja run --phase all` (or ask Claude/Codex to apply).")

    (data_root() / ".current").write_text(candidate, "utf-8")  # later commands need no --candidate
    report["ready"] = onboard.readiness(folder)
    return report
