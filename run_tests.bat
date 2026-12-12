@echo off
rem Runs the unit tests. ASCII only: see CHANGELOG_windows-encoding.md.
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
chcp 65001 >nul

if not exist ".venv\Scripts\python.exe" goto no_env
.venv\Scripts\python.exe -m unittest discover -s tests -v
if errorlevel 1 goto failed
echo Tests passed.
pause
exit /b 0

:no_env
echo Run install_ui.bat first.
pause
exit /b 1

:failed
echo Tests failed.
pause
exit /b 1
