"""Snip Sorter core logic: settings, file naming, saving and undo.
Nothing in here touches the network, and nothing ever modifies a source file."""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path

APP_NAME = "Snip Sorter"
DEFAULT_PATTERN = "{destination-name}_{yyyyMMdd_HHmmss}_{n}.png"
DEFAULT_HOTKEY = "Ctrl+Alt+V"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}


# ------------------------------------------------------------------ settings
def config_dir() -> Path:
    override = os.environ.get("SNIPSORTER_HOME")
    if override:
        d = Path(override)
    elif sys.platform == "win32":
        d = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "SnipSorter"
    else:
        d = Path.home() / ".config" / "SnipSorter"
    d.mkdir(parents=True, exist_ok=True)
    return d


@dataclass
class Destination:
    name: str
    path: str


@dataclass
class Settings:
    destinations: list = field(default_factory=list)     # list[Destination]
    last_destination: str = ""
    pattern: str = DEFAULT_PATTERN
    hotkey: str = DEFAULT_HOTKEY
    auto_add: bool = False
    start_with_windows: bool = False
    close_to_tray: bool = True
    thumb_size: int = 180
    tray_hint_shown: bool = False
    last_app_check: int = 0

    load_warning: str = field(default="", repr=False, compare=False)

    @staticmethod
    def path() -> Path:
        return config_dir() / "settings.json"

    @classmethod
    def load(cls) -> "Settings":
        p = cls.path()
        s = cls()
        if not p.exists():
            return s
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:
            bad = p.with_name(f"settings.broken-{time.strftime('%Y%m%d_%H%M%S')}.json")
            try:
                shutil.copyfile(p, bad)
            except OSError:
                pass
            s.load_warning = (f"Your settings file couldn't be read ({e.__class__.__name__}), so defaults "
                              f"were loaded. The old file was kept as {bad.name}.")
            return s
        for k, v in raw.items():
            if k == "destinations":
                s.destinations = [Destination(str(d.get("name", "")), str(d.get("path", "")))
                                  for d in v if isinstance(d, dict) and d.get("name")]
            elif hasattr(s, k) and k != "load_warning":
                default = getattr(s, k)
                if isinstance(default, bool):
                    setattr(s, k, bool(v))
                elif isinstance(default, int):
                    try:
                        setattr(s, k, int(v))
                    except (TypeError, ValueError):
                        pass
                elif isinstance(v, str):
                    setattr(s, k, v)
        s.thumb_size = max(100, min(360, s.thumb_size))
        if not s.pattern.strip():
            s.pattern = DEFAULT_PATTERN
        return s

    def save(self) -> None:
        data = asdict(self)
        data.pop("load_warning", None)
        p = self.path()
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)

    # destination helpers
    def find(self, name: str):
        for d in self.destinations:
            if d.name.lower() == (name or "").lower():
                return d
        return None


# ------------------------------------------------------------------ naming
_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
_DATE_PARTS = re.compile(r"yyyy|yy|MM|dd|HH|hh|mm|ss|fff|tt")
_TOKEN = re.compile(r"\{([^{}]*)\}")


def _format_date(fmt: str, when: datetime) -> str:
    def part(m):
        t = m.group(0)
        return {
            "yyyy": f"{when.year:04d}", "yy": f"{when.year % 100:02d}", "MM": f"{when.month:02d}",
            "dd": f"{when.day:02d}", "HH": f"{when.hour:02d}", "hh": f"{(when.hour % 12) or 12:02d}",
            "mm": f"{when.minute:02d}", "ss": f"{when.second:02d}", "fff": f"{when.microsecond // 1000:03d}",
            "tt": "AM" if when.hour < 12 else "PM",
        }[t]
    return _DATE_PARTS.sub(part, fmt)


def sanitize(name: str) -> str:
    name = _INVALID.sub("_", name)
    name = re.sub(r"\s+", " ", name).strip().rstrip(". ")
    if name.split(".")[0].upper() in _RESERVED:
        name = "_" + name
    return name[:150] or "image"


def render_name(pattern: str, dest_name: str, prefix: str, n: int, when: datetime,
                original_stem: str, ext: str) -> str:
    """Build a file name (with extension) from the user's pattern.
    Tokens: {destination-name} {prefix} {n} {original-name} and any date format like {yyyyMMdd_HHmmss}.
    The pattern's own extension is replaced by the item's real extension."""
    base = (pattern or DEFAULT_PATTERN).strip()
    root, pext = os.path.splitext(base)
    if pext and re.fullmatch(r"\.[A-Za-z0-9]{2,5}", pext):
        base = root
    prefix = (prefix or "").strip()

    def token(m):
        t = m.group(1).strip()
        low = t.lower()
        if low in ("destination-name", "destination", "dest"):
            return dest_name
        if low == "prefix":
            return prefix
        if low == "n":
            return str(n)
        if low in ("original-name", "original", "name"):
            return original_stem or "snip"
        if _DATE_PARTS.search(t) and re.fullmatch(r"[yMdHhmsft_\-. ]+", t):
            return _format_date(t, when)
        return m.group(0)

    out = _TOKEN.sub(token, base)
    if prefix and not re.search(r"\{\s*prefix\s*\}", base, re.I):
        out = f"{prefix}_{out}"
    out = re.sub(r"__+", "_", sanitize(out)).strip("_ ") or "image"
    return sanitize(out) + ext.lower()


