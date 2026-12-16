"""Snip Sorter — paste screenshots into a batch and save them to a folder in one click."""
from __future__ import annotations

import hashlib
import logging
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (QBuffer, QEvent, QIODevice, QObject, QRect, QRunnable, QSize, Qt,
                            QThread, QThreadPool, QTimer, Signal)
from PySide6.QtGui import (QAction, QColor, QFont, QIcon, QImage, QImageReader, QKeySequence,
                           QLinearGradient, QPainter, QPainterPath, QPalette, QPen, QPixmap, QShortcut)
from PySide6.QtWidgets import (QAbstractItemView, QAbstractSpinBox, QApplication, QCheckBox, QComboBox,
                               QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
                               QKeySequenceEdit, QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem,
                               QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
                               QSlider, QSystemTrayIcon, QVBoxLayout, QWidget)

from . import core, updater as U, winint
from .version import VERSION
from .core import IMAGE_EXTS, Destination, SaveError, Settings

log = logging.getLogger("snipsorter")
ACCENT = "#4c8dff"
TILE_BG = QColor("#16181d")
MAX_THUMB_SRC = 400      # px — thumbnails are kept at this size and rescaled for the grid


# ------------------------------------------------------------------ icon
def make_app_icon() -> QIcon:
    icon = QIcon()
    for s in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        icon.addPixmap(QPixmap.fromImage(render_icon_image(s)))
    return icon


def render_icon_image(s: int) -> QImage:
    img = QImage(s, s, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    r = s * 0.22
    path = QPainterPath()
    path.addRoundedRect(0.5, 0.5, s - 1, s - 1, r, r)
    g = QLinearGradient(0, 0, s, s)
    g.setColorAt(0, QColor("#5b9bff"))
    g.setColorAt(1, QColor("#7c4dff"))
    p.fillPath(path, g)
    # three stacked "snips"
    for i, (dx, dy, a) in enumerate(((0.30, 0.20, 110), (0.22, 0.30, 170), (0.14, 0.40, 255))):
        rect = QRect(int(s * dx), int(s * dy), int(s * 0.52), int(s * 0.40))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, a))
        p.drawRoundedRect(rect, s * 0.05, s * 0.05)
    # scissors-ish dashed corner on the front card
    if s >= 32:
        pen = QPen(QColor("#7c4dff"), max(1.0, s / 32))
        pen.setStyle(Qt.DashLine)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        f = QRect(int(s * 0.14), int(s * 0.40), int(s * 0.52), int(s * 0.40)).adjusted(
            int(s * .06), int(s * .06), -int(s * .06), -int(s * .06))
        p.drawRect(f)
    p.end()
    return img


DARK_QSS = f"""
QWidget {{ font-size: 10pt; }}
QMainWindow, QDialog {{ background: #1e2027; }}
QLabel#muted {{ color: #9aa3b2; }}
QLabel#warn {{ color: #ff8a80; }}
QLabel#count {{ font-size: 11pt; font-weight: 600; }}
QLineEdit, QComboBox, QKeySequenceEdit, QPlainTextEdit {{
    background: #2a2d36; border: 1px solid #3a3e4a; border-radius: 6px; padding: 5px 8px; color: #e8eaf0;
    selection-background-color: {ACCENT}; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
QComboBox QAbstractItemView {{ background: #2a2d36; border: 1px solid #3a3e4a; selection-background-color: {ACCENT}; }}
QPushButton {{ background: #2f333e; border: 1px solid #3f4452; border-radius: 6px; padding: 6px 14px; color: #e8eaf0; }}
QPushButton:hover {{ background: #383d4a; }}
QPushButton:pressed {{ background: #262932; }}
QPushButton:disabled {{ color: #6b7180; background: #262830; border-color: #30333c; }}
QPushButton#primary {{ background: {ACCENT}; border: none; color: white; font-weight: 600; padding: 9px 20px; font-size: 11pt; }}
QPushButton#primary:hover {{ background: #6aa0ff; }}
QPushButton#primary:disabled {{ background: #2b3a57; color: #8796b3; }}
QPushButton#link {{ background: transparent; border: none; color: #8fb6ff; padding: 2px 6px; text-decoration: underline; }}
QListWidget#batch {{ background: #16181d; border: 1px solid #2c2f38; border-radius: 10px; padding: 8px; color: #cfd5e1; }}
QListWidget#batch[dragging="true"] {{ border: 2px dashed {ACCENT}; }}
QListWidget#batch::item {{ border-radius: 8px; padding: 4px; }}
QListWidget#batch::item:selected {{ background: rgba(76,141,255,0.30); border: 2px solid {ACCENT}; }}
QListWidget#batch::item:hover:!selected {{ background: rgba(255,255,255,0.05); }}
QFrame#msgbar {{ border-radius: 8px; padding: 2px; }}
QFrame#msgbar[kind="ok"] {{ background: #1f3a2b; border: 1px solid #2f6b47; }}
QFrame#msgbar[kind="error"] {{ background: #3d2224; border: 1px solid #7a3439; }}
QFrame#msgbar[kind="info"] {{ background: #232b3d; border: 1px solid #34456b; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid #6b7180; border-radius: 4px; background: #2a2d36; }}
QCheckBox::indicator:hover {{ border-color: {ACCENT}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QToolTip {{ background: #2a2d36; color: #e8eaf0; border: 1px solid #3a3e4a; }}
"""


def apply_dark_theme(app: QApplication):
    app.setStyle("Fusion")
    pal = QPalette()
    c = {
        QPalette.Window: "#1e2027", QPalette.WindowText: "#e8eaf0", QPalette.Base: "#2a2d36",
        QPalette.AlternateBase: "#252830", QPalette.ToolTipBase: "#2a2d36", QPalette.ToolTipText: "#e8eaf0",
        QPalette.Text: "#e8eaf0", QPalette.Button: "#2f333e", QPalette.ButtonText: "#e8eaf0",
        QPalette.BrightText: "#ffffff", QPalette.Highlight: ACCENT, QPalette.HighlightedText: "#ffffff",
        QPalette.Link: "#8fb6ff", QPalette.PlaceholderText: "#7c8494",
    }
    for role, col in c.items():
        pal.setColor(role, QColor(col))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor("#6b7180"))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#6b7180"))
    app.setPalette(pal)
    app.setStyleSheet(DARK_QSS)


# ------------------------------------------------------------------ batch items
def image_hash(img: QImage) -> str:
    im = img.convertToFormat(QImage.Format_ARGB32)
    h = hashlib.sha1(f"{im.width()}x{im.height()}".encode())
    h.update(im.constBits())
    return h.hexdigest()


