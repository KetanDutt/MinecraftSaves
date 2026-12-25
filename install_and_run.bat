@echo off
setlocal
cd /d "%~dp0"

echo ==============================================
echo  Minecraft Saves Backup Manager - One-Click Setup
echo ==============================================

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python is not installed or not in PATH.
    echo Download Python 3.10+ from https://www.python.org/downloads/
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Creating virtual environment (.venv)...
    python -m venv .venv
)

echo [2/3] Checking dependencies...
".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
if exist "requirements.txt" (
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt --quiet
)

echo [3/3] Starting dashboard at http://127.0.0.1:8765 ...
start "" "http://127.0.0.1:8765"
".venv\Scripts\python.exe" server.py
pause
