"""PI (personal / sensitive information) detection.

This module is deliberately dependency-free and works on plain strings.  Every
detector yields :class:`Match` objects that describe *where* in the text a piece
of sensitive information lives and *which* sub-range should actually be hidden
(``redact_start``/``redact_end``).  Keeping the "matched" range separate from the
"redacted" range is what lets us leave the last four digits of an SSN or card
visible while removing everything else.

All detection is done locally.  Nothing here touches the network.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Iterable, Iterator, Sequence


@dataclass(frozen=True)
class Match:
    """A single detected piece of sensitive information.

    Attributes
    ----------
    category:
        Machine name of the detector, e.g. ``"ssn"`` or ``"credit_card"``.
    start, end:
        Absolute character offsets of the *full* match within the source text
        (``text[start:end]`` == :attr:`text`).
    text:
        The full matched substring (used for reporting / debugging).
    redact_start, redact_end:
        The sub-range that should actually be covered.  This is a subset of
        ``[start, end)``.  When "keep last 4" is enabled these stop short of the
        final four characters.
    """

    category: str
    start: int
    end: int
    text: str
    redact_start: int
    redact_end: int

    def __post_init__(self) -> None:  # pragma: no cover - cheap invariant guard
        if not (self.start <= self.redact_start <= self.redact_end <= self.end):
            raise ValueError(f"invalid redaction span for {self!r}")


# A detector takes text + options and yields matches.
Detector = Callable[[str, "DetectorOptions"], Iterator[Match]]


@dataclass
class DetectorOptions:
    """Runtime knobs shared by all detectors."""

    keep_last4: bool = True
    # Aggressive mode also flags bare digit runs as possible account numbers even
    # without a nearby "account"/"acct" keyword.  Higher recall, more false
    # positives.
    aggressive_accounts: bool = False


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _digits_only(s: str) -> str:
    return re.sub(r"\D", "", s)


def _luhn_valid(number: str) -> bool:
    """Return True if *number* (digits only) passes the Luhn checksum."""
    digits = [int(c) for c in number]
    if len(digits) < 2:
        return False
    checksum = 0
    parity = len(digits) % 2
    for i, d in enumerate(digits):
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        checksum += d
    return checksum % 10 == 0


def _keep_last4_span(start: int, end: int, matched: str) -> tuple[int, int]:
    """Given a match, return the sub-range to redact while keeping the last 4
    *digits* visible.

    We count digits from the right so that trailing separators (spaces, dashes)
    don't count toward the four we keep.
    """
    keep = 0
    idx = end
    while idx > start and keep < 4:
        idx -= 1
        if matched[idx - start].isdigit():
            keep += 1
    # ``idx`` now points at the first character of the kept tail.  Redact
    # everything before it.
    return start, max(start, idx)


# ---------------------------------------------------------------------------
# Individual detectors
# ---------------------------------------------------------------------------

# Social Security Numbers: NNN-NN-NNNN with -, space or no separator.
_SSN_RE = re.compile(
    r"(?<!\d)(\d{3})([-\s]?)(\d{2})([-\s]?)(\d{4})(?!\d)"
)


def detect_ssn(text: str, opts: DetectorOptions) -> Iterator[Match]:
    for m in _SSN_RE.finditer(text):
        area, _s1, group, _s2, serial = m.groups()
        # Filter out structurally invalid SSNs to cut false positives.
        if area in {"000", "666"} or area[0] == "9":
            continue
        if group == "00" or serial == "0000":
            continue
        # Require a separator OR an explicit context keyword when it's 9 bare
        # digits, otherwise every 9-digit number looks like an SSN.
        has_sep = bool(m.group(2) or m.group(4))
        if not has_sep and not _has_keyword(text, m.start(), ("ssn", "social security")):
            continue
        start, end = m.start(), m.end()
        if opts.keep_last4:
            rs, re_ = _keep_last4_span(start, end, m.group(0))
        else:
            rs, re_ = start, end
        yield Match("ssn", start, end, m.group(0), rs, re_)


# Credit / debit card numbers: 13-19 digits, optionally grouped by space/dash.
_CARD_RE = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")


def detect_credit_card(text: str, opts: DetectorOptions) -> Iterator[Match]:
    for m in _CARD_RE.finditer(text):
        raw = m.group(0)
        digits = _digits_only(raw)
        if not (13 <= len(digits) <= 19):
            continue
        if not _luhn_valid(digits):
            continue
        start, end = m.start(), m.end()
        if opts.keep_last4:
            rs, re_ = _keep_last4_span(start, end, raw)
        else:
            rs, re_ = start, end
        yield Match("credit_card", start, end, raw, rs, re_)


# ABA routing numbers: 9 digits with a valid checksum.
_ROUTING_RE = re.compile(r"(?<!\d)(\d{9})(?!\d)")


def _routing_valid(num: str) -> bool:
    d = [int(c) for c in num]
    checksum = 3 * (d[0] + d[3] + d[6]) + 7 * (d[1] + d[4] + d[7]) + (d[2] + d[5] + d[8])
    return checksum % 10 == 0 and num[0] in "0123"  # first digit: Fed district


def detect_routing_number(text: str, opts: DetectorOptions) -> Iterator[Match]:
    for m in _ROUTING_RE.finditer(text):
        num = m.group(1)
        if not _routing_valid(num):
            continue
        # Only treat as a routing number when the context supports it, to avoid
        # colliding with random 9-digit ids.
        if not _has_keyword(text, m.start(), ("routing", "aba", "rtn", "transit")):
            continue
        yield Match("routing_number", m.start(), m.end(), num, m.start(), m.end())


# IBAN: 2 letters + 2 check digits + up to 30 alphanumerics, optionally written
# in space-separated groups of four ("GB82 WEST 1234 5698 7654 32").
_IBAN_RE = re.compile(r"(?<![A-Z0-9])([A-Z]{2}\d{2}(?:\s?[A-Z0-9]){11,30})(?![A-Z0-9])")


def detect_iban(text: str, opts: DetectorOptions) -> Iterator[Match]:
    for m in _IBAN_RE.finditer(text):
        raw = m.group(1)
        start, end = m.start(), m.end()
        if opts.keep_last4:
            rs, re_ = _keep_last4_span(start, end, raw)
        else:
            rs, re_ = start, end
        yield Match("iban", start, end, raw, rs, re_)


# Generic bank/account numbers.  Two modes:
#   * keyword-anchored (default): a digit run of length 6-17 appearing shortly
#     after an account-ish keyword.
#   * aggressive: any digit run of length 8-17 not already claimed by a stronger
#     detector.
_ACCOUNT_KEYWORDS = (
    "account",
    "acct",
    "a/c",
    "account no",
    "account number",
    "acct no",
    "acct #",
)
_DIGIT_RUN_RE = re.compile(r"(?<!\d)\d[\d -]{5,20}\d(?!\d)")


def detect_bank_account(text: str, opts: DetectorOptions) -> Iterator[Match]:
    lowered = text.lower()
    for m in _DIGIT_RUN_RE.finditer(text):
        raw = m.group(0)
        digits = _digits_only(raw)
        if not (6 <= len(digits) <= 17):
            continue
        near_keyword = _has_keyword(lowered, m.start(), _ACCOUNT_KEYWORDS, window=25, already_lower=True)
        if not near_keyword and not opts.aggressive_accounts:
            continue
        if not near_keyword and len(digits) < 8:
            # In aggressive mode still require a reasonable length.
            continue
        start, end = m.start(), m.end()
        if opts.keep_last4:
            rs, re_ = _keep_last4_span(start, end, raw)
        else:
            rs, re_ = start, end
        yield Match("bank_account", start, end, raw, rs, re_)


_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def detect_email(text: str, opts: DetectorOptions) -> Iterator[Match]:
    for m in _EMAIL_RE.finditer(text):
        yield Match("email", m.start(), m.end(), m.group(0), m.start(), m.end())


# North-American style phone numbers.
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?1[\s.\-]?)?(?:\(\d{3}\)|\d{3})[\s.\-]?\d{3}[\s.\-]?\d{4}(?!\d)"
)


def detect_phone(text: str, opts: DetectorOptions) -> Iterator[Match]:
    for m in _PHONE_RE.finditer(text):
        digits = _digits_only(m.group(0))
        if len(digits) < 10:
            continue
        yield Match("phone", m.start(), m.end(), m.group(0), m.start(), m.end())


# IPv4 addresses with octet validation.
_IPV4_RE = re.compile(
    r"(?<![\d.])((?:25[0-5]|2[0-4]\d|1?\d?\d)(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3})(?![\d.])"
)


def detect_ip_address(text: str, opts: DetectorOptions) -> Iterator[Match]:
    for m in _IPV4_RE.finditer(text):
        yield Match("ip_address", m.start(), m.end(), m.group(1), m.start(), m.end())


def _has_keyword(
    text: str,
    pos: int,
    keywords: Sequence[str],
    window: int = 20,
    already_lower: bool = False,
) -> bool:
    """Return True if any *keyword* appears within *window* chars before *pos*."""
    lo = max(0, pos - window)
    ctx = text[lo:pos]
    if not already_lower:
        ctx = ctx.lower()
    return any(k in ctx for k in keywords)


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CategorySpec:
    name: str
    label: str
    detector: Detector
    default_on: bool
    description: str


REGISTRY: dict[str, CategorySpec] = {}


def _register(name: str, label: str, detector: Detector, default_on: bool, description: str) -> None:
    REGISTRY[name] = CategorySpec(name, label, detector, default_on, description)


_register("ssn", "Social Security numbers", detect_ssn, True,
          "NNN-NN-NNNN (keeps last 4 by default)")
_register("credit_card", "Credit / debit cards", detect_credit_card, True,
          "13-19 digit card numbers validated with the Luhn checksum")
_register("routing_number", "Bank routing numbers", detect_routing_number, True,
          "9-digit ABA routing numbers (checksum validated)")
_register("iban", "IBAN account numbers", detect_iban, True,
          "International bank account numbers")
_register("bank_account", "Account numbers", detect_bank_account, True,
          "Digit runs near an 'account'/'acct' label")
_register("email", "Email addresses", detect_email, True,
          "someone@example.com")
_register("phone", "Phone numbers", detect_phone, True,
          "North-American style phone numbers")
_register("ip_address", "IP addresses", detect_ip_address, False,
          "IPv4 addresses (off by default; noisy)")


def default_categories() -> list[str]:
    return [name for name, spec in REGISTRY.items() if spec.default_on]


def all_categories() -> list[str]:
    return list(REGISTRY)


def compile_custom_pattern(name: str, pattern: str, flags: int = re.IGNORECASE) -> Detector:
    """Build a detector from a user-supplied regular expression."""
    compiled = re.compile(pattern, flags)

    def _detector(text: str, opts: DetectorOptions) -> Iterator[Match]:
        for m in compiled.finditer(text):
            yield Match(name, m.start(), m.end(), m.group(0), m.start(), m.end())

    return _detector


def find_matches(
    text: str,
    categories: Iterable[str] | None = None,
    opts: DetectorOptions | None = None,
    extra_detectors: Sequence[Detector] = (),
) -> list[Match]:
    """Run the selected detectors over *text* and return all matches.

    Results are sorted by position.  Overlap handling (merging spans that touch)
    happens later, in the redaction layer, because different output formats merge
    differently.
    """
    opts = opts or DetectorOptions()
    if categories is None:
        categories = default_categories()
    matches: list[Match] = []
    for name in categories:
        spec = REGISTRY.get(name)
        if spec is None:
            continue
        matches.extend(spec.detector(text, opts))
    for det in extra_detectors:
        matches.extend(det(text, opts))
    matches.sort(key=lambda m: (m.start, m.end))
    return matches


def merge_redaction_spans(matches: Sequence[Match]) -> list[tuple[int, int]]:
    """Collapse the ``redact_start``/``redact_end`` ranges of *matches* into a
    minimal list of non-overlapping, sorted intervals."""
    spans = sorted(
        (m.redact_start, m.redact_end) for m in matches if m.redact_end > m.redact_start
    )
    merged: list[tuple[int, int]] = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            prev_start, prev_end = merged[-1]
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged
