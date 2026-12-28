"""Redaction of plain-text content and ``.txt`` files.

Because the sensitive characters are physically replaced with a block glyph,
this is genuine redaction: the original digits are gone from the output, not
merely hidden.
"""

from __future__ import annotations

import re
from pathlib import Path

from .config import RedactionConfig
from .detectors import Match, find_matches, merge_redaction_spans
from .report import FileReport
from .tables import TableReader, add_matches, shift, text_rows, value_matches

BLOCK = "█"  # █

# Bank downloads tag each field: <ACCTID>000123456789
_OFX_FIELD_RE = re.compile(r"<(ACCTID|BANKID)>([^<\r\n]+)", re.IGNORECASE)
_OFX_CATEGORY = {"ACCTID": "bank_account", "BANKID": "routing_number"}
OFX_EXTS = {".ofx", ".qbo", ".qfx"}


def _ofx_matches(text: str, config: RedactionConfig) -> list[Match]:
    out = []
    for m in _OFX_FIELD_RE.finditer(text):
        category = _OFX_CATEGORY[m.group(1).upper()]
        if category in config.categories:
            out += [shift(v, m.start(2)) for v in
                    value_matches(category, m.group(2), config.detector_options(), exact=True)]
    return out


def redact_text(
    text: str, config: RedactionConfig, suffix: str = ""
) -> tuple[str, list, list[tuple[int, int]]]:
    """Return ``(redacted_text, matches, merged_spans)`` for *text*.

    *suffix* is the file extension, which says how columns are laid out.
    """
    matches = find_matches(
        text,
        categories=config.categories,
        opts=config.detector_options(),
        extra_detectors=config.custom_detectors(),
    )
    if suffix in OFX_EXTS:
        extra = _ofx_matches(text, config)
    else:
        rows, exact = text_rows(text, suffix)
        reader = TableReader(config.categories, config.detector_options(), exact)
        for y, row in enumerate(rows):
            for cell in row:
                cell.y = y
        found = reader.read(rows) + reader.addressees(c for row in rows for c in row)
        extra = [shift(m, cell.start) for cell, ms in found for m in ms]
    matches = add_matches(matches, extra)
    redacted, spans = apply_matches(text, matches)
    return redacted, matches, spans


def apply_matches(text: str, matches: list[Match]) -> tuple[str, list[tuple[int, int]]]:
    """Replace the matched characters; return the new text and the spans hidden."""
    spans = merge_redaction_spans(matches)
    out: list[str] = []
    cursor = 0
    for start, end in spans:
        out.append(text[cursor:start])
        out.append(BLOCK * (end - start))
        cursor = end
    out.append(text[cursor:])
    return "".join(out), spans


def redact_text_file(source: Path, output: Path, config: RedactionConfig) -> FileReport:
    report = FileReport(source=source, output=output, kind="text")
    try:
        raw = source.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        report.error = f"could not read file: {exc}"
        return report

    redacted, matches, _spans = redact_text(raw, config, source.suffix.lower())
    for m in matches:
        report.add(m.category)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(redacted, encoding="utf-8")
    return report
