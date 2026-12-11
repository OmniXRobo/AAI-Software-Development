@echo off
rem Stops AAI and removes the program, its runtime and the desktop shortcut.
rem Project data in "home" is kept unless /all is given. /quiet skips the final pause.
setlocal
if /i not "%~2"=="__fromtemp" (
  rem Run from a temporary copy so this script can remove the folder it lives in.
  copy /y "%~f0" "%TEMP%\AAI_uninstall.cmd" >nul
  "%TEMP%\AAI_uninstall.cmd" "%~1" __fromtemp "%~dp0" "%~2"
  exit /b
)
set "APP=%~3"
set "MODE=%~1"
if exist "%APP%STOP_AAI.cmd" call "%APP%STOP_AAI.cmd"
rem The real Desktop folder (it can be redirected, for example to OneDrive).
for /f "usebackq delims=" %%D in (`powershell -NoProfile -Command "[Environment]::GetFolderPath('Desktop')"`) do set "DESK=%%D"
if defined DESK del "%DESK%\AAI Software Development.lnk" 2>nul
if defined DESK del "%DESK%\AAI Software Factory.lnk" 2>nul
del "%USERPROFILE%\Desktop\AAI Software Development.lnk" 2>nul
if /i "%MODE%"=="/all" (
  echo Removing the program and all data...
  rmdir /s /q "%APP%"
) else (
  for /d %%F in ("%APP%*") do if /i not "%%~nxF"=="home" rmdir /s /q "%%F"
  del /f /q "%APP%*.*" 2>nul
)
if /i "%MODE%"=="/all" (echo AAI Software Development and its data were removed.) else (echo AAI Software Development removed. Your data is kept in %APP%home)
if /i not "%MODE%"=="/quiet" if /i not "%~4"=="/quiet" pause
(goto) 2>nul & del "%~f0"
