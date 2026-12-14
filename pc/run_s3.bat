@echo off
rem Offsite S3 backup: daily zip, text export and new audio chunks.
rem Registered in Task Scheduler (hourly, catch up after missed start);
rem the watcher also spawns it once when the last sync is stale.
setlocal
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

set "PY=%~dp0venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

"%PY%" "%~dp0s3backup.py" %* >> "%~dp0s3backup-task.log" 2>&1
exit /b %ERRORLEVEL%
