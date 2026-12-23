"""Entry point for the packaged desktop executable.

PyInstaller needs a plain script (not a package module) as its entry point.
This launcher starts the GUI (or the CLI, with ``--cli``); keeping it here means relative imports inside
the ``redactor`` package still resolve normally.
"""

import sys

if sys.argv[1:2] == ["--cli"]:
    from redactor.cli import main as cli_main

    def main() -> int:
        return cli_main(sys.argv[2:])
else:
    from redactor.gui import main

if __name__ == "__main__":
    raise SystemExit(main())
