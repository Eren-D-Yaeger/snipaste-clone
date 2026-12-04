@echo off
cd /d "%~dp0"
set "PY=<USER_HOME>\AppData\Local\Programs\Python\Python312\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" main.py
if errorlevel 1 pause