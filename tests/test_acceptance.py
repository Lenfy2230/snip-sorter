"""Acceptance tests for Snip Sorter, run headless (QT_QPA_PLATFORM=offscreen).
They drive the real MainWindow: real clipboard changes, real key presses, real drop events."""
import hashlib
import os
import re
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl, QEvent  # noqa: E402
from PySide6.QtGui import QColor, QDropEvent, QImage, QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from snipsorter import app as A, core, winint  # noqa: E402
from snipsorter.core import Destination, Settings  # noqa: E402


def pump(ms=50):
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents()
        time.sleep(0.005)


def snip(color, w=320, h=200, mark=0):
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(QColor(color))
    for x in range(mark):                      # make images unique even with the same colour
        img.setPixelColor(x, 0, QColor("white"))
    return img


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "appdata"
    monkeypatch.setenv("SNIPSORTER_HOME", str(home))
    dests = {n: tmp_path / n for n in ("lobby", "A", "B")}
    for d in dests.values():
        d.mkdir()
    s = Settings.load()
    s.destinations = [Destination("Lobby refs", str(dests["lobby"])),
                      Destination("Dest A", str(dests["A"])), Destination("Dest B", str(dests["B"]))]
    s.last_destination = "Lobby refs"
    s.save()
    win = A.MainWindow(Settings.load(), winint.HotkeyManager(app))
    win.asked, win.errors = [], []
    win.ask = lambda t, x: (win.asked.append(x), True)[1]
    win.error = lambda t, x: win.errors.append(x)
    win.show()
    win.activateWindow()
    pump()
    yield win, dests, tmp_path
    win.quitting = True
    win.settings.close_to_tray = False
    win.items.clear()
    win.close()
    pump()


def select_dest(win, name):
    win.dest_combo.setCurrentIndex(win.dest_combo.findData(name))
    pump()


def press_ctrl_v(win):
    target = QApplication.focusWidget() or win.view
    QApplication.sendEvent(target, QKeyEvent(QEvent.KeyPress, Qt.Key_V, Qt.ControlModifier, "v"))
    pump()


# ---------------------------------------------------------------- 1
def test1_paste_three_and_save(env):
    win, dests, _ = env
    win.view.setFocus()
    for i, col in enumerate(("red", "green", "blue")):
        QApplication.clipboard().setImage(snip(col))
        pump()
        press_ctrl_v(win)                      # real Ctrl+V key event through the app event filter
    assert len(win.items) == 3
    assert win.count_label.text().startswith("3 images in batch")
    assert win.save_btn.text() == "Save 3 images to Lobby refs"
    res = win.save()
    files = sorted(dests["lobby"].iterdir())
    names = [f.name for f in files]
    assert len(files) == 3
    for n, f in enumerate(files, 1):
        assert re.fullmatch(rf"Lobby refs_\d{{8}}_\d{{6}}_{n}\.png", f.name), names
        img = QImage(str(f))
        assert not img.isNull() and img.width() == 320
    assert QImage(str(files[0])).pixelColor(10, 10) == QColor("red")
    assert len(win.items) == 0
    assert "Saved 3 images to Lobby refs" in win.msg.label.text()
    assert win.msg.open_btn.isVisibleTo(win) and win.msg.folder == dests["lobby"]
    assert res and not res.failed


def test1b_ctrl_v_in_prefix_box(env):
    win, dests, _ = env
    win.prefix.setFocus()
    QApplication.clipboard().setText("petsim-hub")
    pump()
    press_ctrl_v(win)                          # text paste goes into the box, not the batch
    assert len(win.items) == 0
    QApplication.clipboard().setImage(snip("red"))
    pump()
    press_ctrl_v(win)                          # an image on the clipboard is added even from the box
    assert len(win.items) == 1


def test1c_empty_clipboard_message(env):
    win, *_ = env
    QApplication.clipboard().clear()
    pump()
    assert win.paste_from_clipboard() is False
    assert "doesn't contain an image" in win.msg.label.text()
    assert len(win.items) == 0


