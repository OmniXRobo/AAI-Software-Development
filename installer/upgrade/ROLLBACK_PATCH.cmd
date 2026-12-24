@echo off
rem Double-click to UNDO the upgrade to AAI 1.3.0. No administrator needed.
rem It stops AAI, restores the files as they were before the upgrade; your data is kept, and starts AAI again.
setlocal
call :find_aai
if errorlevel 1 goto :end
"%PY%" -I "%~dp0patch_tool.py" rollback "%ROOT%"
:end
echo.
pause
exit /b

:find_aai
set "ROOT="
if defined AAI_ROOT if exist "%AAI_ROOT%\runtime\venv\Scripts\python.exe" set "ROOT=%AAI_ROOT%"
if not defined ROOT if exist "%~dp0..\runtime\venv\Scripts\python.exe" for %%I in ("%~dp0..") do set "ROOT=%%~fI"
if not defined ROOT if exist "%USERPROFILE%\AAI_Software_Factory\runtime\venv\Scripts\python.exe" set "ROOT=%USERPROFILE%\AAI_Software_Factory"
if not defined ROOT (
  echo AAI was not found in %USERPROFILE%\AAI_Software_Factory.
  echo Either unpack this folder inside your AAI folder and run it again, or run:
  echo   set AAI_ROOT=C:\path\to\your\AAI folder
  echo   "%~f0"
  exit /b 1
)
set "PY=%ROOT%\runtime\venv\Scripts\python.exe"
exit /b 0
