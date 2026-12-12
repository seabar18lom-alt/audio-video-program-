@echo off
rem App launcher. ASCII only: a Korean message here breaks cmd.exe on a cp949 console.
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
chcp 65001 >nul

set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" goto no_env

"%PY%" main.py
if errorlevel 1 pause
exit /b 0

:no_env
echo The app environment is not installed yet.
echo Run setup_and_run.bat once first. The file with the Korean name does the same thing.
pause
exit /b 1
