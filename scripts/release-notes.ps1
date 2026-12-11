#Requires -Version 5.1
# Text of a release: its section in CHANGELOG.md, otherwise the one not released yet, and how to install.
param([Parameter(Mandatory)][string]$Version)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$log = Get-Content -Raw -Encoding UTF8 CHANGELOG.md
$found = $null
foreach ($title in [regex]::Escape($Version), 'Unveröffentlicht') {
    $found = [regex]::Match($log, "(?ms)^## $title\b[^\n]*\n(.*?)(?=^## |\z)").Groups[1].Value.Trim()
    if ($found) { break }
}
if (-not $found) { $found = 'Kleine Verbesserungen und Korrekturen.' }
$found
''
Get-Content -Raw -Encoding UTF8 .github\release-install.md
