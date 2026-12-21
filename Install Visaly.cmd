@echo off
rem Double-click to install or update Visaly on this computer.
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
if errorlevel 1 (echo. & echo Visaly was not installed: see the messages above. & pause & exit /b 1)
echo. & echo Done. You can close this window.
timeout /t 15 >nul
