"""Recognise people without a label, using name lists that ship with the app."""

from __future__ import annotations

import gzip
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from .detectors import NOT_NAMES

_DATA = Path(__file__).resolve().parent / "data"
_WORD_RE = re.compile(r"\w+(?:['’.-]\w+)*")
_PARTICLES = frozenset("al bin da de del della der di dos du el la las le los san van von y".split())
_SUFFIXES = frozenset("jr sr ii iii iv esq md phd".split())

# Words that are also in the name lists but rarely name anyone in paperwork.
_NOT_PEOPLE = NOT_NAMES | frozenset(
    "ach air allow american app atm auto authorized autopay available ave avenue balance bank banks "
    "bay beach beginning best bill branch business buy call capital car card care cash center "
    "chase checks city closing co company conf confirmation corp cost county credit cross daily "
    "day days debits delta deposit deposits direct dollar drive earned east ending entry expense "
    "express fees fees financial food foods from funds gas gift general gold goods grand green "
    "group heights high hill home hotel hours house inc income insurance interest international "
    "island lake land last ledger less line lines llc loans long lot ltd main man mark market "
    "may merchant mobile money mortgage new north oil one online outstanding park past payable "
    "pending per pin plus point pos post previous processing products purchase receivable rent "
    "returned river road round sale san santa saving school self shop show shuttle sold south "
    "special spring springs square st standard star stock store stores street sub summit super "
    "supplies to trans transaction transfer travel trust union unit united use val valley via "
    "view visa void water way web week west wire york st fort inn garden church bowl camp music "
    "isles alert bar bonus book bridge brothers burger camera carrier coffee contractor corner "
    "courier current draft eagle farm first fleet flower fresh fuel grill kitchen labor laundry "
    "lease lunch manual marine metro other party pizza profit public royal salon spa sports "
    "station storage tools tours toy wage weekly wine yoga".split()
)
# Of those, the ones that do name people when paired with an ordinary name:
# "Mark Lopez" and "Maria Green", but not "Mark Paid" or "Green Hill".
_ALSO_GIVEN = frozenset("mark bill may grant chase".split())
_ALSO_SURNAMES = frozenset(
    "banks best branch call cross daily day east gold green high hill house lake land "
    "long main may park price rivers west".split()
)
_PLACES = frozenset(
    "virginia carolina georgia charlotte madison austin jackson dallas houston orlando denver "
    "april june will olive rose summer faith hope sunny sandy dawn jean amber".split()
)
# Company names made of ordinary first and last names.
_COMPANIES = frozenset(tuple(c.split()) for c in (
    "john deere", "charles schwab", "morgan stanley", "jackson hewitt", "ashley furniture",
    "edward jones", "raymond james", "merrill lynch", "stanley black", "thomas nelson",
    "dean foods", "dean witter", "johnson controls", "sherwin williams", "marie callender",
    "jimmy john", "jimmy johns", "trader joe", "trader joes", "tiffany co", "calvin klein",
    "ralph lauren", "michael kors", "tommy hilfiger", "eddie bauer", "sally beauty",
    "benjamin moore", "john hancock", "ann taylor", "lane bryant", "kate spade", "vera bradley",
    "eli lilly", "grant thornton", "bob evans", "jean coutu", "perry ellis", "kenneth cole",
    "duke power", "chase ink", "chase sapphire", "april may", "may june",
    "warby parker", "harris teeter", "ross dress", "mary kay", "papa john", "papa johns",
))


_LETTERS = str.maketrans("đĐøØłŁıİ", "dDoOlLiI")


def _norm(word: str) -> str:
    word = unicodedata.normalize("NFKD", word.translate(_LETTERS))
    return "".join(ch for ch in word if ch.isalnum()).lower()


@lru_cache(maxsize=None)
def _names(which: str) -> frozenset:
    with gzip.open(_DATA / f"{which}.txt.gz", "rt", encoding="utf-8") as f:
        return frozenset(f.read().split())


def _is(which: str, word: str) -> bool:
    """Whether *word* (or, if hyphenated, all its parts) is in a name list."""
    if not word[:1].isupper():
        return False
    parts = [_norm(p) for p in word.split("-")]
    return all(p in _names(which) and p not in _NOT_PEOPLE for p in parts)


_CITY_STARTS = frozenset("st fort ft san santa port new mount mt lake".split())  # "ST LOUIS MO"


def _pair(given: str, surname: str) -> bool:
    if _is("given_names", given):
        return _is("surnames", surname) or (
            surname[:1].isupper() and _norm(surname) in _ALSO_SURNAMES
            and _norm(given) not in _PLACES)
    return given[:1].isupper() and _norm(given) in _ALSO_GIVEN and _is("surnames", surname)


