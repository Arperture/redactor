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
    "isles alert ny mt fl tx nc nj nm nh nd nv ky wv wy ct dc ga ri tn vt wa ok chapel hospital "
    "january february march july september october november december bar bonus book bridge brothers burger camera carrier coffee contractor corner "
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
    "jack in", "peter piper", "frank pepe", "harry winston", "louis vuitton", "marc jacobs",
    "tory burch", "hugo boss", "martin marietta", "lockheed martin", "philip morris",
    "henry schein", "howard johnson", "j jill", "martha stewart", "tim hortons", "jenny craig",
    "jordan creek", "max mara", "mary washington", "gloria jeans", "elizabeth arden",
    "ruby tuesday", "stanley steemer", "paris france",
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


_STATES = (
    "alabama alaska arizona arkansas california carolina colorado connecticut dakota delaware florida "
    "georgia hawaii idaho illinois indiana iowa kansas kentucky louisiana maine maryland "
    "massachusetts michigan minnesota mississippi missouri montana nebraska nevada hampshire jersey "
    "mexico ohio oklahoma oregon pennsylvania rhode tennessee texas utah vermont virginia "
    "washington wisconsin wyoming"
)
# Words an English dictionary lacks that still aren't anyone's surname.
_NOT_SURNAMES = frozenset((
    _STATES + " amazon paypal venmo zelle walmart costco google apple uber lyft netflix spotify "
    "quickbooks intuit gusto stripe airbnb starbucks doordash grubhub instacart etsy ebay facebook "
    "fedex usps chipotle walgreens verizon comcast geico exxon chevron citgo sunoco hulu zoom "
    "dropbox microsoft adobe autopay autopmt online website email ecommerce debit payroll llp pllc "
    "bbq ymca ywca wifi atms savings checkcard bankcard mastercard amex"
).split())


def _is_word(word: str) -> bool:
    """Whether *word* is ordinary English, allowing for simple endings."""
    words = _names("words")
    return any(w in words for w in (
        word, word.removesuffix("s"), word.removesuffix("es"), word.removesuffix("ed"),
        word.removesuffix("ing"), word.removesuffix("ing") + "e", word.removesuffix("ies") + "y"))


def _unlisted_surname(given: str, surname: str) -> bool:
    """No list has every surname: "Roxanne Zellicks" is a person all the same."""
    first, last = _norm(given), _norm(surname)
    return (surname[:1].isupper() and 4 <= len(last) <= 13 and last.isalpha()
            and first not in _PLACES
            and (first in _names("common_given") or not _is_word(first))
            and last not in _NOT_PEOPLE and last not in _NOT_SURNAMES and not _is_word(last))


def _pair(given: str, surname: str) -> bool:
    if _is("given_names", given):
        return _is("surnames", surname) or _unlisted_surname(given, surname) or (
            surname[:1].isupper() and _norm(surname) in _ALSO_SURNAMES
            and _norm(given) not in _PLACES)
    return given[:1].isupper() and _norm(given) in _ALSO_GIVEN and _is("surnames", surname)


def _distinct(which: str, word: str) -> bool:
    """A listed name that can hardly be anything else, such as "Lopez"."""
    name = _norm(word)
    return len(word) >= 4 and _is(which, word.title()) and name not in _PLACES and (
        not _is_word(name) or (which == "given_names" and name in _names("common_given")))


# Letters only, so that "MARIA_LOPEZ", "LOPEZ-RENT" and "LOPEZ4417" come apart.
_NAME_PART_RE = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*")
_BETWEEN = frozenset((" ", "  ", "   ", ". ", ".", "-", "_", "*"))


