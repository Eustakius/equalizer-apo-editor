@echo off
rem Launches the configuration editor using the local virtual environment.
rem Pass a config file path as an argument, or omit it to open the
rem config.txt of the detected Equalizer APO installation.
cd /d "%~dp0"

if not exist ".venv\Scripts\pythonw.exe" (
    echo Virtual environment not found. Run this first:
    echo     python -m venv .venv
    echo     .venv\Scripts\python -m pip install -r requirements.txt
    pause
    exit /b 1
)

start "" ".venv\Scripts\pythonw.exe" -m apoeditor %*
