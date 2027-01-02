@echo off
setlocal
echo ====================================================
echo    eSim + OpenROAD Windows Automated Installer
echo         FOSSEE, IIT Bombay
echo ====================================================
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Installation encountered an error.
)
pause
