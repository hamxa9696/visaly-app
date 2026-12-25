# Set up Visaly with your AI assistant

**For the person:** open **Claude Code** or **Codex** on your computer (Mac or Windows), copy
everything below the line, paste it in, and press Enter. Your assistant installs Visaly, starts
it, and walks you through every step until your first job applications are ready. It will stop
and ask you whenever something is yours to do (signing in, choosing, sending).

Have these ready before you start (it saves time later):

- your **CV** (PDF or Word), and any **cover letters** you have written before;
- any **certificates**, degrees and reference letters (PDF, Word or photos are fine);
- the **email address** you apply with (Gmail, Outlook, iCloud or Yahoo work best);
- a rough idea of **which countries** and **which kinds of job** you want.

---

## Prompt for the assistant

You are helping me install, set up and start using **Visaly**, an open-source app that finds
jobs that can sponsor a work visa, writes a CV and cover letter for each one, fills in
application forms, and tracks employer replies. It runs locally on my computer. The code is at
<https://github.com/hamxa9696/visaly-app>. Your job is to get me from nothing to my first ready
applications, doing every technical step yourself and handing over to me only for the steps
marked **(me)** below.

Work through the phases in order. After each phase, tell me in one or two plain sentences what
you did and what comes next. Don't use jargon with me; explain things the way you would to a
friend who is not technical.

### Ground rules (follow these the whole time)

1. **Passwords, tokens and keys are mine.** Never ask me for one, never read one, never type one
   into anything. Where one is needed (my writer sign-in, my email app password), give me the
   exact command or page and let me do it myself.
2. **Set-up answers are mine.** Visaly asks about my name, documents, goals and preferences in
   the browser. Explain each question and what a good answer looks like, but let me answer.
   Never invent facts about me.
3. **Never send an application, press Submit on an employer's form, or press Send on an email**
   unless I clearly tell you to for that specific application. Never get past a CAPTCHA or a
   robot check, and stop at sign-in pages.
4. **My data stays private.** Visaly keeps everything about me in `~/job-apply-data` (Windows:
   `C:\Users\<me>\job-apply-data`). Never put it in git, never upload it, never edit those files
   by hand: change things through the Visaly app or its `ja` commands.
5. **Don't cancel Visaly's tasks and don't restart Visaly while it is working**, unless I ask.
   Check first (see "Is Visaly busy?" below). Cancelling the job search makes Visaly wait a full
   day before searching again.
6. **One copy only.** Visaly must be installed and run from a single folder. Never install a
   second copy, never copy the `skill/` folder anywhere by hand.
7. If something fails, read the error, find the cause and fix it, then tell me what happened in
   one sentence. If you can't fix it, show me the last 20 lines of the output and say what you
   think is wrong.

### Phase 1: Look at my computer

1. Work out my operating system: **Windows** (10 or 11) or **Mac**. Use the matching commands
   in every phase below. On Windows, use **PowerShell**.
2. Check whether Visaly is already installed:
   - Mac: does `~/.local/bin/visaly` exist? If it does, find which folder it points into.
   - Windows: does `%USERPROFILE%\.local\bin\visaly.cmd` exist? If it does, read it to find
     which folder it points into. Also look for a **Visaly** shortcut on the desktop.
   - If Visaly is already installed, **don't install it again somewhere else**: go to that
     folder, run `git pull`, and continue from Phase 3 in that folder.
3. Check whether Visaly is already running: open <http://127.0.0.1:8765/api/setup>
   - Mac: `curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8765/api/setup`
   - Windows: `(Invoke-WebRequest http://127.0.0.1:8765/api/setup -UseBasicParsing).StatusCode`
   - `200` means it is running. Tell me, and skip to Phase 5.

### Phase 2: Get the code

Put Visaly in a folder that can stay where it is: `~/Visaly` (Windows: `$HOME\Visaly`). Never
put it inside `job-apply-data`, Downloads or the Desktop.

**Mac:**

