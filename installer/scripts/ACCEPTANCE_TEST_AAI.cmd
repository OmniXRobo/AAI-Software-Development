@echo off
rem AAI Software Development - acceptance test (Windows 11, offline). Run from a normal, non-administrator window.
rem Disconnect the network (or turn on airplane mode) before starting. Results: home\acceptance\
set AAI_HOME=%~dp0home
"%~dp0runtime\venv\Scripts\python.exe" -m aai --home "%AAI_HOME%" acceptance %*
echo.
echo Send the two acceptance-*.json and acceptance-*.md files in "%AAI_HOME%\acceptance" to the development team.
pause
