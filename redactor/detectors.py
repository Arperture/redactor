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
    # When True, the name detector also uses spaCy NER (if installed) to catch
    # arbitrary person names, not just labelled/titled ones.  Falls back to the
    # regex heuristics silently when spaCy or its model is unavailable.
    use_nlp: bool = True
    # Names already found in this document (a names.NameIndex), so that repeats
    # are caught too.  Detectors add to it as they go.
    known_names: object = None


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
        # Only one separator ("75201-1234") is a ZIP code, not an SSN.
        has_sep = bool(m.group(2) and m.group(4))
        if not has_sep and not _has_keyword(text, m.start(), ("ssn", "social security")):
            continue
        start, end = m.start(), m.end()
        if opts.keep_last4:
            rs, re_ = _keep_last4_span(start, end, m.group(0))
        else:
            rs, re_ = start, end
        yield Match("ssn", start, end, m.group(0), rs, re_)


# Employer and taxpayer ids: NN-NNNNNNN (EIN), 9NN-NN-NNNN (ITIN), or nine bare
# digits after a tax-id label.
_EIN_RE = re.compile(r"(?<![\d-])\d{2}-\d{7}(?![\d-])")
_ITIN_RE = re.compile(r"(?<![\d-])9\d{2}([- ])[5-9]\d\1\d{4}(?!\d)")
_LABELLED_TAX_ID_RE = re.compile(
    r"(?i)\b(?:f?ein|i?tin|tax(?:payer)?\s?id(?:entification)?|employer\s+id(?:entification)?|"
    r"federal\s+id)\b[^\d\n]{0,20}(\d{9})(?!\d)"
)


def detect_tax_id(text: str, opts: DetectorOptions) -> Iterator[Match]:
    spans = {m.span() for rx in (_EIN_RE, _ITIN_RE) for m in rx.finditer(text)}
    spans |= {m.span(1) for m in _LABELLED_TAX_ID_RE.finditer(text)}
    for start, end in sorted(spans):
        raw = text[start:end]
        span = _keep_last4_span(start, end, raw) if opts.keep_last4 else (start, end)
        yield Match("tax_id", start, end, raw, *span)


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


# The line along the bottom of a check: a routing number and an account number
# with little else around them.  The special symbols between them are often
# misread by OCR, so this goes by the shape of the line instead.
_CHECK_DIGITS_RE = re.compile(r"(?<!\d)\d(?:[\d-]*\d)?(?!\d)")


def _check_line_numbers(text: str) -> Iterator[tuple[str, int, int]]:
    """Yield ``(category, start, end)`` for numbers on check lines."""
    for line in re.finditer(r"[^\n]+", text):
        body = line.group()
        rest = re.sub(r"[\d\s-]", "", body)
        if len(rest) > 10 or sum(ch.isalpha() for ch in rest) > 3:
            continue
        runs = [m for m in _CHECK_DIGITS_RE.finditer(body)
                if 5 <= len(_digits_only(m.group())) <= 17]
        routing = next((m for m in runs if re.fullmatch(r"\d{9}", m.group())
                        and _routing_valid(m.group())), None)
        if routing is None or len(runs) < 2:
            continue
        for m in runs:
            yield ("routing_number" if m is routing else "bank_account",
                   line.start() + m.start(), line.start() + m.end())


def detect_routing_number(text: str, opts: DetectorOptions) -> Iterator[Match]:
    on_check = {s for category, s, _ in _check_line_numbers(text) if category == "routing_number"}
    for m in _ROUTING_RE.finditer(text):
        num = m.group(1)
        if not _routing_valid(num):
            continue
        # Only treat as a routing number when the context supports it, to avoid
        # colliding with random 9-digit ids.
        if m.start() not in on_check and not _has_keyword(
            text, m.start(), ("routing", "aba", "rtn", "transit")
        ):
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
DATE_RE = re.compile(r"(?:19|20)\d\d-\d\d-\d\d|\d\d-\d\d-(?:19|20)\d\d")
_DIGIT_RUN_RE = re.compile(r"(?<!\d)\d[\d -]{5,20}\d(?!\d)")


