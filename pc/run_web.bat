@echo off
rem Dashboard with automatic restart after a crash.
setlocal
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

set "PY=%~dp0venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

:loop
"%PY%" "%~dp0web.py" --port 8090 >> "%~dp0web.log" 2>&1
timeout /t 5 /nobreak >nul
goto loop
