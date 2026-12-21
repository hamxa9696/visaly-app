"""Install the unattended schedule: launchd on macOS, Task Scheduler on Windows, crontab
elsewhere.

Every scheduled time runs `ja run --candidate ID`; the runner decides what is due.
"""

import os
import plistlib
import shutil
import subprocess
import sys
from datetime import time as clock
from xml.sax.saxutils import escape
from pathlib import Path

from .db import data_root

LABEL = "com.rolecraft.{candidate}"
CRON_MARK = "# rolecraft:{candidate}"
TASK_NAME = "Rolecraft\\{candidate}"


def times(settings):
    schedule = settings.get("schedule", {})
    values = [
        schedule.get("daily_at", "07:00"),
        *schedule.get("slots", ["08:00", "13:00", "18:00"]),
    ]
    parsed = sorted({clock.fromisoformat(value) for value in values})
    return [(value.hour, value.minute) for value in parsed]


def program(candidate):
    return [sys.executable, "-m", "ja", "run", "--candidate", candidate]


def launchd_plist(candidate, folder, settings):
    logs = folder / "logs"
    return {
        "Label": LABEL.format(candidate=candidate),
        "ProgramArguments": program(candidate),
        "StartCalendarInterval": [{"Hour": h, "Minute": m} for h, m in times(settings)],
        "EnvironmentVariables": {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "JA_DATA_HOME": str(data_root()),
            **({"JA_CHROMIUM": os.environ["JA_CHROMIUM"]} if os.environ.get("JA_CHROMIUM") else {}),
        },
        "StandardOutPath": str(logs / "run.log"),
        "StandardErrorPath": str(logs / "run.err"),
        "RunAtLoad": False,
    }


def cron_lines(candidate, settings):
    command = " ".join(f"'{part}'" for part in program(candidate))
    env = f"JA_DATA_HOME='{data_root()}' PATH='{os.environ.get('PATH', '')}'"
    mark = CRON_MARK.format(candidate=candidate)
    return [f"{m} {h} * * * {env} {command} >/dev/null 2>&1 {mark}" for h, m in times(settings)]


def task_name(candidate):
    return TASK_NAME.format(candidate=candidate)


def windowless_python():
    """pythonw.exe beside the running python.exe: a scheduled run opens no console window."""
    quiet = Path(sys.executable).with_name("pythonw.exe")
    return str(quiet) if quiet.is_file() else sys.executable


def task_launcher(candidate, folder):
    """The small script Task Scheduler starts: Task Scheduler cannot set environment variables
    or send output to a file, so the script does both, then runs `ja run`."""
    logs = folder / "logs"
    environment = {"JA_DATA_HOME": str(data_root())}
    if os.environ.get("JA_CHROMIUM"):
        environment["JA_CHROMIUM"] = os.environ["JA_CHROMIUM"]
    return "\n".join([
        "import os, runpy, sys",
        f"os.environ.update({environment!r})",
        f"sys.stdout = open({str(logs / 'run.log')!r}, 'a', encoding='utf-8')",
        f"sys.stderr = open({str(logs / 'run.err')!r}, 'a', encoding='utf-8')",
        f"sys.argv = ['ja', 'run', '--candidate', {candidate!r}]",
        "runpy.run_module('ja', run_name='__main__', alter_sys=True)",
        "",
    ])


def task_xml(candidate, launcher, settings):
    """Task Scheduler's definition: one daily trigger per scheduled time, as this user, only
    while they are signed in (no stored password), started late after sleep."""
    triggers = "".join(
        "<CalendarTrigger>"
        f"<StartBoundary>2026-01-01T{h:02d}:{m:02d}:00</StartBoundary><Enabled>true</Enabled>"
        "<ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay></CalendarTrigger>"
        for h, m in times(settings))
    return (
        '<?xml version="1.0" encoding="UTF-16"?>\n'
        '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">'
        f"<RegistrationInfo><Description>{escape(f'Rolecraft runs for {candidate}')}"
        "</Description></RegistrationInfo>"
        f"<Triggers>{triggers}</Triggers>"
        '<Principals><Principal id="Author"><LogonType>InteractiveToken</LogonType>'
        "<RunLevel>LeastPrivilege</RunLevel></Principal></Principals>"
        "<Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>"
        "<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>"
        "<StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>"
        "<StartWhenAvailable>true</StartWhenAvailable>"
        "<ExecutionTimeLimit>PT4H</ExecutionTimeLimit><Enabled>true</Enabled></Settings>"
        '<Actions Context="Author"><Exec>'
        f"<Command>{escape(windowless_python())}</Command>"
        f'<Arguments>-X utf8 {escape(chr(34) + str(launcher) + chr(34))}</Arguments>'
        f"<WorkingDirectory>{escape(str(Path(launcher).parent))}</WorkingDirectory>"
        "</Exec></Actions></Task>"
    )


