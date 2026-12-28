"""Find sensitive values by the heading of the column (or row) they sit in.

``000123456789`` on its own could be anything; under "Account Number" it is an
account number.  Every backend turns its content into rows of :class:`Cell`:
real cells for CSV, Word and Excel, and cells rebuilt from the position of the
words for PDFs, scans and plain-text reports.  :class:`TableReader` then says
which category each cell belongs to.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Sequence

from .detectors import DATE_RE, DetectorOptions, Match, NOT_NAMES, _keep_last4_span
from .names import addressees as find_addressees


@dataclass
class Cell:
    text: str
    x0: float
    x1: float
    line: int = 0   # which line of the source this came from
    start: int = 0  # offset of ``text`` within that line
    y: float = 0    # vertical position, for spotting address blocks
    h: float = 0.5  # height of the text, in the same unit


# -- headings ---------------------------------------------------------------

_PEOPLE = (r"(?:employee|customer|client|payee|contractor|worker|cardholder|account (?:holder|owner)|"
           r"member|tenant|patient|beneficiary|recipient|sender|buyer|seller|owner|contact|signer|"
           r"donor|guest|student|technician)s?")
_HEADINGS = (
    ("name", re.compile(
        rf"^{_PEOPLE}$|^{_PEOPLE} (?:.* )?name\b|^name on (?:account|card|check)$"
        r"|^(?:bill|billed|ship|shipped|sold|paid|pay) to(?: name)?$"
        r"|^(?:first|last|middle|full|legal|given|family|sur) ?name\b|^name(?: (?:first|last|middle|mi))*$")),
    ("ssn", re.compile(r"\bssno?\b|\bss (?:no|num|number)\b|\bss#|social security|\bsoc sec\b")),
    ("tax_id", re.compile(r"\b(?:f?ein|i?tin)\b|\btax ?(?:payer)? ?id|\bemployer id|\bfederal id")),
    ("routing_number", re.compile(r"\brouting\b|\baba\b|\brtn\b|\btransit\b")),
    ("credit_card", re.compile(r"\b(?:credit|debit) card\b|\b(?:card|cc) ?(?:no|num|number|#)")),
    ("bank_account", re.compile(
        r"(?:\baccount|acct|accnt)\b(?!.*\b(?:name|type|balance|description|title|holder|owner)\b)"
        r"|\ba/c\b|\biban\b")),
    ("address", re.compile(r"^(?:(?:home|mailing|street|billing|shipping|employee|customer) )?"
                           r"(?:address|street)(?: (?:line )?\d)?$|^city$|^zip(?: code)?$")),
)


def heading_category(text: str) -> str | None:
    """Category promised by a heading such as "Acct #", or None."""
    if len(text) > 48 or re.search(r"\d{3}", text):
        return None
    label = " ".join(re.sub(r"[^a-z0-9#/]+", " ", text.lower()).split())
    if not label or len(label.split()) > 6:
        return None
    return next((name for name, rx in _HEADINGS if rx.search(label)), None)


# -- values -----------------------------------------------------------------

_NUMBER_RE = re.compile(r"(?<![\d.,$])\d(?:[\d -]*\d)?(?!\d|[.,]\d)")
# Spreadsheets drop leading zeros, so accept slightly short numbers too.
_DIGITS = {"ssn": (7, 9), "tax_id": (8, 9), "routing_number": (8, 9),
           "credit_card": (12, 19), "bank_account": (5, 34)}
_TOTAL_RE = re.compile(r"(?i)\s*(?:grand |sub ?)?totals?\b")
_PARTICLES = frozenset("al bin da de del della der di dos du el la le ter van von y".split())
_NAME_WORD_RE = re.compile(r"[^\W\d_a-z][^\W\d_]*(?:[.'’-][^\W\d_]*)*[.,]?$")


def value_matches(category: str, text: str, opts: DetectorOptions, exact: bool) -> list[Match]:
    """Parts of *text* to hide, given that its heading promises *category*.

    *exact* means the cell boundaries are certain.  When they were guessed from
    positions, names must also look like names, so stray prose is left alone.
    """
    if category in _DIGITS:
        low, high = _DIGITS[category]
        out = []
        for m in _NUMBER_RE.finditer(text):
            if DATE_RE.fullmatch(m.group()):
                continue
            if low <= sum(ch.isdigit() for ch in m.group()) <= high:
                span = m.span()
                if opts.keep_last4 and category != "routing_number":
                    span = _keep_last4_span(*m.span(), m.group())
                out.append(Match(category, *m.span(), m.group(), *span))
        return out

    body = text.strip()
    if not body or _TOTAL_RE.match(body) or heading_category(body):
        return []
    if category == "name":
        if not any(ch.isalpha() for ch in body):
            return []
        words = body.split()
        if not exact and not (
            len(words) <= 5
            and all(_NAME_WORD_RE.match(w) or w.strip(",") in _PARTICLES for w in words)
            and not all(w.strip(",") in _PARTICLES for w in words)
            and not any(w.strip(".,").lower() in NOT_NAMES for w in words)
        ):
            return []
    start = text.index(body)
    end = start + len(body)
    return [Match(category, start, end, body, start, end)]


def add_matches(matches: Sequence[Match], extra: Iterable[Match]) -> list[Match]:
    """Merge *extra* in, skipping whatever *matches* already hides."""
    out = list(matches)
    for x in extra:
        if not any(m.redact_start <= x.redact_start and x.redact_end <= m.redact_end
                   and m.redact_end > m.redact_start for m in matches):
            out.append(x)
    return sorted(out, key=lambda m: (m.start, m.end))


# -- rows and columns -------------------------------------------------------

class TableReader:
    """Follows the headings down a document, across pages if it is reused."""

    def __init__(self, categories: Iterable[str], opts: DetectorOptions, exact: bool = True):
        self.categories = set(categories)
        self.opts = opts
        self.exact = exact
        self.columns: list[tuple[float, float, str | None]] = []

    def read(self, rows: Iterable[Sequence[Cell]]) -> list[tuple[Cell, list[Match]]]:
        """Return the cells to redact, with matches relative to each cell's text."""
        found = []
        for row in rows:
            row = [c for c in row if c.text.strip()]
            labels = [heading_category(c.text) for c in row]
            hits = self._beside_label(row, labels)
            # Two or more headings start a new table.  A lone one may just be a
            # word in the data, so the other columns stay in force.
            # A row holding a long number is data, whatever words it contains.
            has_data = any(sum(ch.isdigit() for ch in m) >= 5
                           for c in row for m in re.findall(r"[\d.,-]+", c.text))
            if any(labels) and not hits and not has_data:
                columns = [(c.x0, c.x1, label) for c, label in zip(row, labels)]
                if sum(map(bool, labels)) > 1 or not self.columns:
                    self.columns = columns
                    continue
                hits = self._below_heading(row, labels, hits)
                new = [c for c in columns if c[2]]
                self.columns = [c for c in self.columns
                                if not any(c[0] < n[1] and n[0] < c[1] for n in new)] + new
            else:
                hits = self._below_heading(row, labels, hits)
            found += [(row[i], m) for i, (category, m) in sorted(hits.items())
                      if category in self.categories]
        return found

    def addressees(self, cells: Iterable[Cell]) -> list[tuple[Cell, list[Match]]]:
        """Names printed above a mailing address, as on a statement."""
        if "name" not in self.categories:
            return []
        out = []
        for cell in find_addressees(cells):
            if self.opts.known_names is not None:
                self.opts.known_names.learn(cell.text)
            out.append((cell, [Match("name", 0, len(cell.text), cell.text, 0, len(cell.text))]))
        return out

    def _beside_label(self, row, labels) -> dict:
        """"Account Number | 000123456789" laid out across a row."""
        hits = {}
        for i in range(1, len(row)):
            if labels[i - 1] and not labels[i]:
                # Without a heading above, "Employee | Hours" is ambiguous, so
                # names must look like names here even when the cells are exact.
                m = value_matches(labels[i - 1], row[i].text, self.opts, exact=False)
                if m:
                    hits[i] = (labels[i - 1], m)
        return hits

    def _below_heading(self, row, labels, hits) -> dict:
        hits = dict(hits)
        for i, cell in enumerate(row):
            category = None if labels[i] or i in hits else self._column(cell)
            if category:
                m = value_matches(category, cell.text, self.opts, self.exact)
                if m:
                    hits[i] = (category, m)
        return hits

    def _column(self, cell: Cell) -> str | None:
        best, label = -0.5 * (cell.x1 - cell.x0), None  # tolerate a small miss
        for x0, x1, category in self.columns:
            overlap = min(cell.x1, x1) - max(cell.x0, x0)
            if overlap > best:
                best, label = overlap, category
        return label


