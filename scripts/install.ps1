$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
if (!(Test-Path '.venv\Scripts\python.exe')) {
    if (!(Get-Command py -ErrorAction SilentlyContinue)) { throw 'Install Python 3.12 x64 with Python Launcher first.' }
    py -3.12 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'venv creation failed; check Python 3.12 installation.' }
}
& .\.venv\Scripts\python.exe -c "import sys; sys.exit(0 if sys.maxsize > 2**32 and sys.version_info[:2] == (3,12) else 1)"
if ($LASTEXITCODE -ne 0) { throw 'Existing .venv is not Python 3.12 x64. Rename it manually after stopping UDF; never delete data.' }
# Explicit install holds the runtime lock, runs pip install and pip check.
& .\.venv\Scripts\python.exe -m app.startup_preflight --install --strict
if ($LASTEXITCODE -ne 0) { throw 'Installation or preflight failed; inspect the report above.' }
