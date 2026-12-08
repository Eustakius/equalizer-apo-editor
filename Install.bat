@echo off
setlocal enabledelayedexpansion
title ApoEditor Installer and Setup

echo ================================================================
echo             ApoEditor - Setup and Reinstall Utility
echo ================================================================
echo.
echo  Target directory: %~dp0
echo.
echo  Select an option:
echo    [1] Reinstall / Repair Python Virtual Environment (.venv)
echo    [2] Build Standalone Executable (ApoEditor.exe)
echo    [3] Create Desktop Shortcut
echo    [4] Full Setup (Reinstall venv + Build Standalone + Shortcut)
echo    [5] Exit
echo.
if not "%~1"=="" (
    set "CHOICE=%~1"
) else (
    set /p CHOICE="Enter choice (1-5) [default: 1]: "
)
if "%CHOICE%"=="" set CHOICE=1
set "CHOICE=%CHOICE: =%"

if "%CHOICE%"=="1" goto :REINSTALL_VENV
if "%CHOICE%"=="2" goto :BUILD_EXE
if "%CHOICE%"=="3" goto :MAKE_SHORTCUT
if "%CHOICE%"=="4" goto :FULL_SETUP
if "%CHOICE%"=="5" goto :END
goto :INVALID

:FULL_SETUP
call :REINSTALL_VENV
if %ERRORLEVEL% neq 0 exit /b %ERRORLEVEL%
call :BUILD_EXE
if %ERRORLEVEL% neq 0 exit /b %ERRORLEVEL%
call :MAKE_SHORTCUT
goto :SUCCESS

:REINSTALL_VENV
echo.
echo [*] Checking Python installation...
set "PYTHON_EXE="
set "PYTHON_ARGS="

where python >nul 2>nul
if %ERRORLEVEL% equ 0 (
    set "PYTHON_EXE=python"
)

if not defined PYTHON_EXE (
    where py >nul 2>nul
    if %ERRORLEVEL% equ 0 (
        set "PYTHON_EXE=py"
        set "PYTHON_ARGS=-3"
    )
)

if not defined PYTHON_EXE (
    for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
        if exist "%%D\python.exe" set "PYTHON_EXE=%%D\python.exe"
    )
)

if not defined PYTHON_EXE (
    for /d %%D in ("%ProgramFiles%\Python3*") do (
        if exist "%%D\python.exe" set "PYTHON_EXE=%%D\python.exe"
    )
)

if not defined PYTHON_EXE (
    echo [ERROR] Python 3 was not found on your system!
    echo Please install Python 3.10+ from https://www.python.org/downloads/
    pause
    exit /b 1
)

echo [*] Found Python: "!PYTHON_EXE!" !PYTHON_ARGS!
echo [*] Setting up Python virtual environment in %~dp0.venv ...
if exist "%~dp0.venv" (
    echo [*] Removing existing .venv folder...
    taskkill /F /IM ApoEditor.exe >nul 2>nul
    taskkill /F /FI "IMAGENAME eq python.exe" /FI "WINDOWTITLE eq ApoEditor*" >nul 2>nul
    rmdir /s /q "%~dp0.venv" 2>nul
    if exist "%~dp0.venv" (
        echo [WARNING] Waiting for locked files in .venv to release...
        timeout /t 2 /nobreak >nul
        rmdir /s /q "%~dp0.venv" 2>nul
    )
)

"!PYTHON_EXE!" !PYTHON_ARGS! -m venv "%~dp0.venv"
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Failed to create virtual environment with "!PYTHON_EXE!".
    pause
    exit /b 1
)

echo [*] Upgrading pip...
"%~dp0.venv\Scripts\python.exe" -m pip install --upgrade pip
if %ERRORLEVEL% neq 0 (
    echo [WARNING] Pip upgrade encountered non-critical status, continuing...
)

echo [*] Installing dependencies (requirements.txt)...
"%~dp0.venv\Scripts\python.exe" -m pip install -r "%~dp0requirements.txt"
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Failed to install dependencies from requirements.txt.
    pause
    exit /b 1
)

echo [*] Installing PyInstaller...
"%~dp0.venv\Scripts\python.exe" -m pip install pyinstaller
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Failed to install PyInstaller.
    pause
    exit /b 1
)

echo [OK] Virtual environment reinstalled successfully.
if "%CHOICE%"=="1" goto :SUCCESS
exit /b 0

:BUILD_EXE
echo.
echo [*] Building standalone executable with PyInstaller...
if not exist "%~dp0.venv\Scripts\python.exe" (
    echo [ERROR] .venv not found. Please run option 1 first.
    pause
    exit /b 1
)

taskkill /F /IM ApoEditor.exe >nul 2>nul
cd /d "%~dp0"
"%~dp0.venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean ApoEditor.spec
if %ERRORLEVEL% neq 0 (
    echo [ERROR] PyInstaller build failed.
    pause
    exit /b 1
)
echo [OK] Standalone built at: %~dp0dist\ApoEditor\ApoEditor.exe
if "%CHOICE%"=="2" goto :SUCCESS
exit /b 0

:MAKE_SHORTCUT
echo.
echo [*] Creating Desktop shortcut for ApoEditor...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ws = New-Object -ComObject WScript.Shell; " ^
  "$desktop = [Environment]::GetFolderPath('Desktop'); " ^
  "$s = $ws.CreateShortcut([System.IO.Path]::Combine($desktop, 'ApoEditor.lnk')); " ^
  "if (Test-Path '%~dp0dist\ApoEditor\ApoEditor.exe') { " ^
  "  $s.TargetPath = '%~dp0dist\ApoEditor\ApoEditor.exe'; " ^
  "  $s.WorkingDirectory = '%~dp0dist\ApoEditor'; " ^
  "} else { " ^
  "  $s.TargetPath = '%~dp0ConfigurationEditor.bat'; " ^
  "  $s.WorkingDirectory = '%~dp0'; " ^
  "} " ^
  "if (Test-Path '%~dp0docs\ApoEditor.ico') { $s.IconLocation = '%~dp0docs\ApoEditor.ico'; } " ^
  "$s.Description = 'Equalizer APO Configuration Editor'; " ^
  "$s.Save();"

if %ERRORLEVEL% neq 0 (
    echo [ERROR] Failed to create desktop shortcut.
    pause
    exit /b 1
)
echo [OK] Desktop shortcut created.
if "%CHOICE%"=="3" goto :SUCCESS
exit /b 0

:INVALID
echo [ERROR] Invalid choice: "%CHOICE%". Please enter a number between 1 and 5.
pause
goto :END

:SUCCESS
echo.
echo ================================================================
echo                      Operation Completed!
echo ================================================================
echo You can run ApoEditor via:
echo   - Desktop Shortcut: ApoEditor.lnk
echo   - Batch Launcher:   %~dp0ConfigurationEditor.bat
echo   - Standalone .exe:  %~dp0dist\ApoEditor\ApoEditor.exe
echo.
if "%~1"=="" pause
goto :END

:END
endlocal
