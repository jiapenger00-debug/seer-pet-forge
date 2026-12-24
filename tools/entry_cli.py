"""PyInstaller entry for the console build.

PyInstaller runs the entry script as a top-level module, so a package module
using `from . import ...` dies with "attempted relative import with no known
parent package". Absolute imports from the package work.
"""
from seerpet.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