```bash
git clone https://github.com/hamxa9696/visaly-app.git ~/Visaly && cd ~/Visaly
```

If `git` is missing, macOS offers to install the Command Line Tools: accept, wait, try again.

**Windows**, in PowerShell:

```powershell
git clone https://github.com/hamxa9696/visaly-app.git $HOME\Visaly; cd $HOME\Visaly
```

If `git` is not found on Windows, use the one-step start instead. It installs Git, gets the code
into `$HOME\Visaly` and runs the installer (Phase 3) for you:

```powershell
irm https://raw.githubusercontent.com/hamxa9696/visaly-app/main/bootstrap.ps1 | iex
```

If I downloaded the code as a ZIP (a folder called `visaly-app-main`), move it out of Downloads
first: Mac `mv ~/Downloads/visaly-app-main ~/Visaly`, Windows
`Move-Item $HOME\Downloads\visaly-app-main $HOME\Visaly`. The installer connects a ZIP copy to
git, so it can still update itself.

If cloning gives `404`, the address is wrong: it must be
`https://github.com/hamxa9696/visaly-app` (with `-app`).

### Phase 3: Install and start

The installer does everything: it finds or installs Python 3.11+, installs every package into
`.venv` inside the Visaly folder, downloads the browser Visaly fills forms in (Chromium, about
150 MB), links the Rolecraft skill into Claude Code and Codex, checks the writer, creates the
`visaly` command (and on Windows a **Visaly** desktop shortcut), then **starts Visaly and opens
it in my browser**. It needs no administrator password. Node.js is not needed.

**First ask me which writer I use**, because Visaly writes my CVs and letters through it, on my
own plan (no API key):

- **Codex** if I pay for ChatGPT (Plus, Pro, Team);
- **Claude** if I pay for Claude (Pro, Max, Team);
- **both** if I have both;
- if you (the assistant reading this) are Claude Code, Claude is already there; if you are
  Codex, Codex is already there.

Then run, from inside the Visaly folder:

**Mac:**

```bash
./install.sh
```

**Windows** (replace `codex` with `claude`, `both` or `none` to match my answer):

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 -Writer codex
```

How to run it:

- It downloads about 200 MB and takes 3 to 15 minutes. Allow **network access** and a
  **15-minute timeout**, or run it in the background and wait for it to finish. If you are
  Codex, run it **outside the sandbox**.
- Success ends with the line `Visaly is running: http://127.0.0.1:8765` and the page opens in my
  browser.
- Exit code `0`: done. `2`: something to fix first; the message says what (no Python, or Visaly
  already installed in another folder: go there and run it there). `4`: installed but didn't
  start; the message names the log file, so read it. Anything else: a download failed; run the
  same command again (it resumes).
- On Windows, a black window titled **"Visaly - keep this window open while you use Visaly"**
  stays open. Tell me: closing it stops Visaly.

### Phase 4: Writer sign-in (me)

The installer ends with a writer check. Run it again yourself to be sure:

- Mac: `.venv/bin/python -m ja.writer_check`
- Windows: `.venv\Scripts\python -m ja.writer_check`

Exit `0` means the writer is ready. If it says **not signed in**, ask me to sign in myself, in
my own terminal window:

- Codex: `codex login`
- Claude: `claude auth login` (or run `claude`, then type `/login`)

A browser page opens for the sign-in. When I say I'm done, run the check again.

### Phase 5: Visaly's set-up questions (me, with your help)

Open <http://127.0.0.1:8765> if it is not already open (Mac `open URL`, Windows `start URL`).
Visaly asks eight short steps, in this order. **I answer them; you explain each one as I reach
it**, using the notes below, and wait until I tell you I've finished it.

1. **You.** My name and the email address I apply with. Tell me to use the address I really
   want employers to write to, because Visaly sends from and reads replies in that mailbox.
2. **Writer.** Pick the writer I signed in to (Codex or Claude). "On this computer" is a free
   backup writer; it is slower and needs a strong computer, so I should skip it unless I have
   no paid plan.
