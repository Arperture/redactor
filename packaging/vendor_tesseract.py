#!/usr/bin/env python3
"""Prepare vendor/tesseract for the macOS app (run on macOS before build.py).

Uses the conda-forge build rather than Homebrew's: Homebrew binaries only target
the macOS version they were built on, conda-forge's run on much older ones.
"""

from __future__ import annotations

import platform
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEST = ROOT / "vendor" / "tesseract"
ARCH = {"arm64": "osx-arm64", "x86_64": "osx-64"}[platform.machine()]
URL = ("https://github.com/mamba-org/micromamba-releases/releases/latest/download/"
       f"micromamba-{ARCH}")


def rpath_libs(binary: Path) -> list[str]:
    out = subprocess.run(["otool", "-L", str(binary)], check=True,
                         capture_output=True, text=True).stdout
    names = [line.split()[0] for line in out.splitlines()[1:]]
    return [n.split("/", 1)[1] for n in names if n.startswith("@rpath/")]


def main() -> None:
    shutil.rmtree(DEST, ignore_errors=True)
    for sub in ("bin", "lib", "tessdata", "licenses"):
        (DEST / sub).mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        tool, env, root = Path(tmp, "micromamba"), Path(tmp, "env"), Path(tmp, "root")
        urllib.request.urlretrieve(URL, tool)
        tool.chmod(0o755)
        subprocess.run([str(tool), "create", "-y", "-q", "-r", str(root), "-p", str(env),
                        "-c", "conda-forge", "--override-channels", "tesseract=5.3.4"],
                       check=True)

        shutil.copy2(env / "bin/tesseract", DEST / "bin")
        todo, seen = rpath_libs(env / "bin/tesseract"), set()
        while todo:
            name = todo.pop()
            if name in seen:
                continue
            seen.add(name)
            shutil.copy2(env / "lib" / name, DEST / "lib" / name)
            todo += rpath_libs(env / "lib" / name)
        shutil.copy2(env / "share/tessdata/eng.traineddata", DEST / "tessdata")
        shutil.copytree(env / "share/tessdata/configs", DEST / "tessdata/configs")
        for lic in (root / "pkgs").glob("*/info/licenses"):
            shutil.copytree(lic, DEST / "licenses" / lic.parent.parent.name)
    subprocess.run([str(DEST / "bin/tesseract"), "--version"], check=True)
    print(f"Prepared {DEST} with {len(seen)} libraries")


if __name__ == "__main__":
    main()
