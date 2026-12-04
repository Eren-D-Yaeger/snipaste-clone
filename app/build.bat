@echo off
rem ==========================================================================
rem  SnipasteClone portable (onedir) build script - PyInstaller
rem  Usage: double-click, or run "build.bat" in the project root.
rem  Output: dist\SnipasteClone\SnipasteClone.exe
rem  NOTE: ASCII only on purpose - cmd.exe parses .bat in the OEM codepage,
rem        so non-ASCII text here breaks tokenizing on zh-CN Windows.
rem ==========================================================================
setlocal enabledelayedexpansion
cd /d "%~dp0"

set "PY=<USER_HOME>\AppData\Local\Programs\Python\Python312\python.exe"
set "NAME=SnipasteClone"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
rem Pin PYTHONPATH to vendor\ so that PyInstaller's PySide6 hook - which resolves
rem the package in an isolated subprocess via PYTHONPATH - picks vendor\PySide6
rem (6.12.0) instead of the different PySide6 sitting in site-packages.
rem Mixing the two versions (pyd from one, Qt DLLs from the other) crashes at import.
set "PYTHONPATH=%CD%\vendor;%CD%"

echo ==========================================================
echo  build start: %DATE% %TIME%
echo  work dir   : %CD%
echo  interpreter: %PY%
echo ==========================================================

if not exist "%PY%" (
    echo [FATAL] Python not found: %PY%
    exit /b 1
)

rem --- 1) PyInstaller (skip if already installed: no network round trip) ---
"%PY%" -c "import PyInstaller" >nul 2>&1
if errorlevel 1 (
    echo [1/5] installing pyinstaller ...
    "%PY%" -m pip install --quiet --disable-pip-version-check pyinstaller
    if errorlevel 1 (
        echo [FATAL] pip install pyinstaller failed
        exit /b 1
    )
) else (
    echo [1/5] pyinstaller already present
)

rem --- 2) clean old output ------------------------------------------------
echo [2/5] cleaning build\ and dist\ ...
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

rem --- 3) build -----------------------------------------------------------
echo [3/5] running PyInstaller (5-15 min, please wait) ...
"%PY%" -m PyInstaller ScreenTranslator.spec --noconfirm
if errorlevel 1 (
    echo [FATAL] PyInstaller failed
    exit /b 1
)

rem --- 4) artifact checks -------------------------------------------------
echo [4/5] checking artifacts ...
if not exist "dist\%NAME%\%NAME%.exe" (
    echo [FATAL] dist\%NAME%\%NAME%.exe missing
    exit /b 1
)
if exist "dist\%NAME%\_internal\PySide6\plugins\platforms\qwindows.dll" (
    echo       ok: Qt platform plugin qwindows.dll
) else (
    echo [FATAL] Qt platform plugin qwindows.dll missing
    exit /b 1
)
if not exist "dist\%NAME%\_internal\rapidocr_onnxruntime\models\ch_PP-OCRv4_det_infer.onnx" (
    echo [FATAL] rapidocr det model missing - OCR would be dead
    exit /b 1
)
echo       ok: rapidocr onnx models
if not exist "dist\%NAME%\_internal\vendor\screen_translator\__init__.py" (
    echo [FATAL] vendor\screen_translator missing in bundle
    exit /b 1
)
echo       ok: vendor\screen_translator

rem --- 5) summary: path / size / sha256 -----------------------------------
echo [5/5] summary
powershell -NoProfile -ExecutionPolicy Bypass -Command "$d = Join-Path (Get-Location).Path 'dist\%NAME%'; $f = Join-Path $d '%NAME%.exe'; $s = (Get-ChildItem $d -Recurse -File | Measure-Object -Property Length -Sum).Sum; $sz = (Get-Item $f).Length; $h = (Get-FileHash $f -Algorithm SHA256).Hash; Write-Host ('  product path : ' + $d); Write-Host ('  total size   : ' + [math]::Round($s/1MB,1) + ' MB (' + $s + ' bytes)'); Write-Host ('  exe size     : ' + [math]::Round($sz/1MB,1) + ' MB'); Write-Host ('  exe sha256   : ' + $h)"

echo ==========================================================
echo  build done : %DATE% %TIME%
echo ==========================================================
endlocal
exit /b 0