# ---------------------------------------------------------------- 2
def test2_auto_add_five_no_duplicates(env):
    win, *_ = env
    QApplication.clipboard().setImage(snip("gray"))       # already on clipboard before turning on
    pump(300)
    win.auto_cb.setChecked(True)
    pump(300)
    assert len(win.items) == 0
    for i in range(5):
        img = snip("orange", mark=i + 1)
        QApplication.clipboard().setImage(img)
        pump(30)
        QApplication.clipboard().setImage(img)            # the same snip announced twice
        pump(400)
    assert len(win.items) == 5
    QApplication.clipboard().setImage(snip("orange", mark=3))   # re-copy of snip #3 → skipped
    pump(400)
    assert len(win.items) == 5
    assert "duplicate" in win.msg.label.text().lower()
    win.auto_cb.setChecked(False)
    QApplication.clipboard().setImage(snip("purple"))
    pump(400)
    assert len(win.items) == 5                            # off → nothing added
    assert Settings.load().auto_add is False


# ---------------------------------------------------------------- 3
def make_drop_sources(tmp):
    src = tmp / "src"
    (src / "folder").mkdir(parents=True)
    jpgs = []
    for i in range(4):
        p = src / f"photo{i}.jpg"
        snip("teal", 64, 48, mark=i + 1).save(str(p), "JPG")
        jpgs.append(p)
    pngs = []
    for i in range(6):
        p = src / "folder" / f"shot{i}.png"
        snip("navy", 50, 40, mark=i + 1).save(str(p), "PNG")
        pngs.append(p)
    (src / "folder" / "notes.txt").write_text("not an image")
    old = time.time() - 86400 * 30
    for p in jpgs + pngs:
        os.utime(p, (old, old))
    return src, jpgs, pngs


