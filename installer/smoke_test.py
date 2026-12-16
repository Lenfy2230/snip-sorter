"""Run inside the bundled Python on the build machine: the app must load, paste and save."""
import os
import sys
import tempfile
from pathlib import Path

app_dir = sys.argv[1]
sys.path.insert(0, app_dir)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["SNIPSORTER_HOME"] = tempfile.mkdtemp()

from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from snipsorter import app as A, core, updater, winint  # noqa: E402,F401

qapp = QApplication([])
A.apply_dark_theme(qapp)
dest = Path(tempfile.mkdtemp())
s = core.Settings.load()
s.destinations = [core.Destination("Test", str(dest))]
s.last_destination = "Test"
w = A.MainWindow(s, winint.HotkeyManager(qapp))
w.show()
img = QImage(200, 100, QImage.Format_ARGB32)
img.fill(QColor("red"))
w.add_image(img)
res = w.save()
files = list(dest.iterdir())
print("saved:", [f.name for f in files])
assert res and len(files) == 1 and files[0].suffix == ".png"
assert winint.parse_hotkey("Ctrl+Alt+V")
w.quitting = True
w.settings.close_to_tray = False
w.items.clear()
w.close()
print("SMOKE TEST OK")