def fit(img: QImage, box: int) -> QImage:
    if img.isNull() or (img.width() <= box and img.height() <= box):
        return img
    return img.scaled(box, box, Qt.KeepAspectRatio, Qt.SmoothTransformation)


class BatchItem:
    _next_id = 1

    def __init__(self, kind: str, image: QImage | None = None, source: Path | None = None, label: str = ""):
        self.id = BatchItem._next_id
        BatchItem._next_id += 1
        self.kind = kind                      # "image" (pasted, saved as PNG) or "file" (copied as-is)
        self.image = image
        self.source = Path(source) if source else None
        self.ext = ".png" if kind == "image" else self.source.suffix.lower()
        self.original_stem = self.source.stem if self.source else f"snip{self.id}"
        self.label = label or (self.source.name if self.source else f"Snip {self.id}")
        self.hash = None
        self.dims = (image.width(), image.height()) if image is not None else None
        self.thumb_src: QImage | None = fit(image, MAX_THUMB_SRC) if image is not None else None
        self.broken = False

    def write_to(self, fh):
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        if not self.image.save(buf, "PNG"):
            raise OSError(0, "Couldn't encode the image as PNG")
        fh.write(bytes(buf.data()))

    def full_image(self) -> QImage:
        if self.image is not None:
            return self.image
        r = QImageReader(str(self.source))
        r.setAutoTransform(True)
        return r.read()

    def tooltip(self):
        bits = [self.label]
        if self.dims:
            bits.append(f"{self.dims[0]} × {self.dims[1]} px")
        bits.append("pasted snip → saved as PNG" if self.kind == "image" else f"copied from {self.source}")
        if self.broken:
            bits.append("(can't show a preview, but the file will still be copied)")
        return "\n".join(bits)


class _LoaderSignals(QObject):
    done = Signal(int, QImage, int, int)


class ThumbLoader(QRunnable):
    """Reads a scaled-down thumbnail of a dropped file in a background thread."""

    def __init__(self, item_id: int, path: Path, signals: _LoaderSignals):
        super().__init__()
        self.item_id, self.path, self.signals = item_id, path, signals

    def run(self):
        w = h = 0
        img = QImage()
        try:
            r = QImageReader(str(self.path))
            r.setAutoTransform(True)
            size = r.size()
            if size.isValid():
                w, h = size.width(), size.height()
                if w > MAX_THUMB_SRC or h > MAX_THUMB_SRC:
                    r.setScaledSize(size.scaled(MAX_THUMB_SRC, MAX_THUMB_SRC, Qt.KeepAspectRatio))
            img = r.read()
            if not img.isNull() and not w:
                w, h = img.width(), img.height()
        except Exception:
            img = QImage()
        self.signals.done.emit(self.item_id, img, w, h)


def make_tile(item: BatchItem, size: int, dpr: float) -> QPixmap:
    px = int(size * dpr)
    pm = QPixmap(px, px)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.setPen(Qt.NoPen)
    p.setBrush(TILE_BG.lighter(130))
    p.drawRoundedRect(0, 0, px, px, 8 * dpr, 8 * dpr)
    src = item.thumb_src
    if src is not None and not src.isNull():
        t = src.scaled(px - int(8 * dpr), px - int(8 * dpr), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        p.drawImage((px - t.width()) // 2, (px - t.height()) // 2, t)
    else:
        p.setPen(QColor("#7c8494"))
        f = QFont()
        f.setPixelSize(int(px * 0.09))
        p.setFont(f)
        p.drawText(QRect(0, 0, px, px), Qt.AlignCenter, "no preview" if item.broken else "loading…")
    if item.kind == "file":
        tag = item.ext.lstrip(".").upper()
        f = QFont()
        f.setPixelSize(max(9, int(11 * dpr)))
        f.setBold(True)
        p.setFont(f)
        tw = p.fontMetrics().horizontalAdvance(tag) + int(10 * dpr)
        th = int(18 * dpr)
        r = QRect(px - tw - int(6 * dpr), int(6 * dpr), tw, th)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 170))
        p.drawRoundedRect(r, 4 * dpr, 4 * dpr)
        p.setPen(QColor("white"))
        p.drawText(r, Qt.AlignCenter, tag)
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


# ------------------------------------------------------------------ widgets
class BatchView(QListWidget):
    pathsDropped = Signal(list)
    imageDropped = Signal(QImage)
    deletePressed = Signal()
    openItem = Signal(QListWidgetItem)

    def __init__(self):
        super().__init__()
        self.setObjectName("batch")
        self.setViewMode(QListView.IconMode)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setUniformItemSizes(True)
        self.setSpacing(8)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.ElideMiddle)
        self.setDragEnabled(False)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DropOnly)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.itemDoubleClicked.connect(self.openItem.emit)

    def set_thumb_size(self, s: int):
        self.setIconSize(QSize(s, s))
        self.setGridSize(QSize(s + 22, s + 46))

    # drag & drop (handled here so QListView's own move logic never kicks in)
    @staticmethod
    def _acceptable(md):
        return md is not None and (md.hasUrls() or md.hasImage())

    def _set_dragging(self, on):
        self.setProperty("dragging", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, e):
        if self._acceptable(e.mimeData()):
            e.setDropAction(Qt.CopyAction)
            e.accept()
            self._set_dragging(True)
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if self._acceptable(e.mimeData()):
            e.setDropAction(Qt.CopyAction)
            e.accept()
        else:
            e.ignore()

    def dragLeaveEvent(self, e):
        self._set_dragging(False)

    def dropEvent(self, e):
        self._set_dragging(False)
        md = e.mimeData()
        e.setDropAction(Qt.CopyAction)
        e.accept()
        handle_drop_mime(md, self.pathsDropped.emit, self.imageDropped.emit)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.deletePressed.emit()
            return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and self.currentItem():
            self.openItem.emit(self.currentItem())
            return
        super().keyPressEvent(e)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.count() == 0:
            p = QPainter(self.viewport())
            p.setPen(QColor("#7c8494"))
            f = self.font()
            f.setPointSizeF(f.pointSizeF() * 1.35)
            p.setFont(f)
            p.drawText(self.viewport().rect(), Qt.AlignCenter,
                       "Paste a snip with Ctrl+V\nor drag images / folders here\n\n"
                       "Tip: turn on “Auto-add new snips” and just press Win+Shift+S")
            p.end()


