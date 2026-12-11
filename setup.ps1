# ASTRA3D one-time setup (Windows PowerShell).
# Creates the backend venv outside OneDrive, installs the core backend, then
# optionally installs the AI stack (PyTorch CUDA wheel + model deps).
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File .\setup.ps1
#   powershell -ExecutionPolicy Bypass -File .\setup.ps1 -SkipAI
#   powershell -ExecutionPolicy Bypass -File .\setup.ps1 -CudaIndex cu128

param(
    [switch]$SkipAI,
    [string]$CudaIndex = "cu126",
    [string]$HomeDir = "$env:LOCALAPPDATA\ASTRA3D",
    [string]$Python = "$env:APPDATA\uv\python\cpython-3.11.17-windows-x86_64-none\python.exe"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path

if (-not (Test-Path $Python)) {
    $sys = (Get-Command python -ErrorAction SilentlyContinue)
    if ($sys) { $Python = $sys.Source } else { throw "Python 3.11 not found. Pass -Python <path-to-python.exe>." }
}

$venv = Join-Path $HomeDir "venv"
$venvPy = Join-Path $venv "Scripts\python.exe"

Write-Host "== ASTRA3D setup =="
Write-Host "project: $root"
Write-Host "home:    $HomeDir"
Write-Host "python:  $Python"

New-Item -ItemType Directory -Force -Path $HomeDir | Out-Null
if (-not (Test-Path $venvPy)) {
    & $Python -m venv $venv
}

& $venvPy -m pip install --upgrade pip
& $venvPy -m pip install -r (Join-Path $root "requirements.txt")

if (-not $SkipAI) {
    Write-Host "== Installing AI stack (PyTorch $CudaIndex wheel) =="
    & $venvPy -m pip install torch torchvision --index-url "https://download.pytorch.org/whl/$CudaIndex"
    & $venvPy -m pip install -r (Join-Path $root "requirements-ai.txt")
    # xatlas ships wheels for some Python versions only; don't fail the whole setup on it.
    try { & $venvPy -m pip install xatlas } catch { Write-Warning "xatlas not installed (optional): $($_.Exception.Message)" }
}

# freeze what we actually got
& $venvPy -m pip freeze | Out-File -Encoding utf8 (Join-Path $root "requirements.lock.txt")

# point ASTRA3D at this home on this machine
$userCfg = Join-Path $HomeDir "config.json"
if (-not (Test-Path $userCfg)) {
    @{ offline = $false; host = "127.0.0.1"; port = 8765 } | ConvertTo-Json | Out-File -Encoding utf8 $userCfg
}

Write-Host ""
Write-Host "Setup done."
Write-Host "Backend python: $venvPy"
Write-Host "Next: .\start.ps1  (or set the backend interpreter in Blender add-on prefs to the venv python)"
