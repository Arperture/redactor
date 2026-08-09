#!/usr/bin/env python3
"""Build a standalone desktop executable with PyInstaller.

Usage:
    python build.py

This is a thin convenience wrapper around ``pyinstaller packaging/redactor.spec``.
PyInstaller cannot cross-compile, so run this on the OS you want to ship for
(Windows -> Redactor.exe, macOS -> Redactor.app, Linux -> Redactor binary).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SPEC = ROOT / "packaging" / "redactor.spec"


def main() -> int:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("PyInstaller is not installed. Run:  pip install -e .[build]")
        return 1

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        str(SPEC),
    ]
    print("Running:", " ".join(cmd))
    result = subprocess.run(cmd, cwd=str(ROOT))
    if result.returncode == 0:
        print("\nDone. Find your app in the 'dist' folder.")
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
