@echo off
rem This repo tree carries a Low integrity label, so the exe inherits it and
rem cannot write to %APPDATA% (Medium label) -> no log, no config.json, no pins/index.json.
rem Run this script after every rebuild to raise the exe integrity label to Medium.
rem Idempotent: safe to run repeatedly. Missing exe is not an error (exit 0).
setlocal
set "EXE=%~dp0dist\SnipasteClone\SnipasteClone.exe"
if not exist "%EXE%" goto :eof
echo [fix-integrity] target: %EXE%
icacls "%EXE%" /setintegritylevel Medium
if errorlevel 1 exit /b 1
exit /b 0