def person_spans(text: str) -> list[tuple[int, int]]:
    """Spans such as "Maria T. Lopez", "ANA DE LA CRUZ" and "Lopez, Maria"."""
    words = list(_NAME_PART_RE.finditer(text))
    spans, i = [], 0

    def gap(k: int) -> str:
        return text[words[k].end():words[k + 1].start()] if k + 1 < len(words) else "\n"

    def initial(k: int) -> bool:
        return len(words[k].group()) == 1 and words[k].group().isupper()

    def full_name(i: int) -> int | None:
        """Index of the last word of a "Given [middle] Surname" at *i*."""
        first = words[i].group()
        if not (_is("given_names", first) or (first[:1].isupper() and _norm(first) in _ALSO_GIVEN)):
            return None
        j = i + 1
        while (j < len(words) - 1 and j - i <= 3 and gap(j - 1) in _BETWEEN
               and (initial(j) or _norm(words[j].group()) in _PARTICLES
                    or (_is("given_names", words[j].group()) and gap(j) in _BETWEEN
                        and _pair(words[j].group(), words[j + 1].group())))):
            j += 1
        for k in range(j, i, -1):
            if all(gap(n) in _BETWEEN for n in range(i, k)) and _pair(first, words[k].group()):
                if gap(k) == "-" and _is("surnames", words[k + 1].group()):
                    k += 1  # Smith-Jones
                return k
        return None

    def other_order(i: int) -> int | None:
        a, b = words[i].group(), words[i + 1].group()
        if gap(i) in (", ", ",") and _is("surnames", a) and _is("given_names", b):
            end = i + 1  # Lopez, Maria T
        elif gap(i) == " " and _distinct("surnames", a) and _distinct("given_names", b) \
                and a[0].isupper() == b[0].isupper():
            end = i + 1  # LOPEZ MARIA T
        elif gap(i) == " " and a.islower() and b.islower() \
                and _distinct("given_names", a) and _distinct("surnames", b):
            return i + 1  # maria lopez
        elif initial(i) and b[0].isupper() and (
                (gap(i) in (" ", ". ") and _distinct("surnames", b))
                or (gap(i) == ". " and i and gap(i - 1) == "." and _is("surnames", b))):
            return i + 1  # M. Lopez, J.P. Smith
        else:
            return None
        return end + 1 if gap(end) == " " and initial(end + 1) else end

    while i < len(words) - 1:
        end = None
        in_city = i and gap(i - 1) in (" ", ". ") and _norm(words[i - 1].group()) in _CITY_STARTS
        if not in_city and (_norm(words[i].group()), _norm(words[i + 1].group())) not in _COMPANIES:
            end = full_name(i)
            if end is None:
                end = other_order(i)
        if end is None:
            i += 1
            continue
        if gap(end) in (" ", ", ") and _norm(words[end + 1].group()) in _SUFFIXES:
            end += 1
        start = i
        # "JOHN & MARIA LOPEZ": the first of a couple, or "J.P. Smith"
        while start and (
            (re.fullmatch(r" (?:&|\+) ", gap(start - 1)) and _is("given_names", words[start - 1].group()))
            or (initial(start - 1) and gap(start - 1) in (".", ". "))
        ):
            start -= 1
        if start > 1 and _norm(words[start - 1].group()) == "and" \
                and gap(start - 1) == gap(start - 2) == " " \
                and _is("given_names", words[start - 2].group()):
            start -= 2
        spans.append((words[start].start(), words[end].end()))
        i = end + 1
    return spans


# Card statements head each person's section "ROXANNE ZELLICKS #1234: Transactions".
_CARD_OWNER_RE = re.compile(
    r"(?m)(?:^|(?<=\s))([A-Z][\w'’.-]*(?: [A-Z][\w'’.-]*){1,4}) ?#[xX*•]*\d{4}(?=:)")


def card_owner_spans(text: str) -> list[tuple[int, int]]:
    return [m.span(1) for m in _CARD_OWNER_RE.finditer(text)]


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
        # A surname on no list and in no dictionary is safe to hide on its own.
        if core[-1].isalpha() and len(core[-1]) >= 5 and core[0] in _names("given_names") and not (
                core[-1] in _names("surnames") or core[-1] in _NOT_SURNAMES or _is_word(core[-1])):
            self._add(core[-1:])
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

_CITY_RE = re.compile(
    r"[A-Za-z][A-Za-z.' -]*,?\s+(?:[A-Z]{2}\.?|(?i:" + _STATES.replace(" ", "|") + r")),?\s+\d{5}(?:-?\d{4})?\b"
    r"|^\s*[A-Za-z][A-Za-z.' -]*,?\s+[A-Z]{2}\s*$"  # the ZIP code may be a separate piece
)
_ADDRESS_LINE_RE = re.compile(r"(?i)\s*(?:(?!\d+/)\d+\S*\s+\S|(?:one|two|three|four|five|six|ten)\s+\S+\s+\S|p\.?\s?o\.?\s?box|(?:apt|suite|ste|unit|floor|#)\b)")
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
