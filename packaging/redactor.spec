# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build spec for the Redactor desktop app.

Build from the repository root:

    pip install -e .[build]
    pyinstaller packaging/redactor.spec

Output lands in ``dist/`` — a single ``Redactor`` executable (``Redactor.exe`` on
Windows, ``Redactor.app`` on macOS).  PyInstaller is not a cross-compiler: build
on the OS you want to target.
"""

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

block_cipher = None

hiddenimports = []
# Pillow's Tk bridge is imported lazily; make sure it's bundled.
hiddenimports.append("PIL._tkinter_finder")
# OCR is optional at runtime but include it if present so packaged builds can OCR.
try:
    import pytesseract  # noqa: F401

    hiddenimports += collect_submodules("pytesseract")
except Exception:
    pass

a = Analysis(
    ["launcher.py"],
    pathex=[str(Path(".").resolve().parent)],
    binaries=[],
    datas=[],
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["pytest"],
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="Redactor",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,  # windowed GUI app
    disable_windowed_traceback=False,
    icon=None,
)

# On macOS, wrap the executable in a proper .app bundle.
if sys.platform == "darwin":
    app = BUNDLE(
        exe,
        name="Redactor.app",
        icon=None,
        bundle_identifier="io.arperture.redactor",
    )