def _schtasks(*args):
    try:
        return subprocess.run(["schtasks", *args], capture_output=True, text=True, check=False,
                              timeout=60)
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError(f"Task Scheduler could not be reached: {error}") from error


def _install_windows(candidate, folder, settings, dry_run):
    launcher = data_root() / "schedule" / f"{candidate}.py"
    xml = task_xml(candidate, launcher, settings)
    if dry_run:
        return {"scheduler": "taskschd", "task": task_name(candidate), "times": times(settings),
                "launcher": str(launcher), "xml": xml}
    (folder / "logs").mkdir(mode=0o700, exist_ok=True)
    launcher.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    launcher.write_text(task_launcher(candidate, folder), "utf-8")
    definition = launcher.with_suffix(".xml")
    definition.write_text(xml, "utf-16")
    try:
        done = _schtasks("/Create", "/TN", task_name(candidate), "/XML", str(definition), "/F")
    finally:
        definition.unlink(missing_ok=True)
    if done.returncode:
        raise ValueError(f"Task Scheduler could not add the schedule: "
                         f"{(done.stderr or done.stdout).strip()}")
    return {"scheduler": "taskschd", "task": task_name(candidate), "times": times(settings)}


def install(candidate, folder, settings, *, dry_run=False):
    if sys.platform == "win32":
        return _install_windows(candidate, folder, settings, dry_run)
    if sys.platform == "darwin":
        content = launchd_plist(candidate, folder, settings)
        path = Path.home() / "Library/LaunchAgents" / f"{content['Label']}.plist"
        if dry_run:
            return {
                "scheduler": "launchd",
                "path": str(path),
                "times": times(settings),
                "plist": content,
            }
        (folder / "logs").mkdir(mode=0o700, exist_ok=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        domain = f"gui/{os.getuid()}"
        subprocess.run(
            ["launchctl", "bootout", domain, str(path)], capture_output=True, check=False
        )
        path.write_bytes(plistlib.dumps(content))
        loaded = subprocess.run(
            ["launchctl", "bootstrap", domain, str(path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if loaded.returncode:
            raise ValueError(f"launchctl could not load the schedule: {loaded.stderr.strip()}")
        return {"scheduler": "launchd", "path": str(path), "times": times(settings)}
    lines = cron_lines(candidate, settings)
    if dry_run:
        return {"scheduler": "cron", "times": times(settings), "lines": lines}
    if not shutil.which("crontab"):
        raise ValueError("No supported scheduler found (launchd or crontab).")
    current = subprocess.run(["crontab", "-l"], capture_output=True, text=True, check=False).stdout
    mark = CRON_MARK.format(candidate=candidate)
    kept = [line for line in current.splitlines() if mark not in line]
    subprocess.run(["crontab", "-"], input="\n".join(kept + lines) + "\n", text=True, check=True)
    return {"scheduler": "cron", "times": times(settings)}


def uninstall(candidate):
    if sys.platform == "win32":
        _schtasks("/Delete", "/TN", task_name(candidate), "/F")
        (data_root() / "schedule" / f"{candidate}.py").unlink(missing_ok=True)
        return {"removed": task_name(candidate)}
    if sys.platform == "darwin":
        label = LABEL.format(candidate=candidate)
        path = Path.home() / "Library/LaunchAgents" / f"{label}.plist"
        subprocess.run(
            ["launchctl", "bootout", f"gui/{os.getuid()}", str(path)],
            capture_output=True,
            check=False,
        )
        path.unlink(missing_ok=True)
        return {"removed": str(path)}
    current = subprocess.run(["crontab", "-l"], capture_output=True, text=True, check=False).stdout
    mark = CRON_MARK.format(candidate=candidate)
    kept = [line for line in current.splitlines() if mark not in line]
    subprocess.run(["crontab", "-"], input="\n".join(kept) + "\n", text=True, check=True)
    return {"removed": "crontab entries"}


def status(candidate, settings):
    if sys.platform == "win32":
        found = _schtasks("/Query", "/TN", task_name(candidate)).returncode == 0
        return {"scheduler": "taskschd", "installed": found, "loaded": found,
                "times": times(settings)}
    if sys.platform == "darwin":
        label = LABEL.format(candidate=candidate)
        path = Path.home() / "Library/LaunchAgents" / f"{label}.plist"
        loaded = (
            subprocess.run(
                ["launchctl", "print", f"gui/{os.getuid()}/{label}"],
                capture_output=True,
                check=False,
            ).returncode
            == 0
        )
        return {
            "scheduler": "launchd",
            "installed": path.is_file(),
            "loaded": loaded,
            "times": times(settings),
        }
    current = subprocess.run(["crontab", "-l"], capture_output=True, text=True, check=False).stdout
    mark = CRON_MARK.format(candidate=candidate)
    return {"scheduler": "cron", "installed": mark in current, "times": times(settings)}
