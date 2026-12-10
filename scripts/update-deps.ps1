#Requires -Version 5.1
# Deliberate lockfile update. Direct dependencies are pinned in pyproject.toml: edit those by hand.
# Runs all gates afterwards; on failure restore uv.lock from version control.
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
uv lock --upgrade
if ($LASTEXITCODE) { throw 'uv lock fehlgeschlagen.' }
& "$PSScriptRoot\test.ps1"
exit $LASTEXITCODE
