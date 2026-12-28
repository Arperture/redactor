# Redactor

**A desktop app that redacts personal information from documents — 100% offline.**

Drop in PDFs, images, Word and Excel files, bank downloads, or a whole `.zip`, and
Redactor blacks out (or blurs) Social Security numbers, tax IDs, credit/debit card
numbers, bank account and routing numbers, names, emails, and phone numbers — **so you can share
or upload a document without leaking the sensitive parts.**

Nothing is sent anywhere. All detection and redaction happens locally on your
computer; the app makes no network calls.

![Redactor window](packaging/screenshot.png)

---

## Why this is *real* redaction

Drawing a black rectangle over text in a PDF viewer does **not** remove the text —
anyone can copy it out or extract it from the file. Redactor removes the underlying
data:

- **PDFs** use true redaction annotations that delete the underlying characters
  (and blank overlapping image pixels), so the redacted text is *gone*, not hidden.
- **Word / text files** have the sensitive characters physically replaced with
  block glyphs (`█`).
- **Excel copies** hold values only: formulas become their last result, and charts,
  pictures, pivot tables and macros are left out because they can hide copies of the
  data. The copy is always saved as `.xlsx`.
- **Word files** can hold pictures, tracked changes, comments and footnotes that are not
  checked; the log says so when a file has any.
- **Images / scans** have the pixels painted over (or pixelated + blurred).

There's an automated test that redacts a document and then re-extracts its text to
prove the SSN/account/card values are no longer present.

By default the **last four digits** of SSNs and card/account numbers are kept
visible (handy for identifying a statement) — you can turn that off to redact the
full value.

## What it detects

| Category | On by default | Notes |
|---|---|---|
| Social Security numbers | ✅ | `NNN-NN-NNNN`; invalid ranges filtered out |
| Tax IDs (EIN, ITIN) | ✅ | `NN-NNNNNNN`, or nine digits after a tax-ID label |
| Credit / debit cards | ✅ | 13–19 digits, validated with the Luhn checksum |
| Bank routing numbers | ✅ | 9-digit ABA, checksum-validated; needs a label, or the number line of a check |
| IBAN account numbers | ✅ | international bank account numbers |
| Account numbers | ✅ | digit runs near an "account"/"acct" label, or on the number line of a check |
| Email addresses | ✅ | |
| Phone numbers | ✅ | North-American formats |
| IP addresses | ⬜ | off by default (noisy) |
| Mailing addresses | ⬜ | street lines, "City, ST ZIP", PO boxes |
| Person names | ✅ | statements, memos, labels and name columns |
| **Custom pattern** | — | add your own regex for anything else |

Detection is tuned for **precision** (few false positives): a bare 9-digit number
with no separators or context is *not* flagged as an SSN, for example. Turn on
"aggressive account detection" if you'd rather over-redact.

### Tables and columns

In CSV, Excel, Word, PDF, scanned and plain-text tables, a value is judged by its
heading: a bare `000123456789` is hidden under "Account Number", and everyone under
"Employee" is hidden. Headings carry over to later pages of a PDF. A column with no
heading, or an unusual one, is only checked value by value.

### Names & addresses

Names are on by default. Addresses are **opt-in** (tick them in the app).

