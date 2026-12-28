"""Thin, optional wrapper around Tesseract OCR.

OCR is only needed for images and scanned (image-only) PDF pages.  The rest of
the tool works without it, so everything here degrades gracefully when neither
``pytesseract`` nor the Tesseract binary is installed.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

# Where installers put Tesseract.  Apps started from Finder or the Start menu do
# not inherit the shell's PATH, so PATH alone is not enough.
_INSTALL_LOCATIONS = (
    "/opt/homebrew/bin/tesseract",
    "/usr/local/bin/tesseract",
    "/opt/local/bin/tesseract",
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
)


@dataclass
class OcrWord:
    text: str
    left: int
    top: int
    width: int
    height: int

    @property
    def box(self) -> tuple[int, int, int, int]:
        return (self.left, self.top, self.left + self.width, self.top + self.height)


def _bundled_root() -> Path | None:
    """Folder of the Tesseract copy shipped inside a packaged app, if any."""
    base = getattr(sys, "_MEIPASS", None)
    root = Path(base) / "tesseract" if base else None
    return root if root and (root / "bin" / "tesseract").is_file() else None


def _runs(cmd: str, env: dict[str, str] | None = None) -> bool:
    try:
        return subprocess.run(
            [cmd, "--version"], env=env, capture_output=True, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


@lru_cache(maxsize=1)
def find_tesseract() -> str | None:
    """Path of a Tesseract that actually runs: bundled, on PATH, or installed."""
    root = _bundled_root()
    if root:
        exe = root / "bin" / "tesseract"
        try:
            exe.chmod(0o755)  # PyInstaller unpacks data files without +x
        except OSError:
            pass
        if _runs(str(exe)):
            os.environ["TESSDATA_PREFIX"] = str(root / "tessdata")
            return str(exe)
    for cmd in (shutil.which("tesseract"), *_INSTALL_LOCATIONS):
        if cmd and os.path.isfile(cmd) and _runs(cmd):
            return cmd
    return None


@lru_cache(maxsize=1)
def ocr_available() -> bool:
    """True if both the python binding and the Tesseract binary are present."""
    try:
        import pytesseract  # noqa: F401
    except Exception:
        return False
    return find_tesseract() is not None


def ocr_reason_unavailable() -> str:
    try:
        import pytesseract  # noqa: F401
    except Exception:
        return "the 'pytesseract' package is not installed"
    if find_tesseract() is None:
        return "the Tesseract OCR engine was not found"
    return ""


def image_to_lines(image, lang: str = "eng") -> list[tuple[str, list[OcrWord]]]:
    """OCR a PIL image and group recognised words into text lines.

    Returns a list of ``(line_text, [OcrWord, ...])`` where ``line_text`` is the
    words joined by single spaces (so character offsets line up with the word
    boxes).  Callers run the PI detectors over ``line_text`` and map the matched
    offsets back onto the word boxes.
    """
    key = (lang, image.size, image.mode, hashlib.sha256(image.tobytes()).digest())
    if key not in _recent:
        if len(_recent) >= 500:
            _recent.clear()
        _recent[key] = _read_lines(image, lang)
    return _recent[key]


# Files are read twice (see pipeline.redact_file); only recognise text once.
_recent: dict[tuple, list[tuple[str, list[OcrWord]]]] = {}


def _read_lines(image, lang: str) -> list[tuple[str, list[OcrWord]]]:
    import pytesseract
    from pytesseract import Output

    pytesseract.pytesseract.tesseract_cmd = find_tesseract() or "tesseract"
    data = pytesseract.image_to_data(image, lang=lang, output_type=Output.DICT)
    lines: dict[tuple, list[OcrWord]] = {}
    order: list[tuple] = []
    n = len(data["text"])
    for i in range(n):
        text = data["text"][i]
        if not text or not text.strip():
            continue
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            conf = -1
        if conf < 0:
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        word = OcrWord(
            text=text,
            left=int(data["left"][i]),
            top=int(data["top"][i]),
            width=int(data["width"][i]),
            height=int(data["height"][i]),
        )
        if key not in lines:
            lines[key] = []
            order.append(key)
        lines[key].append(word)

    result: list[tuple[str, list[OcrWord]]] = []
    for key in order:
        words = lines[key]
        line_text = " ".join(w.text for w in words)
        result.append((line_text, words))
    return result