# -- building rows ----------------------------------------------------------

def grid_row(values: Iterable[str], y: int = 0) -> list[Cell]:
    """Cells of a real table row; the column number is the position."""
    return [Cell(v, i, i + 0.9, y=y) for i, v in enumerate(values)]


def text_rows(text: str, suffix: str = "") -> tuple[list[list[Cell]], bool]:
    """Split plain text into rows; cell ``start`` is an offset into *text*.

    Also returns whether the cell boundaries are exact (a delimited file).
    """
    delimiter = _delimiter(text, suffix)
    if delimiter:
        return _delimited_rows(text, delimiter), True
    rows, pos = [], 0
    for line in text.splitlines(keepends=True):
        rows.append([Cell(m.group(), m.start(), m.end(), start=pos + m.start())
                     for m in re.finditer(r"\S+(?: \S+)*", line)])
        pos += len(line)
    return rows, False


def _delimiter(text: str, suffix: str) -> str | None:
    if suffix in (".tsv", ".iif"):
        return "\t"
    lines = [ln for ln in text.splitlines()[:50] if ln.strip()]
    choices = ",;\t|" if suffix == ".csv" else "\t|"
    best = max(choices, key=lambda d: sum(d in ln for ln in lines) * 1000 + text[:20000].count(d))
    if suffix == ".csv":
        return best
    return best if sum(best in ln for ln in lines) >= 2 else None


