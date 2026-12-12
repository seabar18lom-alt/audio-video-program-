@echo off
rem Optional AI dependencies. ASCII only: see CHANGELOG_windows-encoding.md.
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PY=.venv\Scripts\python.exe"

if not exist "%PY%" goto no_env

"%PY%" -m pip install -r requirements-ai.txt
if errorlevel 1 goto failed
type nul > ".venv\ai-installed.ok"
echo AI dependencies are installed.
pause
exit /b 0

:no_env
echo Install the UI first with install_ui.bat
pause
exit /b 1

:failed
echo AI setup failed. Check the network connection and run this file again.
pause
exit /b 1