def handle_drop_mime(md, on_paths, on_image):
    if md.hasUrls():
        paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
        if paths:
            on_paths(paths)
            return
    if md.hasImage():
        img = md.imageData()
        if isinstance(img, QImage) and not img.isNull():
            on_image(img)


class ImageCanvas(QWidget):
    def __init__(self):
        super().__init__()
        self.img = QImage()
        self.setMinimumSize(200, 200)

    def set_image(self, img):
        self.img = img
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#111317"))
        if self.img.isNull():
            p.setPen(QColor("#9aa3b2"))
            p.drawText(self.rect(), Qt.AlignCenter, "This image can't be previewed,\nbut it will still be copied when you save.")
            return
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        dpr = self.devicePixelRatioF()
        box = self.rect().size()
        w, h = self.img.width() / dpr, self.img.height() / dpr
        scale = min(1.0, box.width() / w, box.height() / h)
        tw, th = w * scale, h * scale
        target = QRect(int((box.width() - tw) / 2), int((box.height() - th) / 2), int(tw), int(th))
        p.drawImage(target, self.img)


class PreviewDialog(QDialog):
    def __init__(self, parent, items: list, index: int):
        super().__init__(parent)
        self.items, self.index = items, index
        self.setWindowTitle("Preview")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        self.canvas = ImageCanvas()
        self.info = QLabel()
        self.info.setObjectName("muted")
        lay.addWidget(self.canvas, 1)
        lay.addWidget(self.info)
        scr = (parent.screen() if parent else QApplication.primaryScreen()).availableGeometry()
        self.resize(int(scr.width() * 0.8), int(scr.height() * 0.8))
        self.show_index(index)

    def show_index(self, i):
        self.index = i % len(self.items)
        it = self.items[self.index]
        img = it.full_image()
        self.canvas.set_image(img)
        dims = f"{img.width()} × {img.height()} px" if not img.isNull() else "no preview"
        self.setWindowTitle(f"{it.label} — {self.index + 1} / {len(self.items)}")
        self.info.setText(f"{it.label}   ·   {dims}   ·   ← → to browse, Esc to close")

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Right, Qt.Key_Space, Qt.Key_PageDown):
            self.show_index(self.index + 1)
        elif e.key() in (Qt.Key_Left, Qt.Key_PageUp):
            self.show_index(self.index - 1)
        else:
            super().keyPressEvent(e)


class DestinationDialog(QDialog):
    def __init__(self, parent, settings: Settings, existing: Destination | None = None):
        super().__init__(parent)
        self.settings, self.existing = settings, existing
        self.setWindowTitle("Edit destination" if existing else "Add destination")
        self.setMinimumWidth(560)
        form = QFormLayout()
        self.name = QLineEdit(existing.name if existing else "")
        self.name.setPlaceholderText("e.g. Lobby refs")
        self.path = QLineEdit(existing.path if existing else "")
        self.path.setPlaceholderText(r"e.g. C:\Users\you\Pictures\refs")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self.browse)
        prow = QHBoxLayout()
        prow.addWidget(self.path, 1)
        prow.addWidget(browse)
        form.addRow("Name:", self.name)
        form.addRow("Folder:", prow)
        self.err = QLabel()
        self.err.setObjectName("warn")
        self.err.setWordWrap(True)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.try_accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.err)
        lay.addWidget(bb)

    def browse(self):
        start = self.path.text().strip() or str(Path.home())
        d = QFileDialog.getExistingDirectory(self, "Choose destination folder", start)
        if d:
            self.path.setText(str(Path(d)))
            if not self.name.text().strip():
                self.name.setText(Path(d).name)

    def try_accept(self):
        name, path = self.name.text().strip(), self.path.text().strip().strip('"')
        if not name:
            return self.err.setText("Give the destination a name.")
        other = self.settings.find(name)
        if other is not None and other is not self.existing:
            return self.err.setText(f"There's already a destination called '{other.name}'.")
        if not path:
            return self.err.setText("Choose a folder.")
        p = Path(path)
        if p.exists() and not p.is_dir():
            return self.err.setText("That path is a file, not a folder.")
        if not p.exists():
            r = QMessageBox.question(self, "Folder doesn't exist", f"This folder doesn't exist yet:\n{p}\n\nCreate it?")
            if r != QMessageBox.Yes:
                return
            try:
                p.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                return self.err.setText(core.friendly_os_error(e, p))
        self.result_value = Destination(name, str(p))
        self.accept()


class SettingsDialog(QDialog):
    def __init__(self, parent, settings: Settings, sample_dest: str):
        super().__init__(parent)
        self.settings = settings
        self.sample_dest = sample_dest or "Lobby refs"
        self.setWindowTitle("Settings")
        self.setMinimumWidth(620)
        form = QFormLayout()
        form.setVerticalSpacing(10)

        self.pattern = QLineEdit(settings.pattern)
        reset = QPushButton("Default")
        reset.clicked.connect(lambda: self.pattern.setText(core.DEFAULT_PATTERN))
        prow = QHBoxLayout()
        prow.addWidget(self.pattern, 1)
        prow.addWidget(reset)
        self.preview = QLabel()
        self.preview.setObjectName("muted")
        self.pattern.textChanged.connect(self.update_preview)
        help_ = QLabel("Tokens: {destination-name}  {prefix}  {n}  {original-name}  and any date like "
                       "{yyyyMMdd_HHmmss} or {yyyy-MM-dd}.\nPasted snips are saved as .png; dropped files keep "
                       "their own format. Existing files are never overwritten (_2, _3 … is added).")
        help_.setObjectName("muted")
        help_.setWordWrap(True)
        form.addRow("File name pattern:", prow)
        form.addRow("", self.preview)
        form.addRow("", help_)

        self.hotkey = QKeySequenceEdit(QKeySequence(settings.hotkey))
        try:
            self.hotkey.setMaximumSequenceLength(1)
        except AttributeError:
            pass
        clear = QPushButton("Turn off")
        clear.clicked.connect(self.hotkey.clear)
        hrow = QHBoxLayout()
        hrow.addWidget(self.hotkey, 1)
        hrow.addWidget(clear)
        form.addRow("Global hotkey:", hrow)
        hh = QLabel("Brings Snip Sorter to the front and pastes. Click the box and press the new keys.")
        hh.setObjectName("muted")
        form.addRow("", hh)

        self.thumb = QSlider(Qt.Horizontal)
        self.thumb.setRange(120, 320)
        self.thumb.setSingleStep(10)
        self.thumb.setValue(settings.thumb_size)
        form.addRow("Thumbnail size:", self.thumb)

        self.startup = QCheckBox("Start with Windows (starts quietly in the tray)")
        self.startup.setChecked(settings.start_with_windows)
        self.startup.setEnabled(winint.IS_WIN)
        self.tray = QCheckBox("Closing the window keeps Snip Sorter running in the tray")
        self.tray.setChecked(settings.close_to_tray)
        form.addRow("", self.startup)
        form.addRow("", self.tray)

        shortcut = QPushButton("Add Start menu shortcut")
        shortcut.setEnabled(winint.IS_WIN)
        shortcut.clicked.connect(self.make_shortcut)
        data = QPushButton("Open settings folder")
        data.clicked.connect(lambda: winint.open_folder(core.config_dir()))
        brow = QHBoxLayout()
        brow.addWidget(shortcut)
        brow.addWidget(data)
        brow.addStretch(1)
        form.addRow("", brow)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(bb)
        self.update_preview()

    def update_preview(self):
        name = core.render_name(self.pattern.text(), self.sample_dest, "", 1, datetime.now(), "my-image", ".png")
        self.preview.setText(f"Example: {name}")

    def make_shortcut(self):
        try:
            p = winint.create_start_menu_shortcut()
            QMessageBox.information(self, "Shortcut added", f"Added “Snip Sorter” to the Start menu.\n{p}")
        except Exception as e:
            QMessageBox.warning(self, "Couldn't add shortcut", str(e))

    def values(self):
        return {
            "pattern": self.pattern.text().strip() or core.DEFAULT_PATTERN,
            "hotkey": self.hotkey.keySequence().toString(QKeySequence.PortableText),
            "thumb_size": self.thumb.value(),
            "start_with_windows": self.startup.isChecked(),
            "close_to_tray": self.tray.isChecked(),
        }


