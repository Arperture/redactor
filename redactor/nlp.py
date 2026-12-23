"""Optional spaCy-backed name detection.

Everything here degrades gracefully: if spaCy or its English model is not
installed, the public helpers report "unavailable" and return no spans, and the
regex heuristics in :mod:`redactor.detectors` carry the name category on their
own.  Install the enhancement with::

    pip install "redactor[nlp]"
    python -m spacy download en_core_web_sm

The model is loaded once and cached, so per-line detection stays cheap after
the first call.
"""

from __future__ import annotations

from functools import lru_cache


@lru_cache(maxsize=1)
def _load_model():
    """Return a loaded spaCy pipeline, or None if spaCy/model is unavailable."""
    try:
        import spacy
    except Exception:
        return None
    try:
        # We only need the NER component; disabling the rest keeps it fast.
        return spacy.load(
            "en_core_web_sm",
            disable=["lemmatizer", "tagger", "parser", "attribute_ruler"],
        )
    except Exception:
        # Model not downloaded, or an incompatible spaCy version.
        return None


def spacy_available() -> bool:
    """True when spaCy *and* the English model are both importable/loadable."""
    return _load_model() is not None


def spacy_reason_unavailable() -> str | None:
    """Human-readable reason NER is off, or None when it is available."""
    try:
        import spacy  # noqa: F401
    except Exception:
        return "spaCy is not installed (pip install \"redactor[nlp]\")"
    if _load_model() is None:
        return "spaCy model 'en_core_web_sm' not found (python -m spacy download en_core_web_sm)"
    return None


def spacy_person_spans(text: str) -> list[tuple[int, int]]:
    """Return (start, end) character spans of PERSON entities in *text*.

    Empty when NER is unavailable or the text contains no detected names.
    """
    nlp = _load_model()
    if nlp is None or not text.strip():
        return []
    doc = nlp(text)
    return [
        (ent.start_char, ent.end_char)
        for ent in doc.ents
        if ent.label_ == "PERSON"
    ]
