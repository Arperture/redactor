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
from .tables import Cell, TableReader, add_matches, grid_row, shift, value_matches
from .text_redactor import BLOCK


def _iter_paragraphs(container, reader, category=None):
    """Yield ``(paragraph, category_from_table_heading, tab_reader, addressee_matches)``."""
    tabs = reader()  # columns lined up with tabs instead of a real table
    paragraphs = list(getattr(container, "paragraphs", []))
    lines = []  # an address may be one paragraph with line breaks, or several
    for n, p in enumerate(paragraphs):
        start = 0
        for line in "".join(r.text for r in _runs(p)).split("\n"):
            lines.append(Cell(line, 0, 1, n, start, y=len(lines)))
            start += len(line) + 1
    names: dict = {}
    for cell, found in tabs.addressees(lines):
        names.setdefault(cell.line, []).extend(shift(m, cell.start) for m in found)
    for n, p in enumerate(paragraphs):
        yield p, category, tabs, names.get(n, [])
    for table in getattr(container, "tables", []):
        headings = reader()
        for row in table.rows:
            cells = row.cells
            found = {int(c.x0): m[0].category
                     for c, m in headings.read([grid_row(cell.text for cell in cells)])}
            for i, cell in enumerate(cells):
                yield from _iter_paragraphs(cell, reader, found.get(i))


def _all_paragraphs(document, reader):
    yield from _iter_paragraphs(document, reader)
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
                yield from _iter_paragraphs(hf, reader)


def _runs(paragraph) -> list:
    """All runs of a paragraph, including those inside links and form fields."""
    from docx.text.run import Run

    p = paragraph._p
    return [Run(r, paragraph) for r in p.xpath(".//w:r") if r.xpath("ancestor::w:p[1]")[0] is p]


def _text_boxes(document) -> list:
    """Paragraphs inside text boxes, which python-docx does not list."""
    from docx.text.paragraph import Paragraph

    return [Paragraph(p, part) for part in document.part.package.iter_parts()
            if hasattr(part, "element") for p in part.element.xpath("//w:txbxContent//w:p")]


def _redact_links(document, config: RedactionConfig, opts, custom, report: FileReport) -> None:
    for part in document.part.package.iter_parts():
        for rel in part.rels.values():
            if rel.is_external and rel.reltype.endswith("/hyperlink"):
                matches = find_matches(rel.target_ref, config.categories, opts, custom)
                if matches:
                    rel._target = "about:blank"
                    report.add(matches[0].category)


def _warn_unchecked(document, report: FileReport) -> None:
    parts = list(document.part.package.iter_parts())
    names = " ".join(str(p.partname) for p in parts)
    body = document.element
    found = [label for label, present in (
        ("picture(s)", "/word/media/" in names),
        ("tracked changes", bool(body.xpath("//w:del|//w:moveFrom"))),
        ("comments", "/word/comments" in names),
        ("footnotes", bool(body.xpath("//w:footnoteReference|//w:endnoteReference"))),
        ("embedded file(s)", "/word/embeddings/" in names or "/word/charts/" in names),
    ) if present]
    if found:
        report.warnings.append("contains " + ", ".join(found) + " that were NOT checked")


def _redact_paragraph(
    paragraph, category, tabs, names, config: RedactionConfig, opts, custom, report: FileReport
) -> None:
    runs = _runs(paragraph)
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

    extra = names + (value_matches(category, text, opts, exact=True) if category else [])
    if "\t" in text:
        cells, pos = grid_row(text.split("\t")), 0
        for cell in cells:
            cell.start, pos = pos, pos + len(cell.text) + 1
        extra += [shift(m, c.start) for c, found in tabs.read([cells]) for m in found]
    matches = add_matches(find_matches(text, config.categories, opts, custom), extra)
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
    for paragraph, category, tabs, names in _all_paragraphs(
        document, lambda: TableReader(config.categories, opts)
    ):
        _redact_paragraph(paragraph, category, tabs, names, config, opts, custom, report)
    no_tabs = TableReader((), opts)
    for paragraph in _text_boxes(document):
        _redact_paragraph(paragraph, None, no_tabs, [], config, opts, custom, report)
    _redact_links(document, config, opts, custom, report)
    _warn_unchecked(document, report)

    if config.strip_metadata:
        _strip_metadata(document)

    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        document.save(str(output))
    except Exception as exc:  # noqa: BLE001
        report.error = f"could not save document: {exc}"
    return report
