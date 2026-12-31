@echo off
setlocal
title JSR Trading Terminal (Windows VPS)
if not exist "BreezeTrading.py" (
    echo [ERROR] BreezeTrading.py not found in this folder!
    echo Copy your original JSR Python engine files here first.
    pause
    exit /b 1
)
if not exist "Logs" mkdir Logs
set "PYTHON=.venv\Scripts\python.exe"
if not exist "%PYTHON%" set "PYTHON=python"

echo Launching BreezeTrading.py at %DATE% %TIME%...
"%PYTHON%" BreezeTrading.py
echo.
echo Process exited with code %ERRORLEVEL%.
pause
