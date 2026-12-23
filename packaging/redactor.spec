# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build spec for the Redactor desktop app.

Build from the repository root:

    pip install -e .[build]
    pyinstaller packaging/redactor.spec

Output lands in ``dist/`` — a single ``Redactor`` executable (``Redactor.exe`` on
Windows, ``Redactor.app`` on macOS).  PyInstaller is not a cross-compiler: build
on the OS you want to target.
"""

import os
import sys

from PyInstaller.utils.hooks import collect_submodules

block_cipher = None

# PyInstaller injects SPECPATH (the directory containing this spec). Resolve the
# launcher and the importable project root from it so the build works regardless
# of the current working directory (locally or in CI).
SPEC_DIR = SPECPATH  # noqa: F821 - provided by PyInstaller at exec time
PROJECT_ROOT = os.path.dirname(SPEC_DIR)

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
    [os.path.join(SPEC_DIR, "launcher.py")],
    pathex=[PROJECT_ROOT],
    binaries=[],
    datas=[],
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["pytest"],
    cipher=block_cipher,
    noarchive=False,
)

# Ship Tesseract when packaging/vendor_tesseract.py has prepared it.  Added after
# Analysis so PyInstaller leaves its libraries alone: they would otherwise clash
# with the same-named ones used by Python and Pillow.
_tesseract = os.path.join(PROJECT_ROOT, "vendor", "tesseract")
if os.path.isdir(_tesseract):
    a.datas += Tree(_tesseract, prefix="tesseract")  # noqa: F821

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