class MessageBar(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("msgbar")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 6, 6, 6)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.open_btn = QPushButton("Open folder")
        self.undo_btn = QPushButton("Undo")
        close = QPushButton("✕")
        close.setObjectName("link")
        close.clicked.connect(self.hide)
        lay.addWidget(self.label, 1)
        lay.addWidget(self.open_btn)
        lay.addWidget(self.undo_btn)
        lay.addWidget(close)
        self.folder = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)
        self.hide()

    def show_message(self, text, kind="info", folder=None, undo=False, timeout=None):
        self.label.setText(text)
        self.setProperty("kind", kind)
        self.style().unpolish(self)
        self.style().polish(self)
        self.folder = folder
        self.open_btn.setVisible(folder is not None)
        self.undo_btn.setVisible(undo)
        self.show()
        if timeout is None:
            timeout = {"info": 5000, "ok": 15000, "error": 0}[kind]
        self.timer.stop()
        if timeout:
            self.timer.start(timeout)


# ------------------------------------------------------------------ main window
class MainWindow(QMainWindow):
    def __init__(self, settings: Settings, hotkeys: winint.HotkeyManager | None = None):
        super().__init__()
        self.settings = settings
        self.hotkeys = hotkeys
        self.items: dict[int, BatchItem] = {}
        self.last_save = None              # (SaveResult, {item_id: row})
        self.last_auto_hash = None
        self.snip_counter = 0
        self.quitting = False
        self.pool = QThreadPool.globalInstance()
        self.loader_signals = _LoaderSignals()
        self.loader_signals.done.connect(self._thumb_loaded)

        self.setWindowTitle(core.APP_NAME)
        self.setWindowIcon(make_app_icon())
        self.resize(1120, 780)
        self.setMinimumSize(760, 560)
        self.setAcceptDrops(True)
        self._build_ui()
        self._build_tray()

        cb = QApplication.clipboard()
        cb.dataChanged.connect(self._clipboard_changed)
        self.clip_timer = QTimer(self)
        self.clip_timer.setSingleShot(True)
        self.clip_timer.setInterval(250)
        self.clip_timer.timeout.connect(self.check_clipboard_for_new_snip)
        QApplication.instance().installEventFilter(self)

        QShortcut(QKeySequence.Undo, self, activated=self.undo_last_save)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=lambda: self.save(False))
        QShortcut(QKeySequence("Ctrl+Shift+S"), self, activated=lambda: self.save(True))
        QShortcut(QKeySequence.SelectAll, self.view, activated=self.view.selectAll)

        self.reload_destinations()
        self.set_auto_add(settings.auto_add, save=False)
        self.update_ui()
        if settings.load_warning:
            QTimer.singleShot(300, lambda: self.msg.show_message(settings.load_warning, "error"))

    # dialogs (indirection so tests can answer them)
    def ask(self, title, text) -> bool:
        return QMessageBox.question(self, title, text) == QMessageBox.Yes

    def error(self, title, text):
        QMessageBox.warning(self, title, text)

    # ---------------- UI
    def _build_ui(self):
        root = QWidget()
        outer = QVBoxLayout(root)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(10)

        top = QHBoxLayout()
        top.addWidget(QLabel("Destination:"))
        self.dest_combo = QComboBox()
        self.dest_combo.setMinimumWidth(260)
        self.dest_combo.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.dest_combo.currentIndexChanged.connect(self._dest_changed)
        top.addWidget(self.dest_combo)
        self.add_btn = QPushButton("＋ Add destination")
        self.edit_btn = QPushButton("Edit")
        self.del_btn = QPushButton("Remove")
        self.add_btn.clicked.connect(self.add_destination)
        self.edit_btn.clicked.connect(self.edit_destination)
        self.del_btn.clicked.connect(self.remove_destination)
        for b in (self.add_btn, self.edit_btn, self.del_btn):
            top.addWidget(b)
        top.addStretch(1)
        self.update_btn = QPushButton("⟳ Update")
        self.update_btn.setToolTip(f"You have v{VERSION}. Check for a newer version and install it.")
        self.update_btn.clicked.connect(lambda: self.check_app_update(manual=True))
        top.addWidget(self.update_btn)
        self.settings_btn = QPushButton("⚙ Settings")
        self.settings_btn.clicked.connect(self.open_settings)
        top.addWidget(self.settings_btn)
        outer.addLayout(top)

        self.banner = QFrame()
        self.banner.setObjectName("msgbar")
        self.banner.setProperty("kind", "ok")
        bl = QHBoxLayout(self.banner)
        bl.setContentsMargins(12, 6, 6, 6)
        self.banner_text = QLabel()
        self.banner_text.setWordWrap(True)
        self.banner_go = QPushButton("Update now")
        self.banner_go.setObjectName("primary")
        self.banner_go.clicked.connect(self.apply_app_update)
        later = QPushButton("Later")
        later.clicked.connect(self.banner.hide)
        bl.addWidget(self.banner_text, 1)
        bl.addWidget(self.banner_go)
        bl.addWidget(later)
        self.banner.hide()
        outer.addWidget(self.banner)

        info = QHBoxLayout()
        self.dest_path = QLabel()
        self.dest_path.setObjectName("muted")
        self.dest_path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        info.addWidget(self.dest_path, 1)
        info.addWidget(QLabel("Name prefix:"))
        self.prefix = QLineEdit()
        self.prefix.setPlaceholderText("optional, e.g. petsim-hub")
        self.prefix.setFixedWidth(230)
        self.prefix.setClearButtonEnabled(True)
        info.addWidget(self.prefix)
        outer.addLayout(info)

        self.view = BatchView()
        self.view.set_thumb_size(self.settings.thumb_size)
        self.view.pathsDropped.connect(self.add_paths)
        self.view.imageDropped.connect(lambda img: self.add_image(img, origin="drop"))
        self.view.deletePressed.connect(self.remove_selected)
        self.view.openItem.connect(self.preview_item)
        self.view.itemSelectionChanged.connect(self.update_ui)
        outer.addWidget(self.view, 1)

        mid = QHBoxLayout()
        self.count_label = QLabel()
        self.count_label.setObjectName("count")
        mid.addWidget(self.count_label)
        mid.addSpacing(16)
        self.auto_cb = QCheckBox("Auto-add new snips")
        self.auto_cb.setToolTip("Every new image copied to the clipboard (e.g. Win+Shift+S) is added automatically.\n"
                                "Exact duplicates are skipped.")
        self.auto_cb.toggled.connect(lambda on: self.set_auto_add(on))
        mid.addWidget(self.auto_cb)
        mid.addStretch(1)
        self.paste_btn = QPushButton("Paste (Ctrl+V)")
        self.paste_btn.clicked.connect(lambda: self.paste_from_clipboard())
        self.add_files_btn = QPushButton("Add files…")
        self.add_files_btn.clicked.connect(self.pick_files)
        self.remove_btn = QPushButton("Remove selected")
        self.remove_btn.clicked.connect(self.remove_selected)
        self.clear_btn = QPushButton("Clear batch")
        self.clear_btn.clicked.connect(self.clear_batch)
        for b in (self.paste_btn, self.add_files_btn, self.remove_btn, self.clear_btn):
            mid.addWidget(b)
        outer.addLayout(mid)

        self.msg = MessageBar()
        self.msg.open_btn.clicked.connect(lambda: self.open_folder(self.msg.folder))
        self.msg.undo_btn.clicked.connect(self.undo_last_save)
        outer.addWidget(self.msg)

        bottom = QHBoxLayout()
        self.undo_btn = QPushButton("↶ Undo last save")
        self.undo_btn.clicked.connect(self.undo_last_save)
        bottom.addWidget(self.undo_btn)
        bottom.addStretch(1)
        self.save_sel_btn = QPushButton()
        self.save_sel_btn.clicked.connect(lambda: self.save(True))
        self.save_btn = QPushButton()
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(lambda: self.save(False))
        bottom.addWidget(self.save_sel_btn)
        bottom.addWidget(self.save_btn)
        outer.addLayout(bottom)
        self.setCentralWidget(root)

    def _build_tray(self):
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(make_app_icon(), self)
        menu = QMenu()
        show = QAction("Show Snip Sorter", menu)
        show.triggered.connect(self.show_window)
        self.tray_auto = QAction("Auto-add new snips", menu, checkable=True)
        self.tray_auto.toggled.connect(lambda on: self.set_auto_add(on))
        quit_ = QAction("Quit", menu)
        quit_.triggered.connect(self.quit_app)
        menu.addAction(show)
        menu.addAction(self.tray_auto)
        menu.addSeparator()
        menu.addAction(quit_)
        self.tray_menu = menu
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

    def _tray_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show_window()

    # ---------------- window / tray
    def show_window(self):
        winint.bring_to_front(self)

    def on_hotkey(self):
        self.show_window()
        QTimer.singleShot(60, self.paste_from_clipboard)

    def closeEvent(self, e):
        if not self.quitting and self.settings.close_to_tray and self.tray is not None:
            e.ignore()
            self.hide()
            if not self.settings.tray_hint_shown:
                self.tray.showMessage(core.APP_NAME, "Still running in the tray. Right-click the icon to quit.",
                                      self.windowIcon(), 4000)
                self.settings.tray_hint_shown = True
                self._save_settings()
            return
        pasted = sum(1 for it in self.items.values() if it.kind == "image")
        if pasted and not self.ask("Quit Snip Sorter?",
                                   f"{pasted} pasted snip{'s' if pasted != 1 else ''} in the batch "
                                   "haven't been saved and will be lost. Quit anyway?"):
            self.quitting = False
            e.ignore()
            return
        if self.hotkeys:
            self.hotkeys.unregister()
        if self.tray:
            self.tray.hide()
        job = getattr(self, "_upd", None)
        if job is not None and job.isRunning():
            job.wait(5000)               # let a running update check finish so closing never crashes
        e.accept()
        QApplication.instance().quit()

    def quit_app(self):
        self.quitting = True
        if not self.isVisible():
            self.show()
        self.close()

    # ---------------- settings & destinations
    def _save_settings(self):
        try:
            self.settings.save()
        except OSError as e:
            self.msg.show_message(f"Couldn't save settings: {e}", "error")

    def current_destination(self):
        name = self.dest_combo.currentData()
        return self.settings.find(name) if name else None

    def reload_destinations(self, select: str | None = None):
        select = select or self.settings.last_destination
        self.dest_combo.blockSignals(True)
        self.dest_combo.clear()
        for d in self.settings.destinations:
            self.dest_combo.addItem(d.name, d.name)
            self.dest_combo.setItemData(self.dest_combo.count() - 1, d.path, Qt.ToolTipRole)
        if not self.settings.destinations:
            self.dest_combo.addItem("(no destinations yet — click Add)", None)
        idx = self.dest_combo.findData(select) if select else -1
        self.dest_combo.setCurrentIndex(max(0, idx))
        self.dest_combo.blockSignals(False)
        self._dest_changed()

    def _dest_changed(self, *_):
        d = self.current_destination()
        if d is None:
            self.dest_path.setObjectName("muted")
            self.dest_path.setText("Add a destination folder to save to.")
        elif not Path(d.path).is_dir():
            self.dest_path.setObjectName("warn")
            self.dest_path.setText(f"⚠ Folder not found: {d.path}")
        else:
            self.dest_path.setObjectName("muted")
            self.dest_path.setText(d.path)
        self.dest_path.style().unpolish(self.dest_path)
        self.dest_path.style().polish(self.dest_path)
        if d is not None and d.name != self.settings.last_destination:
            self.settings.last_destination = d.name
            self._save_settings()
        self.edit_btn.setEnabled(d is not None)
        self.del_btn.setEnabled(d is not None)
        self.update_ui()

    def add_destination(self):
        dlg = DestinationDialog(self, self.settings)
        if dlg.exec() == QDialog.Accepted:
            self.add_destination_value(dlg.result_value)

    def add_destination_value(self, dest: Destination):
        self.settings.destinations.append(dest)
        self.settings.last_destination = dest.name
        self._save_settings()
        self.reload_destinations(dest.name)

    def edit_destination(self):
        d = self.current_destination()
        if not d:
            return
        dlg = DestinationDialog(self, self.settings, d)
        if dlg.exec() == QDialog.Accepted:
            d.name, d.path = dlg.result_value.name, dlg.result_value.path
            self.settings.last_destination = d.name
            self._save_settings()
            self.reload_destinations(d.name)

    def remove_destination(self):
        d = self.current_destination()
        if d and self.ask("Remove destination",
                          f"Remove “{d.name}” from the list?\nThe folder and the files in it are not touched."):
            self.settings.destinations.remove(d)
            if self.settings.last_destination == d.name:
                self.settings.last_destination = self.settings.destinations[0].name if self.settings.destinations else ""
            self._save_settings()
            self.reload_destinations()

    def open_settings(self):
        d = self.current_destination()
        dlg = SettingsDialog(self, self.settings, d.name if d else "")
        if dlg.exec() != QDialog.Accepted:
            return
        self.apply_settings(dlg.values())

    def apply_settings(self, v: dict):
        s = self.settings
        s.pattern = v["pattern"]
        s.close_to_tray = v["close_to_tray"]
        if v["thumb_size"] != s.thumb_size:
            s.thumb_size = v["thumb_size"]
            self.view.set_thumb_size(s.thumb_size)
            self.refresh_tiles()
        if v["hotkey"] != s.hotkey and self.hotkeys is not None:
            ok, why = self.hotkeys.register(v["hotkey"])
            if ok:
                s.hotkey = v["hotkey"]
            else:
                self.error("Hotkey not changed", why)
                self.hotkeys.register(s.hotkey)
        elif self.hotkeys is None:
            s.hotkey = v["hotkey"]
        if v["start_with_windows"] != s.start_with_windows:
            try:
                winint.set_startup(v["start_with_windows"])
                s.start_with_windows = v["start_with_windows"]
            except OSError as e:
                self.error("Start with Windows", f"Couldn't change the startup setting:\n{e}")
        self._save_settings()

    # ---------------- adding
    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.KeyPress and ev.matches(QKeySequence.Paste) \
                and isinstance(obj, QWidget) and obj.window() is self:
            fw = QApplication.focusWidget()
            if isinstance(fw, (QLineEdit, QAbstractSpinBox, QKeySequenceEdit, QPlainTextEdit)) \
                    and not self._clipboard_has_image():
                return False                # normal text paste into the prefix box
            self.paste_from_clipboard()
            return True
        return False

    def dragEnterEvent(self, e):
        if BatchView._acceptable(e.mimeData()):
            e.setDropAction(Qt.CopyAction)
            e.accept()

    def dragMoveEvent(self, e):
        self.dragEnterEvent(e)

    def dropEvent(self, e):
        e.setDropAction(Qt.CopyAction)
        e.accept()
        handle_drop_mime(e.mimeData(), self.add_paths, lambda img: self.add_image(img, origin="drop"))

    @staticmethod
    def _clipboard_has_image():
        md = QApplication.clipboard().mimeData()
        if md is None:
            return False
        if md.hasImage():
            return True
        return md.hasUrls() and any(u.isLocalFile() and Path(u.toLocalFile()).suffix.lower() in IMAGE_EXTS
                                    for u in md.urls())

    def paste_from_clipboard(self):
        cb = QApplication.clipboard()
        md = cb.mimeData()
        if md is not None and md.hasImage():
            img = cb.image()
            if not img.isNull():
                self.add_image(img, origin="paste")
                return True
        if md is not None and md.hasUrls():
            paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
            if paths and self.add_paths(paths, quiet_if_none=True):
                return True
        self.msg.show_message("The clipboard doesn't contain an image. Take a snip with Win+Shift+S "
                              "(or copy an image) and paste again.", "info")
        return False

    def _clipboard_changed(self):
        if self.settings.auto_add:
            self.clip_timer.start()

    def check_clipboard_for_new_snip(self):
        if not self.settings.auto_add:
            return
        cb = QApplication.clipboard()
        md = cb.mimeData()
        if md is None or not md.hasImage():
            return
        img = cb.image()
        if img.isNull():
            return
        h = image_hash(img)
        if h == self.last_auto_hash or any(it.hash == h for it in self.items.values()):
            self.last_auto_hash = h
            self.msg.show_message("Skipped a duplicate snip (it's already in the batch).", "info", timeout=2500)
            return
        self.last_auto_hash = h
        self.add_image(img, origin="auto", h=h)

    def set_auto_add(self, on: bool, save=True):
        on = bool(on)
        if on and not self.settings.auto_add:
            # don't treat whatever is already on the clipboard as a new snip
            cb = QApplication.clipboard()
            md = cb.mimeData()
            if md is not None and md.hasImage() and not cb.image().isNull():
                self.last_auto_hash = image_hash(cb.image())
        self.settings.auto_add = on
        for w in (self.auto_cb, getattr(self, "tray_auto", None)):
            if w is not None and w.isChecked() != on:
                w.blockSignals(True)
                w.setChecked(on)
                w.blockSignals(False)
        if save:
            self._save_settings()
            self.msg.show_message("Auto-add is on: new snips are added automatically." if on
                                  else "Auto-add is off.", "info", timeout=3000)
        self.update_ui()

    def add_image(self, img: QImage, origin="paste", h=None):
        self.snip_counter += 1
        item = BatchItem("image", image=img, label=f"Snip {self.snip_counter}")
        item.hash = h or image_hash(img)
        self._insert(item)
        self.view.scrollToBottom()
        self.update_ui()
        return item

    def pick_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Add images", str(Path.home()),
                                                "Images (*.png *.jpg *.jpeg *.webp *.gif *.bmp)")
        if files:
            self.add_paths(files)

    def add_paths(self, paths, quiet_if_none=False):
        files = core.collect_image_paths(paths)
        skipped = sum(1 for p in paths if Path(p).is_file() and Path(p).suffix.lower() not in IMAGE_EXTS)
        if not files:
            if not quiet_if_none:
                self.msg.show_message("No images found there (supported: png, jpg, webp, gif, bmp).", "info")
            return 0
        for f in files:
            item = BatchItem("file", source=f)
            self._insert(item)
            self.pool.start(ThumbLoader(item.id, f, self.loader_signals))
        self.view.scrollToBottom()
        text = f"Added {len(files)} image{'s' if len(files) != 1 else ''}."
        if skipped:
            text += f" {skipped} file{'s' if skipped != 1 else ''} weren't images and were skipped."
        self.msg.show_message(text, "info", timeout=3500)
        self.update_ui()
        return len(files)

    def _thumb_loaded(self, item_id, img, w, h):
        item = self.items.get(item_id)
        if item is None:
            return
        if img.isNull():
            item.broken = True
        else:
            item.thumb_src = img
        if w:
            item.dims = (w, h)
        li = self._list_item(item_id)
        if li is not None:
            li.setIcon(QIcon(make_tile(item, self.settings.thumb_size, self.devicePixelRatioF())))
            li.setToolTip(item.tooltip())

    def _insert(self, item: BatchItem, row: int | None = None):
        self.items[item.id] = item
        li = QListWidgetItem(QIcon(make_tile(item, self.settings.thumb_size, self.devicePixelRatioF())), item.label)
        li.setData(Qt.UserRole, item.id)
        li.setToolTip(item.tooltip())
        li.setTextAlignment(Qt.AlignHCenter | Qt.AlignTop)
        if row is None or row >= self.view.count():
            self.view.addItem(li)
        else:
            self.view.insertItem(row, li)
        return li

    def refresh_tiles(self):
        dpr = self.devicePixelRatioF()
        for i in range(self.view.count()):
            li = self.view.item(i)
            it = self.items[li.data(Qt.UserRole)]
            li.setIcon(QIcon(make_tile(it, self.settings.thumb_size, dpr)))

    # ---------------- batch helpers
    def _list_item(self, item_id):
        for i in range(self.view.count()):
            if self.view.item(i).data(Qt.UserRole) == item_id:
                return self.view.item(i)
        return None

    def ordered_items(self):
        return [self.items[self.view.item(i).data(Qt.UserRole)] for i in range(self.view.count())]

    def selected_items(self):
        rows = sorted(self.view.row(li) for li in self.view.selectedItems())
        return [self.items[self.view.item(r).data(Qt.UserRole)] for r in rows]

    def _remove_items(self, ids):
        ids = set(ids)
        for i in reversed(range(self.view.count())):
            iid = self.view.item(i).data(Qt.UserRole)
            if iid in ids:
                self.view.takeItem(i)
                self.items.pop(iid, None)
        self.update_ui()

    def remove_selected(self):
        sel = self.selected_items()
        if sel:
            self._remove_items(it.id for it in sel)
            self.msg.show_message(f"Removed {len(sel)} image{'s' if len(sel) != 1 else ''} from the batch.",
                                  "info", timeout=3000)

    def clear_batch(self):
        if not self.items:
            return
        if self.ask("Clear batch", f"Remove all {len(self.items)} images from the batch? (Nothing is deleted from disk.)"):
            self._remove_items(list(self.items))

    def preview_item(self, li):
        items = self.ordered_items()
        iid = li.data(Qt.UserRole)
        idx = next((i for i, it in enumerate(items) if it.id == iid), 0)
        PreviewDialog(self, items, idx).exec()

    def update_ui(self):
        n = len(self.items)
        k = len(self.view.selectedItems())
        d = self.current_destination()
        self.count_label.setText(f"{n} image{'s' if n != 1 else ''} in batch" + (f"  ·  {k} selected" if k else ""))
        dn = d.name if d else "…"
        self.save_btn.setText(f"Save {n} image{'s' if n != 1 else ''} to {dn}")
        self.save_btn.setEnabled(n > 0 and d is not None)
        self.save_sel_btn.setText(f"Save selected ({k}) to {dn}")
        self.save_sel_btn.setEnabled(k > 0 and d is not None)
        self.save_sel_btn.setVisible(k > 0)
        self.remove_btn.setEnabled(k > 0)
        self.clear_btn.setEnabled(n > 0)
        self.undo_btn.setEnabled(self.last_save is not None)
        if self.tray:
            self.tray.setToolTip(f"{core.APP_NAME} — {n} image{'s' if n != 1 else ''} in batch"
                                 + (" · auto-add on" if self.settings.auto_add else ""))
        self.view.viewport().update()

    # ---------------- save / undo
    def save(self, selected_only=False):
        d = self.current_destination()
        if d is None:
            self.msg.show_message("Add a destination folder first.", "info")
            self.add_destination()
            return None
        items = self.selected_items() if selected_only else self.ordered_items()
        if not items:
            self.msg.show_message("Nothing to save — the batch is empty." if not selected_only
                                  else "Select some images first.", "info")
            return None
        folder = Path(d.path)
        if not folder.exists():
            if not self.ask("Folder not found", f"The folder for “{d.name}” doesn't exist:\n{folder}\n\nCreate it?"):
                return None
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                self.error("Couldn't create folder", core.friendly_os_error(e, folder))
                return None
            self._dest_changed()
        positions = {it.id: i for i, it in enumerate(self.ordered_items())}
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            res = core.save_items(items, d, self.settings.pattern, self.prefix.text())
        except SaveError as e:
            QApplication.restoreOverrideCursor()
            self.error("Couldn't save", str(e))
            return None
        except Exception as e:
            QApplication.restoreOverrideCursor()
            log.exception("save failed")
            self.error("Couldn't save", f"Something went wrong while saving:\n{e}")
            return None
        QApplication.restoreOverrideCursor()
        if res.created:
            self._remove_items(c.item.id for c in res.created)
            self.last_save = (res, positions)
            n = len(res.created)
            self.msg.show_message(f"Saved {n} image{'s' if n != 1 else ''} to {d.name}", "ok",
                                  folder=folder, undo=True)
        if res.failed:
            reasons = list(dict.fromkeys(m for _, m in res.failed))
            self.error("Some images weren't saved",
                       f"{len(res.failed)} image{'s' if len(res.failed) != 1 else ''} couldn't be saved and "
                       f"{'are' if len(res.failed) != 1 else 'is'} still in the batch:\n\n" + "\n".join(reasons[:5]))
        self.update_ui()
        return res

    def undo_last_save(self, confirm=True):
        if not self.last_save:
            self.msg.show_message("Nothing to undo.", "info", timeout=2500)
            return
        res, positions = self.last_save
        n = len(res.created)
        if confirm and not self.ask("Undo last save",
                                    f"Delete the {n} file{'s' if n != 1 else ''} the last save created in "
                                    f"“{res.dest.name}” and put {'them' if n != 1 else 'it'} back in the batch?\n"
                                    "(Only those files are touched.)"):
            return
        removed, kept = core.undo_save(res)
        for c in sorted(removed, key=lambda c: positions.get(c.item.id, 10 ** 9)):
            self._insert(c.item, positions.get(c.item.id))
        self.last_save = None
        text = f"Undone: removed {len(removed)} file{'s' if len(removed) != 1 else ''} from {res.dest.name}; " \
               f"the images are back in the batch."
        if kept:
            text += " " + " ".join(kept[:3])
        self.msg.show_message(text, "error" if kept else "info", timeout=8000)
        self.update_ui()

    # ---------------- app updates
    def check_app_update(self, manual=False):
        if getattr(self, "_upd", None) is not None:
            return
        if not manual and time.time() - float(self.settings.last_app_check or 0) < 20 * 3600:
            return
        self.update_btn.setEnabled(False)
        self.update_btn.setText("Checking…")
        self._upd = _Job(U.check)
        self._upd.finished_with.connect(lambda res, err: self._app_checked(res, err, manual))
        self._upd.start()

    def _app_checked(self, res, err, manual):
        w, self._upd = self._upd, None
        if w is not None:
            w.wait(1000)
        self.update_btn.setEnabled(True)
        self.update_btn.setText("⟳ Update")
        if err:
            if manual:
                self.error("Update", f"Couldn't check for updates (are you online?).\n\n{err}")
            return
        self.settings.last_app_check = int(time.time())
        self._save_settings()
        latest, notes = res
        if latest and U.is_newer(latest):
            self.banner_text.setText(f"<b>Update available: v{latest}</b> (you have v{VERSION})"
                                     + (f"<br>{notes.replace(chr(10), '<br>')}" if notes else ""))
            self.banner.style().unpolish(self.banner)
            self.banner.style().polish(self.banner)
            self.banner.show()
        elif manual:
            self.msg.show_message(f"You're up to date (v{VERSION}).", "info", timeout=3000)

    def apply_app_update(self):
        if getattr(self, "_upd", None) is not None:
            return
        self.banner_go.setEnabled(False)
        self.banner_go.setText("Updating…")
        self._upd = _Job(U.apply_update, lambda m: None)
        self._upd.finished_with.connect(self._app_updated)
        self._upd.start()

    def _app_updated(self, res, err):
        w, self._upd = self._upd, None
        if w is not None:
            w.wait(1000)
        self.banner_go.setEnabled(True)
        self.banner_go.setText("Update now")
        if err:
            self.error("Update", f"The update didn't install; nothing was changed.\n\n{err}")
            return
        self.banner.hide()
        pasted = sum(1 for it in self.items.values() if it.kind == "image")
        note = (f"\n\nYour {pasted} unsaved pasted snip{'s' if pasted != 1 else ''} will be lost — save them first, "
                "or choose No and restart later.") if pasted else ""
        if self.ask("Updated", f"Updated to v{res}. Restart Snip Sorter now?{note}"):
            if self.hotkeys:
                self.hotkeys.unregister()
            U.restart()
            self.quitting = True
            self.items.clear()
            if self.tray:
                self.tray.hide()
            QApplication.instance().quit()

    def open_folder(self, folder):
        try:
            winint.open_folder(folder)
        except OSError as e:
            self.error("Couldn't open folder", str(e))


