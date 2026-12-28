"""User-facing configuration for a redaction run."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from .detectors import (
    Detector,
    DetectorOptions,
    Match,
    compile_custom_pattern,
    default_categories,
)

RedactMode = Literal["box", "blur"]
OcrMode = Literal["auto", "always", "never"]


@dataclass
class CustomPattern:
    name: str
    pattern: str


@dataclass
class RedactionConfig:
    """Everything that controls how a document gets redacted.

    A single instance is created from the GUI/CLI and threaded through every
    backend so behaviour stays consistent across formats.
    """

    categories: list[str] = field(default_factory=default_categories)
    keep_last4: bool = True
    aggressive_accounts: bool = False

    # Use the optional spaCy NER model (when installed) to catch arbitrary
    # person names, on top of the always-on regex heuristics.  Only matters
    # when the "name" category is enabled.
    use_nlp: bool = True

    # Visual style.  "box" = solid fill (recommended, irreversible).  "blur" =
    # pixelate + blur, only meaningful for image content.
    mode: RedactMode = "box"
    box_color: tuple[int, int, int] = (0, 0, 0)
    pixelate_blocks: int = 12  # smaller = coarser mosaic when mode == "blur"

    # OCR behaviour for images and image-only PDF pages.
    ocr_mode: OcrMode = "auto"
    ocr_lang: str = "eng"

    # Extra user-supplied regexes.
    custom_patterns: list[CustomPattern] = field(default_factory=list)

    # Names or phrases to hide wherever they appear, in any case.
    words: list[str] = field(default_factory=list)

    # Names found so far in the current document (set by the pipeline).
    known_names: object = field(default=None, repr=False, compare=False)

    # Privacy hygiene: strip document metadata (author, title, producer...) from
    # supported outputs.
    strip_metadata: bool = True

    # Output naming.
    suffix: str = "_redacted"

    def detector_options(self) -> DetectorOptions:
        return DetectorOptions(
            keep_last4=self.keep_last4,
            aggressive_accounts=self.aggressive_accounts,
            use_nlp=self.use_nlp,
            known_names=self.known_names,
        )

    def custom_detectors(self) -> list[Detector]:
        dets: list[Detector] = []
        if self.words:
            from .names import NameIndex

            index = NameIndex(self.words)
            dets.append(lambda text, opts: (
                Match("your_words", s, e, text[s:e], s, e) for s, e in index.spans(text)))
        for cp in self.custom_patterns:
            try:
                dets.append(compile_custom_pattern(cp.name, cp.pattern))
            except re.error:
                # A bad user regex should not crash the whole run.
                continue
        return dets

    def invalid_custom_patterns(self) -> list[CustomPattern]:
        bad = []
        for cp in self.custom_patterns:
            try:
                re.compile(cp.pattern)
            except re.error:
                bad.append(cp)
        return bad
