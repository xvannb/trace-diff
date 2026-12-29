# Build standalone Windows desktop executable: release\TraceDiff.exe
# Requires Python 3.9+ on PATH. Uses isolated .venv-build (gitignored).
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$VenvDir = Join-Path $Root ".venv-build"
$VenvPy = Join-Path $VenvDir "Scripts\python.exe"
$ReleaseDir = Join-Path $Root "release"

if (-not (Test-Path $VenvPy)) {
    Write-Host "[trace-diff] Creating isolated build venv in .venv-build..."
    python -m venv $VenvDir
}

Write-Host "[trace-diff] Ensuring PyInstaller is installed..."
& $VenvPy -m pip install --upgrade --quiet pip pyinstaller

New-Item -ItemType Directory -Force -Path $ReleaseDir | Out-Null

$WebData = "$(Join-Path $Root 'trace_diff\web');trace_diff\web"
$SamplesData = "$(Join-Path $Root 'trace_diff\samples');trace_diff\samples"

Write-Host "[trace-diff] Packaging release\TraceDiff.exe (--onefile --noconsole)..."
& $VenvPy -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --noconsole `
    --name TraceDiff `
    --distpath $ReleaseDir `
    --workpath (Join-Path $Root "build") `
    --specpath (Join-Path $Root "build") `
    --paths $Root `
    --add-data $WebData `
    --add-data $SamplesData `
    (Join-Path $Root "trace_diff\desktop_entry.py")

$ExePath = Join-Path $ReleaseDir "TraceDiff.exe"
if (-not (Test-Path $ExePath)) {
    throw "Build failed: release\TraceDiff.exe was not produced."
}

$SizeMB = [Math]::Round((Get-Item $ExePath).Length / 1MB, 2)
Write-Host "[trace-diff] Built $ExePath ($SizeMB MB)"
