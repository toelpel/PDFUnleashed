#Requires -Version 5.1
# The version after the latest tag. Without any tag: the one in pyproject.toml.
param([ValidateSet('patch', 'minor', 'major')][string]$Kind = 'patch')
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$last = git tag --list 'v*' | Where-Object { $_ -match '^v\d+\.\d+\.\d+$' } |
    ForEach-Object { [version]$_.Substring(1) } | Sort-Object | Select-Object -Last 1
if (-not $last) { return (Select-String -Path pyproject.toml -Pattern '^version = "([\d.]+)').Matches[0].Groups[1].Value }
switch ($Kind) {
    'major' { "$($last.Major + 1).0.0" }
    'minor' { "$($last.Major).$($last.Minor + 1).0" }
    'patch' { "$($last.Major).$($last.Minor).$($last.Build + 1)" }
}
