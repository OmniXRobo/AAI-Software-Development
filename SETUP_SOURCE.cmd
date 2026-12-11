@echo off
setlocal
py -3.12 "%~dp0tools\setup_source.py" %*
exit /b %errorlevel%
