@echo off
REM Double-click this file to start AnyLinkDownload on your PC.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-windows.ps1" %*
pause
