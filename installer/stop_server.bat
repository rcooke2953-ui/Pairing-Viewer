@echo off
title Stop Race Manager
echo Stopping 740 Misfits Race Manager...
for /f "tokens=5" %%a in ('netstat -aon ^| find ":5000" ^| find "LISTENING"') do (
    taskkill /PID %%a /F >nul 2>&1
    echo Server stopped.
    goto done
)
echo No server found running on port 5000.
:done
timeout /t 2 /nobreak >nul
