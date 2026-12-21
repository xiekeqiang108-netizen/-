@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "UDF_RUNTIME_ROOT=%CD%\trial20p"
set "UDF_ENABLE_SCHEDULER=0"
set "UDF_OWNER_TOKEN="
set "UDF_ALLOW_WEAK_OWNER_PASSWORD=1"
set "PIP_CONSTRAINT=requirements-win64-py312.constraints"
set "PIP_ONLY_BINARY=:all:"
if not exist "%UDF_RUNTIME_ROOT%\" mkdir "%UDF_RUNTIME_ROOT%"
if not exist "%UDF_RUNTIME_ROOT%\" goto fail
if not exist ".venv\Scripts\python.exe" goto install
if not exist "%UDF_RUNTIME_ROOT%\.installed" goto install
goto test
:install
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install.ps1
if errorlevel 1 goto fail
echo 20P >"%UDF_RUNTIME_ROOT%\.installed"
:test
".venv\Scripts\python.exe" -I scripts\core20p.py
if errorlevel 1 goto fail
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start.ps1
if errorlevel 1 goto fail
exit /b 0
:fail
echo Trial failed. Check diagnostics above.
pause
exit /b 1
