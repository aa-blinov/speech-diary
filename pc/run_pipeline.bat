@echo off
rem One pipeline run. Register in Windows Task Scheduler every 10 minutes.
setlocal
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

set "PY=%~dp0venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

rem Its own log: the watcher keeps pipeline.log open, and Windows refuses a
rem second append to a file held that way (which made the task exit 1).
"%PY%" "%~dp0pipeline.py" %* >> "%~dp0pipeline-task.log" 2>&1
exit /b %ERRORLEVEL%
