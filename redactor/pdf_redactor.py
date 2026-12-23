"""PDF redaction with genuine text removal.

For pages that carry a text layer we locate each sensitive character's bounding
box and use PyMuPDF redaction annotations, which *remove* the underlying text
(and blank overlapping image pixels) rather than merely painting over it.  The
redacted output therefore has no extractable SSN/card/account text left behind.

Scanned (image-only) pages are handled via OCR when available: the page is
rasterised, redacted as an image, and rebuilt from the redacted raster so no
original pixels survive.  When such a page cannot be read the whole file is
reported as an error and no output is written.  Images on pages that also have
text are OCRed too, and matches inside them are blanked in place.
"""

from __future__ import annotations

import io
import re
from pathlib import Path

from .config import RedactionConfig
from .detectors import find_matches, merge_redaction_spans
from .ocr import ocr_available, ocr_reason_unavailable
from .report import FileReport
from .tables import TableReader, add_matches, layout_matches

# Below this many non-whitespace characters a page is treated as scanned.
_MIN_TEXT_CHARS = 8
_OCR_DPI = 200


def _import_pymupdf():
    try:
        import pymupdf  # modern name

        return pymupdf
    except ImportError:  # pragma: no cover - older installs
        import fitz

        return fitz


def _color_float(rgb: tuple[int, int, int]) -> tuple[float, float, float]:
    return tuple(c / 255.0 for c in rgb)


def _iter_lines(page):
    """Yield ``(line_text, char_boxes)`` for each text line on the page."""
    data = page.get_text("rawdict")
    for block in data.get("blocks", []):
        if block.get("type") != 0:  # skip image blocks here
            continue
        for line in block.get("lines", []):
            chars: list[str] = []
            boxes: list[tuple[float, float, float, float]] = []
            for span in line.get("spans", []):
                for ch in span.get("chars", []):
                    chars.append(ch["c"])
                    boxes.append(tuple(ch["bbox"]))
            if chars:
                yield "".join(chars), boxes


def _table_matches(pymupdf, page, lines, reader: TableReader) -> dict:
    """Matches found by column heading, keyed by line index."""
    upright = page.rotation_matrix  # landscape pages are often stored sideways
    placed = []
    for text, boxes in lines:
        words = []
        for m in re.finditer(r"\S+", text):
            box = pymupdf.Rect(_union_box(boxes[m.start():m.end()])) * upright
            words.append((m.start(), m.end(), tuple(box)))
        placed.append((text, words))
    return layout_matches(placed, reader, gap=0.45)


def _union_box(boxes):
    xs0 = [b[0] for b in boxes]
    ys0 = [b[1] for b in boxes]
    xs1 = [b[2] for b in boxes]
    ys1 = [b[3] for b in boxes]
    return (min(xs0), min(ys0), max(xs1), max(ys1))


def _redact_text_page(
    pymupdf, page, config: RedactionConfig, report: FileReport, reader: TableReader
) -> int:
    """Add and apply redaction annotations for the text layer. Returns match count."""
    opts = config.detector_options()
    custom = config.custom_detectors()
    fill = _color_float(config.box_color)
    found = 0
    added = False
    covered = []

    lines = list(_iter_lines(page))
    extra = _table_matches(pymupdf, page, lines, reader)
    for n, (line_text, boxes) in enumerate(lines):
        matches = add_matches(
            find_matches(line_text, config.categories, opts, custom), extra.get(n, [])
        )
        if not matches:
            continue
        for s, e in merge_redaction_spans(matches):
            segment = [b for b in boxes[s:e]]
            if not segment:
                continue
            rect = pymupdf.Rect(_union_box(segment))
            # A hair of padding to fully cover glyph ink.
            rect += (-0.5, -0.5, 0.5, 0.5)
            page.add_redact_annot(rect, fill=fill)
            covered.append(rect)
            added = True
        for m in matches:
            if m.redact_end > m.redact_start:
                report.add(m.category)
                found += 1

    for rect, categories in _image_matches(pymupdf, page, config, report):
        page.add_redact_annot(rect, fill=fill)
        added = True
        # Searchable scans carry the same text twice; count it once.
        if not any((rect & c).get_area() > 0.5 * rect.get_area() for c in covered):
            for category in categories:
                report.add(category)
                found += 1

    if added:
        images_mode = getattr(pymupdf, "PDF_REDACT_IMAGE_PIXELS", 2)
        page.apply_redactions(images=images_mode)
    return found


