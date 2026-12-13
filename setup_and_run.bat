@echo off
rem One-click setup: installs Python 3.11 and FFmpeg when missing, builds .venv,
rem installs the UI, offers the AI packages, then starts the app.
rem ASCII only and CRLF only: see CHANGELOG_windows-encoding.md.
setlocal EnableExtensions
cd /d "%~dp0"
set "PYTHONUTF8=1"
chcp 65001 >nul
set "PY=.venv\Scripts\python.exe"
set "PYTHON_EXE="
set "PYTHON_ARGS="
set "FFMPEG_SRC="

if exist "%PY%" goto have_env
call :find_python311
if defined PYTHON_EXE goto make_env

echo Python 3.11 was not found on this PC.
echo Trying to install Python 3.11 with winget...
where winget >nul 2>&1
if errorlevel 1 goto no_winget
winget install -e --id Python.Python.3.11 --source winget --accept-package-agreements --accept-source-agreements
call :find_python311
if defined PYTHON_EXE goto make_env
echo winget did not install a usable Python 3.11.
goto no_python

:make_env
echo Creating the Python 3.11 environment in .venv...
"%PYTHON_EXE%" %PYTHON_ARGS% -m venv .venv
if not exist "%PY%" goto no_venv

:have_env
if exist ".venv\ui-installed.ok" goto check_ffmpeg
echo Installing UI dependencies...
"%PY%" -m pip install --disable-pip-version-check -r requirements-ui.txt
if errorlevel 1 goto ui_failed
type nul > ".venv\ui-installed.ok"

:check_ffmpeg
call :ensure_ffmpeg

if exist ".venv\ai-installed.ok" goto record_start
echo.
choice /C YN /M "Install offline AI alignment dependencies now (large download)"
if errorlevel 2 goto record_start
"%PY%" -m pip install --disable-pip-version-check -r requirements-ai.txt
if errorlevel 1 goto ai_failed
type nul > ".venv\ai-installed.ok"

:record_start
"%PY%" updater.py --record --quiet
echo Starting the app in a new window...
start "" "%~dp0run.bat"
exit /b 0

:find_python311
set "PYTHON_EXE="
set "PYTHON_ARGS="
call :check_python "%LocalAppData%\Programs\Python\Python311\python.exe"
if defined PYTHON_EXE exit /b 0
call :check_python "%ProgramFiles%\Python311\python.exe"
if defined PYTHON_EXE exit /b 0
where py >nul 2>&1
if errorlevel 1 goto check_python_path
py -3.11 -c "import sys; sys.exit(0 if sys.version_info[:2]==(3,11) and sys.maxsize==9223372036854775807 else 1)" >nul 2>&1
if errorlevel 1 goto check_python_path
set "PYTHON_EXE=py"
set "PYTHON_ARGS=-3.11"
exit /b 0

:check_python_path
where python >nul 2>&1
if errorlevel 1 exit /b 1
python -c "import sys; sys.exit(0 if sys.version_info[:2]==(3,11) and sys.maxsize==9223372036854775807 else 1)" >nul 2>&1
if errorlevel 1 exit /b 1
set "PYTHON_EXE=python"
set "PYTHON_ARGS="
exit /b 0

:check_python
if not exist "%~1" exit /b 1
"%~1" -c "import sys; sys.exit(0 if sys.version_info[:2]==(3,11) and sys.maxsize==9223372036854775807 else 1)" >nul 2>&1
if errorlevel 1 exit /b 1
set "PYTHON_EXE=%~1"
set "PYTHON_ARGS="
exit /b 0

:ensure_ffmpeg
where ffmpeg >nul 2>&1
if not errorlevel 1 exit /b 0
if exist "ffmpeg\bin\ffmpeg.exe" exit /b 0
if exist "ffmpeg.exe" exit /b 0
echo FFmpeg was not found. Trying to install FFmpeg with winget...
where winget >nul 2>&1
if errorlevel 1 goto ffmpeg_manual
winget install -e --id Gyan.FFmpeg --source winget --accept-package-agreements --accept-source-agreements
set "FFMPEG_SRC="
for /d %%D in ("%LocalAppData%\Microsoft\WinGet\Packages\Gyan.FFmpeg*") do call :scan_ffmpeg "%%~fD"
if not defined FFMPEG_SRC goto ffmpeg_manual
if not exist "ffmpeg\bin" mkdir "ffmpeg\bin"
copy /y "%FFMPEG_SRC%" "ffmpeg\bin\ffmpeg.exe" >nul
for %%F in ("%FFMPEG_SRC%") do if exist "%%~dpFffprobe.exe" copy /y "%%~dpFffprobe.exe" "ffmpeg\bin\ffprobe.exe" >nul
if not exist "ffmpeg\bin\ffmpeg.exe" goto ffmpeg_manual
echo FFmpeg is ready in the ffmpeg\bin folder.
exit /b 0

:scan_ffmpeg
if defined FFMPEG_SRC exit /b 0
for /r "%~1" %%F in (ffmpeg.exe) do if not defined FFMPEG_SRC set "FFMPEG_SRC=%%~fF"
exit /b 0

:ffmpeg_manual
echo FFmpeg was not installed automatically.
echo MP4 export needs FFmpeg: https://ffmpeg.org/download.html
echo You can put ffmpeg.exe in this folder later.
exit /b 0

:no_winget
echo winget is not available on this PC.
goto no_python

:no_python
echo Python 3.11 64-bit is required.
echo Install it from https://www.python.org/downloads/windows/ and run this file again.
pause
exit /b 1

:no_venv
echo Could not create the Python 3.11 virtual environment in .venv
echo Check that Python 3.11 is installed and that this folder is writable.
pause
exit /b 1

:ui_failed
echo UI setup failed. Check the network connection and run this file again.
pause
exit /b 1

:ai_failed
echo AI setup failed. The UI is ready. Run install_ai.bat later to retry.
pause
exit /b 1
