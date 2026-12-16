; Snip Sorter installer — per-user, no admin rights needed. Built by installer\build.ps1.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{4ABD27C5-DA63-4983-9321-E99763B80273}
AppName=Snip Sorter
AppVersion={#AppVersion}
AppVerName=Snip Sorter {#AppVersion}
AppPublisher=Lenfy2230
AppPublisherURL=https://github.com/Lenfy2230/snip-sorter
AppSupportURL=https://github.com/Lenfy2230/snip-sorter/issues
DefaultDirName={localappdata}\Programs\Snip Sorter
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
OutputDir={#OutDir}
OutputBaseFilename=SnipSorterSetup
SetupIconFile={#SourceDir}\assets\icon.ico
UninstallDisplayIcon={app}\assets\icon.ico
Compression=lzma2/max
SolidCompression=yes
LZMAUseSeparateProcess=yes
LZMADictionarySize=65536
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop icon"; GroupDescription: "Shortcuts:"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{userprograms}\Snip Sorter"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\Snip Sorter.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\icon.ico"
Name: "{userdesktop}\Snip Sorter"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\Snip Sorter.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\icon.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\Snip Sorter.pyw"""; WorkingDir: "{app}"; Description: "Open Snip Sorter"; Flags: nowait postinstall skipifsilent

[Registry]
; if "Start with Windows" was turned on, remove that entry when Snip Sorter is uninstalled
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "SnipSorter"; ValueType: none; Flags: uninsdeletevalue dontcreatekey

[UninstallDelete]
; files the app adds itself later (updates, graphics-card support, caches)
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\snipsorter"
Type: filesandordirs; Name: "{app}\assets"
Type: filesandordirs; Name: "{app}\.update_staging"
