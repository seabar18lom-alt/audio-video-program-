@echo off
rem Starts main.py with an older v0.1 environment. ASCII only: see CHANGELOG_windows-encoding.md.
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
chcp 65001 >nul
set "LYRICS_PY=%USERPROFILE%\Downloads\lyrics-sync-maker-v0.1\lyrics-sync-maker\.venv\Scripts\python.exe"
if exist "%LYRICS_PY%" goto run
echo Enter the full path to your working v0.1 .venv\Scripts\python.exe
set /p "LYRICS_PY=Python path: "
if not exist "%LYRICS_PY%" goto no_python

:run
"%LYRICS_PY%" main.py
if errorlevel 1 pause
exit /b 0

:no_python
echo Python not found.
pause
exit /b 1
