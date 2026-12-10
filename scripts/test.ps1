#Requires -Version 5.1
# Quality gates: lint, format, tests, native edit gate. Exit code 0 only if all pass.
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$failed = @()
function Invoke-Gate([string]$Name, [string[]]$Command) {
    Write-Host "== $Name"
    & uv run --locked --all-extras @Command
    if ($LASTEXITCODE) { $script:failed += $Name }
}
Invoke-Gate 'Ruff' @('ruff', 'check', '.')
Invoke-Gate 'Format' @('ruff', 'format', '--check', '.')
Invoke-Gate 'Tests' @('pytest', '-q')
Invoke-Gate 'Native Edit Gate' @('python', 'spikes/edit_gate.py')
if ($failed) { Write-Host "FAIL: $($failed -join ', ')"; exit 1 }
Write-Host 'PASS'
