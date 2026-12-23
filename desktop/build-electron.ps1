param(
    [switch] $SkipBackend
)

$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$venvPython = Join-Path $root ".venv\Scripts\python.exe"
$frontend = Join-Path $root "frontend"
$electron = Join-Path $PSScriptRoot "electron"

Push-Location $frontend
try {
    npm run build
    if ($LASTEXITCODE -ne 0) { throw "Frontend build failed." }
} finally {
    Pop-Location
}

if (-not $SkipBackend) {
    & (Join-Path $PSScriptRoot "build.ps1")
    if ($LASTEXITCODE -ne 0) { throw "Backend bundle build failed." }
}

$backendBundle = Join-Path $PSScriptRoot "dist\GoldenEye"
if (-not (Test-Path -LiteralPath (Join-Path $backendBundle "GoldenEye.exe"))) {
    throw "PyInstaller backend missing. Run without -SkipBackend."
}

Push-Location $electron
try {
    npm run build:win
    if ($LASTEXITCODE -ne 0) { throw "Electron Windows build failed." }
} finally {
    Pop-Location
}

Write-Output "Built GoldenEye Electron installer: $(Join-Path $electron 'dist')"
