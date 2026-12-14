param(
    [ValidateSet("all", "smoke", "e2e", "property", "visual", "scale", "legacy")]
    [string]$Suite = "all"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ProjectRoot

$PythonExe = Join-Path $ProjectRoot "venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    $PythonExe = "python"
}

$env:QT_QPA_PLATFORM = "offscreen"

Write-Host "========================================" -ForegroundColor Cyan
Write-Host " Nemov QA Suite Runner (Suite: $Suite)" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan

switch ($Suite) {
    "all"      { & $PythonExe -m pytest tests/qa -v --tb=short }
    "legacy"   { & $PythonExe -m pytest tests/test_qa_toolchain_ready.py -v --tb=short }
    default    { & $PythonExe -m pytest tests/qa -m $Suite -v --tb=short }
}

$code = $LASTEXITCODE
if ($code -eq 0) {
    Write-Host "[PASS] QA Suite '$Suite' succeeded." -ForegroundColor Green
} else {
    Write-Host "[FAIL] QA Suite '$Suite' failed with exit code $code." -ForegroundColor Red
}
exit $code
