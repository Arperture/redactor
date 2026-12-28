"""Redaction of Excel workbooks (``.xlsx`` / ``.xlsm``).

The copy holds plain values: formulas become their last calculated result, and
the parts of a workbook that keep hidden duplicates of cell data (pivot caches,
charts, filters, macros, pictures) are left out.
"""

from __future__ import annotations

from pathlib import Path

from .config import RedactionConfig
from .report import FileReport
from .tables import TableReader, add_matches, grid_row
from .text_redactor import apply_matches, redact_text


def _as_text(cell) -> str:
    """What to scan: numbers without decimals count, amounts and dates do not."""
    value = cell.value
    if isinstance(value, str):
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value):
        return ""
    text = str(int(value))
    pattern = str(cell.number_format).replace("\\", "").replace("-", "")
    return text.zfill(len(pattern)) if pattern and set(pattern) == {"0"} else text


def redact_xlsx(source: Path, output: Path, config: RedactionConfig) -> FileReport:
    output = output.with_suffix(".xlsx")  # macros are not kept
    report = FileReport(source=source, output=output, kind="xlsx")
    try:
        import openpyxl
        from openpyxl.formatting.formatting import ConditionalFormattingList
        from openpyxl.packaging.custom import CustomPropertyList
        from openpyxl.packaging.core import DocumentProperties
    except ImportError:
        report.error = "openpyxl is not installed"
        return report

    try:
        book = openpyxl.load_workbook(source, data_only=True, keep_links=False)
        formulas = openpyxl.load_workbook(source, keep_links=False)
    except Exception as exc:  # noqa: BLE001
        report.error = f"could not open workbook (is it password-protected?): {exc}"
        return report

    def scrub(text: str) -> str:
        new, matches, _ = redact_text(text, config)
        for m in matches:
            report.add(m.category)
        return new

    missing, dropped = 0, False
    for ws in book.worksheets:
        source_sheet = formulas[ws.title]
        for row in source_sheet.iter_rows():
            missing += sum(c.data_type == "f" and ws[c.coordinate].value is None for c in row)
        changed = _redact_cells(ws, config, report)

        for row in ws.iter_rows():
            for cell in row:
                if cell.comment:
                    cell.comment.text = scrub(cell.comment.text)
                    cell.comment.author = ""
                if cell.hyperlink:
                    link = " ".join(filter(None, (cell.hyperlink.target, cell.hyperlink.tooltip,
                                                  cell.hyperlink.display, cell.hyperlink.location)))
                    if cell.coordinate in changed or redact_text(link, config)[1]:
                        cell.hyperlink = None

        dropped = dropped or bool(ws._charts or ws._images or ws._pivots)
        ws._charts, ws._images, ws._pivots = [], [], []
        ws.auto_filter.filterColumn = []
        ws.data_validations.dataValidation = []
        ws.conditional_formatting = ConditionalFormattingList()
        ws.defined_names.clear()
        ws.tables.clear()
        for part in (ws.oddHeader, ws.oddFooter, ws.evenHeader, ws.evenFooter,
                     ws.firstHeader, ws.firstFooter):
            for side in (part.left, part.center, part.right):
                if side.text:
                    side.text = scrub(side.text)
        title = scrub(ws.title)
        if title != ws.title:
            ws.title = title

    dropped = dropped or bool(book.chartsheets)
    for sheet in list(book.chartsheets):
        book.remove(sheet)
    if not book.worksheets:
        report.output, report.error = None, "workbook has no sheets with cells"
        return report
    book.defined_names.clear()
    if config.strip_metadata:
        book.properties = DocumentProperties()
        book.custom_doc_props = CustomPropertyList()

    if missing:
        report.warnings.append(
            f"{missing} formula(s) had no saved result and are blank in the copy; "
            "open and save the original in Excel first to include them")
    if dropped:
        report.warnings.append("charts, pictures and pivot tables were left out of the copy")
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        book.save(output)
    except Exception as exc:  # noqa: BLE001
        report.error = f"could not save workbook: {exc}"
    return report


def _redact_cells(ws, config: RedactionConfig, report: FileReport) -> set[str]:
    """Redact the cells of one sheet in place; return changed coordinates."""
    opts = config.detector_options()
    reader = TableReader(config.categories, opts)
    changed = set()
    grid = [grid_row((_as_text(c) for c in row), y) for y, row in enumerate(ws.iter_rows())]
    addressees = {(c.y, c.x0): m for c, m in reader.addressees(c for row in grid for c in row)}
    for y, row in enumerate(ws.iter_rows()):
        texts = [c.text for c in grid[y]]
        by_heading = {int(cell.x0): m for cell, m in reader.read([grid[y]])}
        by_heading.update({x: m for (at, x), m in addressees.items() if at == y})
        for i, (cell, text) in enumerate(zip(row, texts)):
            if not text:
                continue
            _, matches, _ = redact_text(text, config)
            matches = add_matches(matches, by_heading.get(i, []))
            new = apply_matches(text, matches)[0]
            if new != text:
                cell.value = new
                cell.number_format = "General"
                changed.add(cell.coordinate)
                for m in matches:
                    report.add(m.category)
    return changed