def drop(widget, paths):
    md = QMimeData()
    md.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    pos = QPointF(widget.width() / 2, widget.height() / 2)
    for t in (QEvent.DragEnter, QEvent.DragMove):
        from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent
        cls = QDragEnterEvent if t == QEvent.DragEnter else QDragMoveEvent
        ev = cls(pos.toPoint(), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(widget, ev)
        assert ev.isAccepted()
    ev = QDropEvent(pos, Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(widget, ev)
    pump(500)


def test3_drag_files_and_folder(env):
    win, dests, tmp = env
    src, jpgs, pngs = make_drop_sources(tmp)
    before = {p: (sha(p), p.stat().st_mtime, p.stat().st_size) for p in jpgs + pngs}
    drop(win.view.viewport(), jpgs + [src / "folder"])
    assert len(win.items) == 10
    QThreadPool = A.QThreadPool
    QThreadPool.globalInstance().waitForDone(5000)
    pump(200)
    assert all(it.thumb_src is not None and not it.thumb_src.isNull() for it in win.items.values())
    res = win.save()
    out = sorted(dests["lobby"].iterdir())
    assert len(out) == 10 and not res.failed
    assert sorted(f.suffix for f in out) == [".jpg"] * 4 + [".png"] * 6
    out_hashes = {sha(f) for f in out}
    for p, (h, m, sz) in before.items():
        assert p.exists() and sha(p) == h and p.stat().st_mtime == m and p.stat().st_size == sz
        assert h in out_hashes                       # byte-for-byte copy
    assert (src / "folder" / "notes.txt").exists()


# ---------------------------------------------------------------- 4
def test4_split_selected(env):
    win, dests, _ = env
    for i in range(5):
        win.add_image(snip("yellow", mark=i + 1))
    select_dest(win, "Dest A")
    win.view.item(1).setSelected(True)
    win.view.item(3).setSelected(True)
    pump()
    assert win.save_sel_btn.text() == "Save selected (2) to Dest A"
    win.save(selected_only=True)
    assert len(list(dests["A"].iterdir())) == 2
    assert len(win.items) == 3
    labels = [win.view.item(i).text() for i in range(win.view.count())]
    assert labels == ["Snip 1", "Snip 3", "Snip 5"]
    select_dest(win, "Dest B")
    win.save()
    assert len(list(dests["B"].iterdir())) == 3
    assert len(list(dests["lobby"].iterdir())) == 0
    assert len(win.items) == 0
    # the right pixels went to the right place: snip 2 had 2 white marker pixels
    marks = sorted(sum(1 for x in range(10) if QImage(str(f)).pixelColor(x, 0) == QColor("white"))
                   for f in dests["A"].iterdir())
    assert marks == [2, 4]


# ---------------------------------------------------------------- 5
def test5_never_overwrite(env):
    win, dests, _ = env
    win.settings.pattern = "{destination-name}_{n}.png"
    existing = dests["lobby"] / "Lobby refs_1.png"
    existing.write_bytes(b"precious")
    for round_ in range(2):
        win.add_image(snip("red", mark=round_ + 1))
        win.add_image(snip("blue", mark=round_ + 1))
        win.save()
    names = sorted(f.name for f in dests["lobby"].iterdir())
    assert names == ["Lobby refs_1.png", "Lobby refs_1_2.png", "Lobby refs_1_3.png",
                     "Lobby refs_2.png", "Lobby refs_2_2.png"]
    assert existing.read_bytes() == b"precious"


# ---------------------------------------------------------------- 6
def test6_undo_last_save(env):
    win, dests, _ = env
    keep = dests["lobby"] / "unrelated.png"
    keep.write_bytes(b"x")
    for i in range(4):
        win.add_image(snip("green", mark=i + 1))
    win.view.item(0).setSelected(True)
    win.save(selected_only=True)                      # first save (1 file)
    first = set(dests["lobby"].iterdir())
    win.save()                                        # last save (3 files)
    assert len(list(dests["lobby"].iterdir())) == 5
    assert win.undo_btn.isEnabled()
    win.undo_last_save()
    assert set(dests["lobby"].iterdir()) == first     # only the last save's files are gone
    assert keep.exists()
    assert len(win.items) == 3
    assert [win.view.item(i).text() for i in range(3)] == ["Snip 2", "Snip 3", "Snip 4"]
    assert not win.undo_btn.isEnabled()
    # the images are still fully there — they can be saved again
    win.save()
    assert len(list(dests["lobby"].iterdir())) == 5


def test6b_undo_leaves_changed_files(env):
    win, dests, _ = env
    win.add_image(snip("red"))
    win.add_image(snip("blue"))
    res = win.save()
    changed = res.created[0].path
    changed.write_bytes(b"edited by the user afterwards")
    win.undo_last_save()
    assert changed.exists()
    assert not res.created[1].path.exists()
    assert len(win.items) == 1


# ---------------------------------------------------------------- 7
def test7_settings_persist(env):
    win, dests, tmp = env
    new = tmp / "newdest"
    new.mkdir()
    win.add_destination_value(Destination("Pet sim hub", str(new)))
    select_dest(win, "Dest B")
    win.close()
    s = Settings.load()
    assert [d.name for d in s.destinations] == ["Lobby refs", "Dest A", "Dest B", "Pet sim hub"]
    assert s.last_destination == "Dest B"
    win2 = A.MainWindow(s, None)
    assert win2.current_destination().name == "Dest B"
    assert win2.dest_combo.count() == 4
    assert (Path(os.environ["SNIPSORTER_HOME"]) / "settings.json").exists()
    win2.quitting = True
    win2.settings.close_to_tray = False
    win2.close()


# ---------------------------------------------------------------- errors
def test_missing_folder_is_offered_and_created(env):
    win, dests, tmp = env
    gone = tmp / "gone" / "deeper"
    win.add_destination_value(Destination("Gone", str(gone)))
    win.add_image(snip("red"))
    win.save()
    assert any("doesn't exist" in a for a in win.asked)
    assert gone.is_dir() and len(list(gone.iterdir())) == 1


def test_missing_folder_declined_keeps_batch(env):
    win, dests, tmp = env
    win.add_destination_value(Destination("Gone", str(tmp / "nope")))
    win.ask = lambda t, x: False
    win.add_image(snip("red"))
    assert win.save() is None
    assert len(win.items) == 1 and not (tmp / "nope").exists()


def test_destination_is_a_file(env):
    win, dests, tmp = env
    f = tmp / "afile"
    f.write_text("x")
    win.add_destination_value(Destination("File", str(f)))
    win.add_image(snip("red"))
    win.save()
    assert win.errors and "not a folder" in win.errors[-1]
    assert len(win.items) == 1


def test_source_deleted_before_save(env):
    win, dests, tmp = env
    src, jpgs, pngs = make_drop_sources(tmp)
    win.add_paths([str(jpgs[0]), str(jpgs[1])])
    jpgs[0].unlink()
    win.save()
    assert len(list(dests["lobby"].iterdir())) == 1
    assert len(win.items) == 1 and "gone" in win.errors[-1]


def test_permission_error_is_plain(tmp_path, monkeypatch):
    d = Destination("Locked", str(tmp_path))
    real_open = open

    def fake_open(path, mode="r", *a, **k):
        if "x" in mode:
            raise PermissionError(13, "Access is denied")
        return real_open(path, mode, *a, **k)
    monkeypatch.setattr("builtins.open", fake_open)

    class It:
        kind, ext, original_stem = "image", ".png", "s"

        def write_to(self, fh):
            fh.write(b"x")
    res = core.save_items([It(), It(), It()], d, core.DEFAULT_PATTERN)
    assert len(res.failed) == 3 and not res.created
    assert "no permission" in res.failed[0][1]


def test_broken_settings_file(tmp_path, monkeypatch):
    monkeypatch.setenv("SNIPSORTER_HOME", str(tmp_path))
    (tmp_path / "settings.json").write_text("{not json")
    s = Settings.load()
    assert s.destinations == [] and "couldn't be read" in s.load_warning
    assert list(tmp_path.glob("settings.broken-*.json"))


# ---------------------------------------------------------------- naming & hotkey
def test_naming():
    from datetime import datetime
    when = datetime(2026, 12, 15, 22, 37, 5)
    r = core.render_name
    assert r(core.DEFAULT_PATTERN, "Lobby refs", "", 3, when, "x", ".png") == "Lobby refs_20261215_223705_3.png"
    assert r(core.DEFAULT_PATTERN, "Lobby refs", "petsim-hub", 1, when, "x", ".jpg") == \
        "petsim-hub_Lobby refs_20261215_223705_1.jpg"
    assert r("{prefix}-{n}-{yyyy-MM-dd}", "D", "pre", 2, when, "x", ".png") == "pre-2-2026-12-15.png"
    assert r("{original-name}_{n}.png", "D", "", 1, when, "photo", ".webp") == "photo_1.webp"
    assert r("a:b/c?_{n}.png", "D", "", 1, when, "x", ".png") == "a_b_c_1.png"
    assert r("{destination-name}.png", "CON", "", 1, when, "x", ".png") == "_CON.png"


def test_hotkey_parse():
    assert winint.parse_hotkey("Ctrl+Alt+V") == (winint.MOD_CONTROL | winint.MOD_ALT, ord("V"))
    assert winint.parse_hotkey("Shift+F9") == (winint.MOD_SHIFT, 0x78)
    assert winint.parse_hotkey("F8") == (0, 0x77)
    assert winint.parse_hotkey("Meta+Shift+S") == (winint.MOD_WIN | winint.MOD_SHIFT, ord("S"))
    with pytest.raises(ValueError):
        winint.parse_hotkey("V")


def test_hotkey_change_via_settings(env):
    win, *_ = env
    win.apply_settings({"pattern": "{n}.png", "hotkey": "Ctrl+Shift+F7", "thumb_size": 240,
                        "start_with_windows": False, "close_to_tray": True})
    s = Settings.load()
    assert s.hotkey == "Ctrl+Shift+F7" and s.pattern == "{n}.png" and s.thumb_size == 240
