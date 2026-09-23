; Inno Setup script for the Bridge Engine desktop app.
;
; Prereq: PyInstaller build already done (dist\BridgeEngine\ must exist --
; see bridge_engine.spec).
; Build: "C:\Users\<you>\AppData\Local\Programs\Inno Setup 6\ISCC.exe" installer.iss
; Output: installer_output\BridgeEngine-Setup-<version>.exe
;
; Installs to Program Files (PrivilegesRequired=admin below triggers the
; UAC prompt that requires -- per feedback, chosen over the no-admin
; per-user-folder alternative many desktop apps use instead).
#define MyAppName "Bridge Engine"
#define MyAppVersion "1.1.1"
#define MyAppExeName "BridgeEngine.exe"
#define MyAppPublisher "Gianni Hsieh"

[Setup]
; Fixed, random GUID identifying this app across versions/reinstalls --
; regenerating it would make Windows treat an upgrade as a different,
; unrelated program (no clean upgrade/uninstall of the old one). Do not
; change once anyone has installed a build using it.
AppId={{3D45B08C-58F1-42ED-BD1A-1C9E61742DC8}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=admin
; x64compatible (not plain x64): PyInstaller built this a native x64
; binary, but this still installs and runs fine under ARM64 Windows via
; its x64 emulation -- x64compatible allows both instead of refusing ARM64
; outright.
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=installer_output
OutputBaseFilename=BridgeEngine-Setup-{#MyAppVersion}
SetupIconFile=frontend\static\icon.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
; No Flags -- Inno Setup tasks are checked by default unless given
; "unchecked" (there's no separate "checked" flag; that was a compile
; error, confirmed directly). A Start Menu shortcut was already being
; created unconditionally before this task existed, so leaving it
; checked-by-default keeps that the default behavior for anyone who
; doesn't touch the checkbox, while still letting someone opt out.
Name: "startmenuicon"; Description: "Create a &Start Menu shortcut"; GroupDescription: "Additional shortcuts:"
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
; The whole one-dir PyInstaller output (BridgeEngine.exe + its _internal
; support files) -- see bridge_engine.spec. Must be built first; this
; script doesn't invoke PyInstaller itself.
Source: "dist\BridgeEngine\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: startmenuicon
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"; Tasks: startmenuicon
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent
