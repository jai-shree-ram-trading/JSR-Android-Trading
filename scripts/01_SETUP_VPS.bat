@echo off
setlocal enabledelayedexpansion
title JSR Windows VPS Setup
echo ============================================================
echo   JSR TRADING SYSTEM - WINDOWS VPS ONE-TIME SETUP
echo ============================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python not found! Install Python 3.10 or 3.11 (64-bit) with "Add to PATH".
    pause
    exit /b 1
)

python --version
echo.
if not exist ".venv\Scripts\python.exe" (
    echo [1/4] Creating virtual environment (.venv)...
    python -m venv .venv
) else (
    echo [1/4] Virtual environment (.venv) already exists.
)

echo [2/4] Upgrading pip and installing dependencies...
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install requests breeze-connect pandas numpy

echo [3/4] Creating runtime folders (Logs, Data, Config)...
if not exist "Logs" mkdir Logs
if not exist "Data" mkdir Data
if not exist "Config" mkdir Config

echo [4/4] Setting Windows Power Plan to High Performance (no sleep)...
powercfg /setactive 8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c >nul 2>nul
powercfg /change standby-timeout-ac 0 >nul 2>nul
powercfg /change monitor-timeout-ac 0 >nul 2>nul

echo.
echo [DONE] Setup complete!
echo Next step: Run 02_CHECK_STATIC_IP_AND_PREFLIGHT.bat
echo.
pause
