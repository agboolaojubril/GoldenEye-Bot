param(
    [switch] $ValidateOnly
)

$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$venvPython = Join-Path $root ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $venvPython)) {
    throw "Virtual environment not found: $venvPython"
}

& $venvPython (Join-Path $root "desktop\launcher.py") --validate-only
if ($LASTEXITCODE -ne 0) { throw "Desktop startup validation failed." }
if ($ValidateOnly) { return }

$frontendIndex = Join-Path $root "frontend\dist\index.html"
if (-not (Test-Path -LiteralPath $frontendIndex)) {
    throw "Bundled UI missing. Run 'npm run build' in frontend first."
}

$pyinstaller = Join-Path $root ".venv\Scripts\pyinstaller.exe"
if (-not (Test-Path -LiteralPath $pyinstaller)) {
    throw "PyInstaller is not installed in .venv. Install it manually with '.venv\Scripts\python.exe -m pip install pyinstaller==6.*' before building."
}

Push-Location $root
try {
    & $pyinstaller --clean --noconfirm --distpath desktop\dist --workpath desktop\build desktop\golden_eye.spec
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed." }
    Write-Output "Built portable desktop bundle: $(Join-Path $root 'desktop\dist\GoldenEye\GoldenEye.exe')"
} finally {
    Pop-Location
}
