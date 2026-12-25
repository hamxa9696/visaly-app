# Visaly on Windows

Visaly (Rolecraft) runs on Windows 10 and Windows 11. A PC with **8 GB of memory is enough**:
CVs and letters are written by Codex or Claude in the cloud, so very little runs on your own
computer. 16 GB gives more room if you also keep many browser tabs open.

## Install (about 15 minutes, once)

You do not need administrator rights: everything goes into your own user folder. (Windows may
ask once to allow Node.js, which Codex needs.)

1. **Get Visaly.** Either download the Visaly folder (on GitHub: Code, Download ZIP, then unzip
   it, for example into `Documents\Visaly`), or let the one-step start do it: open PowerShell
   (press the Windows key, type `PowerShell`, press Enter) and run, with `bootstrap.ps1` from
   the repository:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\bootstrap.ps1
   ```

   It installs Git if it is missing and puts Visaly in your user folder, under `Visaly`, then
   runs step 2 for you.
2. **Double-click "Install Visaly"** in the Visaly folder. It installs what is missing, one
   step after another, and you watch it in its window:
   - Python, with winget (Windows' own app installer), if your PC has no Python 3.11 or newer;
   - Visaly itself, and the browser Visaly uses to fill in forms (about 150 MB);
   - your writer: it asks whether you use ChatGPT (Codex), Claude, or both, and installs it.
     Both use your existing plan, so you need no API key;
   - the writer's sign-in: a second window opens and your browser shows the sign-in page.
     Sign in there; Visaly never sees your password;
   - a **Visaly** shortcut on your desktop. Then it starts Visaly.
3. **Visaly opens** in your browser at <http://127.0.0.1:8765>. A black window stays open
   behind it: keep it open while you use Visaly; closing it stops Visaly. Next time, double-click
   **Visaly** on your desktop. If the page is not there yet, wait a few seconds and refresh it.

Running it again (double-click **Install Visaly**, or `bootstrap.ps1` again) updates Visaly and
keeps your data. When an assistant such as Claude Code or Codex installs Visaly for you, it
asks you which writer you use, then runs the installer with `-Writer codex`, `claude`, `both`
or `none`; the sign-in is still yours.

4. **Set yourself up in Visaly** (the first time only). Visaly asks, one step at a time:
   - who you are: your name and the email address you apply with;
   - your documents: CVs, past cover letters, certificates, references (PDF, Word or text);
   - your goals: city, languages and levels, the countries and kind of roles you want, whether
     you need visa sponsorship, notice period, earliest start, lowest salary;
   - your writer: Codex or Claude (whichever you signed in to in step 2);
   - your profile: your writer reads your documents and lists your roles and achievements; you
     check it and confirm it. Visaly never claims anything that is not in it;
   - sending: whether Visaly may send applications for you, or prepares them for you to check.

   The same steps work on a Mac. People who prefer a terminal can run `ja setup --candidate
   <your id>` instead.

To remove Visaly later, run `powershell -ExecutionPolicy Bypass -File .\uninstall.ps1` in the
same folder. Your CVs, letters and applications in `job-apply-data` are kept.

## Reading employer replies (one extra step on Windows)

On a Mac, Visaly can read replies from the Mail app. **Windows has no Mail app Visaly can read**,
so it reads your mailbox directly instead (IMAP, read-only: nothing in your mailbox is changed).
For that it needs an *app password*, which you create and store yourself. Visaly never asks for
it and never sees you type it.

1. Create an app password for your email account:
   - Gmail: Google Account → Security → turn on 2-Step Verification → App passwords → create
     one named Visaly.
   - Outlook / Hotmail, iCloud and Yahoo also offer app passwords in their security settings.
2. Open the **Replies** page in Visaly. It shows a line like this, with your address in it:

   ```powershell
   cmdkey /generic:"rolecraft-imap:you@gmail.com" /user:"you@gmail.com" /pass
   ```

   Paste it into PowerShell and press Enter. When it asks for a password, paste the app
   password and press Enter. It is kept in **Windows Credential Manager**, protected by your
   Windows sign-in.
3. Press **Read inbox now** on the Replies page. From then on replies are read every 30 minutes.

Until you do this, you can still paste an employer's email into the Replies page.

The same app password lets Visaly send email applications from your mailbox, when you allow it.

The free Adzuna job source works the same way: Settings shows the two `cmdkey` lines to run.

## Running every day by itself

In PowerShell run `ja schedule install --candidate <your id>` (your id is the name of your folder in
`job-apply-data\candidates`, for example `jane-doe`). This adds a task to **Windows Task Scheduler** that runs at the times in
your settings while you are signed in to Windows. `ja schedule status --candidate <your id>`
shows it, and `ja schedule remove --candidate <your id>` removes it.

## What is the same and what differs

| | Mac | Windows |
|---|---|---|
| Finding jobs, writing CVs and letters, filling forms | yes | yes, the same |
| Writer | Codex or Claude, in the cloud | the same |
| Visaly's browser window with the form helper | yes | yes (the browser installed by `install.ps1`) |
| Reading employer replies | Mail app, or the mailbox directly | the mailbox directly only (app password, see above) |
| Where keys and app passwords are stored | Keychain | Windows Credential Manager |
| Sending email applications for you | from your own mailbox once it is connected (Settings > Your email), else through the Mail app | from your own mailbox once it is connected (Settings > Your email: Gmail, Outlook, iCloud, Yahoo) |
| Opening an email application for you to send | connected: in your Drafts with the CV and letter attached; a Gmail address not connected: Gmail opens written, PDFs shown in Finder to drag in; other addresses: the Mail app | the same, with File Explorer; an Outlook or Hotmail address not connected: Outlook on the web opens written, PDFs shown; other addresses: your mail program. A refused app password or an offline mailbox falls back to the next way and says why |
| Daily schedule | launchd | Task Scheduler |
| Notifications | Notification Center | Windows notifications |
| Writer that runs on your own computer | built in on Apple Silicon (MLX) | only with [Ollama](https://ollama.com) installed and `ollama pull qwen3:4b`; needs about 4 GB free memory, so it is not advised on an 8 GB PC. Without it, Visaly uses Codex or Claude. |

Messages in Visaly that say "Mac" or "Finder" mean your PC and File Explorer.

## For developers: what was checked, and what was not

Checked on macOS with Windows simulated (`sys.platform` patched; Windows-only calls mocked):
the run lock (`msvcrt`), Credential Manager lookups, Task Scheduler commands and the task
definition, PowerShell notifications, File Explorer, memory readings, Chrome and Playwright
paths, browser launch and process matching, the npm `.cmd` shim handling and prompts on stdin
for the `codex`/`claude` CLIs, UTF-8 mode, and that no module needs a Unix-only module to import
(`tests/test_windows.py`). The Mac test suite passes unchanged.

Run on a real Windows 11 PC (December 2026, branch `windows-fixes`; details in
[WINDOWS-AUDIT.md](WINDOWS-AUDIT.md)): `install.ps1` end to end from Windows PowerShell 5.1
(Python detection, the virtual environment, Chromium, the desktop shortcut, PATH); both writers
found and signed in from the Microsoft Store Codex app and the Claude desktop app; Visaly's
browser starting from `.venv\ms-playwright`, the window coming to the front and its process
found through PowerShell; a search cut off by a restart queued again on the next start; the
app at 1280 and 1920 CSS pixels wide (150% and 100% scaling of a 1920x1080 screen) and at 760
and 375.

Not yet run on a real Windows PC, so these need a first check there:

- `uninstall.ps1` end to end.
- The form helper filling a real employer's form in Visaly's browser, and a second launch
  adding a tab.
- The local writer: installing Ollama and its model from the Writer step.
- `cmdkey /pass` asking for the password and the stored value being read back by Visaly
  (`CredReadW`).
- `schtasks /Create /XML` accepting the task definition, and a scheduled run starting with
  `pythonw.exe` (no console window).
- The PowerShell toast notification (Windows may show it under "Windows PowerShell").
- `claude -p` and `codex exec -` reading the prompt from stdin, and `--system-prompt-file`.
- The `msvcrt` lock with two Visaly processes at once (exit 7, "busy").
- Sending an email application over SMTP from a real mailbox, and an `.eml` draft opening in
  Outlook or the Windows Mail app.
- `explorer /select,"C:\Users\Name With Space\…\CV.pdf"` (one command line, quotes around the
  path only) selecting the PDF in a folder whose path has spaces and accents.
- Chrome opening Gmail or Outlook compose links of a long email (Chrome's own path from
  `PROGRAMFILES`/`LOCALAPPDATA`), and the default browser when Chrome is missing or will not start.
- The Outlook on the web compose link (`outlook.live.com/mail/0/deeplink/compose`) filling the
  address, subject and text for an Outlook/Hotmail address. Microsoft has been turning off app
  passwords for IMAP/SMTP on personal Outlook.com accounts; check whether "Test the connection"
  still succeeds there.
- Watching Sent in a mailbox whose folders are in another language (Gesendete Elemente,
  Éléments envoyés) on a real server.
- The changes made on the Mac on 15–16 December 2026 (job boards that send you on, forms after
  a sign-in, SmartRecruiters' components, refused answers corrected, filling in a minimised
  window, typed answers kept at once, the open form's AI retried and switched between writers,
  choices matched without the AI, the final check, honeypots, AI-written answers marked, and
  the form filler's record, recipes and `ja forms learn`/`report`):
  one check each is listed in [WINDOWS-PARITY.md](WINDOWS-PARITY.md), section 5a.

Linux works the same way where it is cheap: the desktop keyring through `secret-tool`,
`notify-send` notifications and the cron schedule; it is not a supported system yet.
