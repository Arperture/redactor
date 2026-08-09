"""redactor — offline PI redaction for documents.

A local-only tool that blacks out or blurs sensitive information (SSNs, card and
account numbers, emails, phone numbers, ...) in PDFs, images, Word documents,
text files and zip archives — so documents can be shared or uploaded without
leaking personal information.

Nothing in this package makes network calls.
"""

from __future__ import annotations

__version__ = "0.1.0"

from .config import CustomPattern, RedactionConfig
from .detectors import all_categories, default_categories
from .pipeline import redact_file, redact_inputs
from .report import FileReport, RedactionReport

__all__ = [
    "__version__",
    "RedactionConfig",
    "CustomPattern",
    "redact_file",
    "redact_inputs",
    "FileReport",
    "RedactionReport",
    "all_categories",
    "default_categories",
]
