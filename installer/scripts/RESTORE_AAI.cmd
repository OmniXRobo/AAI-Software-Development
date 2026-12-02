@echo off
if "%~1"=="" (echo Usage: RESTORE_AAI.cmd path\to\aai-backup.zip & exit /b 1)
set AAI_HOME=%~dp0home
call "%~dp0STOP_AAI.cmd"
"%~dp0runtime\venv\Scripts\python.exe" -m aai --home "%AAI_HOME%" restore "%~1"
pause
