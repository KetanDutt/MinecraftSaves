@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"

echo ==============================================
echo  Minecraft Saves Backup Manager - One-Click Setup
echo ==============================================

set "PY_CMD="

REM 1. Prefer official Windows Python launcher (avoids MSYS2/Microsoft Store shims)
where py >nul 2>nul
if not errorlevel 1 (
    py -3 --version >nul 2>nul
    if not errorlevel 1 set "PY_CMD=py -3"
)

REM 2. Fallback to standard python in PATH
if not defined PY_CMD (
    where python >nul 2>nul
    if not errorlevel 1 (
        python --version >nul 2>nul
        if not errorlevel 1 set "PY_CMD=python"
    )
)

if not defined PY_CMD (
    echo [ERROR] Python 3.10+ is not installed or not in PATH.
    echo Download it from https://www.python.org/downloads/
    pause
    exit /b 1
)

echo Using Python: %PY_CMD%

REM Detect or create virtual environment
set "VENV_PY="
if exist ".venv\Scripts\python.exe" set "VENV_PY=.venv\Scripts\python.exe"
if not defined VENV_PY if exist ".venv\bin\python.exe" set "VENV_PY=.venv\bin\python.exe"

if not defined VENV_PY (
    echo [1/3] Creating virtual environment .venv ...
    %PY_CMD% -m venv .venv
    if exist ".venv\Scripts\python.exe" set "VENV_PY=.venv\Scripts\python.exe"
    if not defined VENV_PY if exist ".venv\bin\python.exe" set "VENV_PY=.venv\bin\python.exe"
)

if not defined VENV_PY (
    echo [WARNING] Could not create .venv; falling back to system Python.
    set "VENV_PY=%PY_CMD%"
)

echo [2/3] Checking dependencies...
set "HAS_REQS="
if exist "requirements.txt" (
    for /f "usebackq tokens=*" %%L in ("requirements.txt") do (
        set "LINE=%%L"
        if not "!LINE:~0,1!"=="#" if not "!LINE!"=="" set "HAS_REQS=1"
    )
)
if defined HAS_REQS (
    "%VENV_PY%" -m pip install --upgrade pip --quiet
    "%VENV_PY%" -m pip install -r requirements.txt --quiet
) else (
    echo No external packages required - uses Python stdlib.
)

set "MC_PORT=8765"
if defined PORT set "MC_PORT=%PORT%"
echo [3/3] Starting dashboard at http://127.0.0.1:%MC_PORT% ...
start "" "http://127.0.0.1:%MC_PORT%"
if "%VENV_PY%"=="py -3" (
    py -3 server.py --reload
) else (
    "%VENV_PY%" server.py --reload
)
if errorlevel 1 (
    echo [ERROR] Server exited with an error.
    pause
)
