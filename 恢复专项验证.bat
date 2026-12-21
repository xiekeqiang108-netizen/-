@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Run scripts/install.ps1 first
    exit /b 1
)
".venv\Scripts\python.exe" -m scripts.recovery_check20
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%
