"""Image redaction tests (skipped automatically when OCR is unavailable)."""

from __future__ import annotations

from pathlib import Path

import pytest

from redactor.config import RedactionConfig
from redactor.ocr import ocr_available

pytestmark = pytest.mark.skipif(not ocr_available(), reason="Tesseract OCR not available")


def _render(path: Path, lines: list[str]):
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (760, 60 + 55 * len(lines)), "white")
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 26)
    except Exception:
        font = ImageFont.load_default()
    y = 20
    for line in lines:
        draw.text((20, y), line, fill="black", font=font)
        y += 55
    img.save(path)
    return path


def test_image_box_redaction(tmp_path: Path):
    import pytesseract
    from PIL import Image

    from redactor.image_redactor import redact_image_file

    src = _render(tmp_path / "scan.png", ["SSN: 123-45-6789", "Account number: 000123456789"])
    out = tmp_path / "scan_redacted.png"
    report = redact_image_file(src, out, RedactionConfig(mode="box"))
    assert report.ok
    assert report.redaction_count >= 2

    text = pytesseract.image_to_string(Image.open(out)).replace(" ", "")
    assert "123-45" not in text     # prefix removed
    assert "00012345" not in text   # account body removed


def test_image_blur_runs(tmp_path: Path):
    from redactor.image_redactor import redact_image_file

    src = _render(tmp_path / "b.png", ["Card 4111 1111 1111 1111"])
    out = tmp_path / "b_redacted.png"
    report = redact_image_file(src, out, RedactionConfig(mode="blur"))
    assert report.ok
    assert out.exists()
