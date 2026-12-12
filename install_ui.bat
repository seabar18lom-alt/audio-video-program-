@echo off
rem UI dependencies only. ASCII only: see CHANGELOG_windows-encoding.md.
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PY=.venv\Scripts\python.exe"

if exist "%PY%" goto install
where py >nul 2>&1
if errorlevel 1 goto no_python
py -3.11 -m venv .venv
if not exist "%PY%" goto no_venv

:install
"%PY%" -m pip install -r requirements-ui.txt
if errorlevel 1 goto failed
type nul > ".venv\ui-installed.ok"
echo UI dependencies are installed.
pause
exit /b 0

:no_python
echo Python 3.11 64-bit is required. Install it from https://www.python.org/downloads/windows/
pause
exit /b 1

:no_venv
echo Could not create the Python 3.11 virtual environment in .venv
pause
exit /b 1

:failed
echo UI setup failed. Check the network connection and run this file again.
pause
exit /b 1
