@echo off
rem Pipeline in watch mode: transcribes chunks as they arrive, no 10-minute wait.
rem pipeline.py exits 3 when another watcher already holds watch.lock: this
rem launcher then exits instead of spawning a duplicate restart loop.
rem The log is opened by Python (DIARY_LOG), so a second launcher can start,
rem report "another watcher is already running" and exit on code 3.
setlocal
set PYTHONIOENCODING=utf-8
set "DIARY_LOG=%~dp0pipeline.log"
cd /d "%~dp0"

set "PY=%~dp0venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

:loop
"%PY%" -u "%~dp0pipeline.py" --watch
if "%errorlevel%"=="3" exit /b 0
timeout /t 5 /nobreak >nul
goto loop
