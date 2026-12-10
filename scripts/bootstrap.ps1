#Requires -Version 5.1
# Installs the locked development environment into .venv. No admin rights, nothing global
# except uv's own cache and its managed Python.
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw 'uv fehlt. Installation: https://docs.astral.sh/uv/getting-started/installation/'
}
uv sync --locked --all-extras
if ($LASTEXITCODE) { throw 'uv sync fehlgeschlagen.' }
uv run python --version
