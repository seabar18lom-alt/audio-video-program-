@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (echo First install the UI. & pause & exit /b 1)
.venv\Scripts\python.exe -m pip install -r requirements-ai.txt
if not errorlevel 1 type nul > .venv\ai-installed.ok
pause
