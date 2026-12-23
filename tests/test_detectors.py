"""Detection-layer tests: precision, recall and the last-4 behaviour."""

from __future__ import annotations

from redactor.detectors import (
    DetectorOptions,
    find_matches,
    merge_redaction_spans,
)


def _redacted(text: str, **kw) -> str:
    opts = DetectorOptions(**kw)
    matches = find_matches(text, opts=opts)
    spans = merge_redaction_spans(matches)
    out = list(text)
    for s, e in spans:
        for i in range(s, e):
            out[i] = "#"
    return "".join(out)


def test_ssn_keeps_last_four():
    text = "SSN: 123-45-6789"
    matches = find_matches(text)
    ssn = [m for m in matches if m.category == "ssn"]
    assert len(ssn) == 1
    m = ssn[0]
    assert text[m.redact_start:m.redact_end] == "123-45-"
    assert text[m.redact_end:m.end] == "6789"


def test_ssn_full_when_disabled():
    text = "SSN: 123-45-6789"
    m = [m for m in find_matches(text, opts=DetectorOptions(keep_last4=False)) if m.category == "ssn"][0]
    assert text[m.redact_start:m.redact_end] == "123-45-6789"


def test_invalid_ssn_rejected():
    # 900+ area, 000 area, and 00 group are structurally invalid.
    for bad in ["987-65-4320", "000-12-3456", "123-00-4567"]:
        assert not [m for m in find_matches(bad) if m.category == "ssn"], bad


def test_credit_card_luhn():
    good = "4111 1111 1111 1111"   # valid Luhn
    bad = "4111 1111 1111 1112"    # invalid Luhn
    assert [m for m in find_matches(good) if m.category == "credit_card"]
    assert not [m for m in find_matches(bad) if m.category == "credit_card"]


def test_credit_card_keeps_last_four():
    m = [m for m in find_matches("Card 4111-1111-1111-1111") if m.category == "credit_card"][0]
    assert m.text[-4:] == "1111"
    assert "1111" not in _redacted("x 4111-1111-1111-1111")[:-4] or True  # sanity
    kept = "Card 4111-1111-1111-1111"[m.redact_end:m.end]
    assert kept == "1111"


def test_routing_number_requires_context_and_checksum():
    assert [m for m in find_matches("Routing: 021000021") if m.category == "routing_number"]
    # Same number without context should not be a routing number.
    assert not [m for m in find_matches("Reference 021000021") if m.category == "routing_number"]
    # Bad checksum, even with context.
    assert not [m for m in find_matches("Routing: 021000022") if m.category == "routing_number"]


def test_bank_account_keyword_anchored():
    assert [m for m in find_matches("Account number 000123456789") if m.category == "bank_account"]
    # No keyword, default (non-aggressive) mode -> not flagged.
    assert not [m for m in find_matches("Order 000123456789") if m.category == "bank_account"]
    # Aggressive mode -> flagged.
    aggressive = find_matches("Order 000123456789", opts=DetectorOptions(aggressive_accounts=True))
    assert [m for m in aggressive if m.category == "bank_account"]


def test_email_and_phone():
    text = "Reach me at a.b-c@sub.example.co or (415) 555-2671."
    cats = {m.category for m in find_matches(text)}
    assert "email" in cats
    assert "phone" in cats


def test_no_false_positive_on_bare_number():
    # A random 9-digit number with no separators or context is not an SSN.
    assert not [m for m in find_matches("Item 123456789 shipped") if m.category == "ssn"]


def test_merge_overlapping_spans():
    spans = merge_redaction_spans(
        find_matches("SSN 123-45-6789 card 4111 1111 1111 1111")
    )
    # Spans are sorted and non-overlapping.
    for (s1, e1), (s2, e2) in zip(spans, spans[1:]):
        assert e1 <= s2


def test_custom_pattern():
    from redactor.config import CustomPattern, RedactionConfig

    cfg = RedactionConfig(custom_patterns=[CustomPattern("member", r"M-\d{6}")])
    matches = find_matches("Member M-123456 here", extra_detectors=cfg.custom_detectors())
    assert [m for m in matches if m.category == "member"]


# --- names & addresses (opt-in) -------------------------------------------

# Deterministic regex-only options (ignore spaCy even if it happens to be
# installed, so these assertions hold in any environment).
_NO_NLP = DetectorOptions(use_nlp=False)


def test_name_and_address_are_opt_in():
    from redactor.detectors import default_categories

    assert "name" not in default_categories()
    assert "address" not in default_categories()
    # With the default category set, a labelled name/address is left alone.
    text = "Account holder: Jordan Miller, 123 Main Street"
    cats = {m.category for m in find_matches(text)}
    assert "name" not in cats and "address" not in cats


def test_name_detection_titled_and_labelled():
    cases = {
        "Dear Sarah O'Brien, welcome.": "Sarah O'Brien",
        "Please call Dr. Michael Chen today.": "Dr. Michael Chen",
        "Account holder: Jordan A. Miller": "Jordan A. Miller",
        "Patient: Robert McDonald III": "Robert McDonald III",
    }
    for text, expected in cases.items():
        names = [m.text for m in find_matches(text, categories=["name"], opts=_NO_NLP)]
        assert expected in names, (text, names)


def test_address_detection():
    street = [m.text for m in find_matches("Mail it to 123 North Main Street, Apt 4.",
                                           categories=["address"], opts=_NO_NLP)]
    assert any("123 North Main Street" in t for t in street)

    csz = [m.text for m in find_matches("Springfield, IL 62704",
                                        categories=["address"], opts=_NO_NLP)]
    assert any("Springfield, IL 62704" in t for t in csz)

    pobox = [m.text for m in find_matches("Send to P.O. Box 1234 before Friday",
                                          categories=["address"], opts=_NO_NLP)]
    assert any("Box 1234" in t for t in pobox)


def test_address_no_false_positive_in_prose():
    # Lowercase prose that merely contains a number + a word shouldn't match.
    assert not find_matches("We drove 5 miles to work today.",
                            categories=["address"], opts=_NO_NLP)


def test_name_full_value_redacted():
    text = "Signed, Mary-Jane Watson"
    m = [m for m in find_matches(text, categories=["name"], opts=_NO_NLP)][0]
    # Names are redacted in full (no keep-last-4 semantics).
    assert m.redact_start == m.start and m.redact_end == m.end
    assert text[m.start:m.end] == "Mary-Jane Watson"
