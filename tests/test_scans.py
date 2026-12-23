"""Scans and images: nothing unread may be saved as a redacted copy."""

from __future__ import annotations

import io
import zipfile

import pymupdf
import pytest

from redactor import image_redactor, ocr, pdf_redactor
from redactor.config import RedactionConfig
from redactor.pipeline import redact_file

needs_ocr = pytest.mark.skipif(not ocr.ocr_available(), reason="Tesseract not available")


def _png(text="SSN: 123-45-6789") -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=120)
    page.insert_text((20, 60), text, fontsize=20)
    return page.get_pixmap(dpi=200).tobytes("png")


def _pdf(path, text="", rotation=0):
    doc = pymupdf.open()
    page = doc.new_page()
    if text:
        page.insert_text((72, 72), text)
    # On a rotated page, place the image so that it displays upright.
    rect = pymupdf.Rect(100, 100, 220, 500) if rotation else pymupdf.Rect(72, 100, 472, 220)
    page.insert_image(rect, stream=_png(), rotate=rotation)
    page.set_rotation(rotation)
    doc.save(path)
    return path


def _read(path) -> str:
    """OCR a PDF as a person would see it."""
    import pytesseract
    from PIL import Image

    pix = pymupdf.open(path)[0].get_pixmap(dpi=200)
    return pytesseract.image_to_string(Image.open(io.BytesIO(pix.tobytes("png"))))


@pytest.fixture
def no_ocr(monkeypatch):
    for mod in (image_redactor, pdf_redactor):
        monkeypatch.setattr(mod, "ocr_available", lambda: False)


def test_unreadable_scans_are_errors_without_output(tmp_path, no_ocr):
    img = tmp_path / "id.png"
    img.write_bytes(_png())
    for src in (img, _pdf(tmp_path / "scan.pdf")):
        out = tmp_path / f"out_{src.name}"
        report = redact_file(src, out, RedactionConfig())
        assert not report.ok and "no copy was saved" in report.error
        assert not out.exists()


def test_unreadable_scan_in_zip_is_left_out_and_reported(tmp_path, no_ocr):
    src = tmp_path / "in.zip"
    with zipfile.ZipFile(src, "w") as z:
        z.writestr("id.png", _png())
    out = tmp_path / "out.zip"
    report = redact_file(src, out, RedactionConfig())
    assert zipfile.ZipFile(out).namelist() == ["REDACTION_REPORT.txt"]
    assert any("id.png: NOT included" in w for w in report.warnings)


def test_blank_page_does_not_block_text_pdf(tmp_path, no_ocr):
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Nothing sensitive in here")
    doc.new_page()
    doc.save(tmp_path / "a.pdf")
    assert redact_file(tmp_path / "a.pdf", tmp_path / "b.pdf", RedactionConfig()).ok


def test_unchecked_image_beside_text_warns(tmp_path, no_ocr):
    src = _pdf(tmp_path / "m.pdf", "Please see the attached card")
    report = redact_file(src, tmp_path / "o.pdf", RedactionConfig())
    assert any("NOT checked" in w for w in report.warnings)


@needs_ocr
@pytest.mark.parametrize("rotation", [0, 90])
def test_image_beside_text_is_redacted(tmp_path, rotation):
    src = _pdf(tmp_path / "m.pdf", "Please see the attached card", rotation)
    out = tmp_path / "o.pdf"
    report = redact_file(src, out, RedactionConfig())
    assert report.counts_by_category["ssn"] == 1
    assert "attached card" in pymupdf.open(out)[0].get_text()  # text layer kept
    assert "123-45" in _read(src) and "123-45" not in _read(out)
    # The pixels themselves are blanked, not just covered by a box.
    doc = pymupdf.open(out)
    import pytesseract
    from PIL import Image

    raw = doc.extract_image(doc[0].get_images()[0][0])["image"]
    assert "123-45" not in pytesseract.image_to_string(Image.open(io.BytesIO(raw)))


@needs_ocr
def test_sideways_phone_photo_is_redacted(tmp_path):
    from PIL import Image

    img = Image.open(io.BytesIO(_png())).convert("RGB").rotate(90, expand=True)
    exif = Image.Exif()
    exif[0x0112] = 6  # "rotate 90 clockwise to display"
    img.save(tmp_path / "p.jpg", exif=exif)
    report = redact_file(tmp_path / "p.jpg", tmp_path / "o.jpg", RedactionConfig())
    assert report.counts_by_category["ssn"] == 1


@needs_ocr
def test_tesseract_found_without_path(monkeypatch):
    real = ocr.find_tesseract()
    ocr.find_tesseract.cache_clear()
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(ocr, "_INSTALL_LOCATIONS", (real,))
    try:
        assert ocr.find_tesseract() == real
    finally:
        ocr.find_tesseract.cache_clear()
