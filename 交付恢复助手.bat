@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo Install UDF first.
 pause
 exit /b 2
)
".venv\Scripts\python.exe" scripts\delivery_assistant15.py
set "rc=%errorlevel%"
pause
exit /b %rc%
