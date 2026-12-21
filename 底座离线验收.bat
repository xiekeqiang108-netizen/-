@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Run scripts/install.ps1 first
    exit /b 1
)
".venv\Scripts\python.exe" -I scripts\core20p.py
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%
