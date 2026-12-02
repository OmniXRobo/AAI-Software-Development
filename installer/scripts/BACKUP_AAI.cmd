@echo off
set AAI_HOME=%~dp0home
"%~dp0runtime\venv\Scripts\python.exe" -m aai --home "%AAI_HOME%" backup %*
pause
