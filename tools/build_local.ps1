# Build NOVA on this PC, the same way the GitHub release build does, without
# publishing anything.
#
#   powershell -ExecutionPolicy Bypass -File tools\build_local.ps1
#   powershell -ExecutionPolicy Bypass -File tools\build_local.ps1 -SkipTests
#
# Result: out\stage\NOVA.exe (run it straight from there), and
# out\release\NOVA-Setup-<version>.exe when Inno Setup 6 is installed.
param([switch]$SkipTests)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "No .venv found. See Building From Source in README.md." }

function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }
function Run {
    & $args[0] $args[1..($args.Count - 1)]
    if ($LASTEXITCODE -ne 0) { throw "Failed: $($args -join ' ')" }
}

$version = & $py -c "import dudecmd; print(dudecmd.__version__)"
Write-Host "NOVA $version"

if (-not $SkipTests) {
    Step "Tests"
    $env:QT_QPA_PLATFORM = "offscreen"
    Run $py -m pytest -q
    Remove-Item Env:QT_QPA_PLATFORM
}

Step "Speech models"
Run $py tools\fetch_models.py tiny.en base.en ocr

Step "Build"
Run $py -m PyInstaller --noconfirm dudecmd.spec
Run $py -m PyInstaller --noconfirm updater.spec
Run $py -m PyInstaller --noconfirm bridge.spec
Run $py tools\release.py stage

Step "Smoke test"
$p = Start-Process out\stage\NOVA.exe -ArgumentList "--smoke-test" -PassThru -Wait
if ($p.ExitCode -ne 0) { throw "Smoke test failed ($($p.ExitCode))" }
$report = "out\selftest.txt"  # relative: a path with spaces would be split in two
$p = Start-Process out\stage\NOVA.exe -ArgumentList "--self-test", $report -PassThru -Wait
Get-Content $report
if ($p.ExitCode -ne 0) { throw "Self-test failed ($($p.ExitCode))" }
Remove-Item $report

Step "Installer"
$iscc = @(
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if ($iscc) {
    Run $iscc /Q "/DAppVersion=$version" packaging\installer.iss
    Write-Host "Installer: out\release\NOVA-Setup-$version.exe" -ForegroundColor Green
} else {
    Write-Host "Inno Setup 6 isn't installed, so no installer was made." -ForegroundColor Yellow
    Write-Host "Run the app from out\stage\NOVA.exe, or install Inno Setup 6 to get one."
}
Write-Host "`nDone: out\stage\NOVA.exe" -ForegroundColor Green
