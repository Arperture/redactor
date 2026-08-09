"""Thin, optional wrapper around Tesseract OCR.

OCR is only needed for images and scanned (image-only) PDF pages.  The rest of
the tool works without it, so everything here degrades gracefully when neither
``pytesseract`` nor the Tesseract binary is installed.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from functools import lru_cache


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


@lru_cache(maxsize=1)
def ocr_available() -> bool:
    """True if both the python binding and the Tesseract binary are present."""
    try:
        import pytesseract  # noqa: F401
    except Exception:
        return False
    return shutil.which("tesseract") is not None


def ocr_reason_unavailable() -> str:
    try:
        import pytesseract  # noqa: F401
    except Exception:
        return "the 'pytesseract' package is not installed"
    if shutil.which("tesseract") is None:
        return "the Tesseract OCR engine is not installed or not on PATH"
    return ""


def image_to_lines(image, lang: str = "eng") -> list[tuple[str, list[OcrWord]]]:
    """OCR a PIL image and group recognised words into text lines.

    Returns a list of ``(line_text, [OcrWord, ...])`` where ``line_text`` is the
    words joined by single spaces (so character offsets line up with the word
    boxes).  Callers run the PI detectors over ``line_text`` and map the matched
    offsets back onto the word boxes.
    """
    import pytesseract
    from pytesseract import Output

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
