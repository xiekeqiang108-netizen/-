@echo off
setlocal
cd /d "%~dp0" || exit /b 1
chcp 65001 >nul
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -X utf8 handoff\start21.py
) else (
  py -3.12 -X utf8 handoff\start21.py
)
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%
