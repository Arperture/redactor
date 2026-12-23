"""Redaction of ``.zip`` archives.

Each supported entry is extracted, redacted, and written into a new archive.
Unsupported entries are omitted (never passed through un-redacted) and listed in
a ``REDACTION_REPORT.txt`` placed inside the output archive.

Guards against two classic archive hazards:
  * *zip-slip* — entries whose paths escape the extraction directory.
  * *zip-bombs* — archives whose declared uncompressed size or entry count is
    implausibly large.
"""

from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path

from .config import RedactionConfig
from .pipeline import is_supported, output_name, redact_file
from .report import FileReport

# Safety limits for untrusted archives.
_MAX_TOTAL_UNCOMPRESSED = 4 * 1024 * 1024 * 1024  # 4 GiB
_MAX_ENTRIES = 20_000


def _is_within(base: Path, target: Path) -> bool:
    try:
        target.resolve().relative_to(base.resolve())
        return True
    except ValueError:
        return False


def redact_archive(source: Path, output: Path, config: RedactionConfig) -> FileReport:
    report = FileReport(source=source, output=output, kind="archive")

    try:
        zf = zipfile.ZipFile(source)
    except zipfile.BadZipFile:
        report.error = "not a valid zip archive"
        return report

    with zf:
        infos = zf.infolist()
        if len(infos) > _MAX_ENTRIES:
            report.error = f"archive has too many entries (> {_MAX_ENTRIES})"
            return report
        total_size = sum(i.file_size for i in infos)
        if total_size > _MAX_TOTAL_UNCOMPRESSED:
            report.error = "archive uncompressed size exceeds safety limit"
            return report

        with tempfile.TemporaryDirectory(prefix="redactor_") as tmp:
            tmp_path = Path(tmp)
            in_dir = tmp_path / "in"
            out_dir = tmp_path / "out"
            in_dir.mkdir()
            out_dir.mkdir()

            manifest: list[str] = []
            produced: list[tuple[Path, str]] = []  # (file on disk, arcname)

            for info in infos:
                if info.is_dir():
                    continue
                name = info.filename
                dest = in_dir / name
                if not _is_within(in_dir, dest):
                    report.warnings.append(f"skipped unsafe path in archive: {name}")
                    manifest.append(f"SKIPPED (unsafe path): {name}")
                    continue

                src_path = Path(zf.extract(info, in_dir))
                if not is_supported(src_path):
                    report.warnings.append(f"unsupported entry not included: {name}")
                    manifest.append(f"SKIPPED (unsupported type): {name}")
                    continue

                rel = Path(name)
                out_file = (out_dir / rel).with_name(output_name(src_path, config))
                fr = redact_file(src_path, out_file, config)

                # Fold the inner file's results into the archive report.
                report.counts_by_category.update(fr.counts_by_category)
                report.redaction_count += fr.redaction_count
                for w in fr.warnings:
                    report.warnings.append(f"{name}: {w}")
                if fr.error:
                    report.warnings.append(f"{name}: NOT included, {fr.error}")
                    manifest.append(f"ERROR ({fr.error}): {name}")
                    continue

                out_actual = fr.output or out_file
                if out_actual.exists():
                    arcname = str(rel.with_name(out_actual.name))
                    produced.append((out_actual, arcname))
                    manifest.append(
                        f"REDACTED [{fr.redaction_count}]: {name} -> {arcname}"
                    )

            output.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as zout:
                for disk_path, arcname in produced:
                    zout.write(disk_path, arcname)
                zout.writestr(
                    "REDACTION_REPORT.txt",
                    "Redaction summary for " + source.name + "\n\n" + "\n".join(manifest) + "\n",
                )

    return report
