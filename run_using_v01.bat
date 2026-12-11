@echo off
setlocal
cd /d "%~dp0"
set "LYRICS_PY=%USERPROFILE%\Downloads\lyrics-sync-maker-v0.1\lyrics-sync-maker\.venv\Scripts\python.exe"
if exist "%LYRICS_PY%" goto run
echo Enter the full path to your working v0.1 .venv\Scripts\python.exe
set /p "LYRICS_PY=Python path: "
if not exist "%LYRICS_PY%" (echo Python not found. & pause & exit /b 1)
:run
"%LYRICS_PY%" main.py
if errorlevel 1 pause
