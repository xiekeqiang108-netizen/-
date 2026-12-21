@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo Python environment not found. Install UDF first.
 pause
 exit /b 2
)
echo Offline preview only. Stop UDF first. No recovery is applied.
echo Check the runtime directory before proceeding:
if defined UDF_RUNTIME_ROOT (set UDF_RUNTIME_ROOT) else (cd)
".venv\Scripts\python.exe" -m app.project_recovery
set "rc=%errorlevel%"
echo See docs\CLOSE35_BATCH14.md for the next steps.
pause
exit /b %rc%
