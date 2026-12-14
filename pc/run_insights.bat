@echo off
rem Batch insights: rebuild every day that is stale, with pauses between calls.
rem Register in Task Scheduler every 6 hours.
setlocal
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

set "PY=%~dp0venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

"%PY%" -u "%~dp0insights.py" --queue >> "%~dp0insights.log" 2>&1