def _delimited_rows(text: str, delimiter: str) -> list[list[Cell]]:
    rows, row, start, quoted, i = [], [], 0, False, 0

    def end_cell(end: int) -> None:
        s, e = start, end
        if e - s >= 2 and text[s] == '"' and text[e - 1] == '"':
            s, e = s + 1, e - 1
        row.append(Cell(text[s:e], len(row), len(row) + 0.9, start=s))

    for i, ch in enumerate(text):
        if ch == '"' and (quoted or i == start):
            quoted = not quoted  # a doubled quote flips twice
        elif not quoted and ch == delimiter:
            end_cell(i)
            start = i + 1
        elif not quoted and ch in "\r\n":
            end_cell(i)
            rows.append(row)
            row, start = [], i + 1
    end_cell(len(text))
    return rows + [row]


def layout_matches(lines, reader: TableReader, gap: float) -> dict[int, list[Match]]:
    """Table matches for positioned text.

    *lines* is a list of ``(text, words)`` with words as ``(start, end, box)``.
    A space wider than *gap* times the text height starts a new cell.  Returns
    matches per line index, as offsets into that line's text.
    """
    cells = []  # (y0, y1, Cell)
    for n, (text, words) in enumerate(lines):
        group: list = []
        for word in words + [None]:
            if group and (word is None or word[2][0] - group[-1][2][2]
                          > gap * (group[-1][2][3] - group[-1][2][1])):
                s, e = group[0][0], group[-1][1]
                boxes = [w[2] for w in group]
                cells.append((min(b[1] for b in boxes), max(b[3] for b in boxes),
                              Cell(text[s:e], boxes[0][0], boxes[-1][2], n, s)))
                y0, y1, cell = cells[-1]
                # OCR boxes hug the ink, so they are shorter than the font.
                cell.y, cell.h = (y0 + y1) / 2, (y1 - y0) * (1.4 if gap > 0.9 else 1)
                group = []
            if word:
                group.append(word)

    cells.sort(key=lambda c: c[0] + c[1])
    rows: list[list] = []
    for y0, y1, cell in cells:
        if rows and rows[-1][0] <= (y0 + y1) / 2 <= rows[-1][1]:
            rows[-1][2].append(cell)
        else:
            rows.append([y0, y1, [cell]])

    out: dict[int, list[Match]] = {}
    found = reader.read(sorted(r[2], key=lambda c: c.x0) for r in rows)
    for cell, matches in found + reader.addressees(c[2] for c in cells):
        out.setdefault(cell.line, []).extend(shift(m, cell.start) for m in matches)
    return out


def shift(m: Match, by: int) -> Match:
    return Match(m.category, m.start + by, m.end + by, m.text, m.redact_start + by, m.redact_end + by)
