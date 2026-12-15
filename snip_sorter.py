"""Snip Sorter launcher (this file is what PyInstaller builds into SnipSorter.exe)."""
import sys

from snipsorter.app import main

if __name__ == "__main__":
    sys.exit(main())
