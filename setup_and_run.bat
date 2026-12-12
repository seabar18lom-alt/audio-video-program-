@echo off
rem First run: install once, then start the app. ASCII only: see CHANGELOG_windows-encoding.md.
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
chcp 65001 >nul
set "PY=.venv\Scripts\python.exe"

if exist "%PY%" goto have_env
where py >nul 2>&1
if errorlevel 1 goto no_python
py -3.11 -m venv .venv
if not exist "%PY%" goto no_venv

:have_env
if exist ".venv\ui-installed.ok" goto check_ai
echo Installing UI dependencies...
"%PY%" -m pip install -r requirements-ui.txt
if errorlevel 1 goto ui_failed
type nul > ".venv\ui-installed.ok"

:check_ai
if exist ".venv\ai-installed.ok" goto start_app
echo.
choice /C YN /M "Install offline AI alignment dependencies now (large download)"
if errorlevel 2 goto start_app
"%PY%" -m pip install -r requirements-ai.txt
if errorlevel 1 goto ai_failed
type nul > ".venv\ai-installed.ok"
goto start_app

:start_app
call "%~dp0run.bat"
exit /b 0

:no_python
echo Python 3.11 64-bit is required. Install it from https://www.python.org/downloads/windows/
pause
exit /b 1

:no_venv
echo Could not create the Python 3.11 virtual environment in .venv
echo Check that Python 3.11 is installed and that this folder is writable.
pause
exit /b 1

:ui_failed
echo UI setup failed. Check the network connection and run this file again.
pause
exit /b 1

:ai_failed
echo AI setup failed. The UI is ready. Run install_ai.bat later to retry.
pause
exit /b 1
