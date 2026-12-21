# Removes what install.ps1 added (the same steps as uninstall.sh). Candidate data under
# job-apply-data is kept. Run from this folder:
#   powershell -ExecutionPolicy Bypass -File .\uninstall.ps1

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 3

$root = $PSScriptRoot
$skill = Join-Path $root 'skill'
$codexDir = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$claudeDir = if ($env:CLAUDE_CONFIG_DIR) { $env:CLAUDE_CONFIG_DIR } else { Join-Path $HOME '.claude' }
$binDir = if ($env:JA_BIN_DIR) { $env:JA_BIN_DIR } else { Join-Path $HOME '.local\bin' }
$marker = 'rem rolecraft-managed'

# skill junctions that point at this folder's skill: only the link goes, never its contents
foreach ($path in @((Join-Path $codexDir 'skills\rolecraft'), (Join-Path $HOME '.agents\skills\rolecraft'),
                    (Join-Path $claudeDir 'skills\rolecraft'))) {
    $item = Get-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
    if (-not $item -or -not $item.LinkType) { continue }
    $target = @($item.Target)[0]
    if ($target -and ([IO.Path]::GetFullPath($target.TrimEnd('\')) -eq [IO.Path]::GetFullPath($skill))) {
        [IO.Directory]::Delete($path, $false)
    }
}

# the ja and visaly wrappers this installer wrote
foreach ($name in @('ja.cmd', 'visaly.cmd')) {
    $wrapper = Join-Path $binDir $name
    if ((Test-Path -LiteralPath $wrapper) -and ((Get-Content -LiteralPath $wrapper -Raw) -match $marker)) {
        Remove-Item -LiteralPath $wrapper -Force
    }
}

# the desktop shortcut, when it starts this folder's Visaly
$venv = Join-Path $root '.venv'
try {
    $link = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Visaly.lnk'
    if (Test-Path -LiteralPath $link) {
        $shell = New-Object -ComObject WScript.Shell
        if ($shell.CreateShortcut($link).TargetPath -eq (Join-Path $venv 'Start Visaly.cmd')) {
            Remove-Item -LiteralPath $link -Force
        }
    }
} catch { }

# the virtual environment, when this installer made it
if (Test-Path -LiteralPath $venv) {
    $item = Get-Item -LiteralPath $venv -Force
    if (-not $item.LinkType -and (Test-Path (Join-Path $venv '.rolecraft-managed'))) {
        Remove-Item -LiteralPath $venv -Recurse -Force
    }
}
Write-Host 'Rolecraft is removed. Your candidate data in job-apply-data was kept.'
Write-Host 'A daily schedule, if you turned one on, is removed with: ja schedule remove --candidate <your id> (before uninstalling).'
