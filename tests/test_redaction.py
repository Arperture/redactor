"""End-to-end redaction tests.

The central guarantee is *true* redaction: after processing, the sensitive text
must not be extractable from the output file.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from redactor.config import RedactionConfig
from redactor.text_redactor import redact_text, redact_text_file

from ._util import docx_text, make_docx, make_pdf, pdf_text

SENSITIVE = [
    "Customer: Jane Roe",
    "SSN: 123-45-6789",
    "Account number: 000123456789",
    "Card: 4111 1111 1111 1111",
    "Email: jane.roe@example.com",
]


def _assert_scrubbed(text: str) -> None:
    assert "123-45" not in text          # SSN prefix gone
    assert "6789" in text                # SSN last 4 kept
    assert "00012345" not in text        # account body gone
    assert "4111 1111 1111" not in text  # card body gone
    assert "jane.roe@example.com" not in text
    assert "Jane Roe" in text            # non-PII preserved


# --- plain text -----------------------------------------------------------

def test_text_redaction_removes_data():
    redacted, matches, _spans = redact_text("\n".join(SENSITIVE), RedactionConfig())
    _assert_scrubbed(redacted)


def test_text_file_roundtrip(tmp_path: Path):
    src = tmp_path / "in.txt"
    src.write_text("\n".join(SENSITIVE), encoding="utf-8")
    out = tmp_path / "out.txt"
    report = redact_text_file(src, out, RedactionConfig())
    assert report.ok
    _assert_scrubbed(out.read_text(encoding="utf-8"))
    assert report.redaction_count >= 4


def test_text_name_and_address_redaction_opt_in():
    """With name/address enabled, those values are removed; names/addresses are
    left untouched under the default category set."""
    doc = "Dear Jordan Miller,\nYour package ships to 123 Main Street, Dallas, TX 75201."

    # Default categories: name/address are opt-in, so they survive.
    default_out, _m, _s = redact_text(doc, RedactionConfig())
    assert "Jordan Miller" in default_out
    assert "123 Main Street" in default_out

    # Opt in explicitly (regex-only so the test is deterministic without spaCy).
    cfg = RedactionConfig(categories=["name", "address"], use_nlp=False)
    out, _m, _s = redact_text(doc, cfg)
    assert "Jordan Miller" not in out
    assert "123 Main Street" not in out
    assert "75201" not in out
    assert out.startswith("Dear ")  # surrounding text preserved


# --- PDF ------------------------------------------------------------------

def test_pdf_true_redaction(tmp_path: Path):
    pytest.importorskip("pymupdf")
    from redactor.pdf_redactor import redact_pdf

    src = make_pdf(tmp_path / "in.pdf", SENSITIVE)
    out = tmp_path / "out.pdf"
    report = redact_pdf(src, out, RedactionConfig())
    assert report.ok, report.error
    _assert_scrubbed(pdf_text(out))


def test_pdf_metadata_stripped(tmp_path: Path):
    pymupdf = pytest.importorskip("pymupdf")
    from redactor.pdf_redactor import redact_pdf

    src = tmp_path / "meta.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "SSN 123-45-6789")
    doc.set_metadata({"author": "Secret Author", "title": "Private"})
    doc.save(str(src))
    doc.close()

    out = tmp_path / "meta_out.pdf"
    redact_pdf(src, out, RedactionConfig(strip_metadata=True))
    doc = pymupdf.open(str(out))
    meta = doc.metadata
    doc.close()
    assert not meta.get("author")
    assert not meta.get("title")


def test_pdf_full_redaction_no_last4(tmp_path: Path):
    pytest.importorskip("pymupdf")
    from redactor.pdf_redactor import redact_pdf

    src = make_pdf(tmp_path / "in2.pdf", ["SSN: 123-45-6789"])
    out = tmp_path / "out2.pdf"
    redact_pdf(src, out, RedactionConfig(keep_last4=False))
    text = pdf_text(out)
    assert "6789" not in text
    assert "123-45" not in text


# --- DOCX -----------------------------------------------------------------

def test_docx_true_redaction(tmp_path: Path):
    pytest.importorskip("docx")
    from redactor.docx_redactor import redact_docx

    src = make_docx(tmp_path / "in.docx", SENSITIVE)
    out = tmp_path / "out.docx"
    report = redact_docx(src, out, RedactionConfig())
    assert report.ok, report.error
    _assert_scrubbed(docx_text(out))


def test_docx_preserves_run_count(tmp_path: Path):
    """Redaction should swap characters, not obliterate paragraph structure."""
    pytest.importorskip("docx")
    import docx

    from redactor.docx_redactor import redact_docx

    src = tmp_path / "runs.docx"
    document = docx.Document()
    p = document.add_paragraph()
    p.add_run("SSN ")
    p.add_run("123-45-6789")
    p.add_run(" end")
    document.save(str(src))

    out = tmp_path / "runs_out.docx"
    redact_docx(src, out, RedactionConfig())
    result = docx.Document(str(out))
    para = result.paragraphs[0]
    assert len(para.runs) == 3          # structure preserved
    assert para.text.endswith(" end")   # trailing run intact
    assert "123-45" not in para.text
