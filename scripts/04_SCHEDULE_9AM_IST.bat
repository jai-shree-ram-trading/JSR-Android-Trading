@echo off
setlocal
title Schedule JSR Daily 08:55 AM IST Task
set "TASK_NAME=JSR_Trading_Daily_0855"
set "WORKDIR=%~dp0"
set "TARGET=%WORKDIR%03_RUN_JSR_DAILY.bat"

echo Registering Windows Task Scheduler entry: %TASK_NAME%
echo Make sure VPS timezone is set to: (UTC+05:30) Chennai, Kolkata, Mumbai, New Delhi
schtasks /Create /F /TN "%TASK_NAME%" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 08:55 /TR "\"%TARGET%\""
if errorlevel 1 (
    echo [ERROR] Failed to create task. Run this script as Administrator.
) else (
    echo [DONE] Scheduled Mon-Fri at 08:55 AM.
)
echo.
pause
