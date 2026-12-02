@echo off
call "%~dp0STOP_AAI.cmd"
call "%~dp0START_AAI.cmd" --no-browser
