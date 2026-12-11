@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (echo Run "처음 설치 및 실행.bat" once first. & pause & exit /b 1)
.venv\Scripts\python.exe main.py
if errorlevel 1 pause
