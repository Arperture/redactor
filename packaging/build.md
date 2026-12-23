# Building the desktop executable

Redactor packages into a single standalone application with
[PyInstaller](https://pyinstaller.org). End users then don't need Python installed.

> **PyInstaller cannot cross-compile.** To ship a Windows `.exe` you must build on
> Windows; for a macOS `.app`, build on macOS; for a Linux binary, build on Linux.
> Use a CI matrix (e.g. GitHub Actions with `windows-latest`, `macos-latest`,
> `ubuntu-latest`) if you need all three.

## Steps (any OS)

```bash
# 1. From the repository root, install the app plus build tooling.
pip install -e .[build]

# 2. Build.
python build.py
#    (equivalent to: pyinstaller packaging/redactor.spec)

# 3. The result is in dist/
#      Windows: dist/Redactor.exe
#      macOS:   dist/Redactor.app
#      Linux:   dist/Redactor
```

## Including OCR in the build

OCR (for images and scanned PDFs) relies on the external **Tesseract** engine,
which is a separate native program. On macOS, run
`python packaging/vendor_tesseract.py` before `build.py` to include it in the app;
on Windows and Linux it is *not* bundled.

- If you want the built app to support image/scan redaction, install the OCR extra
  before building so the `pytesseract` binding is included:
  ```bash
  pip install -e .[build,ocr]
  python build.py
  ```
- If it isn't bundled, each end user must install Tesseract. Without it, the app
  still redacts text-based files, and refuses to save copies of scans or images.

## Platform notes

### Windows
- Build inside the same Python environment you tested with.
- To add an icon: put an `.ico` file somewhere and set `icon="path/to/app.ico"` in
  `packaging/redactor.spec`.
- SmartScreen may warn about an unsigned executable. Sign it with a code-signing
  certificate for distribution.

### macOS
- The spec produces `Redactor.app`. Turn it into a drag-to-install DMG with
  `pip install dmgbuild && python packaging/make_dmg.py release/Redactor.dmg`.
- The icon and DMG background come from `packaging/make_artwork.py`.
- For distribution outside your own machine you'll
  want to codesign and notarize it, otherwise Gatekeeper blocks it.

### Linux
- The output is a single binary. Tkinter must be available in the build Python
  (`sudo apt install python3-tk` on Debian/Ubuntu).
- Consider shipping a `.desktop` launcher alongside the binary.

## Troubleshooting

- **`ModuleNotFoundError` at runtime** — add the missing module to `hiddenimports`
  in `packaging/redactor.spec`.
- **GUI fails to start / "no display"** — the GUI needs a desktop session; on a
  headless machine use the CLI (`redactor ...`) instead.
- **Antivirus flags the binary** — a known PyInstaller false-positive; code-signing
  and/or `--upx-exclude` can help. You can also disable UPX by editing the spec.
- **Large binary** — PyMuPDF and Pillow are sizeable. That's expected for a
  self-contained app; a one-dir build (`console`/`onefile` variants) can start
  faster than one-file.
