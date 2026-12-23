"""Pipeline dispatch, batch/directory handling and archive tests."""

from __future__ import annotations

import zipfile
from pathlib import Path

from redactor.config import RedactionConfig
from redactor.pipeline import is_supported, output_name, redact_inputs

from ._util import make_pdf, pdf_text


def test_output_name():
    cfg = RedactionConfig()
    assert output_name(Path("/a/b/report.pdf"), cfg) == "report_redacted.pdf"


def test_is_supported():
    assert is_supported(Path("x.PDF"))
    assert is_supported(Path("x.docx"))
    assert is_supported(Path("x.png"))
    assert not is_supported(Path("x.exe"))


def test_directory_batch(tmp_path: Path):
    d = tmp_path / "docs"
    (d / "sub").mkdir(parents=True)
    (d / "a.txt").write_text("SSN 123-45-6789", encoding="utf-8")
    (d / "sub" / "b.txt").write_text("Card 4111 1111 1111 1111", encoding="utf-8")
    (d / "ignore.bin").write_bytes(b"\x00\x01")

    out = tmp_path / "out"
    report = redact_inputs([d], out, RedactionConfig())

    # Structure is mirrored under the output dir.
    assert (out / "a_redacted.txt").exists()
    assert (out / "sub" / "b_redacted.txt").exists()
    # Unsupported files are skipped, not copied.
    assert not list(out.rglob("ignore*"))
    assert report.total_redactions >= 2


def test_unsupported_skipped_with_warning(tmp_path: Path):
    f = tmp_path / "thing.bin"
    f.write_bytes(b"\x00")
    report = redact_inputs([f], tmp_path / "o", RedactionConfig())
    assert len(report.files) == 1
    assert report.files[0].kind == "skipped"
    assert report.files[0].warnings


def test_zip_archive(tmp_path: Path):
    # Build an input archive with a text file and a PDF.
    txt = tmp_path / "notes.txt"
    txt.write_text("SSN 123-45-6789", encoding="utf-8")
    pdf = make_pdf(tmp_path / "form.pdf", ["Account number 000123456789"])

    src_zip = tmp_path / "bundle.zip"
    with zipfile.ZipFile(src_zip, "w") as zf:
        zf.write(txt, "notes.txt")
        zf.write(pdf, "nested/form.pdf")

    out_zip = tmp_path / "bundle_redacted.zip"
    report = redact_inputs([src_zip], tmp_path / "outdir", RedactionConfig())
    produced = report.files[0]
    assert produced.kind == "archive"
    assert produced.ok

    result_zip = produced.output
    assert result_zip and result_zip.exists()
    with zipfile.ZipFile(result_zip) as zf:
        names = zf.namelist()
        assert any(n.endswith("notes_redacted.txt") for n in names)
        assert any(n.endswith("form_redacted.pdf") for n in names)
        assert "REDACTION_REPORT.txt" in names
        notes = zf.read(
            next(n for n in names if n.endswith("notes_redacted.txt"))
        ).decode("utf-8")
        assert "123-45" not in notes
        assert "6789" in notes


def test_zip_slip_guard(tmp_path: Path):
    src_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(src_zip, "w") as zf:
        zf.writestr("../escape.txt", "SSN 123-45-6789")
        zf.writestr("ok.txt", "SSN 123-45-6789")

    report = redact_inputs([src_zip], tmp_path / "out", RedactionConfig())
    archive_report = report.files[0]
    # The unsafe entry is refused; the safe one still processes.
    assert any("unsafe path" in w for w in archive_report.warnings)
    assert not (tmp_path / "escape.txt").exists()
    assert not (tmp_path.parent / "escape.txt").exists()


def test_pdf_pipeline_output(tmp_path: Path):
    src = make_pdf(tmp_path / "s.pdf", ["SSN: 123-45-6789"])
    out = tmp_path / "outp"
    redact_inputs([src], out, RedactionConfig())
    produced = out / "s_redacted.pdf"
    assert produced.exists()
    assert "123-45" not in pdf_text(produced)
