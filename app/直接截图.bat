@echo off
chcp 936 >nul
cd /d "%~dp0"

set "PY=<USER_HOME>\AppData\Local\Programs\Python\Python312\python.exe"
if not exist "%PY%" set "PY=python"

"%PY%" main.py --snip
if errorlevel 1 pause