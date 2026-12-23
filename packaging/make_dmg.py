#!/usr/bin/env python3
"""Wrap dist/Redactor.app in a drag-to-install DMG (macOS, after build.py).

    pip install dmgbuild
    python packaging/make_dmg.py release/Redactor-macOS-arm64.dmg
"""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import dmgbuild

HERE = Path(__file__).resolve().parent
APP = HERE.parent / "dist" / "Redactor.app"


def main(target: str) -> None:
    # The app may be installed read-only, so this cannot wait until it runs.
    for exe in APP.rglob("tesseract/bin/tesseract"):
        os.chmod(exe, exe.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    Path(target).parent.mkdir(parents=True, exist_ok=True)
    dmgbuild.build_dmg(target, "Redactor", settings={
        "files": [str(APP)],
        "symlinks": {"Applications": "/Applications"},
        "icon": str(HERE / "assets" / "icon.icns"),
        "background": str(HERE / "assets" / "dmg-background.png"),
        "window_rect": ((200, 200), (640, 420)),
        "icon_locations": {"Redactor.app": (170, 190), "Applications": (470, 190)},
        "default_view": "icon-view",
        "icon_size": 128,
        "text_size": 13,
        "format": "UDZO",
    })
    print(f"Wrote {target}")


if __name__ == "__main__":
    main(sys.argv[1])
