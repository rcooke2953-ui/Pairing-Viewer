@echo off
title 740 Misfits Race Manager — Build
color 0A
echo.
echo  ==========================================
echo   740 Misfits Race Manager — Desktop Build
echo  ==========================================
echo.

:: ── Check Python ─────────────────────────────────────────────────
python --version >nul 2>&1
if errorlevel 1 (
    echo  [ERROR] Python not found. Download from https://python.org
    pause & exit /b 1
)
echo  [OK] Python found

:: ── Install / upgrade dependencies ───────────────────────────────
echo.
echo  Installing dependencies...
python -m pip install flask pyinstaller --quiet --upgrade
if errorlevel 1 (
    echo  [ERROR] pip install failed.
    pause & exit /b 1
)
echo  [OK] Dependencies ready

:: ── Rename app_desktop.py -> app.py for the build ─────────────────
if exist app_desktop.py (
    if exist app.py ren app.py app_original.py
    copy app_desktop.py app.py >nul
    set RENAMED=1
) else (
    set RENAMED=0
)

:: ── Clean previous build ──────────────────────────────────────────
echo.
echo  Cleaning previous build...
if exist dist rmdir /s /q dist
if exist build rmdir /s /q build

:: ── Run PyInstaller ───────────────────────────────────────────────
echo.
echo  Building .exe (this takes 30-90 seconds)...
echo.
python -m PyInstaller 740misfits.spec
if errorlevel 1 (
    echo.
    echo  [ERROR] Build failed. See output above.
    if "%RENAMED%"=="1" (
        del app.py
        ren app_original.py app.py
    )
    pause & exit /b 1
)

:: ── Restore original app.py ───────────────────────────────────────
if "%RENAMED%"=="1" (
    del app.py
    ren app_original.py app.py
)

:: ── Copy database to dist if it exists ───────────────────────────
if exist rc.sqlite (
    copy rc.sqlite "dist\rc.sqlite" >nul
    echo  [OK] Copied existing rc.sqlite to dist\
)

:: ── Done ──────────────────────────────────────────────────────────
echo.
echo  ==========================================
echo   BUILD COMPLETE!
echo  ==========================================
echo.
echo   Your app is at:
echo   dist\740 Misfits Race Manager.exe
echo.
echo   To distribute:
echo     1. Copy the entire "dist" folder to a USB drive
echo     2. The .exe and rc.sqlite must stay in the same folder
echo     3. Double-click the .exe to launch
echo.
pause
