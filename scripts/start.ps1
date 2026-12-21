$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
if (!(Test-Path '.venv\Scripts\python.exe')) { throw 'Run scripts/install.ps1 first' }
& .\.venv\Scripts\python.exe -m app.startup_preflight --strict
if ($LASTEXITCODE -ne 0) { throw 'Environment preflight failed. Resolve blockers before starting.' }
if (!$env:UDF_OWNER_TOKEN -or $env:UDF_OWNER_TOKEN.Length -lt 32) {
    $secure = Read-Host 'Enter owner password (at least 32 characters)' -AsSecureString
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { $env:UDF_OWNER_TOKEN = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr); $secure.Dispose() }
}
if ($env:UDF_OWNER_TOKEN.Length -lt 32) { throw 'Password too short' }
# Office-first: do not automatically enable schedulers or model/runner channels.
Write-Host 'Open http://127.0.0.1:8000 after startup. Username: owner. Press Ctrl+C to stop.'
& .\.venv\Scripts\python.exe -m app.serve
if ($LASTEXITCODE -ne 0) { throw 'UDF server exited with an error' }
