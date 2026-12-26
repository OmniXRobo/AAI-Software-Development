@echo off
rem AAI portable development tools (JDK, Maven, Node.js, Gradle, .NET SDK) without administrator rights.
rem   RUNTIME_MANAGER.cmd                      show what each build tool resolves to
rem   RUNTIME_MANAGER.cmd verify-bundle DIR    check a transferred bundle against TRANSFER_MANIFEST.json
rem   RUNTIME_MANAGER.cmd install-bundle DIR   verify, then unpack it into development_tools (user folder)
rem   RUNTIME_MANAGER.cmd stage DIR --os windows --tools jdk,maven,node --allow-network
rem                                            (internet staging PC only) download official archives + manifest
rem   RUNTIME_MANAGER.cmd stage DIR --os windows --apps laravel,spring,aspnet --sign KEY --allow-network
rem                                            (staging PC) also the packages of generated applications, checked and signed
rem   RUNTIME_MANAGER.cmd new-key FILE         (staging PC) a key pair to sign bundles with
rem   RUNTIME_MANAGER.cmd import GROUP ARCHIVE SHA256    one IT-supplied archive
rem   RUNTIME_MANAGER.cmd source-only TASK | local TASK  choose how a coding task is verified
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
if /i "%~1"=="stage" goto bundle
if /i "%~1"=="verify-bundle" goto bundle
if /i "%~1"=="install-bundle" goto bundle
if /i "%~1"=="new-key" goto bundle
"%PY%" -m aai.harness.portable_runtime %*
exit /b %errorlevel%
:bundle
"%PY%" -m aai.harness.runtime_bundle %*
exit /b %errorlevel%
