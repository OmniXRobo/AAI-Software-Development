@echo off
rem Re-checks prerequisites and the audit chain, then the service health.
set AAI_HOME=%~dp0home
set PY="%~dp0runtime\venv\Scripts\python.exe"
%PY% -m aai --home "%AAI_HOME%" prereq
%PY% -m aai --home "%AAI_HOME%" verify-audit
%PY% -m aai --home "%AAI_HOME%" status
pause
