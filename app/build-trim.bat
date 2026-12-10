@echo off
cd /d "%~dp0"
echo [%DATE% %TIME%] build start > build-pinframe.log
call build.bat >> build-pinframe.log 2>&1
if errorlevel 1 (
  echo [%DATE% %TIME%] BUILD FAILED errorlevel=%errorlevel% >> build-pinframe.log
  exit /b 1
)
echo [%DATE% %TIME%] build ok, trimming >> build-pinframe.log
powershell -NoProfile -ExecutionPolicy Bypass -File trim_bundle.ps1 -Dist dist\PinFrame -List tools\trim-list.txt >> build-pinframe.log 2>&1
if errorlevel 1 (
  echo [%DATE% %TIME%] TRIM FAILED errorlevel=%errorlevel% >> build-pinframe.log
  exit /b 1
)
echo [%DATE% %TIME%] fixing integrity level >> build-pinframe.log
call fix-integrity.bat >> build-pinframe.log 2>&1
if errorlevel 1 (
  echo [%DATE% %TIME%] INTEGRITY FAILED errorlevel=%errorlevel% >> build-pinframe.log
  exit /b 1
)
echo [%DATE% %TIME%] all done >> build-pinframe.log
exit /b 0
