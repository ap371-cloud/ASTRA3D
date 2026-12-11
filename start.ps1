# Start the ASTRA3D backend on 127.0.0.1:8765.
# The backend serves the Blender add-on; keep this window open while using it.

param(
    [string]$HomeDir = "$env:LOCALAPPDATA\ASTRA3D",
    [string]$BindHost = "127.0.0.1",
    [int]$Port = 8765,
    [switch]$Offline
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$venvPy = Join-Path $HomeDir "venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) { throw "venv not found at $venvPy. Run setup.ps1 first." }

$env:PYTHONPATH = (Join-Path $root "backend")
$env:ASTRA3D_HOME = $HomeDir
$env:ASTRA3D_HOST = $BindHost
$env:ASTRA3D_PORT = "$Port"
if ($Offline) { $env:ASTRA3D_OFFLINE = "1" }

Write-Host "ASTRA3D backend -> http://${BindHost}:${Port}  (home $HomeDir)"
& $venvPy -m astra3d
