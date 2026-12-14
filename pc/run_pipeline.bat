@echo off
rem Один прогон пайплайна. Ставится в Планировщик задач Windows каждые 10 минут.
setlocal
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

set "PY=%~dp0venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

"%PY%" "%~dp0pipeline.py" %* >> "%~dp0pipeline.log" 2>&1
