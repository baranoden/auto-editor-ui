# Builds dist\Auto-Editor-UI.exe. Needs: python -m pip install pyinstaller
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot
Set-Location $root
python -m PyInstaller app.py --noconfirm --clean --onefile --windowed --name "Auto-Editor-UI" `
    --icon "$root\packaging\icon.ico" --add-data "$root\ui;ui" `
    --distpath "$root\dist" --workpath "$root\build" --specpath "$root\build" --log-level WARN
if ($LASTEXITCODE) { throw "PyInstaller failed" }
