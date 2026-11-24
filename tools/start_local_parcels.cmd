@echo off
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_portal_preview.ps1" -LocalParcels %*
if errorlevel 1 (
    pause
    exit /b 1
)
