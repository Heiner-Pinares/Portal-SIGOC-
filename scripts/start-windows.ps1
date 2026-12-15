param(
    [string]$Bind = "0.0.0.0:8009",
    [ValidateRange(1, 128)][int]$Threads = 8
)
$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot
. (Join-Path $PSScriptRoot "windows-common.ps1")

Assert-SigocProject -ProjectRoot $ProjectRoot
Import-SigocSecrets -ProjectRoot $ProjectRoot

$python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
    throw "No existe .venv. Ejecute la instalacion primero."
}
& $python -m waitress --listen=$Bind --threads=$Threads wsgi:app
exit $LASTEXITCODE

