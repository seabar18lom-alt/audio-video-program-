@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" py -3.11 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-ui.txt
if not errorlevel 1 type nul > .venv\ui-installed.ok
pause
