@echo off
setlocal
set "ROOT=%USERPROFILE%\AAI_Software_Factory"
if defined AAI_ROOT set "ROOT=%AAI_ROOT%"
set "PY=%ROOT%\runtime\venv\Scripts\python.exe"
if not exist "%PY%" (
  echo AAI Python not found. Set AAI_ROOT to your installed AAI folder.
  exit /b 1
)
if "%~1"=="" (
  "%PY%" -m aai.harness.portable_runtime report
  pause
  exit /b
)
"%PY%" -m aai.harness.portable_runtime %*
exit /b %errorlevel%
