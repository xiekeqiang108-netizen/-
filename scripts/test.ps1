$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
if (!(Test-Path '.venv\Scripts\python.exe')) { throw 'Run scripts/install.ps1 first' }
& .\.venv\Scripts\python.exe scripts/test_supervisor.py
if ($LASTEXITCODE -ne 0) { throw 'Tests failed' }
