# Rolecraft / Visaly installer for Windows 10 and 11 (the same steps as install.sh).
# Double-click "Install Visaly.cmd" in this folder, or run:
#   powershell -ExecutionPolicy Bypass -File .\install.ps1 [-Writer codex|claude|both|none] [-NoStart]
# It installs what is missing (Python with winget, the writer you pick), opens the writer's
# sign-in in its own window (you sign in there, in your browser; nothing here sees a password),
# then starts Visaly. Everything goes into this folder and your own user profile.
#   -Writer  which writer to install when none is ready. Not given: asked in a window; when
#            Claude Code or Codex runs this, the writer it runs on; otherwise skipped.
#   -NoStart do not start Visaly at the end.  JA_NO_AUTO_INSTALL=1: install no system software.
param([string]$Writer = '', [switch]$NoStart)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 3

$root = $PSScriptRoot
$codexDir = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$claudeDir = if ($env:CLAUDE_CONFIG_DIR) { $env:CLAUDE_CONFIG_DIR } else { Join-Path $HOME '.claude' }
$binDir = if ($env:JA_BIN_DIR) { $env:JA_BIN_DIR } else { Join-Path $HOME '.local\bin' }
$dataHome = if ($env:JA_DATA_HOME) { $env:JA_DATA_HOME } else { Join-Path $HOME 'job-apply-data' }
$marker = 'rem rolecraft-managed'

function Stop-Install([string]$message, [int]$code = 2) {
    Write-Host $message -ForegroundColor Red
    exit $code
}

# --- Python 3.11 or later: JA_PYTHON, else the py launcher, else python on PATH
function Find-Python {
    $tries = @()
    if ($env:JA_PYTHON) { $tries += , @($env:JA_PYTHON) }
    $tries += , @('py', '-3')
    # every python on PATH, not only the first (an older 3.10 earlier on PATH hid a newer one),
    # then the folders python.org's installer uses when PATH was not ticked
    foreach ($name in @('python', 'python3')) {
        foreach ($cmd in @(Get-Command $name -All -CommandType Application -ErrorAction SilentlyContinue)) {
            $tries += , @($cmd.Source)
        }
    }
    foreach ($base in @((Join-Path $env:LOCALAPPDATA 'Programs\Python'), $env:ProgramFiles)) {
        if (-not $base -or -not (Test-Path $base)) { continue }
        foreach ($dir in @(Get-ChildItem -LiteralPath $base -Directory -Filter 'Python3*' -ErrorAction SilentlyContinue |
                Sort-Object Name -Descending)) {
            $exe = Join-Path $dir.FullName 'python.exe'
            if (Test-Path $exe) { $tries += , @($exe) }
        }
    }
    foreach ($try in $tries) {
        $exe = $try[0]
        $rest = @($try | Select-Object -Skip 1)
        if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
        try {
            # no double quotes in the code: Windows PowerShell 5.1 strips them from a program's
            # arguments, which made this check a syntax error and every Python look missing
            $found = & $exe @rest -c 'import sys; print(sys.executable if sys.version_info >= (3, 11) else str())' 2>$null
        } catch { continue }
        if ($LASTEXITCODE -eq 0 -and $found -and (Test-Path $found.Trim())) { return $found.Trim() }
    }
    return $null
}

# the PATH as a new window would have it: after a winget or npm install in this same window
function Update-SessionPath {
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $user = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = (@($machine, $user, $env:Path) | Where-Object { $_ }) -join ';'
}

# installs nothing when JA_NO_AUTO_INSTALL is set, in CI, or where winget is missing
function Install-WithWinget([string]$id, [string[]]$extra = @()) {
    if ($env:JA_NO_AUTO_INSTALL -or $env:CI) { return $false }
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { return $false }
    Write-Host "Installing $id with winget (Windows' own app installer)..."
    & winget install -e --id $id --silent --accept-package-agreements --accept-source-agreements @extra | Out-Host
    Update-SessionPath
    return $true
}

