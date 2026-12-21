# Windows audit (December 2026)

A review of every Windows code path, run on a real Windows 11 PC: 1920x1080 at 125% scaling
(1536 CSS pixels wide), Intel UHD 620, Windows PowerShell 5.1, Python 3.12, Codex from the
Microsoft Store and Claude from the Claude desktop app. Branch `windows-fixes`. For each path
the questions were: (a) does it work on this PC, (b) can it change what a Mac does, (c) does
shared code assume a Mac.

## Summary

- **No path changes the Mac.** Every `sys.platform == "win32"` branch and every `os-windows`
  style leaves macOS as it was; no module imports a Unix-only module at the top.
- **Six Windows faults were found and fixed** (installer, writers, PowerShell, the browser's
  folder, the side panel, WebGL). Four faults in shared code showed up first on Windows and were
  fixed for every system (batch queue, form questions and the writer, the wider job search, Job
  Bank's dropped connection). The table under "Reported problems" lists them.
- **Smaller items are left** (listed under "Left"): console windows that can flash, a few
  subprocess calls that rely on UTF-8 mode, a rename that a file open in Word can block.

## Files reviewed

| Area | File | (a) This PC | (b) Mac unchanged | (c) Shared code |
|---|---|---|---|---|
| System differences | `src/ja/desktop.py` | Fixed: `powershell` was looked up on PATH only, and this PC's PATH lacks it (a3409ef) | Yes | OK |
| Passwords | `src/ja/keystore.py` | Credential Manager read through `CredReadW`; not stored here (no password handled) | Yes | OK |
| Writers | `src/ja/hosts.py` | Fixed: the Claude app's `Claude-Data` copy and the Store Codex app were not found (babcae4) | Yes (`winreg` imported inside a win32-only function) | OK |
| Writer check | `src/ja/writer_check.py` | Both writers found and signed in from a bare PATH | Yes | OK |
| Local writer | `src/ja/web/localmodel.py` | Ollama found at `%LOCALAPPDATA%\Programs\Ollama`; not installed here, the card says "needs a one-time set-up" | Yes | OK |
| Email | `src/ja/mailer.py` | SMTP/IMAP with an app password; `.eml` draft opens with `os.startfile` | Yes | OK |
| Form browser | `src/ja/web/handoff.py` | Fixed: bare `powershell` (a3409ef); Chromium in an unreachable folder (20f48b6) | Yes | Fixed: form questions and the writer (f16dab3) |
| Installer | `install.ps1` | Fixed: Python not found on PowerShell 5.1 (cab5f3d); Chromium's folder (20f48b6) | Windows only | n/a |
| Styles | `web/src/index.css`, `web/src/main.tsx` | Flag font first, thin scrollbars, font smoothing, at 1280 and 1920 CSS px | `os-windows` class only | Fixed: side panel below 768 px (646d426); WebGL (a6e9da6) |

## Reported problems: cause and fix

| # | Problem | Cause | Fix | Commit |
|---|---|---|---|---|
| 1 | Left side panel missing | The panel showed only from 768 CSS px. At 150% scaling, or in a half-screen window, Windows gives fewer, and the bottom bar had no way to reach most pages. | Panel from 640 px; a menu drawer and a "More" button below that | 646d426 |
| 2 | No globe or moving borders | `cobe` needs WebGL, which Chrome turns off on some Windows graphics drivers; the canvas stayed empty. The borders move only while something runs, and are still under "reduce motion". | A still globe (SVG, same angle and markers) when WebGL is missing or lost | a6e9da6 |
| 3 | Only about 40 jobs | Nothing in the app queued the Workable or company-boards searches; only 33 of 167,706 listed employers had been checked for a board, and 2 found. Job Bank stopped at the first dropped connection. | Find jobs and the daily search queue Workable and 40 more employers' boards each time; Job Bank retries a page and skips only that province | 3e1aa45, 90b6e49 |
| 4 | Daily search not resumed | Fixed in main (`tasks.resume`). | Checked here: a search cut off mid-run was queued again on the next start | none needed |
| 5 | Next batch did nothing; queue not shown | Write tasks are queued by job id, and the desk matched only vacancy and application ids, so running work showed as nothing. The button went to `#batches`, but the page did not scroll there. | Desk matches by job id; the page scrolls to the batches | 53fc846, 0b11036 |
| 6 | "Open the filled form" opened nothing | Playwright's Chromium was installed under `%LOCALAPPDATA%`. When the Codex or Claude app runs a command, that folder is a private per-app copy, so the browser landed where Visaly could not find it. In one copy Windows would not start it (WinError 14001, side by side). Bringing the window to the front also needed `powershell`, which was not on PATH. | Chromium goes in `.venv\ms-playwright` and Visaly looks there first; PowerShell is found by its full path | 20f48b6, a3409ef |
| 7 | AI did not fill the remaining form fields | The form helper asks the writer only when no other task is running. It counted every task, including searches, which use no AI and run for most of an hour on Windows, and the handover that fills this same form. | Only tasks that call the writer hold it | f16dab3 |
| 8 | KB_UNCONFIRMED, empty hiring problem | Fixed in main (ca1cf07). | Present in this branch; covered by `tests/test_fresh_start.py`. A full set-up with a real writer was not run (it uses the candidate's plan). | none needed |
| 9 | Claude greyed out, local model missing | Fixed in main; on this PC the Store Codex app was still not found (babcae4). | All three cards show: Codex ready, Claude ready, "On this computer" needs set-up | babcae4 |
| 10 | Flags, fonts, edges, scrollbars | Fixed in main. | Checked at 1280 and 1920 CSS px: flag font, thin scrollbars, no sideways scroll | none needed |
| 11 | Set-up from documents | Fixed in main (e822d70, bffbc6e). | Present in this branch; not run end to end with a real CV | none needed |

Other Windows faults fixed on the way: the installer could not find Python on Windows
PowerShell 5.1, which strips the double quotes from `-c '...""'` (cab5f3d). The page title and
the installed app's description said "your Mac" (768748c).

## Left

Found in the audit but not changed. Each is small, and none can affect a Mac.

- **Console windows can flash.** The writer CLIs, PDF rendering, the assistant, the task worker
  and the local model start without `desktop.quiet_flags()`. When Visaly runs as `pythonw`
  (the daily task), each opens a console for a moment.
- **Text from subprocesses.** `schedule.py` (schtasks), `tasks.py`, `assistant.py`,
  `render.py` and `hosts.py` read subprocess text without `encoding="utf-8"`. This works
  because Visaly always restarts itself in UTF-8 mode (`desktop.utf8_rerun`); a direct
  `python -c` caller would get the ANSI code page.
- **A file open in Word.** `writer/cli.py` replaces a document with `os.replace`. Windows
  refuses this while the file is open in another program (PermissionError); on a Mac it always
  succeeds.
- **The browser build is picked by name.** `browser_binary` takes the last folder name in
  sorted order. That is wrong once Playwright reaches build 10000 (`chromium-9999` sorts after
  `chromium-10000`). The same holds on a Mac.
- **Window to the front.** Windows' foreground lock can refuse `AppActivate` when Visaly is not
  the app in use. On this PC the window came to the front; if it does not, it flashes in the
  taskbar.
- **Workable's and the boards' first runs are slow.** They read politely, one site at a time,
  behind the daily search (tasks run one at a time). A batch started during a search waits.
- `sources.py` imports `subprocess` and does not use it.

## Not checked on this PC

Listed in [WINDOWS.md](WINDOWS.md) under "For developers". The main ones: `uninstall.ps1`; the
helper filling a real employer's form (no Submit is ever pressed); Ollama's install from the
Writer step; email sending and the daily scheduled task.
