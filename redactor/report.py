"""Result/reporting types shared across the redaction backends."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class FileReport:
    """Outcome of redacting a single input file."""

    source: Path
    output: Path | None = None
    kind: str = "unknown"          # pdf / image / docx / text / archive / skipped
    redaction_count: int = 0
    counts_by_category: Counter = field(default_factory=Counter)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None

    def add(self, category: str, n: int = 1) -> None:
        self.counts_by_category[category] += n
        self.redaction_count += n

    def summary_line(self) -> str:
        if self.error:
            return f"ERROR  {self.source.name}: {self.error}"
        cats = ", ".join(f"{c}×{n}" for c, n in sorted(self.counts_by_category.items()))
        detail = f" ({cats})" if cats else ""
        warn = f"  [!] {'; '.join(self.warnings)}" if self.warnings else ""
        return f"OK     {self.source.name}: {self.redaction_count} redaction(s){detail}{warn}"


@dataclass
class RedactionReport:
    """Aggregate outcome across a batch of files."""

    files: list[FileReport] = field(default_factory=list)

    def add(self, report: FileReport) -> None:
        self.files.append(report)

    @property
    def total_redactions(self) -> int:
        return sum(f.redaction_count for f in self.files)

    @property
    def totals_by_category(self) -> Counter:
        total: Counter = Counter()
        for f in self.files:
            total.update(f.counts_by_category)
        return total

    @property
    def had_errors(self) -> bool:
        return any(not f.ok for f in self.files)

    def text_summary(self) -> str:
        lines = [f.summary_line() for f in self.files]
        lines.append("")
        lines.append(
            f"{len(self.files)} file(s), {self.total_redactions} redaction(s) total"
        )
        cats = self.totals_by_category
        if cats:
            lines.append(
                "By type: " + ", ".join(f"{c}={n}" for c, n in sorted(cats.items()))
            )
        return "\n".join(lines)
