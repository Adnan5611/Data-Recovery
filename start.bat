@echo off
rem One-click launcher (Windows): creates a virtual env, installs
rem dependencies and starts the GUI.
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo Python not found. Please install Python 3.10+ from https://python.org
    echo and tick "Add python.exe to PATH" during setup.
    pause
    exit /b 1
)

if not exist .venv (
    echo Creating virtual environment ...
    python -m venv .venv
)
call .venv\Scripts\activate.bat

python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r requirements.txt

python run.py