# ------------------------------------------------------------------ saving
class SaveError(Exception):
    """A problem with the whole destination (missing folder, no permission)."""


@dataclass
class Created:
    path: Path
    item: object
    size: int


@dataclass
class SaveResult:
    dest: Destination
    created: list = field(default_factory=list)   # list[Created]
    failed: list = field(default_factory=list)    # list[(item, message)]


def _exclusive_path(folder: Path, filename: str):
    """Open a new file that does not exist yet: name.png, name_2.png, name_3.png …
    Uses O_EXCL so an existing file can never be overwritten, even in a race."""
    stem, ext = os.path.splitext(filename)
    i = 1
    while True:
        cand = folder / (filename if i == 1 else f"{stem}_{i}{ext}")
        try:
            return cand, open(cand, "xb")
        except FileExistsError:
            i += 1
            if i > 100000:
                raise SaveError("Couldn't find a free file name.")


def friendly_os_error(e: OSError, folder: Path) -> str:
    if isinstance(e, PermissionError):
        return f"Windows won't let Snip Sorter write to {folder} (no permission). Pick another folder or check it isn't read-only."
    if isinstance(e, FileNotFoundError):
        return f"The folder {folder} doesn't exist (anymore)."
    if getattr(e, "errno", None) == 28:
        return f"The drive for {folder} is full."
    return f"{e.strerror or e.__class__.__name__}: {folder}"


def check_folder(dest: Destination) -> Path:
    folder = Path(dest.path)
    if not dest.path.strip():
        raise SaveError(f"'{dest.name}' has no folder set.")
    if not folder.exists():
        raise SaveError(f"The folder for '{dest.name}' doesn't exist:\n{folder}")
    if not folder.is_dir():
        raise SaveError(f"'{folder}' is a file, not a folder.")
    return folder


def save_items(items, dest: Destination, pattern: str, prefix: str = "", when: datetime | None = None) -> SaveResult:
    """items: objects with .kind ('image'|'file'), .ext, .original_stem, .source (Path for files)
    and .write_to(fileobj) for images. Files are copied byte-for-byte; sources are only read."""
    folder = check_folder(dest)
    when = when or datetime.now()
    res = SaveResult(dest)
    for n, item in enumerate(items, 1):
        name = render_name(pattern, dest.name, prefix, n, when, item.original_stem, item.ext)
        path = None
        try:
            path, fh = _exclusive_path(folder, name)
            try:
                with fh:
                    if item.kind == "file":
                        with open(item.source, "rb") as src:
                            shutil.copyfileobj(src, fh, 1024 * 1024)
                    else:
                        item.write_to(fh)
            except BaseException:
                try:
                    os.remove(path)           # remove our own half-written file only
                except OSError:
                    pass
                raise
            if item.kind == "file":
                try:
                    st = os.stat(item.source)
                    os.utime(path, (st.st_atime, st.st_mtime))
                except OSError:
                    pass
            res.created.append(Created(path, item, path.stat().st_size))
        except PermissionError as e:
            msg = friendly_os_error(e, folder)
            res.failed.append((item, msg))
            # no permission for the folder → the rest will fail the same way
            for rest in items[n:]:
                res.failed.append((rest, msg))
            break
        except FileNotFoundError as e:
            if item.kind == "file" and not Path(item.source).exists():
                res.failed.append((item, f"The original file is gone: {item.source}"))
            else:
                res.failed.append((item, friendly_os_error(e, folder)))
        except OSError as e:
            res.failed.append((item, friendly_os_error(e, folder)))
        except SaveError as e:
            res.failed.append((item, str(e)))
    return res


def undo_save(result: SaveResult):
    """Delete exactly the files the save created (if unchanged since). Returns (removed, kept_msgs)."""
    removed, kept = [], []
    for c in result.created:
        p = Path(c.path)
        try:
            if not p.exists():
                removed.append(c)          # already gone — still put the image back
                continue
            if p.stat().st_size != c.size:
                kept.append(f"{p.name} was changed after saving, so it was left alone.")
                continue
            os.remove(p)
            removed.append(c)
        except OSError as e:
            kept.append(f"{p.name}: {e.strerror or e}")
    return removed, kept


def collect_image_paths(paths):
    """Expand dropped paths: image files as-is, folders → image files inside (recursively), sorted."""
    out, seen = [], set()
    for raw in paths:
        p = Path(raw)
        try:
            if p.is_dir():
                found = sorted((f for f in p.rglob("*") if f.is_file() and f.suffix.lower() in IMAGE_EXTS),
                               key=lambda f: str(f).lower())
            elif p.is_file() and p.suffix.lower() in IMAGE_EXTS:
                found = [p]
            else:
                found = []
        except OSError:
            found = []
        for f in found:
            key = str(f.resolve()).lower()
            if key not in seen:
                seen.add(key)
                out.append(f)
    return out
