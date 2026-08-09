"""Small helpers for building and reading back test documents."""

from __future__ import annotations

from pathlib import Path


def make_pdf(path: Path, lines: list[str], fontsize: int = 12) -> Path:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    y = 72
    for line in lines:
        page.insert_text((72, y), line, fontsize=fontsize)
        y += fontsize * 1.6
    doc.save(str(path))
    doc.close()
    return path


def pdf_text(path: Path) -> str:
    import pymupdf

    doc = pymupdf.open(str(path))
    text = "\n".join(page.get_text("text") for page in doc)
    doc.close()
    return text


def make_docx(path: Path, paragraphs: list[str]) -> Path:
    import docx

    document = docx.Document()
    for p in paragraphs:
        document.add_paragraph(p)
    document.save(str(path))
    return path


def docx_text(path: Path) -> str:
    import docx

    document = docx.Document(str(path))
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                parts.extend(pp.text for pp in cell.paragraphs)
    return "\n".join(parts)