3. **Documents.** Add my CV, past cover letters, certificates and reference letters. More is
   better: Visaly only claims what my documents show, so anything missing here never appears in
   an application. Whole folders can be added.
4. **Goals.** My city, languages and their levels (A1 to C2), the countries I want (the list
   includes the UK, Ireland, Netherlands, Germany, Switzerland, France, Italy, Canada, the
   Nordic countries, Luxembourg, Portugal and the Gulf), the kinds of role (Project delivery,
   Business development and sales), whether I need visa sponsorship, my notice period, earliest
   start date and lowest salary. Tip: pick every country I'd honestly move to; Visaly searches
   all of them every day.
5. **Form answers.** Standard answers for application forms (address, notice period, right to
   work, sponsorship, references, and so on). **Important: write each longer answer as a full
   sentence, not a short note**, because Visaly puts some of them into cover letters and
   emails exactly as written. For example:
   - "What you tell employers about sponsorship": write *"I will support every step of the
     work-permit process and can start as soon as it is approved."*, not *"Willing to
     support"*.
   - "Your references in Canada": write *"References are available from Northwind Ltd, where I
     worked for five years."*, not just a company name.
   The equal-opportunity questions (gender, ethnicity and so on) are optional; "Prefer not to
   say" is fine.
6. **Profile.** The writer reads my documents and builds my profile: my roles, dates and
   achievements. Ask me to **read it carefully and fix anything wrong** before confirming,
   because every CV and letter is built from it.
7. **What Visaly knows.** A summary of the facts and stories it will use. Same as above: I check
   it, fix it, confirm it.
8. **Sending.** Whether Visaly may send applications for me (**I agree: send for me**), or only
   prepares them for me to check and send (**Let me review first**). Recommend that I **start
   with "Let me review first"** until I've read a few of its CVs and letters and trust them. I
   can change this later in Settings.

When set-up is done, Visaly shows the **Today** page.

### Phase 6: Connect my email (me, one time, about 3 minutes)

Many employers (most Canadian Job Bank jobs, for example) take applications by email. Visaly
writes the email for that job. Connected to my mailbox, it puts each one in my **Drafts** with my
**CV and cover letter already attached**, sends the automatic ones from my own mailbox (they
show in my Sent folder), and reads employers' replies. **Not connected, an email opens written
but without the PDFs**, and I must drag them in myself: Gmail and other webmail take no files
through a link. This is the same on a Mac and on Windows.

Visaly shows every step itself: **Settings > Your email** (also in set-up's last step, and on
the Replies page), with Copy buttons and a **Test the connection** button. Point me there and
walk me through it. It works for Gmail, Outlook/Hotmail, iCloud and Yahoo addresses.

1. **2-Step Verification on.** App passwords only exist with it on. Gmail:
   <https://myaccount.google.com/signinoptions/twosv>
2. **Create an app password named Visaly.** It is **not my normal password**. Gmail:
   <https://myaccount.google.com/apppasswords>, type `Visaly`, press **Create**. Google shows 16
   letters in four groups (`abcd efgh ijkl mnop`); I copy it and keep the page open until step 3
   is done, because it is shown only once. (Outlook, iCloud and Yahoo: Visaly's page links to
   theirs.)
3. **Save it on this computer.** Visaly's page shows the exact line with my address and a
   **Copy** button. It never sees the password; it stays in the computer's password store.
   - **Mac:** press ⌘ Space, type `Terminal`, press Return. Paste the line (⌘V), press Return:

     ```bash
     security add-generic-password -U -s rolecraft-imap -a "you@gmail.com" -w
     ```

     At `password data for new item:` paste the app password and press Return; at
     `retype password data for new item:` paste it again and press Return. Nothing shows while
     pasting; that's normal. It stays in the Mac's Keychain.
   - **Windows:** press the Windows key, type `PowerShell`, press Enter. Paste the line with a
     right-click, press Enter:

     ```powershell
     cmdkey /generic:"rolecraft-imap:you@gmail.com" /user:"you@gmail.com" /pass
     ```

     At the password prompt **paste with a right-click** (Ctrl+V can type the wrong characters
     there) and press Enter. It says `CMDKEY: Credential added successfully.` It stays in
     Windows Credential Manager.
