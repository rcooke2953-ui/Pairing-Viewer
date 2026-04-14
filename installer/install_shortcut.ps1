# Run this once to create the desktop shortcut.
# Right-click the file and choose "Run with PowerShell"

$scriptDir  = Split-Path -Parent $MyInvocation.MyCommand.Definition
$vbsPath    = Join-Path $scriptDir "launch_silent.vbs"
$desktop    = [Environment]::GetFolderPath("Desktop")
$shortcut   = Join-Path $desktop "740 Misfits Race Manager.lnk"

# Find a race-flag emoji icon built into Windows, fallback to a browser icon
$iconPath   = "$env:SystemRoot\System32\shell32.dll"
$iconIndex  = 44   # checkered flag-ish icon in shell32

$wsh  = New-Object -ComObject WScript.Shell
$link = $wsh.CreateShortcut($shortcut)
$link.TargetPath       = "wscript.exe"
$link.Arguments        = """$vbsPath"""
$link.WorkingDirectory = $scriptDir
$link.Description      = "Launch 740 Misfits Race Manager"
$link.IconLocation     = "$iconPath,$iconIndex"
$link.Save()

Write-Host ""
Write-Host "✓ Shortcut created on your Desktop:" -ForegroundColor Green
Write-Host "  $shortcut" -ForegroundColor Cyan
Write-Host ""
Write-Host "Double-click '740 Misfits Race Manager' on your desktop to launch." -ForegroundColor White
Read-Host "Press Enter to close"
