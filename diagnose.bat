@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (echo Run install_ui.bat first. & pause & exit /b 1)
.venv\Scripts\python.exe diagnose.py
pause
