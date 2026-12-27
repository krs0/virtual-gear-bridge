# Builds dist\VirtualGearBridge-Setup-x64.exe. Needs 64-bit Python and Inno Setup 6.7 or newer.
$ErrorActionPreference = "Stop"
Set-Location "$PSScriptRoot\.."

function Assert-Success($step) { if ($LASTEXITCODE) { throw "$step failed" } }

$iscc = "$env:LOCALAPPDATA\Programs", ${env:ProgramFiles(x86)}, $env:ProgramFiles |
    ForEach-Object { "$_\Inno Setup 6\ISCC.exe" } | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 not found: winget install JRSoftware.InnoSetup" }

# A clean environment, so nothing else on this computer ends up in the installer.
$python = "build\venv\Scripts\python.exe"
if (-not (Test-Path $python)) { python -m venv build\venv; Assert-Success "venv" }
& $python -m pip install --quiet --disable-pip-version-check --upgrade . "pyinstaller>=6.16"
Assert-Success "pip"
$version = & $python -c "from importlib.metadata import version; print(version('virtual-gear-bridge'))"

& $python -m PyInstaller packaging\start.py --name "Virtual Gear Bridge" --noconfirm --clean `
    --windowed --noupx --icon "$PWD\packaging\icon.ico" --collect-data virtual_gear_bridge `
    --collect-submodules winrt --log-level WARN --workpath build\pyinstaller --specpath build
Assert-Success "PyInstaller"

& $iscc /Qp "/DAppVersion=$version" packaging\installer.iss
Assert-Success "Inno Setup"
Get-Item dist\VirtualGearBridge-Setup-x64.exe
