# Build Windows single-file double-click ContextForge-Windows.exe
$ErrorActionPreference = "Stop"

python -m pip install --upgrade pip pyinstaller
python -m pip install -e .

pyinstaller --noconfirm --clean apps/desktop/contextforge.spec

Copy-Item "dist\ContextForge.exe" "dist\ContextForge-Windows.exe" -Force
Write-Host "Built dist\ContextForge-Windows.exe"
