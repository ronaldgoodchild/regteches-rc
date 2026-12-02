; REGTeches RC - Setup program (Inno Setup 6).  Built by release\build_release.py; to build by hand:
;   ISCC.exe /DMyVersion=3.1.0 /DPkgDir=<folder with RC.exe and manual\> /DArtDir=<wizard pictures> /DOutDir=<folder> RC.iss
; Developed by Ronald Goodchild, REGTeches.
#ifndef MyVersion
  #define MyVersion "0.0.0"
#endif
#define MyName "REGTeches RC"
#define MyPublisher "REGTeches"
#define MyUrl "https://github.com/ronaldgoodchild/regteches-rc"

[Setup]
AppId={{6B1D2C7E-4F0A-4D55-9C1E-52A8E0C3A7D1}
AppName={#MyName}
AppVersion={#MyVersion}
AppVerName={#MyName} {#MyVersion}
AppPublisher={#MyPublisher}
AppPublisherURL={#MyUrl}
AppSupportURL={#MyUrl}/issues
AppUpdatesURL={#MyUrl}/releases
AppCopyright=Copyright (c) 2026 Ronald Goodchild (REGTeches)
VersionInfoVersion={#MyVersion}
VersionInfoCompany={#MyPublisher}
VersionInfoDescription={#MyName} Setup
VersionInfoProductName={#MyName}
DefaultDirName={autopf}\{#MyName}
DefaultGroupName={#MyName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile={#PkgDir}\LICENSE
SetupIconFile={#PkgDir}\source\rc.ico
UninstallDisplayIcon={app}\RC.exe
UninstallDisplayName={#MyName} {#MyVersion}
OutputDir={#OutDir}
OutputBaseFilename=REGTeches_RC_Setup_{#MyVersion}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
WizardImageFile={#ArtDir}\wizard_big.bmp,{#ArtDir}\wizard_big_2x.bmp
WizardSmallImageFile={#ArtDir}\wizard_small.bmp,{#ArtDir}\wizard_small_2x.bmp
CloseApplications=yes
RestartApplications=no
ChangesAssociations=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
WelcomeLabel2=This will install [name/ver] on your computer.%n%nOne window for every server: SSH terminal, file manager, Remote Desktop, VNC, tunnels, live server stats and drive letters for network shares and SFTP / FTP servers.%n%nIt is recommended that you close other programs before continuing.

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "drivemenu"; Description: "Add &Map a drive... and Disconnect a drive... to the right-click menu of the RC shortcuts"; GroupDescription: "Right-click menus (Windows 11: under Show more options):"
Name: "foldermenu"; Description: "Add &Open in REGTeches RC to the right-click menu of folders"; GroupDescription: "Right-click menus (Windows 11: under Show more options):"

[Files]
Source: "{#PkgDir}\RC.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#PkgDir}\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#PkgDir}\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#PkgDir}\CHANGELOG.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#PkgDir}\QUICK START.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#PkgDir}\manual\*"; DestDir: "{app}\manual"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyName}\{#MyName}"; Filename: "{app}\RC.exe"; WorkingDir: "{app}"; Comment: "Remote Connection Manager"
Name: "{autoprograms}\{#MyName}\{#MyName} manual"; Filename: "{app}\manual\index.html"; Comment: "Pictures, video and a step-by-step guide"
Name: "{autoprograms}\{#MyName}\All features"; Filename: "{app}\manual\features.html"
Name: "{autoprograms}\{#MyName}\Your data folder"; Filename: "{code:DataDir}"
Name: "{autoprograms}\{#MyName}\Uninstall {#MyName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyName}"; Filename: "{app}\RC.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Registry]
; Right-click the RC shortcuts: Map a drive... / Disconnect a drive... (small windows that do not open the whole program)
Root: HKA; Subkey: "Software\Classes\lnkfile\shell\REGTeches.REGTechesRC.map"; ValueType: string; ValueName: "MUIVerb"; ValueData: "Map a drive..."; Flags: uninsdeletekey; Tasks: drivemenu
Root: HKA; Subkey: "Software\Classes\lnkfile\shell\REGTeches.REGTechesRC.map"; ValueType: string; ValueName: "AppliesTo"; ValueData: "System.FileName:=""{#MyName}.lnk"""; Tasks: drivemenu
Root: HKA; Subkey: "Software\Classes\lnkfile\shell\REGTeches.REGTechesRC.map"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\RC.exe"""; Tasks: drivemenu
Root: HKA; Subkey: "Software\Classes\lnkfile\shell\REGTeches.REGTechesRC.map\command"; ValueType: string; ValueName: ""; ValueData: """{app}\RC.exe"" --drive-pick map"; Tasks: drivemenu
Root: HKA; Subkey: "Software\Classes\lnkfile\shell\REGTeches.REGTechesRC.disconnect"; ValueType: string; ValueName: "MUIVerb"; ValueData: "Disconnect a drive..."; Flags: uninsdeletekey; Tasks: drivemenu
Root: HKA; Subkey: "Software\Classes\lnkfile\shell\REGTeches.REGTechesRC.disconnect"; ValueType: string; ValueName: "AppliesTo"; ValueData: "System.FileName:=""{#MyName}.lnk"""; Tasks: drivemenu
Root: HKA; Subkey: "Software\Classes\lnkfile\shell\REGTeches.REGTechesRC.disconnect"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\RC.exe"""; Tasks: drivemenu
Root: HKA; Subkey: "Software\Classes\lnkfile\shell\REGTeches.REGTechesRC.disconnect\command"; ValueType: string; ValueName: ""; ValueData: """{app}\RC.exe"" --drive-pick disconnect"; Tasks: drivemenu
; Right-click a folder (or the empty space inside one): Open in REGTeches RC
Root: HKA; Subkey: "Software\Classes\Directory\shell\REGTeches.RC.open"; ValueType: string; ValueName: "MUIVerb"; ValueData: "Open in {#MyName}"; Flags: uninsdeletekey; Tasks: foldermenu
Root: HKA; Subkey: "Software\Classes\Directory\shell\REGTeches.RC.open"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\RC.exe"""; Tasks: foldermenu
Root: HKA; Subkey: "Software\Classes\Directory\shell\REGTeches.RC.open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\RC.exe"" --local-dir ""%1"""; Tasks: foldermenu
Root: HKA; Subkey: "Software\Classes\Directory\Background\shell\REGTeches.RC.open"; ValueType: string; ValueName: "MUIVerb"; ValueData: "Open in {#MyName}"; Flags: uninsdeletekey; Tasks: foldermenu
Root: HKA; Subkey: "Software\Classes\Directory\Background\shell\REGTeches.RC.open"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\RC.exe"""; Tasks: foldermenu
Root: HKA; Subkey: "Software\Classes\Directory\Background\shell\REGTeches.RC.open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\RC.exe"" --local-dir ""%V"""; Tasks: foldermenu

[UninstallDelete]
Type: files; Name: "{app}\rc_data_dir.txt"

[Run]
Filename: "{app}\RC.exe"; Description: "Start {#MyName} now"; Flags: nowait postinstall skipifsilent runasoriginaluser

[Code]
var
  DataPage: TInputDirWizardPage;
  UninstallDataFolder: String;

function UserDefaultDataDir: String;
begin
  Result := ExpandConstant('{userappdata}\REGTeches\RC');
end;

function DataDir(Param: String): String;
begin
  Result := '';
  if DataPage <> nil then
    Result := Trim(DataPage.Values[0]);
  if Result = '' then
    Result := UserDefaultDataDir;
end;

procedure InitializeWizard;
begin
  DataPage := CreateInputDirPage(wpSelectDir,
    'Your data folder',
    'Where should RC keep your servers, saved logins and settings?',
    'RC keeps this folder separate from the program, so updating or reinstalling RC never touches your servers. ' +
    'To move to another PC, use File > Backup in RC.' + #13#10 + #13#10 +
    'Setup will use the folder below. To choose a different one, click Browse.',
    False, '');
  DataPage.Add('');
  DataPage.Values[0] := UserDefaultDataDir;
end;

procedure CurPageChanged(CurPageID: Integer);
var
  Previous: AnsiString;
  Choice: String;
begin
  if CurPageID = DataPage.ID then
  begin
    { an earlier install keeps its folder; /DATADIR=... on the command line wins (silent installs) }
    Choice := ExpandConstant('{param:DATADIR|}');
    if Choice = '' then
      if LoadStringFromFile(WizardDirValue + '\rc_data_dir.txt', Previous) then
        Choice := Trim(String(Previous));
    if Choice <> '' then
      DataPage.Values[0] := Choice;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Folder, Given: String;
begin
  if CurStep = ssPostInstall then
  begin
    Given := ExpandConstant('{param:DATADIR|}');
    if (Given <> '') and (WizardSilent) then
      Folder := Given
    else
      Folder := DataDir('');
    ForceDirectories(Folder);
    SaveStringToFile(ExpandConstant('{app}\rc_data_dir.txt'), Folder + #13#10, False);
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Previous: AnsiString;
begin
  if CurUninstallStep = usUninstall then
  begin
    UninstallDataFolder := '';
    if LoadStringFromFile(ExpandConstant('{app}\rc_data_dir.txt'), Previous) then
      UninstallDataFolder := Trim(String(Previous));
  end;
  if CurUninstallStep = usPostUninstall then
    if (UninstallDataFolder <> '') and DirExists(UninstallDataFolder) and (not UninstallSilent) then
      MsgBox('Your servers, saved logins and settings were kept in:' + #13#10 + UninstallDataFolder + #13#10 + #13#10 +
             'Delete that folder yourself if you no longer need them.', mbInformation, MB_OK);
end;