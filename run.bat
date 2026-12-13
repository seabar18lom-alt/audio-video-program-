@echo off
rem App launcher: quick update check, then start. ASCII only and CRLF only.
setlocal EnableExtensions
cd /d "%~dp0"
set "PYTHONUTF8=1"
chcp 65001 >nul

set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" goto no_env

if /i "%~1"=="--no-update" goto start_app
"%PY%" updater.py --quick --quiet --skip-bat run.bat

:start_app
"%PY%" main.py
if errorlevel 1 pause
exit /b 0

:no_env
echo The app environment is not installed yet.
echo Run setup_and_run.bat once first. The file with the Korean name does the same thing.
echo setup_and_run.bat also installs Python 3.11 and FFmpeg when they are missing.
pause
exit /b 1