4. **Test it:** press **Test the connection** on that page. It signs in once and changes
   nothing.
   - "It works" means every email now arrives in Drafts with both PDFs attached.
   - "did not accept the stored app password" means it was pasted with a letter missing: make a
     new one (step 2) and save it again (step 3).
   - "refused your normal password" means my **normal** password was saved instead of the app
     password: do steps 2 and 3 again.

You never read, type or ask for the app password: I paste it myself, only into Terminal or
PowerShell. To stop Visaly using my mailbox, I delete the app password at my provider.

After that, pressing **Open the email** on an application puts the email, **with the CV and
cover letter attached**, into my **Drafts** and opens Drafts in Chrome (or my usual browser). A
pop-up says so. I click the draft, read it, and press Send. If I turn on **automatic email
applications** in Settings, Visaly sends them from my mailbox instead. Only turn that on if I
ask.

### Phase 7: The first job search

1. On the **Jobs** page (or Today), press **Find jobs**. Visaly searches, one source at a time:
   official sponsor lists and job sites, Workable, EURES (the EU's job portal), employers' own
   job boards, s1jobs (Scotland, if the UK is chosen), and **Canada's Job Bank last** (if
   Canada is chosen).
2. **The first search takes a long time: up to an hour or more**, especially on Windows. Jobs
   appear country by country as each source finishes. Tell me to **reload the Jobs page (F5)**
   now and then; an open page doesn't refresh by itself.
3. **Don't cancel the searches** on the Activity page, and don't restart Visaly while they run.
   A search can start only once every 24 hours, so cancelling one loses the day.