def person_spans(text: str) -> list[tuple[int, int]]:
    """Spans such as "Maria T. Lopez", "ANA DE LA CRUZ" and "Lopez, Maria"."""
    words = list(_WORD_RE.finditer(text))
    spans, i = [], 0

    def gap(k: int) -> str:
        return text[words[k].end():words[k + 1].start()] if k + 1 < len(words) else "\n"

    def initial(k: int) -> bool:
        return len(words[k].group()) == 1 and words[k].group().isupper()

    while i < len(words) - 1:
        end = None
        first = words[i].group()
        in_city = i and gap(i - 1) in (" ", ". ") and _norm(words[i - 1].group()) in _CITY_STARTS
        if in_city:
            pass
        elif _is("given_names", first) or (first[:1].isupper() and _norm(first) in _ALSO_GIVEN):
            j = i + 1
            while (j < len(words) - 1 and j - i <= 3 and gap(j - 1) in (" ", "  ", ". ")
                   and (initial(j) or _norm(words[j].group()) in _PARTICLES
                        or (_is("given_names", words[j].group()) and gap(j) == " "
                            and _is("surnames", words[j + 1].group())))):
                j += 1
            end = next((k for k in range(j, i, -1) if gap(k - 1) in (" ", "  ", ". ")
                        and _pair(first, words[k].group())), None)
        elif _is("surnames", words[i].group()) and gap(i) == ", " \
                and _is("given_names", words[i + 1].group()):
            end = i + 1
            if gap(end) == " " and initial(end + 1):
                end += 1
        if end is None or (_norm(words[i].group()), _norm(words[i + 1].group())) in _COMPANIES:
            i += 1
            continue
        if gap(end) in (" ", ", ") and _norm(words[end + 1].group()) in _SUFFIXES:
            end += 1
        stop = words[end].end()
        spans.append((words[i].start(), stop))
        i = end + 1
    return spans


# Person-to-person payments name the other party: "ZELLE PAYMENT TO PRIYA NAIR".
_PAID_PERSON_RE = re.compile(
    r"(?i:\b(?:zelle|venmo|cash ?app)\b[^\n]{0,40}?\b(?:to|from))[ \t]+"
    r"([A-Z][\w'’.-]*(?:[ \t]+[A-Z][\w'’.-]*){0,3})"
)


def payment_spans(text: str) -> list[tuple[int, int]]:
    out = []
    for m in _PAID_PERSON_RE.finditer(text):
        end = m.start(1)
        for w in re.finditer(r"\S+", m.group(1)):
            if _norm(w.group()) in _NOT_PEOPLE or any(ch.isdigit() for ch in w.group()):
                break
            end = m.start(1) + w.end()
        if end > m.start(1):
            out.append((m.start(1), end))
    return out


class NameIndex:
    """Finds known names again, whatever their case, spacing or word order."""

    def __init__(self, phrases=()):
        self._by_first: dict[str, set[tuple[str, ...]]] = {}
        self.size = 0
        for phrase in phrases:
            self._add([_norm(w) for w in _WORD_RE.findall(phrase)])

    def _add(self, words) -> None:
        words = tuple(w for w in words if w)
        known = self._by_first.setdefault(words[0], set()) if words else None
        if words and words not in known:
            known.add(words)
            self.size += 1

    def learn(self, name: str) -> None:
        """Remember a full name.  Single words are too common to repeat."""
        words = [_norm(w) for w in _WORD_RE.findall(name)]
        core = [w for w in words if len(w) > 1 and w not in _SUFFIXES
                and w not in ("llc", "inc", "corp", "co", "ltd")]
        if len(core) < 2 or all(w in _NOT_PEOPLE for w in core):
            return
        self._add(words)
        self._add(core)
        if len(core) > 2 and len(core[-1]) <= 3:
            self._add(core[:-1])  # scans misread endings: "Blue Heron Design LLG"
        if len(core) == 2:
            self._add(core[::-1])

    def spans(self, text: str) -> list[tuple[int, int]]:
        if not self._by_first:
            return []
        words = [(m.start(), m.end(), _norm(m.group())) for m in _WORD_RE.finditer(text)]
        out = []
        for i, (start, _, first) in enumerate(words):
            for phrase in self._by_first.get(first, ()):
                part = words[i:i + len(phrase)]
                if tuple(w[2] for w in part) == phrase and all(
                    b[0] - a[1] <= 3 for a, b in zip(part, part[1:])
                ):
                    out.append((start, part[-1][1]))
        return out


# -- address blocks ----------------------------------------------------------

_CITY_RE = re.compile(r"[A-Za-z][A-Za-z.' -]*,?\s+[A-Z]{2}\.?,?\s+\d{5}(?:-?\d{4})?\b")
_ADDRESS_LINE_RE = re.compile(r"(?i)\s*(?:\d+\S*\s+\S|p\.?\s?o\.?\s?box|(?:apt|suite|ste|unit|floor|#)\b)")
_NOT_ADDRESSEE = NOT_NAMES | frozenset(
    "ally bank banking bill call capital chase citi citibank discover fargo fcu from jpmorgan mail "
    "page payable pnc questions remit return sent ship sold to truist union usaa visit write www".split()
)


def _addressee(text: str) -> bool:
    words = text.split()
    return (1 <= len(words) <= 7 and text.strip()[0].isupper() and ":" not in text
            and sum(ch.isalpha() for ch in text) >= 3 and not re.search(r"\d{3}", text)
            and not any(_norm(w) in _NOT_ADDRESSEE for w in words))


def addressees(cells) -> list:
    """Cells holding the names printed above a mailing address.

    Cells need ``x0``, ``y`` and ``h`` (position of the line and its height).
    """
    cells = sorted((c for c in cells if c.text.strip()), key=lambda c: c.y)

    def above(cell):
        near = [c for c in cells if 0.3 * cell.h < cell.y - c.y <= 2.2 * max(cell.h, c.h)
                and abs(c.x0 - cell.x0) <= 2 * cell.h]
        return near[-1] if near else None

    found = []
    for cell in cells:
        city = _CITY_RE.search(cell.text)
        if not city:
            continue
        line = cell if _ADDRESS_LINE_RE.match(cell.text) else above(cell)
        if line is None or not _ADDRESS_LINE_RE.match(line.text):
            continue
        line = above(line)
        if line is not None and _ADDRESS_LINE_RE.match(line.text):
            line = above(line)
        for _ in range(3):
            if line is None or not _addressee(line.text):
                break
            if line not in found:
                found.append(line)
            line = above(line)
    return found
