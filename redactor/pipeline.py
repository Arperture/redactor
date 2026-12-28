"""Format dispatch and batch orchestration.

The pipeline decides which backend handles a given file, computes output paths,
and walks directories / multiple inputs.  Everything runs locally and in-process
— no data leaves the machine.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Callable, Iterable, Sequence

from .config import RedactionConfig
from .docx_redactor import redact_docx
from .image_redactor import redact_image_file
from .names import NameIndex
from .pdf_redactor import redact_pdf
from .report import FileReport, RedactionReport
from .text_redactor import redact_text_file
from .xlsx_redactor import redact_xlsx

ProgressCallback = Callable[[int, int, str], None]

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif", ".webp"}
TEXT_EXTS = {".txt", ".text", ".md", ".csv", ".tsv", ".log", ".json",
             ".iif", ".ofx", ".qbo", ".qfx"}
PDF_EXTS = {".pdf"}
DOCX_EXTS = {".docx"}
XLSX_EXTS = {".xlsx", ".xlsm"}
ARCHIVE_EXTS = {".zip"}

SUPPORTED_EXTS = IMAGE_EXTS | TEXT_EXTS | PDF_EXTS | DOCX_EXTS | XLSX_EXTS | ARCHIVE_EXTS


def is_supported(path: Path) -> bool:
    return path.suffix.lower() in SUPPORTED_EXTS


def unsupported_message(path: Path) -> str:
    ext = path.suffix.lower()
    newer = {".xls": ".xlsx", ".doc": ".docx"}.get(ext)
    hint = f"; open it and save it as {newer} first" if newer else ""
    return f"unsupported file type '{ext}'; skipped{hint}"


def output_name(source: Path, config: RedactionConfig) -> str:
    return f"{source.stem}{config.suffix}{source.suffix}"


def redact_file(source: Path, output: Path, config: RedactionConfig) -> FileReport:
    """Redact a single file.

    A name found anywhere (say, above the address) is hidden everywhere, so when
    the first pass finds names a second one looks for repeats.
    """
    if "name" not in config.categories or source.suffix.lower() in ARCHIVE_EXTS:
        return _redact_once(source, output, config)
    config = replace(config, known_names=NameIndex())
    report = _redact_once(source, output, config)
    if report.ok and config.known_names.size:
        report = _redact_once(source, output, config)
        if not report.ok:  # don't leave the incomplete first pass behind
            output.unlink(missing_ok=True)
    return report


def _redact_once(source: Path, output: Path, config: RedactionConfig) -> FileReport:
    """Dispatch to the appropriate backend by extension."""
    ext = source.suffix.lower()
    if ext in PDF_EXTS:
        return redact_pdf(source, output, config)
    if ext in DOCX_EXTS:
        return redact_docx(source, output, config)
    if ext in XLSX_EXTS:
        return redact_xlsx(source, output, config)
    if ext in IMAGE_EXTS:
        return redact_image_file(source, output, config)
    if ext in TEXT_EXTS:
        return redact_text_file(source, output, config)
    if ext in ARCHIVE_EXTS:
        from .archive import redact_archive  # lazy to avoid import cycle

        return redact_archive(source, output, config)
    report = FileReport(source=source, output=None, kind="skipped")
    report.warnings.append(unsupported_message(source))
    return report


def _resolve_output(source: Path, out_dir: Path | None, base_dir: Path | None,
                    config: RedactionConfig) -> Path:
    name = output_name(source, config)
    if out_dir is None:
        return source.with_name(name)
    if base_dir is not None:
        rel = source.relative_to(base_dir)
        return (out_dir / rel).with_name(name)
    return out_dir / name


def _expand_inputs(inputs: Iterable[Path]) -> list[tuple[Path, Path | None]]:
    """Expand files/dirs into ``(file, base_dir)`` work items."""
    work: list[tuple[Path, Path | None]] = []
    for item in inputs:
        item = Path(item)
        if item.is_dir():
            for sub in sorted(item.rglob("*")):
                if sub.is_file():
                    work.append((sub, item))
        elif item.is_file():
            work.append((item, None))
    return work


def redact_inputs(
    inputs: Sequence[Path],
    out_dir: Path | None,
    config: RedactionConfig,
    progress: ProgressCallback | None = None,
    skip_unsupported: bool = True,
) -> RedactionReport:
    """Redact any mix of files, directories and archives into *out_dir*."""
    report = RedactionReport()
    work = _expand_inputs(inputs)
    total = len(work)
    for i, (source, base_dir) in enumerate(work, start=1):
        if progress:
            progress(i, total, source.name)
        if not is_supported(source):
            if skip_unsupported:
                fr = FileReport(source=source, output=None, kind="skipped")
                fr.warnings.append(unsupported_message(source))
                report.add(fr)
            continue
        output = _resolve_output(source, out_dir, base_dir, config)
        report.add(redact_file(source, output, config))
    return report