def _image_matches(pymupdf, page, config: RedactionConfig, report: FileReport):
    """OCR a page's images; return ``(rect, categories)`` for each match in them."""
    from PIL import Image

    from .image_redactor import _rects_for_span, _word_positions, ocr_table_matches
    from .ocr import image_to_lines

    areas = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
    areas = [a for a in areas if a.width >= 36 and a.height >= 8]  # skip icons/rules
    if not areas:
        return []
    if config.ocr_mode == "never" or not ocr_available():
        reason = "OCR is turned off" if config.ocr_mode == "never" else ocr_reason_unavailable()
        report.warnings.append(
            f"page {page.number + 1}: contains image(s) that were NOT checked ({reason})"
        )
        return []

    zoom = _OCR_DPI / 72.0
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    image = Image.open(io.BytesIO(pix.tobytes("png")))
    opts, custom = config.detector_options(), config.custom_detectors()
    found = []
    lines = image_to_lines(image, lang=config.ocr_lang)
    extra = ocr_table_matches(lines, TableReader(config.categories, opts, exact=False))
    for n, (line_text, words) in enumerate(lines):
        matches = add_matches(
            find_matches(line_text, config.categories, opts, custom), extra.get(n, [])
        )
        positions = _word_positions(line_text, words)
        for s, e in merge_redaction_spans(matches):
            categories = [m.category for m in matches if m.redact_start < e and m.redact_end > s]
            for box in _rects_for_span(words, positions, s, e):
                rect = pymupdf.Rect(box) / zoom * page.derotation_matrix
                if any(rect.intersects(a) for a in areas):
                    found.append((rect, categories))
                    categories = []  # count a match once even if it spans words
    return found


def _page_is_scanned(page) -> bool:
    return len(page.get_text("text").strip()) < _MIN_TEXT_CHARS


def _redacted_image_stream(
    pymupdf, page, config: RedactionConfig, report: FileReport, reader: TableReader
) -> bytes:
    """Rasterise *page*, redact it as an image, return PNG bytes."""
    from PIL import Image

    from .image_redactor import redact_pil_image

    zoom = _OCR_DPI / 72.0
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    image = Image.open(io.BytesIO(pix.tobytes("png")))
    redacted, counts, warnings = redact_pil_image(image, config, reader)
    report.counts_by_category.update(counts)
    report.redaction_count += sum(counts.values())
    for w in warnings:
        report.warnings.append(f"page {page.number + 1}: {w}")
    buf = io.BytesIO()
    redacted.save(buf, format="PNG")
    return buf.getvalue()


def redact_pdf(source: Path, output: Path, config: RedactionConfig) -> FileReport:
    pymupdf = _import_pymupdf()
    report = FileReport(source=source, output=output, kind="pdf")

    try:
        doc = pymupdf.open(source)
    except Exception as exc:  # noqa: BLE001
        report.error = f"could not open PDF: {exc}"
        return report

    if doc.needs_pass:
        report.error = "PDF is password-protected; unlock it first"
        doc.close()
        return report

    if config.ocr_mode == "never" or not ocr_available():
        unreadable = [
            str(p.number + 1) for p in doc
            if _page_is_scanned(p) and (p.get_image_info() or p.get_drawings())
        ]
        if unreadable:
            reason = "OCR is turned off" if config.ocr_mode == "never" else ocr_reason_unavailable()
            report.output = None
            report.error = (
                f"scanned page(s) {', '.join(unreadable)} could not be checked "
                f"({reason}); no copy was saved"
            )
            doc.close()
            return report

    out = pymupdf.open()
    # Shared by all pages: long tables often show their headings only once.
    # Scans measure in pixels, so they keep their own.
    text_reader, scan_reader = (
        TableReader(config.categories, config.detector_options(), exact=False) for _ in range(2)
    )
    try:
        for index in range(doc.page_count):
            page = doc[index]
            scanned = _page_is_scanned(page)
            force_ocr = config.ocr_mode == "always"
            use_ocr = force_ocr or (config.ocr_mode == "auto" and scanned)

            if use_ocr and ocr_available():
                stream = _redacted_image_stream(pymupdf, page, config, report, scan_reader)
                new_page = out.new_page(width=page.rect.width, height=page.rect.height)
                new_page.insert_image(new_page.rect, stream=stream)
            else:
                _redact_text_page(pymupdf, page, config, report, text_reader)
                out.insert_pdf(doc, from_page=index, to_page=index)

        if config.strip_metadata:
            out.set_metadata({})
            try:
                out.del_xml_metadata()
            except Exception:  # pragma: no cover
                pass

        output.parent.mkdir(parents=True, exist_ok=True)
        out.save(output, garbage=4, deflate=True, clean=True)
    except Exception as exc:  # noqa: BLE001
        report.error = f"redaction failed: {exc}"
    finally:
        out.close()
        doc.close()
    return report