# --- a copy downloaded as a ZIP is not a git copy, so Visaly's update button would never find a
# newer version: make it one (the public repository's main branch, tracked), getting Git with
# winget when it is missing. Offline or without Git it installs as it is and tries again next time.
$repoUrl = if ($env:VISALY_REPO) { $env:VISALY_REPO } else { 'https://github.com/hamxa9696/visaly-app.git' }
if (-not (Test-Path -LiteralPath (Join-Path $root '.git'))) {
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        if (Install-WithWinget 'Git.Git') {
            $gitCmd = Join-Path $env:ProgramFiles 'Git\cmd'
            if (-not (Get-Command git -ErrorAction SilentlyContinue) -and (Test-Path $gitCmd)) { $env:Path += ";$gitCmd" }
        }
    }
    if (Get-Command git -ErrorAction SilentlyContinue) {
        Write-Host "This copy was downloaded without git: connecting it to $repoUrl so it can update itself..."
        $installer = Join-Path $root 'install.ps1'
        $before = (Get-FileHash -LiteralPath $installer).Hash
        $env:GIT_TERMINAL_PROMPT = '0'
        $ok = $true
        foreach ($step in @(@('init', '-q'), @('remote', 'add', 'origin', $repoUrl), @('fetch', '-q', '--depth', '1', 'origin', 'main'),
                            @('checkout', '-q', '-f', '-B', 'main', '--track', 'origin/main'))) {
            if ($ok) { & git -C $root @step 2>&1 | Out-Null; if ($LASTEXITCODE -ne 0) { $ok = $false } }
        }
        if ($ok) {
            Write-Host 'Connected: Visaly can now update itself (an "Update now" button appears when a newer version is out).'
            if ((Get-FileHash -LiteralPath $installer).Hash -ne $before) {  # the download was older: run the newer installer
                $again = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $installer)
                if ($Writer) { $again += @('-Writer', $Writer) }
                if ($NoStart) { $again += '-NoStart' }
                & (Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe') @again
                exit $LASTEXITCODE
            }
        } else {
            Remove-Item -LiteralPath (Join-Path $root '.git') -Recurse -Force -ErrorAction SilentlyContinue
            Write-Host "Could not reach $repoUrl (offline?): installing this copy as it is. Run the installer again later to connect it." -ForegroundColor Yellow
        }
    }
}
if ($root -match '\\(Downloads|Desktop)\\') {
    Write-Host ("Note: Visaly is installed in $root. Keep this folder where it is (moving or deleting it stops Visaly), " +
        "or move it to $HOME\Visaly first and run the installer there.") -ForegroundColor Yellow
}

# --- room on the disk first: Python, the packages and the form browser take about 2 GB while
# installing; a full disk stopped the install halfway with an error nobody could read
$drive = (Get-Item -LiteralPath $root).PSDrive
$needMb = if ($env:JA_MIN_FREE_MB) { [int]$env:JA_MIN_FREE_MB } else { 2048 }
$freeMb = [math]::Floor($drive.Free / 1MB)
if ($freeMb -lt $needMb) {
    Stop-Install ("Only $([math]::Round($freeMb / 1024, 1)) GB is free on drive $($drive.Name):. Visaly needs " +
        "about $([math]::Round($needMb / 1024, 1)) GB to install. Free some space (empty the Recycle Bin, " +
        "move large downloads elsewhere), then run the installer again.")
}

$python = Find-Python
if (-not $python -and (Install-WithWinget 'Python.Python.3.12' @('--scope', 'user'))) { $python = Find-Python }
if (-not $python) {
    Stop-Install ("Rolecraft requires Python 3.11 or later. Install it from https://www.python.org/downloads/ " +
        "(tick 'Add python.exe to PATH'), then run this installer again.") 1
}
Write-Host "Using Python: $python"

# --- what would be replaced must be ours (a junction to this skill folder, or our ja.cmd)
$targets = @()
$hasCodex = [bool](Get-Command codex -ErrorAction SilentlyContinue)
$hasClaude = [bool](Get-Command claude -ErrorAction SilentlyContinue)
if ($hasCodex -or (Test-Path $codexDir)) { $targets += (Join-Path $codexDir 'skills\rolecraft') }
if ($hasCodex -or (Test-Path (Join-Path $HOME '.agents'))) { $targets += (Join-Path $HOME '.agents\skills\rolecraft') }
if ($hasClaude -or (Test-Path $claudeDir)) { $targets += (Join-Path $claudeDir 'skills\rolecraft') }
$skill = Join-Path $root 'skill'

