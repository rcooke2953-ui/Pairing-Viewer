@echo off
title Install 740 Misfits Shortcut

set "APP_DIR=%~dp0"
if "%APP_DIR:~-1%"=="\" set "APP_DIR=%APP_DIR:~0,-1%"

set "VBS=%APP_DIR%\launch_silent.vbs"
set "DESKTOP=%USERPROFILE%\Desktop"
set "SHORTCUT=%DESKTOP%\740 Misfits Race Manager.lnk"

echo Creating shortcut...

powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "$wsh = New-Object -ComObject WScript.Shell; ^
   $lnk = $wsh.CreateShortcut('%SHORTCUT%'); ^
   $lnk.TargetPath = 'wscript.exe'; ^
   $lnk.Arguments = '\"%VBS%\"'; ^
   $lnk.WorkingDirectory = '%APP_DIR%'; ^
   $lnk.Description = '740 Misfits Race Manager'; ^
   $lnk.IconLocation = '%SystemRoot%\System32\shell32.dll,44'; ^
   $lnk.Save()"

if exist "%SHORTCUT%" (
    echo.
    echo SUCCESS! Desktop shortcut created.
    echo Double-click "740 Misfits Race Manager" on your desktop to launch.
) else (
    echo.
    echo FAILED. Trying alternate desktop location...
    set "DESKTOP2=%PUBLIC%\Desktop"
    set "SHORTCUT2=%DESKTOP2%\740 Misfits Race Manager.lnk"
    powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
      "$wsh = New-Object -ComObject WScript.Shell; ^
       $lnk = $wsh.CreateShortcut('%SHORTCUT2%'); ^
       $lnk.TargetPath = 'wscript.exe'; ^
       $lnk.Arguments = '\"%VBS%\"'; ^
       $lnk.WorkingDirectory = '%APP_DIR%'; ^
       $lnk.Description = '740 Misfits Race Manager'; ^
       $lnk.IconLocation = '%SystemRoot%\System32\shell32.dll,44'; ^
       $lnk.Save()"
    if exist "%SHORTCUT2%" (
        echo SUCCESS on Public Desktop!
    ) else (
        echo Still failed. Run this file as Administrator ^(right-click ^> Run as administrator^).
    )
)

echo.
pause
