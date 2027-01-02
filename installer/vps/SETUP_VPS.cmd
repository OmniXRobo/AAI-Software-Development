@echo off
rem Double-click: installs AAI, the build tools, Git, the AI engine (Ollama) and an AI model on an empty Windows server.
rem Options: SETUP_VPS.cmd -Model gpt-oss:20b | -NoModel | -InstallDir D:\AAI_Software_Factory
rem Running it again is safe: what is there already is kept.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup_vps.ps1" %*
set "RC=%ERRORLEVEL%"
echo %* | find /i "-AdminUser" >nul || pause
exit /b %RC%
