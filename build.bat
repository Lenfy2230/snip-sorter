@echo off
REM Builds dist\SnipSorter.exe. Needs Python 3.10+ (python.org). No admin rights needed.
cd /d "%~dp0"
if not exist ".buildenv\Scripts\python.exe" (
  echo Creating build environment...
  py -3 -m venv .buildenv 2>nul || python -m venv .buildenv
)
".buildenv\Scripts\python.exe" -m pip install -q --upgrade pip
".buildenv\Scripts\python.exe" -m pip install -q "PySide6-Essentials>=6.6" "pyinstaller>=6.6" pytest || goto :fail
echo Running tests...
set QT_QPA_PLATFORM=windows
".buildenv\Scripts\python.exe" -m pytest -q -p no:warnings tests || goto :fail
echo Building SnipSorter.exe...
".buildenv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name SnipSorter --icon assets\icon.ico ^
  --exclude-module tkinter --exclude-module unittest --exclude-module pydoc ^
  snip_sorter.py || goto :fail
echo.
echo Done: %~dp0dist\SnipSorter.exe
exit /b 0
:fail
echo.
echo BUILD FAILED - see the messages above.
exit /b 1
