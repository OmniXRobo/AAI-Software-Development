@echo off
rem AAI Software Development 1.0 offline installer (runs as the current user; no administrator rights).
rem Unattended: set AAI_ADMIN_PASSWORD, then INSTALL_AAI.cmd -AdminUser <name> -NoLaunch
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
set "RC=%ERRORLEVEL%"
echo %* | find /i "-AdminUser" >nul || pause
exit /b %RC%
