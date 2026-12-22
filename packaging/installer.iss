; Inno Setup script for the Dear Moments installer. Built by packaging\build.ps1.
; The program goes to Program Files; photos, events and settings stay in the data folder
; (C:\DearMoments, or C:\StallSync on laptops that had StallSync before), so installing
; a new version (or uninstalling) never touches them.
#ifndef AppVer
  #define AppVer "0.0.0"
#endif

[Setup]
; same AppId as StallSync 3.0: installing Dear Moments upgrades it in place
AppId={{6B0E5B8C-3F1D-4C55-9A3E-5D1C7A2F9E41}
AppName=Dear Moments
AppVersion={#AppVer}
AppVerName=Dear Moments {#AppVer}
AppPublisher=Dear Moments
AppPublisherURL=https://github.com/nanitdr006/stallsync
DefaultDirName={autopf}\Dear Moments
DefaultGroupName=Dear Moments
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=DearMoments-Setup-{#AppVer}
SetupIconFile=..\build\stallsync.ico
UninstallDisplayIcon={app}\DearMoments.exe
UninstallDisplayName=Dear Moments
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"
Name: "autostart"; Description: "Start Dear Moments automatically when Windows starts"; Flags: unchecked

[InstallDelete]
; leftovers of StallSync 3.0 (same app, old name)
Type: files; Name: "{app}\StallSync.exe"
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{autodesktop}\StallSync.lnk"
Type: files; Name: "{autoprograms}\StallSync.lnk"
Type: files; Name: "{autoprograms}\StallSync data folder.lnk"
Type: files; Name: "{commonstartup}\StallSync.lnk"

[Dirs]
Name: "{code:DataDir}"; Permissions: users-modify; Flags: uninsneveruninstall
Name: "{code:DataDir}\hotfolder"; Flags: uninsneveruninstall

[Files]
Source: "..\dist\DearMoments\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\templates\*"; DestDir: "{code:DataDir}\templates"; Flags: onlyifdoesntexist uninsneveruninstall recursesubdirs
Source: "..\config.example.yaml"; DestDir: "{code:DataDir}"; Flags: ignoreversion uninsneveruninstall

[Icons]
Name: "{autoprograms}\Dear Moments"; Filename: "{app}\DearMoments.exe"
Name: "{autoprograms}\Dear Moments data folder"; Filename: "{code:DataDir}"
Name: "{autodesktop}\Dear Moments"; Filename: "{app}\DearMoments.exe"; Tasks: desktopicon
Name: "{commonstartup}\Dear Moments"; Filename: "{app}\DearMoments.exe"; Parameters: "--no-browser"; Tasks: autostart

[Run]
; Let phones and cameras reach the laptop on any network (Wi-Fi hotspots are often "Public").
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""StallSync"""; Flags: runhidden
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Dear Moments"""; Flags: runhidden
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""Dear Moments"" dir=in action=allow program=""{app}\DearMoments.exe"" enable=yes profile=any"; Flags: runhidden; StatusMsg: "Allowing phones and cameras to connect..."
Filename: "{app}\DearMoments.exe"; Description: "Start Dear Moments now"; Flags: nowait postinstall skipifsilent
; After a one-click update from inside the app, start the new version again.
Filename: "{app}\DearMoments.exe"; Flags: nowait runasoriginaluser; Check: IsUpdate

[UninstallRun]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Dear Moments"""; Flags: runhidden; RunOnceId: "fwrule"

[Code]
function IsUpdate(): Boolean;
begin
  Result := ExpandConstant('{param:UPDATE|0}') = '1';
end;

{ Must match stallsync.config.data_dir(): keep C:\StallSync if it is there. }
function DataDir(Param: String): String;
begin
  if DirExists(ExpandConstant('{sd}\StallSync')) then
    Result := ExpandConstant('{sd}\StallSync')
  else
    Result := ExpandConstant('{sd}\DearMoments');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  { Make sure no old copy is still running and holding files. }
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM DearMoments.exe /F', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM StallSync.exe /F', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;
