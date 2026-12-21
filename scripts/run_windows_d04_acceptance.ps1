$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Python = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path $Python)) {
    throw '未找到项目虚拟环境。请先安装 Python 3.12 x64 和 Python Launcher，再运行 scripts\install.ps1；不要启动 UDF 服务。'
}
$Stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$Evidence = Join-Path $Root ("docs\evidence_windows_d04_" + $Stamp)
New-Item -ItemType Directory -Path $Evidence | Out-Null

Write-Host "证据目录：$Evidence"
# Native stderr must be logged, not abort the summary in Windows PowerShell 5.1.
$ErrorActionPreference = 'Continue'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
Remove-Item Env:PYTEST_ADDOPTS -ErrorAction SilentlyContinue
Remove-Item Env:PYTEST_PLUGINS -ErrorAction SilentlyContinue
& $Python --version 2>&1 | Tee-Object -FilePath (Join-Path $Evidence 'python-version.log')
$PythonExit = $LASTEXITCODE
& $Python -m pip check 2>&1 | Tee-Object -FilePath (Join-Path $Evidence 'pip-check.log')
$PipExit = $LASTEXITCODE

$FocusedXml = Join-Path $Evidence 'test-test-supervisor.xml'
$FocusedLog = Join-Path $Evidence 'test-test-supervisor.log'
& $Python -m pytest -q --junitxml=$FocusedXml tests\test_test_supervisor.py tests\test_windows_job_contract.py 2>&1 | Tee-Object -FilePath $FocusedLog
$FocusedExit = $LASTEXITCODE

$ProbeDir = Join-Path $Evidence 'probe'
& $Python scripts\windows_d04_probe.py --output $ProbeDir 2>&1 | Tee-Object -FilePath (Join-Path $Evidence 'probe-console.log')
$ProbeExit = $LASTEXITCODE

$Summary = [ordered]@{
    timestamp = (Get-Date).ToString('o')
    python_exit = $PythonExit
    pip_check_exit = $PipExit
    focused_test_exit = $FocusedExit
    windows_probe_exit = $ProbeExit
    focused_xml = 'test-test-supervisor.xml'
    probe_report = 'probe/report.json'
    production_ready = $false
    d04_closed = $false
}
$Summary | ConvertTo-Json -Depth 5 | Set-Content -Encoding UTF8 (Join-Path $Evidence 'summary.json')
Write-Host "验收材料已保存：$Evidence"
Write-Host '请保留所有日志。若返回2，表示验收未通过或证据不足，请保留完整证据并停止重复运行。'

if ($PythonExit -ne 0 -or $PipExit -ne 0 -or $FocusedExit -ne 0 -or $ProbeExit -ne 0) {
    exit 2
}
exit 0
