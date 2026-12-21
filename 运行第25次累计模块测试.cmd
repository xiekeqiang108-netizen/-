@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -m pytest -q tests -k udf25
) else (
  py -3.12 -m pytest -q tests -k udf25
)
echo.
echo Exit code: %ERRORLEVEL%
pause
