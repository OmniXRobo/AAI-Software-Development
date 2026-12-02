@echo off
rem AAI Software Factory 1.0 offline installer (runs as the current user; no administrator rights).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
pause
