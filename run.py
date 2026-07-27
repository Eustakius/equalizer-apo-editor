"""Entry point for the packaged build and for running from a source checkout.

`python -m apoeditor` works too, but PyInstaller executes its entry script as a
top-level module rather than as part of a package, which breaks the relative
imports inside apoeditor/__main__.py. This module imports absolutely, so the
same file works both ways.
"""

import sys

from apoeditor.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
