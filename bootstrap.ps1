# Visaly on a new Windows computer, in one step: gets Git if it is missing, puts Visaly in
# %USERPROFILE%\Visaly (or updates it there), then runs its installer, which installs Python,
# the browser part and your writer, opens the writer's sign-in and starts Visaly.
#
# In PowerShell:
#   powershell -ExecutionPolicy Bypass -File .\bootstrap.ps1 [-Writer codex|claude|both|none]
# or, where the repository can be read without signing in:
#   irm https://raw.githubusercontent.com/hamxa9696/visaly-app/main/bootstrap.ps1 | iex
# A private repository asks you to sign in to GitHub once, in your browser (Git's own window).
# VISALY_REPO and VISALY_HOME choose another repository or folder.
param([string]$Writer = '', [switch]$NoStart)

$ErrorActionPreference = 'Stop'
$repo = if ($env:VISALY_REPO) { $env:VISALY_REPO } else { 'https://github.com/hamxa9696/visaly-app.git' }
$home_ = if ($env:VISALY_HOME) { $env:VISALY_HOME } else { Join-Path $HOME 'Visaly' }

function Update-SessionPath {
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $user = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = (@($machine, $user, $env:Path) | Where-Object { $_ }) -join ';'
}

# Visaly already installed in another folder: update that copy, never install a second one
$wrapper = Join-Path $HOME '.local\bin\visaly.cmd'
if (-not $env:VISALY_HOME -and (Test-Path -LiteralPath $wrapper)) {
    $found = Select-String -LiteralPath $wrapper -Pattern '"(.+)\\\.venv\\Scripts\\visaly\.exe"' | Select-Object -First 1
    if ($found) { $home_ = $found.Matches[0].Groups[1].Value }
}

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Write-Host 'Visaly needs Git: install it from https://git-scm.com/download/win, then run this again.' -ForegroundColor Red
        exit 1
    }
    Write-Host 'Installing Git with winget (Windows'' own app installer)...'
    & winget install -e --id Git.Git --silent --accept-package-agreements --accept-source-agreements | Out-Host
    Update-SessionPath
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        $git = Join-Path $env:ProgramFiles 'Git\cmd'
        if (Test-Path $git) { $env:Path += ";$git" }
    }
}

if (Test-Path -LiteralPath (Join-Path $home_ '.git')) {
    Write-Host "Updating Visaly in $home_ ..."
    & git -C $home_ pull --ff-only
    if ($LASTEXITCODE -ne 0) { Write-Host 'Visaly could not be updated (see above); installing what is there.' -ForegroundColor Yellow }
} elseif (Test-Path -LiteralPath $home_) {
    Write-Host "$home_ exists and is not a copy of Visaly: move it, or choose another folder with VISALY_HOME." -ForegroundColor Red
    exit 2
} else {
    Write-Host "Getting Visaly into $home_ ..."
    & git clone $repo $home_
    if ($LASTEXITCODE -ne 0) { Write-Host 'Visaly could not be downloaded (see above).' -ForegroundColor Red; exit 1 }
}

$ps = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$args_ = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $home_ 'install.ps1'))
if ($Writer) { $args_ += @('-Writer', $Writer) }
if ($NoStart) { $args_ += '-NoStart' }
& $ps @args_
exit $LASTEXITCODE
