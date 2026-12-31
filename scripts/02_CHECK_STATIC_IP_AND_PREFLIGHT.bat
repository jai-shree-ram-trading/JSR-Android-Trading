@echo off
title JSR VPS Static IP & Preflight Check
if exist ".venv\Scripts\python.exe" (
    .venv\Scripts\python.exe 02_CHECK_STATIC_IP_AND_PREFLIGHT.py
) else (
    python 02_CHECK_STATIC_IP_AND_PREFLIGHT.py
)
echo.
pause
