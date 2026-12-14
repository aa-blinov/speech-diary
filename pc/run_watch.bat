@echo off
rem Pipeline in watch mode: transcribes chunks as they arrive, no 10-minute wait.
setlocal
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

set "PY=%~dp0venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

:loop
"%PY%" -u "%~dp0pipeline.py" --watch >> "%~dp0pipeline.log" 2>&1
rem exit code 3: another watcher is alive, check again a minute later
if "%errorlevel%"=="3" (
  timeout /t 65 /nobreak >nul
) else (
  timeout /t 5 /nobreak >nul
)
goto loop
