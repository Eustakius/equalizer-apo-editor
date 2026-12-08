@echo off
rem Launches the configuration editor using standalone build or local virtual environment.
rem Pass a config file path as an argument, or omit it to open the
rem config.txt of the detected Equalizer APO installation.
cd /d "%~dp0"

if exist "dist\ApoEditor\ApoEditor.exe" (
    start "" "dist\ApoEditor\ApoEditor.exe" %*
    exit /b 0
)

if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" -m apoeditor %*
    exit /b 0
)

echo [ERROR] ApoEditor is not installed or built yet!
echo Please run Install.bat or Install-ApoEditor.bat first.
pause
exit /b 1
