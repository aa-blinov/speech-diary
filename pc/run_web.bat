@echo off
rem Dashboard with automatic restart after a crash, one instance only.
rem web.py exits 3 when another dashboard holds web.lock or the port.
rem The log is opened by Python (DIARY_LOG), not by cmd >>: a second launcher
rem must still be able to start, print "already running" and exit on code 3.
setlocal
set PYTHONIOENCODING=utf-8
set "DIARY_LOG=%~dp0web.log"
cd /d "%~dp0"

set "PY=%~dp0venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

:loop
"%PY%" "%~dp0web.py" --port 8090
if "%errorlevel%"=="3" exit /b 0
timeout /t 5 /nobreak >nul
goto loop
