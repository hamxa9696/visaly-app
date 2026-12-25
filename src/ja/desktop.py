"""Small things the computer itself does, per system: notifications, showing a file in its
folder, and how much memory there is. macOS keeps exactly what it did before; Windows has its
own path; Linux uses notify-send and /proc/meminfo when they are there; anything else does
nothing quietly."""

import contextlib
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW: a helper started on Windows opens no console


def windows():
    return sys.platform == "win32"


def browsers_here(prefix=None):
    """On Windows, Visaly's browser lives in its own folder (.venv\\ms-playwright, put there by
    install.ps1), and every Visaly process is pointed at it. In %LOCALAPPDATA% it was not safe:
    an install or a start by an app from the Microsoft Store (the Codex or Claude app) sees a
    private copy of that folder, so the browser landed where Visaly could not find it, or where
    Windows would not start it ("side-by-side configuration is incorrect"). Returns the folder
    used, or None (other systems, a folder of the candidate's own choosing, or none there)."""
    if not windows() or os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        return None
    folder = os.path.join(prefix or sys.prefix, "ms-playwright")
    if not os.path.isdir(folder):
        return None
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = folder
    return folder


def trust_windows():
    """On Windows, check web certificates with Windows itself, as Chrome and Edge do. Python's
    own check knows only the certificates already on the computer, so a site that leaves out
    the middle certificate of its chain (ind.nl, the Dutch register of recognised sponsors)
    failed with CERTIFICATE_VERIFY_FAILED, though every browser opens it: Windows fetches the
    missing one. Returns True when switched on; nothing changes on other systems."""
    if not windows():
        return False
    try:
        import truststore  # noqa: PLC0415 - installed with Visaly on Windows only
    except ImportError:
        return False
    truststore.inject_into_ssl()
    return True


def write_private(path, text):
    """Write a text file whole or not at all, readable only by the candidate. Each write has
    a temporary file of its own beside it: two threads saving the same file at once (the
    answer bank, while two forms are being filled) once shared one temporary file, and the
    longer save's last characters were left behind the shorter one, so the file no longer
    read (Extra data)."""
    import tempfile  # noqa: PLC0415

    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
        try:
            os.chmod(name, 0o600)
        except OSError:
            pass
        replace(name, path)
    except BaseException:
        try:
            os.unlink(name)
        except OSError:
            pass
        raise


def replace(temporary, path, tries=40, wait=0.05):
    """Put a freshly written file in place of the old one. On Windows the swap is refused for
    a moment while another thread or program has the old file open (reading the answer bank
    while a form's next question saves to it): tried again for up to two seconds there.
    Elsewhere the swap never waits."""
    for attempt in range(tries if windows() else 1):
        try:
            return os.replace(temporary, path)
        except PermissionError:
            if attempt == tries - 1 or not windows():
                raise
            time.sleep(wait)
    return None


def utf8_rerun(module, argv, runner=subprocess.call):
    """On Windows, run this command again in Python's UTF-8 mode and return its exit code.
    Windows Python otherwise reads and writes text, and talks to its child processes, in the
    old ANSI code page, which garbles names and letters outside English. None everywhere
    else, and when the mode is already on."""
    if not windows() or sys.flags.utf8_mode or os.environ.get("JA_UTF8_RERUN"):
        return None
    env = {**os.environ, "PYTHONUTF8": "1", "JA_UTF8_RERUN": "1"}
    try:
        return runner([sys.executable, "-X", "utf8", "-m", module, *argv], env=env)
    except KeyboardInterrupt:
        return 130


def powershell():
    """Full path to Windows PowerShell, or None. Its folder is often missing from PATH (a PATH
    edited by an installer, or a program started by another app), but it always lives here."""
    found = shutil.which("powershell") or shutil.which("pwsh")
    if found:
        return found
    root = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
    fixed = os.path.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    return fixed if os.path.isfile(fixed) else None


def quiet_flags():
    """subprocess keyword arguments that keep a console window from flashing up on Windows."""
    return {"creationflags": NO_WINDOW} if windows() else {}


DETACHED = 0x00000008  # DETACHED_PROCESS
NEW_GROUP = 0x00000200  # CREATE_NEW_PROCESS_GROUP


def detached():
    """subprocess keyword arguments for a program that keeps running after the one that started
    it stops, and after its window or terminal is closed (Visaly starting itself again after an
    update): its own session on a Mac or Linux, its own process group and no console on Windows."""
    if windows():
        return {"creationflags": DETACHED | NEW_GROUP}  # detached: no console window either
    return {"start_new_session": True}


TOAST = """
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml('<toast><visual><binding template="ToastGeneric"><text></text><text></text></binding></visual></toast>')
$texts = $xml.GetElementsByTagName('text')
$texts.Item(0).AppendChild($xml.CreateTextNode($env:VISALY_TITLE)) > $null
$texts.Item(1).AppendChild($xml.CreateTextNode($env:VISALY_TEXT)) > $null
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
"""


