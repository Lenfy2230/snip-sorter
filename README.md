# Snip Sorter

Paste your Win+Shift+S screenshots into one window, pick a folder, and save the whole batch in one click —
instead of saving each screenshot by hand.

![Snip Sorter](assets/screenshot.png)

Free for anyone to use (MIT licence). Windows 11/10, works offline, no account, never connects to the internet.

**Highlights:** Ctrl+V to add · **auto-add** every new snip (duplicates skipped) · drag in files or whole folders ·
saved destination folders with friendly names · **save all** or **save selected** (split one batch across folders) ·
never overwrites · **undo last save** · global hotkey (Ctrl+Alt+V) · lives in the tray · dark theme.

**Get it:** go to **[Releases](../../releases/latest)**, download **`SnipSorterSetup.exe`** and double-click it. No Python and no admin rights needed. It keeps itself up to date (⟳ Update).

## Install (no admin rights needed)

1. Download **`SnipSorterSetup.exe`** from **[Releases](../../releases/latest)**.
2. Double-click it. It adds **Snip Sorter** to your Start menu (and desktop if you tick it) and opens it.

Updates: click **⟳ Update** (Snip Sorter also checks once a day and shows a green bar when there's a new version).

Only one copy runs at a time. Starting it again just brings the window to the front.

<details><summary>Build it yourself (for developers)</summary>

Install Python 3.10+ and double-click `build.bat` — it runs the tests and creates `dist\SnipSorter.exe`.
</details>

## Adding snips

| How | What happens |
|---|---|
| **Ctrl+V** anywhere in the window | Adds the image on the clipboard. Paste as many times as you like. |
| **Auto-add new snips** (checkbox, or tray menu) | Every new image copied to the clipboard is added by itself, including while the window is hidden in the tray. Exact duplicates are skipped. |
| **Drag & drop** files or folders | Adds png, jpg, webp, gif and bmp files. Folders are searched for images. Other files are ignored. |
| **Global hotkey** (default **Ctrl+Alt+V**) | Brings Snip Sorter to the front from anywhere and pastes. |

In the grid: click to select, **Shift/Ctrl-click** to select several, **Delete** to remove from the
batch, **double-click** (or Enter) for a full-size preview (← → to browse, Esc to close).

## Destinations

1. Click **＋ Add destination**, give it a name (e.g. `Lobby refs`) and pick the folder with **Browse…**.
2. Pick it from the **Destination** dropdown. **Edit** renames it or changes its folder, and **Remove**
   takes it off the list (the folder and its files are never touched).

Your destinations, and the one you used last, are remembered in
`%APPDATA%\SnipSorter\settings.json`.

## Saving

* **Save N images to <destination>** (Ctrl+S) saves the whole batch and clears it.
* **Save selected (k) to <destination>** (Ctrl+Shift+S) saves only the selected thumbnails and leaves
  the rest. This lets you split one batch across several folders.
* **Name prefix** (optional) puts a word like `petsim-hub` in front of the names for this batch.
* Pasted snips are saved as **PNG**. Dropped files are **copied** in their own format, and the originals
  are never moved, changed or deleted.
* File names follow the pattern in **Settings**. The default is
  `{destination-name}_{yyyyMMdd_HHmmss}_{n}.png` → `Lobby refs_20261215_223705_1.png`.
  Tokens: `{destination-name}` `{prefix}` `{n}` `{original-name}` and any date such as `{yyyy-MM-dd}`.
* Nothing is ever overwritten. If a name is taken, `_2`, `_3` … is added.
* **Undo last save** (Ctrl+Z, or *Undo* on the green message) deletes only the files that last save
  created and puts the images back in the batch. A file you changed after saving is left alone.

## Hotkey, tray and startup

* Change or turn off the hotkey in **⚙ Settings** (click the box, press the new keys). If another app
  already uses that combination, Snip Sorter tells you and keeps the old one.
* Closing the window keeps Snip Sorter running in the **tray**, so auto-add keeps working.
  Right-click the tray icon for **Show / Auto-add new snips / Quit**. You can turn this off in Settings.
* **Start with Windows** in Settings starts it quietly in the tray when you log in. It uses the
  current-user startup list, so no admin rights are needed.

## Privacy

Snip Sorter never connects to the internet. It only reads the clipboard, the files you add, and writes
to the folders you choose plus its own settings folder.

## Source

Built with Python + PySide6, packaged with PyInstaller.

`snipsorter/core.py` handles naming, saving, undo and settings. `snipsorter/winint.py` handles the hotkey, startup
and shortcut. `snipsorter/app.py` is the window. `tests/` has the acceptance tests (`pytest tests`).
