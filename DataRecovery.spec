# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Data Recovery Toolkit.

Build:
    pyinstaller --noconfirm --clean DataRecovery.spec

Produces a portable folder: dist/DataRecovery/  (DataRecovery.exe on Windows)

Debian/Ubuntu note: system Python there is built without libpython3.X.so, so
PyInstaller needs an externally built shared libpython on LD_LIBRARY_PATH.
In that case also point DR_EXTRA_DYNLOAD at the directory containing the
matching extension modules (e.g. .../build/lib.linux-x86_64-3.11) so that
modules which are built-in to the system interpreter get shipped too.
"""
import importlib.machinery
import os
import sys

SYSTEM_LIBS = {
    # Never bundle these: target machines must use their own graphics /
    # input / dbus runtime libraries.
    "libGL.so.1", "libGL.so.1.7.0", "libGLX.so.0", "libOpenGL.so.0",
    "libEGL.so.1", "libxkbcommon.so.0", "libdbus-1.so.3",
    "opengl32.dll", "libGL.dylib",
}

a = Analysis(
    ["run.py"],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets", "PySide6.QtMultimedia",
        "PySide6.QtSvg", "PySide6.QtTest", "PySide6.QtDesigner",
        "PySide6.QtXml", "PySide6.QtBluetooth", "PySide6.QtNfc",
        "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtSql",
        "PySide6.QtCharts", "PySide6.QtDataVisualization",
        "tkinter", "matplotlib", "numpy",
    ],
    noarchive=False,
)

# Drop system GUI runtime libs collected from the build machine.
a.binaries = [b for b in a.binaries
              if os.path.basename(b[0]) not in SYSTEM_LIBS]

# Ship extension modules for names that are built-in to the *system*
# interpreter but not to the shared libpython that ends up in the bundle.
_extra_dir = os.environ.get("DR_EXTRA_DYNLOAD", "")
if _extra_dir and os.path.isdir(_extra_dir):
    _ver = f"python{sys.version_info.major}.{sys.version_info.minor}"
    for _mod in sys.builtin_module_names:
        if _mod in ("sys", "builtins", "__main__"):
            continue
        for _suffix in importlib.machinery.EXTENSION_SUFFIXES:
            _src = os.path.join(_extra_dir, _mod + _suffix)
            if os.path.isfile(_src):
                a.binaries.append((
                    f"{_ver}/lib-dynload/{os.path.basename(_src)}",
                    _src, "EXTENSION"))
                break

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="DataRecovery",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,          # GUI app: no terminal window
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="DataRecovery",
)
