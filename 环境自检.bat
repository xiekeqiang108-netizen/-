@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo Run install first. Python 3.12 x64 and Python Launcher required.
 pause
 exit /b 1
)
".venv\Scripts\python.exe" -m app.startup_preflight --strict
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%
