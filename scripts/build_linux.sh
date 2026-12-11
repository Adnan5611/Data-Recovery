#!/usr/bin/env bash
# Builds a portable Linux app: dist/DataRecovery/DataRecovery
set -e
cd "$(dirname "$0")/.."

# Debian/Ubuntu system Python ships without the shared libpython that
# PyInstaller needs.  If that is the case, install it first:
if ! python3 -c "import sysconfig, os; p=os.path.join(sysconfig.get_config_var('LIBDIR') or '', sysconfig.get_config_var('LDLIBRARY') or ''); sys.exit(0 if os.path.isfile(p) else 1)" 2>/dev/null; then
    echo "NOTE: this Python has no shared libpython (common on Debian/Ubuntu)."
    echo "      Install it first, e.g.:  sudo apt install libpython3.11"
    echo "      (or build one and export LD_LIBRARY_PATH + DR_EXTRA_DYNLOAD,"
    echo "       see DataRecovery.spec)"
fi

echo "=== Installing build dependencies ==="
python3 -m pip install --quiet -r requirements.txt pyinstaller
echo "=== Building with PyInstaller ==="
python3 -m PyInstaller --noconfirm --clean DataRecovery.spec
echo
echo "DONE. Portable app folder: dist/DataRecovery/"
echo "Run it with:  ./dist/DataRecovery/DataRecovery"
