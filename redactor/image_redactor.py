"""Redaction of raster images (and, via the PDF backend, scanned pages).

Detection relies on OCR to locate text and its bounding boxes.  Matched regions
are then either filled with a solid box (default, irreversible) or pixelated and
blurred.  Solid boxes are recommended for anything sensitive because blur/pixel
mosaics can sometimes be partially reversed.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from .config import RedactionConfig
from .detectors import find_matches, merge_redaction_spans
from .ocr import OcrWord, image_to_lines, ocr_available, ocr_reason_unavailable
from .report import FileReport
from .tables import TableReader, add_matches, layout_matches


def _word_positions(line_text: str, words: list[OcrWord]) -> list[tuple[int, int]]:
    """Char ranges of each word inside ``line_text`` (space-joined)."""
    positions = []
    cursor = 0
    for w in words:
        start = cursor
        end = start + len(w.text)
        positions.append((start, end))
        cursor = end + 1  # account for the single joining space
    return positions


def ocr_table_matches(lines, reader: TableReader) -> dict:
    """Matches found by column heading, keyed by line index."""
    return layout_matches(
        [(text, [(s, e, w.box) for w, (s, e) in zip(words, _word_positions(text, words))])
         for text, words in lines],
        reader, gap=1.0,
    )


def _rects_for_span(
    words: list[OcrWord],
    positions: list[tuple[int, int]],
    s: int,
    e: int,
) -> list[tuple[float, float, float, float]]:
    """Pixel rectangles covering ``line_text[s:e]`` across the word boxes."""
    rects = []
    for w, (ws, we) in zip(words, positions):
        os_ = max(s, ws)
        oe = min(e, we)
        if os_ >= oe:
            continue
        wlen = we - ws
        if wlen <= 0:
            continue
        # Interpolate the covered horizontal slice of this word.
        x0 = w.left + (os_ - ws) / wlen * w.width
        x1 = w.left + (oe - ws) / wlen * w.width
        rects.append((x0, float(w.top), x1, float(w.top + w.height)))
    return rects


def _obscure(image, draw, rect, config: RedactionConfig) -> None:
    from PIL import Image, ImageFilter

    W, H = image.size
    pad = 2
    x0 = max(0, int(rect[0]) - pad)
    y0 = max(0, int(rect[1]) - pad)
    x1 = min(W, int(rect[2]) + pad)
    y1 = min(H, int(rect[3]) + pad)
    if x1 <= x0 or y1 <= y0:
        return

    if config.mode == "blur":
        w, h = x1 - x0, y1 - y0
        block = max(1, config.pixelate_blocks)
        region = image.crop((x0, y0, x1, y1))
        small = region.resize(
            (max(1, w // block), max(1, h // block)), Image.BILINEAR
        )
        mosaic = small.resize((w, h), Image.NEAREST)
        mosaic = mosaic.filter(ImageFilter.GaussianBlur(radius=block / 2))
        image.paste(mosaic, (x0, y0))
    else:
        draw.rectangle([x0, y0, x1, y1], fill=config.box_color)


def redact_pil_image(image, config: RedactionConfig, reader: TableReader | None = None):
    """Redact a PIL image in place-ish.

    Returns ``(redacted_image, counts, warnings)``.  The image is always returned
    in RGB mode.
    """
    from PIL import ImageDraw

    counts: Counter = Counter()
    warnings: list[str] = []

    if config.ocr_mode == "never":
        warnings.append("OCR disabled (ocr_mode=never); image left unredacted")
        return image.convert("RGB"), counts, warnings

    if not ocr_available():
        warnings.append(
            f"image not redacted — {ocr_reason_unavailable()}. "
            "Install Tesseract to redact images/scans."
        )
        return image.convert("RGB"), counts, warnings

    image = image.convert("RGB")
    draw = ImageDraw.Draw(image)
    opts = config.detector_options()
    custom = config.custom_detectors()

    lines = image_to_lines(image, lang=config.ocr_lang)
    extra = ocr_table_matches(lines, reader or TableReader(config.categories, opts, exact=False))
    if not lines:
        warnings.append("no readable text found; check this one by eye")
    for n, (line_text, words) in enumerate(lines):
        matches = add_matches(
            find_matches(line_text, config.categories, opts, custom), extra.get(n, [])
        )
        if not matches:
            continue
        positions = _word_positions(line_text, words)
        for s, e in merge_redaction_spans(matches):
            for rect in _rects_for_span(words, positions, s, e):
                _obscure(image, draw, rect, config)
        for m in matches:
            if m.redact_end > m.redact_start:
                counts[m.category] += 1

    return image, counts, warnings


def redact_image_file(source: Path, output: Path, config: RedactionConfig) -> FileReport:
    from PIL import Image, ImageOps

    report = FileReport(source=source, output=output, kind="image")
    # Never write a "_redacted" copy of something we could not read.
    if config.ocr_mode == "never" or not ocr_available():
        reason = "OCR is turned off" if config.ocr_mode == "never" else ocr_reason_unavailable()
        report.output = None
        report.error = f"image could not be checked ({reason}); no copy was saved"
        return report
    try:
        image = Image.open(source)
        image.load()
        # Phone photos are stored sideways plus a rotation tag; OCR needs upright.
        image = ImageOps.exif_transpose(image)
    except Exception as exc:  # noqa: BLE001 - Pillow raises many types
        report.error = f"could not open image: {exc}"
        return report

    redacted, counts, warnings = redact_pil_image(image, config)
    report.counts_by_category.update(counts)
    report.redaction_count += sum(counts.values())
    report.warnings.extend(warnings)

    output.parent.mkdir(parents=True, exist_ok=True)
    save_kwargs = {}
    if output.suffix.lower() in {".jpg", ".jpeg"}:
        save_kwargs["quality"] = 95
    try:
        redacted.save(output, **save_kwargs)
    except (KeyError, OSError):
        # Unknown/unsupported extension -> fall back to PNG next to the target.
        output = output.with_suffix(".png")
        report.output = output
        redacted.save(output)
    return report