- **People** are recognised from name lists that ship with the app ("ZELLE PAYMENT TO MARIA
  LOPEZ"), from labels ("Account holder: …"), from titles ("Dr. Chen") and in name columns.
- **Statement headings**: the person or business printed above a mailing address.
- **Repeats**: a full name found once in a document is hidden everywhere in it.
- **Always hide**: type a client's business name, or any name that gets missed, in the app
  (or use `--hide "Blue Heron"`).

A first or last name on its own is usually missed, and so are some unusual names without a label. A
company named after a person may be hidden by mistake.

**Full NER** — developers can add a language model to catch more names in sentences:

  ```bash
  pip install -e ".[nlp]"
  python -m spacy download en_core_web_sm
  ```

  NER maximises recall and therefore **errs toward over-redaction** — it may black out
  the occasional title-case heading. Pass `--no-nlp` (CLI) to leave it out.
  `redactor --list-types` shows whether the NER model is active.

## Supported files

`.pdf` · `.docx` · `.xlsx` `.xlsm` · `.csv` `.tsv` `.txt` `.md` `.json` `.log` ·
`.qbo` `.ofx` `.qfx` `.iif` (bank and QuickBooks downloads) · `.png` `.jpg` `.tiff`
`.bmp` `.gif` `.webp` · `.zip` (processed recursively)

---

## Install on a Mac

1. Download `Redactor-macOS-arm64.dmg` from the
   [latest release](https://github.com/Arperture/redactor/releases/latest) (Macs with
   an M1 chip or newer) and double-click it.
2. Drag **Redactor** onto **Applications**, then open it from there.
3. The app is not signed with Apple yet, so macOS blocks it the first time. Click
   **Done**, then open **System Settings → Privacy & Security** and click
   **Open Anyway**.

## Run it

### Option A — build the desktop app (the user needs no Python)

Build a standalone executable with [PyInstaller](https://pyinstaller.org):

```bash
pip install -e .[build]
python build.py            # or: pyinstaller packaging/redactor.spec
```

The app appears in `dist/` — `Redactor.exe` (Windows), `Redactor.app` (macOS), or a
`Redactor` binary (Linux). PyInstaller is **not** a cross-compiler: build on the OS
you want to ship for. See [`packaging/build.md`](packaging/build.md) for details.

### Option B — run from Python

```bash
pip install -e .          # installs the core dependencies
redactor-gui              # launch the desktop GUI
```

### Option C — command line

```bash
redactor statement.pdf                       # writes statement_redacted.pdf beside it
redactor ./inbox -o ./clean                  # redact a whole folder
redactor archive.zip --types ssn,credit_card # only these categories
redactor scan.png --mode blur                # pixelate/blur instead of black boxes
redactor doc.pdf --no-keep-last4             # hide the last 4 digits too
redactor notes.txt --pattern "case_id=CASE-\d{5}"   # add a custom pattern
redactor --list-types                        # show all categories
```

Exit status is non-zero if any file failed, so it's script-friendly.

---

## Images & scanned PDFs (optional OCR)

The packaged macOS app includes Tesseract, so scans work out of the box. Elsewhere,
redacting text inside images or scanned PDFs needs OCR. Install
[Tesseract](https://tesseract-ocr.github.io/tessdoc/Installation.html) and the
Python binding:

```bash
pip install -e .[ocr]
# then install the Tesseract engine:
#   macOS:          brew install tesseract
#   Debian/Ubuntu:  sudo apt install tesseract-ocr
#   Windows:        https://github.com/UB-Mannheim/tesseract/wiki
```

Without OCR, text PDFs / Word / text files still redact perfectly; image-only pages
are reported as errors and **no copy is saved**, so nothing unread is ever labelled redacted. The `--ocr` option
controls this: `auto` (default, OCR only image-only pages), `always` (OCR every
page — safest for hidden image text, but rasterizes the output), or `never`.

## Options at a glance

| GUI control / CLI flag | What it does |
|---|---|
| Category checkboxes / `--types`, `--all-types` | choose what to redact |
| Black box vs Blur / `--mode box\|blur` | solid fill (irreversible) or pixelate+blur |
| Keep last 4 digits / `--no-keep-last4` | keep or hide the trailing 4 digits |
| Aggressive accounts / `--aggressive-accounts` | flag long digit runs without a keyword |
| Strip metadata / `--no-strip-metadata` | remove author/title/etc. from outputs |
| Custom pattern / `--pattern NAME=REGEX` | redact anything matching your regex |
| Output folder / `-o` | where to write (default: beside each input) |

## Responsible use

Automated detection is a strong first pass, **not a guarantee**. Always eyeball the
output before sharing anything truly sensitive — unusual formatting, handwriting, or
data types the tool doesn't know about can slip through. Prefer **black box** over
blur for anything high-stakes (blur/pixelation can sometimes be partially reversed).

## Development

```bash
pip install -e .[dev]
pytest                    # runs the full suite (image tests skip without Tesseract)
```

Layout:

```
redactor/
  detectors.py      # PI pattern detection (regex, Luhn/ABA checks, custom regex)
  text_redactor.py  # plain text / .txt
  pdf_redactor.py   # PDF — true text removal + scanned-page OCR
  image_redactor.py # images — box or blur, OCR-driven
  docx_redactor.py  # Word documents
  archive.py        # .zip (recursive, zip-slip / zip-bomb guards)
  tables.py         # column headings -> what each cell holds
  xlsx_redactor.py  # Excel workbooks
  pipeline.py       # format dispatch + batch/directory orchestration
  config.py         # one settings object shared by GUI & CLI
  cli.py            # command-line interface
  gui.py            # Tkinter desktop GUI
  ocr.py            # optional Tesseract wrapper
```

## License

MIT — see [`LICENSE`](LICENSE).
