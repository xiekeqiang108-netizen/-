@echo off
setlocal
cd /d "%~dp0" || exit /b 2
if not exist ".venv\Scripts\python.exe" (
 echo Install the project virtual environment first.
 pause
 exit /b 2
)
".venv\Scripts\python.exe" -I scripts\accept18.py
set "rc=%errorlevel%"
echo Exit code %rc%
pause
exit /b %rc%
