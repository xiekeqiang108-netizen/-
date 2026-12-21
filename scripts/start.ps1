$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
if (!(Test-Path '.venv\Scripts\python.exe')) { throw 'Run scripts/install.ps1 first' }
& .\.venv\Scripts\python.exe -m app.startup_preflight --strict
if ($LASTEXITCODE -ne 0) { throw 'Environment preflight failed. Resolve blockers before starting.' }
$weakMode = ($env:UDF_ALLOW_WEAK_OWNER_PASSWORD -eq '1')
$minLength = if ($weakMode) { 1 } else { 32 }
if (!$env:UDF_OWNER_TOKEN -or $env:UDF_OWNER_TOKEN.Length -lt $minLength) {
    $prompt = if ($weakMode) { 'Enter owner password (local test mode, no length limit)' } else { 'Enter owner password (at least 32 characters)' }
    $secure = Read-Host $prompt -AsSecureString
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { $env:UDF_OWNER_TOKEN = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr); $secure.Dispose() }
}
if ($env:UDF_OWNER_TOKEN.Length -lt $minLength) { throw 'Password too short' }
if ($weakMode) { Write-Host 'WARNING: local test mode allows short owner passwords (127.0.0.1 only).' -ForegroundColor Yellow }
# Office-first: do not automatically enable schedulers or model/runner channels.
Write-Host 'Open http://127.0.0.1:8000 after startup. Username: owner. Press Ctrl+C to stop.'
& .\.venv\Scripts\python.exe -m app.serve
if ($LASTEXITCODE -ne 0) { throw 'UDF server exited with an error' }
