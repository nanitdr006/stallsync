; Inno Setup script for the StallSync installer. Built by packaging\build.ps1.
; The program goes to Program Files; photos, events and settings stay in C:\StallSync,
; so installing a new version (or uninstalling) never touches them.
#ifndef AppVer
  #define AppVer "0.0.0"
#endif

[Setup]
AppId={{6B0E5B8C-3F1D-4C55-9A3E-5D1C7A2F9E41}
AppName=StallSync
AppVersion={#AppVer}
AppVerName=StallSync {#AppVer}
AppPublisher=StallSync
AppPublisherURL=https://github.com/nanitdr006/stallsync
DefaultDirName={autopf}\StallSync
DefaultGroupName=StallSync
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=StallSync-Setup-{#AppVer}
SetupIconFile=..\build\stallsync.ico
UninstallDisplayIcon={app}\StallSync.exe
UninstallDisplayName=StallSync
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"
Name: "autostart"; Description: "Start StallSync automatically when Windows starts"; Flags: unchecked

[Dirs]
Name: "{sd}\StallSync"; Permissions: users-modify; Flags: uninsneveruninstall
Name: "{sd}\StallSync\hotfolder"; Flags: uninsneveruninstall

[Files]
Source: "..\dist\StallSync\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\templates\*"; DestDir: "{sd}\StallSync\templates"; Flags: onlyifdoesntexist uninsneveruninstall recursesubdirs
Source: "..\config.example.yaml"; DestDir: "{sd}\StallSync"; Flags: ignoreversion uninsneveruninstall

[Icons]
Name: "{autoprograms}\StallSync"; Filename: "{app}\StallSync.exe"
Name: "{autoprograms}\StallSync data folder"; Filename: "{sd}\StallSync"
Name: "{autodesktop}\StallSync"; Filename: "{app}\StallSync.exe"; Tasks: desktopicon
Name: "{commonstartup}\StallSync"; Filename: "{app}\StallSync.exe"; Parameters: "--no-browser"; Tasks: autostart

[Run]
; Let phones and cameras reach the laptop on any network (Wi-Fi hotspots are often "Public").
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""StallSync"""; Flags: runhidden
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""StallSync"" dir=in action=allow program=""{app}\StallSync.exe"" enable=yes profile=any"; Flags: runhidden; StatusMsg: "Allowing phones and cameras to connect..."
Filename: "{app}\StallSync.exe"; Description: "Start StallSync now"; Flags: nowait postinstall skipifsilent
; After a one-click update from inside the app, start the new version again.
Filename: "{app}\StallSync.exe"; Flags: nowait runasoriginaluser; Check: IsUpdate

[UninstallRun]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""StallSync"""; Flags: runhidden; RunOnceId: "fwrule"

[Code]
function IsUpdate(): Boolean;
begin
  Result := ExpandConstant('{param:UPDATE|0}') = '1';
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  { Make sure no old copy is still running and holding files. }
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM StallSync.exe /F', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;
