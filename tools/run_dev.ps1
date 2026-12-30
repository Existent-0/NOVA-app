# Run NOVA from this folder's source, with head tracking included. No build needed.
#
#   powershell -ExecutionPolicy Bypass -File tools\run_dev.ps1
#   powershell -ExecutionPolicy Bypass -File tools\run_dev.ps1 -Update   (reinstall libraries)
#
# The first run makes .venv and installs everything, including the camera library head
# tracking needs (about 110 MB), and downloads the speech and head tracking models. Later
# runs go straight to starting NOVA. Close the installed NOVA first: only one can run.
param([switch]$Update)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py = Join-Path $root ".venv\Scripts\python.exe"

function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }
function Run {
    & $args[0] $args[1..($args.Count - 1)]
    if ($LASTEXITCODE -ne 0) { throw "Failed: $($args -join ' ')" }
}

if (-not (Test-Path $py)) {
    Step "Making .venv (Python 3.12)"
    Run py -3.12 -m venv .venv
    $Update = $true
}

# Looks without importing: a failed import prints an error, which Windows PowerShell 5.1
# treats as fatal here, even when it's sent to $null.
& $py -c "import sys, importlib.util as u; sys.exit(not all(u.find_spec(m) for m in ('mediapipe', 'dudecmd')))"
if ($Update -or $LASTEXITCODE -ne 0) {
    Step "Installing NOVA's libraries, with head tracking"
    Run $py -m pip install -e ".[dev,headtrack]"
}

if (-not (Test-Path (Join-Path $root "models"))) {
    Step "Speech models"
    Run $py tools\fetch_models.py
}

Step "Head tracking models (20 MB, once)"
Run $py -m dudecmd.headtrack fetch

Step "Starting NOVA"
Write-Host "Open Settings > Head Tracking and click Set Up. Messages from NOVA show below."
& $py -m dudecmd.app