def notify(title, text, runner=subprocess.run):
    """A desktop notification. False when this computer cannot show one (nothing is raised).
    The text goes in as data (an argument or environment variable), never into the script."""
    if os.environ.get("JA_NO_NOTIFY"):
        return False
    text = str(text)[:200]
    try:
        if windows():
            shell = powershell()
            if not shell:
                return False
            done = runner([shell, "-NoProfile", "-NonInteractive", "-Command", TOAST],
                          capture_output=True, timeout=20, check=False,
                          env={**os.environ, "VISALY_TITLE": title, "VISALY_TEXT": text},
                          **quiet_flags())
            return done.returncode == 0
        if sys.platform != "darwin":
            if not shutil.which("notify-send"):
                return False
            done = runner(["notify-send", "--app-name=Visaly", "--", title, text],
                          capture_output=True, timeout=10, check=False)
            return done.returncode == 0
        if not shutil.which("osascript"):
            return False
        script = ["-e", "on run argv", "-e",
                  f'display notification (item 1 of argv) with title "{title}"', "-e", "end run"]
        done = runner(["osascript", *script, text], capture_output=True, timeout=10, check=False)
        return done.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def reveal(path, runner=subprocess.run):
    """Show a file selected in its folder (Finder, File Explorer, or the folder on Linux).
    False when nothing could show it (nothing is raised: the email it goes with is open)."""
    path = str(path)
    try:
        if windows():
            # one command line: explorer reads /select,"C:\\My files\\CV.pdf" itself; a quoted
            # whole argument ("/select,C:\\My files\\CV.pdf") opened Documents instead
            runner(f'explorer /select,"{path}"', check=False, timeout=15)  # noqa: S607
        elif sys.platform == "darwin":
            runner(["/usr/bin/open", "-R", path], check=False, timeout=15)  # noqa: S603
        elif shutil.which("xdg-open"):
            runner(["xdg-open", os.path.dirname(path)], check=False, timeout=15)  # noqa: S607
        else:
            return False
    except (OSError, subprocess.SubprocessError):
        return False
    return True


CHROME_MAC = "/Applications/Google Chrome.app"


def _chrome_mac():
    """Chrome on a Mac: in Applications, or in the candidate's own Applications folder."""
    for path in (CHROME_MAC, os.path.expanduser("~/Applications/Google Chrome.app")):
        if os.path.isdir(path):
            return path
    return None


def _chrome_windows():
    for base in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"),
                 os.environ.get("LOCALAPPDATA")):
        path = os.path.join(base or "", "Google", "Chrome", "Application", "chrome.exe")
        if base and os.path.isfile(path):
            return path
    return None


def browse(url, runner=subprocess.run, opener=None, starter=None):
    """Open a web page in Google Chrome, where the candidate is signed in to their mailbox,
    when it is installed (a Mac's default is often Safari); else in the default browser. A
    Chrome that would not start (moved, half uninstalled, blocked) is passed over, not raised."""
    try:
        if sys.platform == "darwin" and _chrome_mac():
            done = runner(["/usr/bin/open", "-a", "Google Chrome", url], check=False, timeout=15)  # noqa: S603
            if getattr(done, "returncode", 0) == 0:
                return "chrome"
        elif windows() and (chrome := _chrome_windows()):
            (starter or subprocess.Popen)([chrome, url])  # noqa: S603 - the page as one argument
            return "chrome"
    except (OSError, subprocess.SubprocessError):
        pass
    import webbrowser  # noqa: PLC0415

    (opener or webbrowser.open)(url)
    return "default"


def _windows_memory():
    """(total bytes, available bytes) from GlobalMemoryStatusEx."""
    import ctypes  # noqa: PLC0415

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

    status = MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise OSError("GlobalMemoryStatusEx failed")
    return status.ullTotalPhys, status.ullAvailPhys


def _meminfo():
    """Linux's memory figures ('' elsewhere)."""
    try:
        with open("/proc/meminfo", encoding="ascii") as info:
            return info.read()
    except OSError:
        return ""


def total_gb(runner=subprocess.run):
    """This computer's memory in GB (0 when it cannot be read)."""
    with contextlib.suppress(Exception):
        if windows():
            return _windows_memory()[0] / 2**30
        if sys.platform == "darwin":
            out = runner(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True,
                         timeout=5).stdout
            return int(out.strip()) / 2**30
        found = re.search(r"MemTotal:\s*(\d+) kB", _meminfo())
        return int(found.group(1)) / 2**20 if found else 0
    return 0


def free_percent(runner=subprocess.run, timeout=5):
    """Free memory in percent, or None when it cannot be read."""
    with contextlib.suppress(Exception):
        if windows():
            total, available = _windows_memory()
            return int(available * 100 / total) if total else None
        if sys.platform == "darwin":
            out = runner(["memory_pressure"], capture_output=True, text=True,
                         timeout=timeout).stdout
            found = re.search(r"free percentage:\s*(\d+)%", out)
            return int(found.group(1)) if found else None
        text = _meminfo()
        total = re.search(r"MemTotal:\s*(\d+) kB", text)
        available = re.search(r"MemAvailable:\s*(\d+) kB", text)
        if total and available and int(total.group(1)):
            return int(int(available.group(1)) * 100 / int(total.group(1)))
    return None