function Test-OurLink([string]$path) {
    $item = Get-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
    if (-not $item -or -not $item.LinkType) { return $false }
    $target = @($item.Target)[0]
    return ($target -and ([IO.Path]::GetFullPath($target.TrimEnd('\')) -eq [IO.Path]::GetFullPath($skill)))
}

foreach ($path in $targets) {
    if ((Test-Path -LiteralPath $path) -and -not (Test-OurLink $path)) {
        Stop-Install "Existing path needs to be moved before installation: $path"
    }
}
foreach ($name in @('ja.cmd', 'visaly.cmd')) {
    $wrapper = Join-Path $binDir $name
    if ((Test-Path -LiteralPath $wrapper) -and -not ((Get-Content -LiteralPath $wrapper -Raw) -match $marker)) {
        Stop-Install "Existing path needs to be moved before installation: $wrapper"
    }
}

# --- the virtual environment
$venv = Join-Path $root '.venv'
if (Test-Path -LiteralPath $venv) {
    $item = Get-Item -LiteralPath $venv -Force
    if ($item.LinkType -or -not (Test-Path (Join-Path $venv '.rolecraft-managed'))) {
        Stop-Install "Existing virtual environment is outside this installer's ownership: $venv"
    }
}
& $python -m venv $venv
if ($LASTEXITCODE -ne 0) { Stop-Install 'Python could not create the virtual environment.' 1 }
New-Item -ItemType File -Force (Join-Path $venv '.rolecraft-managed') | Out-Null
$venvPython = Join-Path $venv 'Scripts\python.exe'
& $venvPython -m pip install --upgrade pip
& $venvPython -m pip install -e "$root[render,web]"
if ($LASTEXITCODE -ne 0) { Stop-Install 'Installing Rolecraft failed (see the messages above).' 1 }

# --- the browser that prints PDFs and opens filled forms
$chromiumFile = Join-Path $venv 'rolecraft-chromium'
if ($env:JA_CHROMIUM) {
    $chosen = (Get-Command $env:JA_CHROMIUM -ErrorAction Stop).Source
    $env:JA_CHROMIUM = $chosen
}
# Visaly's own form window needs Playwright's Chromium (Google Chrome no longer loads a helper
# from a folder), so it is installed even when JA_CHROMIUM names another browser for PDFs.
# It goes into Visaly's own folder, not %LOCALAPPDATA%: an install run by an app from the
# Microsoft Store (the Codex or Claude app) sees a private copy of %LOCALAPPDATA%, where the
# browser cannot be found by Visaly or started by Windows. Visaly looks here first.
if (-not $env:PLAYWRIGHT_BROWSERS_PATH) { $env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $venv 'ms-playwright' }
& $venvPython -m playwright install chromium
if ($LASTEXITCODE -ne 0) { Stop-Install 'The browser part could not be downloaded. Check the internet connection and run this again.' 1 }

$env:PYTHONUTF8 = '1'
& (Join-Path $venv 'Scripts\ja.exe') doctor --render
if ($LASTEXITCODE -ne 0) { Stop-Install 'Rolecraft is installed but its check failed (see above).' 1 }
if ($env:JA_CHROMIUM) { Set-Content -LiteralPath $chromiumFile -Value $env:JA_CHROMIUM -Encoding UTF8 }

# --- the candidate data folder (private to this Windows user by default)
New-Item -ItemType Directory -Force (Join-Path $dataHome 'candidates') | Out-Null

# --- `ja` and `visaly` by name: small wrappers in the user's bin folder, in Python's UTF-8 mode
New-Item -ItemType Directory -Force $binDir | Out-Null
foreach ($name in @('ja', 'visaly')) {
    $exe = Join-Path $venv "Scripts\$name.exe"
    $text = "@echo off`r`n$marker`r`nsetlocal`r`nset PYTHONUTF8=1`r`n`"$exe`" %*`r`n"
    Set-Content -LiteralPath (Join-Path $binDir "$name.cmd") -Value $text -Encoding ASCII -NoNewline
}

# --- the skill for Codex and Claude Code: a directory junction (no administrator rights needed)
foreach ($path in $targets) {
    New-Item -ItemType Directory -Force (Split-Path -Parent $path) | Out-Null
    if (-not (Test-Path -LiteralPath $path)) {
        New-Item -ItemType Junction -Path $path -Target $skill | Out-Null
    }
}

# --- a "Visaly" shortcut on the desktop: starts the dashboard and opens it in the browser
$starter = Join-Path $venv 'Start Visaly.cmd'
$visaly = Join-Path $venv 'Scripts\visaly.exe'
$starterText = "@echo off`r`n$marker`r`ntitle Visaly - keep this window open while you use Visaly`r`n" +
    "set PYTHONUTF8=1`r`n`"$visaly`"`r`n"
Set-Content -LiteralPath $starter -Value $starterText -Encoding ASCII -NoNewline
try {
    $desktop = [Environment]::GetFolderPath('Desktop')
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut((Join-Path $desktop 'Visaly.lnk'))
    $link.TargetPath = $starter
    $link.WorkingDirectory = $root
    $link.Description = 'Start Visaly'
    $link.Save()
} catch {
    Write-Host "No desktop shortcut was made. Start Visaly with: $starter"
}

# --- PATH for the user (not the whole computer)
$userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
if (-not $userPath) { $userPath = '' }
if (-not (($userPath -split ';') -contains $binDir)) {
    [Environment]::SetEnvironmentVariable('Path', ($userPath.TrimEnd(';') + ';' + $binDir).TrimStart(';'), 'User')
    Write-Host "Added $binDir to your PATH. Open a new PowerShell window to run ja by name."
}
# --- the writer: Claude Code or Codex on the candidate's own plan (installed and signed in once)
$venvPython = Join-Path $venv 'Scripts\python.exe'
$env:PYTHONIOENCODING = 'utf-8'
# Windows PowerShell by its full path: some computers' PATH lacks its folder
$ps = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$asked = -not $env:CI -and [Environment]::UserInteractive -and -not [Console]::IsInputRedirected

function Get-Writers { (& $venvPython -m ja.writer_check --json | Out-String | ConvertFrom-Json) }

function Install-Writer([string]$name) {
    if ($name -eq 'claude') {  # the official installer: no Node.js needed
        Write-Host 'Installing Claude Code (the official installer from claude.ai)...'
        # in a PowerShell of its own, so nothing it does can end this installer
        & $ps -NoProfile -ExecutionPolicy Bypass -Command 'irm https://claude.ai/install.ps1 | iex' | Out-Host
    } else {
        if (-not (Get-Command npm -ErrorAction SilentlyContinue)) { Install-WithWinget 'OpenJS.NodeJS.LTS' | Out-Null }
        if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
            Write-Host 'Codex needs Node.js, which could not be installed here: https://nodejs.org' -ForegroundColor Yellow
            return
        }
        Write-Host 'Installing Codex (npm install -g @openai/codex)...'
        & npm install -g '@openai/codex' | Out-Host
    }
    Update-SessionPath
}

# the agent running this installer is itself a writer on the candidate's plan: that one
function Get-AgentWriter {
    if ($env:CLAUDECODE) { return 'claude' }
    foreach ($name in @('CODEX_THREAD_ID', 'CODEX_SANDBOX', 'CODEX_SANDBOX_NETWORK_DISABLED', 'CODEX_CI')) {
        if ([Environment]::GetEnvironmentVariable($name)) { return 'codex' }
    }
    return ''
}

$pick = $Writer.ToLower()
if (-not $pick -and -not $asked) { $pick = Get-AgentWriter }
$writers = Get-Writers
if (-not @($writers.ready).Count) {
    if (-not $pick -and $asked) {
        Write-Host 'Visaly writes with your own Codex (ChatGPT plan) or Claude (Claude plan).'
        $pick = switch (Read-Host 'Which do you use? 1 = ChatGPT (Codex), 2 = Claude, 3 = both, Enter = skip') {
            '1' { 'codex' } '2' { 'claude' } '3' { 'both' } default { 'none' }
        }
    }
    if ($pick -and $pick -notin @('codex', 'claude', 'both', 'none')) { Stop-Install "-Writer must be codex, claude, both or none (got: $Writer)." }
    foreach ($name in @('codex', 'claude')) {
        if ($pick -in @($name, 'both') -and -not $writers.writers.$name.found) { Install-Writer $name }
    }
    $writers = Get-Writers
}

# sign-in: in a window of its own, where the candidate signs in in their browser. Nothing here
# reads, stores or types a password; Visaly's Writer step checks again once it is done.
$signIn = @{ claude = @('auth', 'login'); codex = @('login') }
if (-not @($writers.ready).Count -and -not $env:CI -and $pick -ne 'none') {
    foreach ($name in @('codex', 'claude')) {
        $item = $writers.writers.$name
        if (-not $item.found -or $item.signed_in -ne $false) { continue }
        if ($pick -and $pick -notin @($name, 'both')) { continue }
        $exe = $item.path -replace "'", "''"
        $line = "Write-Host 'Sign in to $name in the browser page that opens, then close this window.'; & '$exe' $($signIn[$name] -join ' ')"
        Start-Process $ps -ArgumentList @('-NoProfile', '-NoExit', '-Command', $line)
        Write-Host "A window opened to sign in to $name. Sign in there; Visaly sees it by itself."
    }
}
& $venvPython -m ja.writer_check | Out-Host

# --- start Visaly (once: a copy already running is left alone, its tasks keep going)
$port = if ($env:VISALY_PORT) { $env:VISALY_PORT } else { '8765' }
# a Visaly, not just any program on that port (which Visaly then steps around)
$running = $false
if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
    try { $running = $null -ne (Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/setup" -TimeoutSec 5).step } catch { $running = $false }
}
if ($NoStart -or $env:CI) {
    Write-Host 'Rolecraft is installed. Double-click Visaly on your desktop to start it.' -ForegroundColor Green
} elseif ($running) {
    Write-Host "Rolecraft is installed. Visaly is already running at http://127.0.0.1:$port (close its window and double-click Visaly to use this update)." -ForegroundColor Green
} else {
    Start-Process -FilePath $starter -WorkingDirectory $root
    # (when another program has port $port, Visaly takes the next free one and opens that)
    Write-Host "Rolecraft is installed. Visaly is starting and opens in your browser (usually http://127.0.0.1:$port); next time double-click Visaly on your desktop." -ForegroundColor Green
}
