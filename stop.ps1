# Stop the ASTRA3D backend listening on the configured port.

param(
    [int]$Port = 8765
)

$ErrorActionPreference = "Continue"
$matches = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if (-not $matches) {
    Write-Host "No process listening on port $Port."
    exit 0
}

$pids = $matches | Select-Object -ExpandProperty OwningProcess -Unique
foreach ($procId in $pids) {
    try {
        Stop-Process -Id $procId -Force -ErrorAction Stop
        Write-Host "Stopped PID $procId (port $Port)."
    } catch {
        Write-Warning "Could not stop PID ${procId}: $($_.Exception.Message)"
    }
}
