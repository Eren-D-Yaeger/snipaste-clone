@echo off
cd /d "%~dp0"
echo [%DATE% %TIME%] build start > build-20261117-1825.log
call build.bat >> build-20261117-1825.log 2>&1
if errorlevel 1 (
  echo [%DATE% %TIME%] BUILD FAILED errorlevel=%errorlevel% >> build-20261117-1825.log
  exit /b 1
)
echo [%DATE% %TIME%] build ok, trimming >> build-20261117-1825.log
powershell -NoProfile -ExecutionPolicy Bypass -File trim_bundle.ps1 -Dist dist\SnipasteClone -List tools\trim-list.txt >> trim-20261117-1825.log 2>&1
if errorlevel 1 (
  echo [%DATE% %TIME%] TRIM FAILED errorlevel=%errorlevel% >> trim-20261117-1825.log
  exit /b 1
)
echo [%DATE% %TIME%] fixing integrity level >> build-20261117-1825.log
call fix-integrity.bat >> build-20261117-1825.log 2>&1
if errorlevel 1 (
  echo [%DATE% %TIME%] INTEGRITY FAILED errorlevel=%errorlevel% >> build-20261117-1825.log
  exit /b 1
)
echo [%DATE% %TIME%] all done >> build-20261117-1825.log
exit /b 0
