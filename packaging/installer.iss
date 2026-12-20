; Inno Setup script for the NOVA installer.
; Build (after tools/release.py stage):
;   iscc /DAppVersion=0.10.0 packaging\installer.iss
; Installs per user into %LOCALAPPDATA%\Programs\NOVA, so updates can replace files
; without an administrator prompt. Commands and settings live elsewhere
; (Documents\NOVA and %APPDATA%\NOVA) and are never touched.
; Installing over an older copy keeps the folder it's in (Inno reuses it by the AppId).

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "NOVA"
#define AppExe "NOVA.exe"

[Setup]
AppId={{9BDE8A4A-24B9-4567-863D-9044E42D030E}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Existent_0
AppPublisherURL=https://github.com/Existent-0/NOVA-app
DefaultDirName={localappdata}\Programs\NOVA
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; Not the old "Void Command" Start menu folder from an earlier install.
UsePreviousGroup=no
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\out\release
OutputBaseFilename=NOVA-Setup-{#AppVersion}
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
LicenseFile=..\LICENSE
; What it does, its limits and how it uses data, with a support contact, shown before
; installing (required by the Star Citizen Developer Terms, section 4).
InfoBeforeFile=before_install.txt
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\out\stage\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; The shortcuts from before the rename (the app also tidies these when it's updated in place).
Type: files; Name: "{autoprograms}\Void Command\Void Command.lnk"
Type: dirifempty; Name: "{autoprograms}\Void Command"
Type: files; Name: "{autodesktop}\Void Command.lnk"
; The program's names until 0.16.1. VoidCommand.exe comes back as the small bridge that
; starts NOVA.exe for old pinned shortcuts; NOVA removes it once it has run.
Type: files; Name: "{app}\VoidUpdater.exe"

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "Existent0.VoidCommand"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "Existent0.VoidCommand"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Start {#AppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Files added later by updates aren't in the installer's list; remove the whole folder.
Type: filesandordirs; Name: "{app}"
; Downloaded updates and backups (commands and settings are kept).
Type: filesandordirs; Name: "{localappdata}\NOVA\updates"
Type: filesandordirs; Name: "{localappdata}\VoidCommand\updates"

[Registry]
; "Start with Windows" (set in Settings) is removed on uninstall.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "NOVA"; Flags: uninsdeletevalue dontcreatekey
; The same entry under its name until 0.16.1.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "VoidCommand"; Flags: uninsdeletevalue dontcreatekey
