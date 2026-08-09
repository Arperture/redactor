"""Entry point for the packaged desktop executable.

PyInstaller needs a plain script (not a package module) as its entry point.
This launcher just starts the GUI; keeping it here means relative imports inside
the ``redactor`` package still resolve normally.
"""

from redactor.gui import main

if __name__ == "__main__":
    raise SystemExit(main())
