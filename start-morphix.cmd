@echo off
setlocal
powershell.exe -NoProfile -File "%~dp0start-morphix.ps1" %*
if errorlevel 1 pause
