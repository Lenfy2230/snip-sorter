"""Opens Snip Sorter with no console window (used by the Start menu / desktop shortcut)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from snipsorter.app import main  # noqa: E402

sys.exit(main())
