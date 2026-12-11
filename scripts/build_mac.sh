#!/usr/bin/env bash
# Builds a macOS app bundle: dist/DataRecovery.app
set -e
cd "$(dirname "$0")/.."
echo "=== Installing build dependencies ==="
python3 -m pip install --quiet -r requirements.txt pyinstaller
echo "=== Building with PyInstaller ==="
python3 -m PyInstaller --noconfirm --clean DataRecovery.spec
echo
echo "DONE. App bundle: dist/DataRecovery.app"
echo "Run it with:  open dist/DataRecovery.app   (or double-click in Finder)"
echo "Tip: zip it for distribution:  cd dist && zip -r DataRecovery-mac.zip DataRecovery.app"
