@echo off
rem Stops AAI and removes the program. Project data in "home" is kept unless /all is given.
call "%~dp0STOP_AAI.cmd"
del "%USERPROFILE%\Desktop\AAI Software Factory.lnk" 2>nul
if /i "%~1"=="/all" (echo Removing all data... & rmdir /s /q "%~dp0home")
rmdir /s /q "%~dp0runtime"
rmdir /s /q "%~dp0wheels"
echo AAI Software Factory removed. Data kept in %~dp0home unless /all was used.
pause
