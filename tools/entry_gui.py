"""PyInstaller entry for the GUI build (see entry_cli.py for why it exists)."""
from seerpet.ui.app import main

if __name__ == "__main__":
    raise SystemExit(main())