class _Job(QThread):
    """Runs one function off the UI thread; emits (result, error_text)."""
    finished_with = Signal(object, str)

    def __init__(self, fn, *args):
        super().__init__()
        self.fn, self.args = fn, args

    def run(self):
        try:
            self.finished_with.emit(self.fn(*self.args), "")
        except Exception as e:
            self.finished_with.emit(None, str(e) or e.__class__.__name__)


# ------------------------------------------------------------------ entry
def install_excepthook():
    def hook(etype, value, tb):
        text = "".join(traceback.format_exception(etype, value, tb))
        try:
            with open(core.config_dir() / "error.log", "a", encoding="utf-8") as f:
                f.write(f"\n--- {datetime.now():%Y-%m-%d %H:%M:%S}\n{text}")
        except OSError:
            pass
        if QApplication.instance() is not None:
            QMessageBox.warning(None, core.APP_NAME,
                                f"Something went wrong, but your batch is still there.\n\n{value}\n\n"
                                f"(Details were written to {core.config_dir() / 'error.log'})")
    sys.excepthook = hook


def main(argv=None):
    argv = list(sys.argv if argv is None else argv)
    from PySide6.QtGui import QGuiApplication
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    if winint.IS_WIN:
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SnipSorter.App")
        except Exception:
            pass
    app = QApplication(argv)
    app.setApplicationName(core.APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    install_excepthook()

    from .single import SingleInstance
    single = SingleInstance()
    if not single.acquire(wait_for_old="--restarted" in argv):
        return 0                     # another copy is running — it has been asked to show itself

    apply_dark_theme(app)
    app.setWindowIcon(make_app_icon())
    settings = Settings.load()
    hotkeys = winint.HotkeyManager(app)
    win = MainWindow(settings, hotkeys)
    single.activated.connect(win.show_window)
    hotkeys.triggered.connect(win.on_hotkey)
    ok, why = hotkeys.register(settings.hotkey)
    if not ok:
        QTimer.singleShot(500, lambda: win.msg.show_message(why, "error"))
    if settings.start_with_windows:
        try:
            winint.set_startup(True)      # refresh the path in case the exe was moved
        except OSError:
            pass
    if not ("--minimized" in argv and win.tray is not None):
        win.show()
    QTimer.singleShot(3000, win.check_app_update)
    return app.exec()
