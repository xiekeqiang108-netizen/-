@echo off
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install.ps1
if errorlevel 1 goto fail
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start.ps1
if errorlevel 1 goto fail
exit /b 0
:fail
echo Installation or startup failed. See output above.
pause
exit /b 1
