"""Redaction of plain-text content and ``.txt`` files.

Because the sensitive characters are physically replaced with a block glyph,
this is genuine redaction: the original digits are gone from the output, not
merely hidden.
"""

from __future__ import annotations

from pathlib import Path

from .config import RedactionConfig
from .detectors import find_matches, merge_redaction_spans
from .report import FileReport

BLOCK = "█"  # █


def redact_text(text: str, config: RedactionConfig) -> tuple[str, list, list[tuple[int, int]]]:
    """Return ``(redacted_text, matches, merged_spans)`` for *text*."""
    matches = find_matches(
        text,
        categories=config.categories,
        opts=config.detector_options(),
        extra_detectors=config.custom_detectors(),
    )
    spans = merge_redaction_spans(matches)
    if not spans:
        return text, matches, spans

    out: list[str] = []
    cursor = 0
    for start, end in spans:
        out.append(text[cursor:start])
        out.append(BLOCK * (end - start))
        cursor = end
    out.append(text[cursor:])
    return "".join(out), matches, spans


def redact_text_file(source: Path, output: Path, config: RedactionConfig) -> FileReport:
    report = FileReport(source=source, output=output, kind="text")
    try:
        raw = source.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        report.error = f"could not read file: {exc}"
        return report

    redacted, matches, _spans = redact_text(raw, config)
    for m in matches:
        report.add(m.category)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(redacted, encoding="utf-8")
    return report
