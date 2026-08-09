"""Redaction of ``.docx`` (Office Open XML) documents.

Sensitive characters are replaced in-place with a block glyph while keeping each
run's formatting intact, so the original text is removed from the file (true
redaction) rather than hidden behind a shape.  Body text, tables, and
headers/footers are all covered.
"""

from __future__ import annotations

from pathlib import Path

from .config import RedactionConfig
from .detectors import find_matches, merge_redaction_spans
from .report import FileReport
from .text_redactor import BLOCK


def _iter_paragraphs(container):
    for p in getattr(container, "paragraphs", []):
        yield p
    for table in getattr(container, "tables", []):
        for row in table.rows:
            for cell in row.cells:
                yield from _iter_paragraphs(cell)


def _all_paragraphs(document):
    yield from _iter_paragraphs(document)
    for section in document.sections:
        for part in (
            "header",
            "footer",
            "first_page_header",
            "first_page_footer",
            "even_page_header",
            "even_page_footer",
        ):
            try:
                hf = getattr(section, part)
            except Exception:  # pragma: no cover
                continue
            if hf is not None:
                yield from _iter_paragraphs(hf)


def _redact_paragraph(paragraph, config: RedactionConfig, opts, custom, report: FileReport) -> None:
    runs = paragraph.runs
    if not runs:
        return
    char_map: list[tuple[int, int]] = []
    pieces: list[str] = []
    for ri, run in enumerate(runs):
        for ci, ch in enumerate(run.text):
            pieces.append(ch)
            char_map.append((ri, ci))
    text = "".join(pieces)
    if not text:
        return

    matches = find_matches(text, config.categories, opts, custom)
    if not matches:
        return

    run_chars = [list(run.text) for run in runs]
    for s, e in merge_redaction_spans(matches):
        for k in range(s, e):
            ri, ci = char_map[k]
            run_chars[ri][ci] = BLOCK
    for ri, run in enumerate(runs):
        new_text = "".join(run_chars[ri])
        if new_text != run.text:
            run.text = new_text

    for m in matches:
        if m.redact_end > m.redact_start:
            report.add(m.category)


def _strip_metadata(document) -> None:
    props = document.core_properties
    for attr in ("author", "last_modified_by", "title", "subject", "comments", "keywords", "category"):
        try:
            setattr(props, attr, "")
        except Exception:  # pragma: no cover
            pass


def redact_docx(source: Path, output: Path, config: RedactionConfig) -> FileReport:
    report = FileReport(source=source, output=output, kind="docx")
    try:
        import docx
    except ImportError:
        report.error = "python-docx is not installed"
        return report

    try:
        document = docx.Document(str(source))
    except Exception as exc:  # noqa: BLE001
        report.error = f"could not open document: {exc}"
        return report

    opts = config.detector_options()
    custom = config.custom_detectors()
    for paragraph in _all_paragraphs(document):
        _redact_paragraph(paragraph, config, opts, custom, report)

    if config.strip_metadata:
        _strip_metadata(document)

    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        document.save(str(output))
    except Exception as exc:  # noqa: BLE001
        report.error = f"could not save document: {exc}"
    return report
