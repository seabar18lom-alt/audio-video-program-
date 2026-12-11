@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  where py >nul 2>&1
  if errorlevel 1 (echo Python 3.11 64-bit is required. & pause & exit /b 1)
  py -3.11 -m venv .venv
  if errorlevel 1 (echo Python 3.11 is required. & pause & exit /b 1)
)
if not exist ".venv\ui-installed.ok" (
  .venv\Scripts\python.exe -m pip install -r requirements-ui.txt
  if errorlevel 1 (echo UI setup failed. & pause & exit /b 1)
  type nul > .venv\ui-installed.ok
)
if not exist ".venv\ai-installed.ok" (
  echo.
  choice /C YN /M "Install offline AI alignment dependencies now (big download)"
  if not errorlevel 2 (
    .venv\Scripts\python.exe -m pip install -r requirements-ai.txt
    if errorlevel 1 (echo AI setup failed. UI is ready. & pause) else (type nul > .venv\ai-installed.ok)
  )
)
call run.bat
