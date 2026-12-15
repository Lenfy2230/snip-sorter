"""Windows integration: global hotkey, Start with Windows, Start-menu shortcut, focus.
Everything here uses local Windows APIs only (user32 / registry under HKCU) — no admin rights, no network.
On other systems these functions quietly do nothing so the app can still be developed/tested."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Signal

IS_WIN = sys.platform == "win32"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "SnipSorter"

if IS_WIN:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY = 0x0312
HOTKEY_ID = 0x5A11

_NAMED_VK = {
    "SPACE": 0x20, "PGUP": 0x21, "PAGEUP": 0x21, "PGDOWN": 0x22, "PAGEDOWN": 0x22, "END": 0x23,
    "HOME": 0x24, "LEFT": 0x25, "UP": 0x26, "RIGHT": 0x27, "DOWN": 0x28, "PRINT": 0x2C,
    "INS": 0x2D, "INSERT": 0x2D, "DEL": 0x2E, "DELETE": 0x2E, "TAB": 0x09, "ESC": 0x1B,
    "ESCAPE": 0x1B, "BACKSPACE": 0x08, "RETURN": 0x0D, "ENTER": 0x0D, "PAUSE": 0x13,
    ";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF, "`": 0xC0,
    "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE,
}


def parse_hotkey(text: str):
    """'Ctrl+Alt+V' → (modifiers, vk). Raises ValueError with a plain message."""
    text = (text or "").strip()
    if not text:
        raise ValueError("No hotkey set.")
    parts = [p for p in text.replace(" ", "").split("+")]
    if text.endswith("++"):                 # e.g. "Ctrl++"
        parts = parts[:-2] + ["+"]
    *mods, key = parts
    m = 0
    for mod in mods:
        u = mod.upper()
        if u in ("CTRL", "CONTROL"):
            m |= MOD_CONTROL
        elif u == "ALT":
            m |= MOD_ALT
        elif u == "SHIFT":
            m |= MOD_SHIFT
        elif u in ("META", "WIN", "WINDOWS"):
            m |= MOD_WIN
        else:
            raise ValueError(f"Unknown modifier '{mod}'.")
    ku = key.upper()
    if len(ku) == 1 and (ku.isalpha() or ku.isdigit()):
        vk = ord(ku)
    elif ku.startswith("F") and ku[1:].isdigit() and 1 <= int(ku[1:]) <= 24:
        vk = 0x6F + int(ku[1:])
    elif ku in _NAMED_VK:
        vk = _NAMED_VK[ku]
    elif key == "+":
        vk = 0xBB
    else:
        raise ValueError(f"'{key}' can't be used as a global hotkey.")
    if m == 0 and not (0x70 <= vk <= 0x87):
        raise ValueError("A global hotkey needs Ctrl, Alt, Shift or Win (or use an F-key).")
    return m, vk


class _Filter(QAbstractNativeEventFilter):
    def __init__(self, on_hotkey):
        super().__init__()
        self._on_hotkey = on_hotkey

    def nativeEventFilter(self, eventType, message):
        try:
            if bytes(eventType) == b"windows_generic_MSG":
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                    self._on_hotkey()
                    return True, 0
        except Exception:
            pass
        return False, 0


class HotkeyManager(QObject):
    """Registers one system-wide hotkey with RegisterHotKey (no admin needed)."""
    triggered = Signal()

    def __init__(self, app):
        super().__init__()
        self.current = ""
        self._registered = False
        if IS_WIN:
            self._filter = _Filter(self.triggered.emit)
            app.installNativeEventFilter(self._filter)

    def register(self, text: str):
        """Returns (ok, message)."""
        self.unregister()
        if not text:
            self.current = ""
            return True, "Global hotkey turned off."
        try:
            mods, vk = parse_hotkey(text)
        except ValueError as e:
            return False, str(e)
        if not IS_WIN:
            self.current = text
            return True, ""
        if user32.RegisterHotKey(None, HOTKEY_ID, mods | MOD_NOREPEAT, vk):
            self._registered = True
            self.current = text
            return True, ""
        return False, (f"{text} is already used by another app, so it couldn't be set as the "
                       "Snip Sorter hotkey. Pick a different one in Settings.")

    def unregister(self):
        if IS_WIN and self._registered:
            user32.UnregisterHotKey(None, HOTKEY_ID)
        self._registered = False


# ------------------------------------------------------------------ focus
def bring_to_front(widget):
    from PySide6.QtCore import Qt
    widget.show()
    if widget.windowState() & Qt.WindowMinimized:
        widget.setWindowState(widget.windowState() & ~Qt.WindowMinimized)
    widget.raise_()
    widget.activateWindow()
    if IS_WIN:
        try:
            hwnd = int(widget.winId())
            user32.ShowWindow(hwnd, 9)        # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
        except Exception:
            pass


def allow_other_to_foreground():
    if IS_WIN:
        try:
            user32.AllowSetForegroundWindow(0xFFFFFFFF)   # ASFW_ANY
        except Exception:
            pass


# ------------------------------------------------------------------ startup / shortcut
def launch_command(minimized=True) -> str:
    if getattr(sys, "frozen", False):
        cmd = f'"{sys.executable}"'
    else:
        exe = Path(sys.executable)
        pyw = exe.with_name("pythonw.exe")
        script = Path(sys.argv[0]).resolve()
        cmd = f'"{pyw if pyw.exists() else exe}" "{script}"'
    return cmd + (" --minimized" if minimized else "")


def startup_enabled() -> bool:
    if not IS_WIN:
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_VALUE)
            return True
    except OSError:
        return False


def set_startup(enabled: bool):
    """Adds/removes Snip Sorter under HKCU\\...\\Run (current user only, no admin)."""
    if not IS_WIN:
        return
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if enabled:
            winreg.SetValueEx(k, RUN_VALUE, 0, winreg.REG_SZ, launch_command(minimized=True))
        else:
            try:
                winreg.DeleteValue(k, RUN_VALUE)
            except FileNotFoundError:
                pass


def create_start_menu_shortcut() -> Path:
    """Creates %APPDATA%\\Microsoft\\Windows\\Start Menu\\Programs\\Snip Sorter.lnk (no admin)."""
    if not IS_WIN:
        raise OSError("Start menu shortcuts only exist on Windows.")
    programs = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    lnk = programs / "Snip Sorter.lnk"
    if getattr(sys, "frozen", False):
        target, args, icon = sys.executable, "", sys.executable
    else:
        exe = Path(sys.executable)
        pyw = exe.with_name("pythonw.exe")
        target, args, icon = str(pyw if pyw.exists() else exe), f'"{Path(sys.argv[0]).resolve()}"', str(exe)

    def q(s):
        return "'" + str(s).replace("'", "''") + "'"
    ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut({q(lnk)});"
          f"$s.TargetPath={q(target)};$s.Arguments={q(args)};$s.IconLocation={q(icon)};"
          f"$s.WorkingDirectory={q(Path(target).parent)};$s.Save()")
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps],
                       capture_output=True, text=True, timeout=30,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0 or not lnk.exists():
        raise OSError((r.stderr or "PowerShell couldn't create the shortcut.").strip()[:300])
    return lnk


def open_folder(path):
    p = str(path)
    if IS_WIN:
        os.startfile(p)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", p])
    else:
        subprocess.Popen(["xdg-open", p])