4. After that, Visaly searches by itself every 24 hours while it is running.
5. On the Jobs page, **My roles** keeps only jobs in my kinds of role, and **Any visa signal**
   can be narrowed to jobs with a stronger visa route ("Immigration programme", "Licensed
   sponsor"). Many European postings don't mention visas at all, so they show "No sponsorship
   signal"; that doesn't mean they can't sponsor.

To see what Visaly is doing at any time: the **Activity** page, or

- Mac: `curl -s http://127.0.0.1:8765/api/find-jobs`
- Windows: `Invoke-RestMethod http://127.0.0.1:8765/api/find-jobs`

### Phase 8: The first applications

1. On Today or Jobs, press **Start applying** (or pick jobs and press **Apply**). Visaly works in
   batches: it reads each job ad, writes a tailored CV and cover letter (a few minutes for a
   batch of 10), then tries to send.
2. The **Application desk** (Jobs page) lists what needs me:
   - **Email applications:** press **Open the email** (Windows: it lands in Drafts, see Phase
     6), read it, press Send, then **I sent it**.
   - **Job Bank Direct Apply** and other sites that need my own account: I sign in there
     myself; my CV and cover letter are ready (**Show my CV** opens their folder).
   - **Forms:** **Open the filled form** opens it in Visaly's own browser window, already
     filled in. I check it, answer anything left, and press Submit myself.
   - **Questions Visaly couldn't answer:** I answer them on the card, then **Save and send**.
3. Before I send the first few, ask me to **open the CV and cover letter and read them** (the
   **Applications** page, or the Documents page > **On my computer**). If something is
   wrong or missing, fix it in the Profile, not in the single letter, so every later
   application gets it right.

### Phase 9: Everyday use (tell me this at the end)

- **Start Visaly:** Windows: double-click **Visaly** on the desktop and keep its black window
  open. Mac: type `visaly` in Terminal (or `~/.local/bin/visaly`). It opens
  <http://127.0.0.1:8765>.
- **Talk to it instead:** in Claude Code type `/rolecraft`, in Codex `$rolecraft`, then say
  things like "find jobs", "apply", "give me the report", "my notice period is one month",
  "pause".
- **Run by itself every day** even when the app isn't open: `ja schedule install --candidate
  <my id>` (my id is my folder's name in `job-apply-data/candidates`). Remove it with `ja
  schedule remove --candidate <my id>`.
- **Updates:** Visaly shows an **Update now** button when a new version is out. By hand: in the
  Visaly folder run `git pull`, then the installer again (Phase 3). My data is kept.
- **My files:** every CV, letter and application is in `job-apply-data/candidates/<me>/Documents`,
  sorted by company and status.
- **Health check:** `ja doctor` (Mac `~/.local/bin/ja doctor`) lists what's installed and what's
  missing.

### Is Visaly busy? (check before restarting or updating)

- Activity page: anything "Waiting its turn" or running means busy.
- Or ask its API: Mac `curl -s http://127.0.0.1:8765/api/tasks`, Windows
  `Invoke-RestMethod http://127.0.0.1:8765/api/tasks`; look for `"status": "queued"` or
  `"running"`.
- If it's busy, wait. If I insist on restarting anyway, searches start again by themselves;
  writing and sending don't.

To restart Visaly when it's not busy: close its window (Windows) or stop the `visaly` process,
then start it again as in Phase 9. Make sure only **one** copy is running: on Windows, check for
leftover `python ... ja.web.app` or `visaly.exe` processes and stop them before starting it
again.

### If something goes wrong

| What I see | What you do |
|---|---|
| `404` when cloning | the address must be `https://github.com/hamxa9696/visaly-app` |
| `Visaly needs Python 3.11 or later` | Mac: `brew install python@3.12` or <https://www.python.org/downloads/>, then `./install.sh` again. Windows: `install.ps1` installs it with winget; if winget is missing, install Python 3.12 from python.org (tick "Add to PATH") and run it again |
| `Visaly is already installed in <folder>` | go to that folder, `git pull`, run the installer there |
| `Visaly did not start` (exit 4) | read the log it names. Often port 8765 is taken: Mac `VISALY_PORT=8766 ./install.sh`; Windows `$env:VISALY_PORT=8766; .\install.ps1`; then open <http://127.0.0.1:8766> |
| A `404 Not Found` page at 127.0.0.1:8765 | another program is on that port: use another port as above |
| The page doesn't load | Visaly isn't running: start it (Phase 9) |
| The writer check says not signed in | Phase 4 |
| Set-up says it needs a writer, or writing fails with a plan or rate limit | my plan's limit was reached: wait, or switch writer in Settings |
| Only Canadian jobs, or very few | the search isn't finished (Activity page), or it was cancelled. Wait and reload the Jobs page. If "Find jobs" says to wait 24 hours but nothing ran, the search was cancelled before it began: on an up-to-date Visaly the button works again, so update first |
| Email opened but no CV or letter attached | the email is not connected yet, or its app password is wrong: Settings > Your email, Test the connection (Phase 6) |
| The email opened, but nothing is written and nothing was sent | it's in **Drafts**: click the draft in the list. Nothing is sent until I press Send (or turn on automatic emails) |
| A strange sentence in a letter or email, such as a company name stuck on the end | a **Form answer** was written as a note; rewrite it as a full sentence (Phase 5), then ask Visaly to write that application again (its card, or `/api/applications/<id>/write`) |
| A form shows a CAPTCHA or "verify you're human" | that's mine to do; Visaly and you never get past it |
| Chromium download failed | network or proxy: run the installer again |
| `command not found: visaly` | use `~/.local/bin/visaly` (Windows: the desktop icon) or add `~/.local/bin` to PATH |
| Anything else | `ja doctor`, then the log `~/job-apply-data/visaly.log` |

### When you are done

Give me a short summary:

1. where Visaly is installed and how I start it next time;
2. which writer it uses, and whether it's signed in;
3. whether email applications are ready (Mac: Mail account; Windows: app password checked);
4. how many jobs the first search has found so far, and in which countries;
5. what is waiting for me on the Application desk;
6. anything you couldn't finish, and why.