def detect_bank_account(text: str, opts: DetectorOptions) -> Iterator[Match]:
    for category, start, end in _check_line_numbers(text):
        if category == "bank_account":
            raw = text[start:end]
            span = _keep_last4_span(start, end, raw) if opts.keep_last4 else (start, end)
            yield Match("bank_account", start, end, raw, *span)
    lowered = text.lower()
    for m in _DIGIT_RUN_RE.finditer(text):
        raw = m.group(0)
        digits = _digits_only(raw)
        if not (6 <= len(digits) <= 17) or DATE_RE.fullmatch(raw):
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
# Names and mailing addresses
#
# Unlike the structured identifiers above, names and addresses have no rigid
# format, so detection is best-effort:
#   * Addresses have enough structure for reasonably precise regexes
#     (street lines, "City, ST ZIP" lines, PO boxes).
#   * Names are caught from titles (Dr./Mr./...), from labels that are
#     normally followed by a name ("Account holder:", "Dear ..."), and by
#     looking words up in name lists (see names.py).  When the
#     optional spaCy NER model is installed, it additionally flags arbitrary
#     person names anywhere in the text.
# Addresses are opt-in (default_on=False) because they are noisier than the
# structured detectors.
# ---------------------------------------------------------------------------

def _dedupe_spans(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Sort (start, end) spans and merge overlapping/touching ones."""
    out: list[tuple[int, int]] = []
    for s, e in sorted(spans):
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


# Street address, e.g. "123 North Main St, Apt 4".  Street-name words must be
# capitalised (keeps it from matching prose like "5 reasons to drive").
_STREET_RE = re.compile(
    r"\b\d{1,6}(?:[-/]\d{1,6})?\s+"
    r"(?:[A-Z][A-Za-z0-9.'-]*\s+){1,4}"
    r"(?i:street|st|avenue|ave|boulevard|blvd|road|rd|lane|ln|drive|dr|court|ct|"
    r"place|pl|terrace|ter|circle|cir|highway|hwy|parkway|pkwy|square|sq|"
    r"trail|trl|loop|pike|row|run|plaza|crossing|xing|way)\b\.?"
    r"(?:,?\s+(?i:apt|apartment|suite|ste|unit|bldg|building|fl|floor|rm|room|no|#)"
    r"\.?\s*#?\s*\w+)?"
)

# "City, ST 12345" or "City, ST 12345-6789".
_CITY_STATE_ZIP_RE = re.compile(
    r"\b([A-Z][A-Za-z.'-]+(?:\s+[A-Z][A-Za-z.'-]+){0,3}),?\s+"
    r"(A[LKZR]|C[AOT]|D[EC]|FL|GA|HI|I[ADLN]|K[SY]|LA|M[ADEINOST]|N[CDEHJMVY]|"
    r"O[HKR]|PA|RI|S[CD]|T[NX]|UT|V[AT]|W[AIVY])\s+"
    r"\d{5}(?:-\d{4})?\b"
)

# PO Box lines.
_PO_BOX_RE = re.compile(r"\bP\.?\s?O\.?\s?Box\s+\d+\b", re.IGNORECASE)


def detect_address(text: str, opts: DetectorOptions) -> Iterator[Match]:
    spans: list[tuple[int, int]] = []
    for rx in (_STREET_RE, _CITY_STATE_ZIP_RE, _PO_BOX_RE):
        for m in rx.finditer(text):
            spans.append((m.start(), m.end()))
    for s, e in _dedupe_spans(spans):
        yield Match("address", s, e, text[s:e], s, e)


_TITLE = r"(?:Mr|Mrs|Ms|Mx|Dr|Prof|Rev|Sir|Hon|Fr|Sgt|Capt|Lt|Col|Gen)\.?"
# A single name word: starts capitalised, may contain internal apostrophes,
# hyphens and caps (O'Brien, McDonald, Smith-Jones), ends in a lowercase letter
# (so it won't swallow all-caps acronyms).
_NAME_TOKEN = r"[A-Z][A-Za-z'’\-]*[a-z]"
_INITIAL = r"[A-Z]\."
_SUFFIX = r"(?:Jr|Sr|III|IV|II|PhD|MD|Esq)\.?"
_NAME_CORE = (
    rf"(?:{_TITLE}\s+)?{_NAME_TOKEN}"
    rf"(?:[ \t]+(?:{_INITIAL}|{_NAME_TOKEN})){{0,3}}"
    rf"(?:,?[ \t]+{_SUFFIX})?"
)

# A title followed by a name, anywhere, e.g. "Dr. Sarah O'Brien".
_TITLED_NAME_RE = re.compile(
    rf"\b{_TITLE}\s+{_NAME_TOKEN}(?:\s+(?:{_INITIAL}|{_NAME_TOKEN})){{0,2}}"
)

# A label that is normally followed by a person's name; only the name (group 1)
# is redacted, not the label itself.
_NAME_LABEL_RE = re.compile(
    r"\b(?i:(?:account holder|cardholder|holder|customer|client|patient|"
    r"member|insured|beneficiary|applicant|employee|contractor|payee|recipient|full)"
    r"(?:[ \t]+name)?|name|pay to the order of|pay to|paid to|"
    r"attn|attention|dear|bill to|ship to|sold to|signed|sincerely|regards)"
    rf"(?:[ \t]*[:,]\s*|[ \t]{{1,2}})({_NAME_CORE})"
)

# After a colon the name may also be in capitals: "INDN:MARIA LOPEZ CO ID:".
_CAPS = r"(?!\w+(?: NAME)?:)[A-Z][A-Za-z'’.\-]*"
_CAPS_LABEL_RE = re.compile(
    r"\b(?<!\bCO )(?i:(?:account (?:holder|owner)|cardholder|customer|client|patient|member|insured|"
    r"beneficiary|applicant|employee|contractor|payee|recipient|individual|ind|full)(?: name)?"
    r"|name|indn|attn|bill to|ship to|sold to|pay to the order of)"
    rf"(?:[ \t]*:[ \t]*|(?<=order of)[ \t]+|(?<=ORDER OF)[ \t]+)({_CAPS}(?:,?[ \t]?[ \t]?{_CAPS}){{0,3}})"
)

# Words that follow those labels, or fill the cells around them, without being
# part of anyone's name ("Customer Service", "Employee Number").
NOT_NAMES = frozenset(
    "account accounts address agreement amount balance benefits check co code conf contact copy cost "
    "count credit customer date debit deductions department dept description details discount due "
    "earnings email employee employer fdic federal from fica fee gross handbook hours id info information "
    "invoice item job loan medicare member memo method name net no note notes number office order "
    "overtime paid pay payment payroll period phone position price quantity rate ref reference "
    "register regular relations report salary sales savings checking section security service "
    "services signature since ssn start state statement status summary support tax taxes terms "
    "the title total totals type wages withholding year ytd".split()
)


def _trim_name(text: str, start: int, end: int) -> tuple[int, int]:
    """Cut a labelled name short at the first word that cannot be part of it."""
    for word in re.finditer(r"\S+", text[start:end]):
        if word.group().strip(".,").lower() in NOT_NAMES:
            end = start + len(text[start:start + word.start()].rstrip(" \t,"))
            break
    return start, end


def detect_name(text: str, opts: DetectorOptions) -> Iterator[Match]:
    from .names import card_owner_spans, payment_spans, person_spans

    spans = person_spans(text) + payment_spans(text) + card_owner_spans(text)
    for m in _TITLED_NAME_RE.finditer(text):
        spans.append((m.start(), m.end()))
    for m in (*_NAME_LABEL_RE.finditer(text), *_CAPS_LABEL_RE.finditer(text)):
        s, e = _trim_name(text, m.start(1), m.end(1))
        if e > s:
            spans.append((s, e))
    if opts.use_nlp:
        try:
            from .nlp import spacy_person_spans

            spans.extend(spacy_person_spans(text))
        except Exception:
            # spaCy missing / model absent / any NER failure -> regex only.
            pass
    if opts.known_names is not None:
        for s, e in _dedupe_spans(spans):
            opts.known_names.learn(text[s:e])
        spans += opts.known_names.spans(text)
    for s, e in _dedupe_spans(spans):
        yield Match("name", s, e, text[s:e], s, e)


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
_register("tax_id", "Tax IDs (EIN, ITIN)", detect_tax_id, True,
          "Employer and taxpayer ids (keeps last 4 by default)")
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
_register("address", "Mailing addresses", detect_address, False,
          "Street lines, 'City, ST ZIP', PO boxes (off by default)")
_register("name", "Person names", detect_name, True,
          "Titled/labelled names and name columns; full NER with the optional 'nlp' extra")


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
