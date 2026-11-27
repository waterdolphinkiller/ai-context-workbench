#!/usr/bin/env bash
set -euo pipefail

# Build macOS ContextForge.app and package into a drag-to-Applications ContextForge-macOS.dmg
python3 -m pip install --upgrade pip pyinstaller
python3 -m pip install -e .

pyinstaller --noconfirm --clean apps/desktop/contextforge.spec

mkdir -p dist/dmg_stage
cp -R dist/ContextForge.app dist/dmg_stage/
ln -sf /Applications dist/dmg_stage/Applications

hdiutil create \
  -volname "ContextForge" \
  -srcfolder dist/dmg_stage \
  -ov -format UDZO \
  dist/ContextForge-macOS.dmg

echo "Built dist/ContextForge-macOS.dmg"
