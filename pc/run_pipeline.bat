@echo off
rem One pipeline run. Register in Windows Task Scheduler every 10 minutes.
setlocal
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

set "PY=%~dp0venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

"%PY%" "%~dp0pipeline.py" %* >> "%~dp0pipeline.log" 2>&1
