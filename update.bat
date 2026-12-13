@echo off
rem Manual update from GitHub. ASCII only and CRLF only.
setlocal EnableExtensions
cd /d "%~dp0"
set "PYTHONUTF8=1"
chcp 65001 >nul
set "PY=.venv\Scripts\python.exe"

if not exist "%PY%" goto no_env
echo Checking GitHub for a newer version...
"%PY%" updater.py --skip-bat update.bat
echo.
echo You can close this window.
pause
exit /b 0

:no_env
echo Run setup_and_run.bat once first.
pause
exit /b 1
