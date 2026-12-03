; ---------------------------------------------------------------------------
; StampOffice - Inno Setup 6 installer
;
;   Built by packaging\build.bat (after PyInstaller), or by hand:
;   "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" packaging\StampOffice.iss
;
; Installs the five programs from dist\StampOffice (one folder, shared _internal).
; Installation for the current user (no administrator rights, %LOCALAPPDATA%\Programs)
; or, on request, for all users (C:\Program Files: the Databases and Photos folders
; are then made writable for the users).
; Catalogues, collection, mount boxes, photos and settings are NEVER replaced by an
; update nor deleted by the uninstallation.
; ---------------------------------------------------------------------------

#define AppName      "StampOffice"
#define AppVersion   "2026.12"
#define AppPublisher "Boris du Reau"
#define SourceDir    "..\dist\StampOffice"

[Setup]
; Do not change AppId: it identifies the installation for the updates
AppId={{373F4232-C05E-4222-B215-414ADE83EC88}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; Current user by default; the user may choose "all users" (administrator)
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\installer
OutputBaseFilename=StampOffice-Setup-{#AppVersion}
SetupIconFile=..\StampAlbum\stamp_book.ico
UninstallDisplayIcon={app}\StampAlbum.exe
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ShowLanguageDialog=auto
LanguageDetectionMethod=uilanguage
; Close the programs of the suite if they are running during an update
CloseApplications=yes
RestartApplications=no
ChangesAssociations=yes

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
fr.AssocSta=Ouvrir les albums (.sta) avec Stamp Album
en.AssocSta=Open albums (.sta) with Stamp Album
fr.OtherTasks=Autres options :
en.OtherTasks=Other options:
fr.AlbumFile=Album Stamp Album
en.AlbumFile=Stamp Album album

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "assocsta"; Description: "{cm:AssocSta}"; GroupDescription: "{cm:OtherTasks}"

[InstallDelete]
; Libraries of the previous version (avoid mixing two versions of Qt or Python)
Type: filesandordirs; Name: "{app}\_internal"

[Dirs]
; User data folders: writable by the users when installed in C:\Program Files
Name: "{app}\Databases"; Permissions: users-modify; Check: IsAdminInstallMode
Name: "{app}\Photos";    Permissions: users-modify; Check: IsAdminInstallMode
Name: "{app}\Databases"; Check: not IsAdminInstallMode
Name: "{app}\Photos";    Check: not IsAdminInstallMode

[Files]
; Programs and shared libraries (replaced at each update)
Source: "{#SourceDir}\*.exe";        DestDir: "{app}";           Flags: ignoreversion
Source: "{#SourceDir}\_internal\*";  DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs
; Resources (replaced at each update)
Source: "{#SourceDir}\Images\*";     DestDir: "{app}\Images";    Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#SourceDir}\locale\*";     DestDir: "{app}\locale";    Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#SourceDir}\Help\*";       DestDir: "{app}\Help";      Flags: ignoreversion recursesubdirs createallsubdirs
; User data and settings: installed only if absent, never removed
Source: "{#SourceDir}\Databases\*";  DestDir: "{app}\Databases"; Flags: onlyifdoesntexist uninsneveruninstall recursesubdirs createallsubdirs skipifsourcedoesntexist
Source: "{#SourceDir}\Photos\*";     DestDir: "{app}\Photos";    Flags: onlyifdoesntexist uninsneveruninstall recursesubdirs createallsubdirs skipifsourcedoesntexist
Source: "{#SourceDir}\*.cfg";        DestDir: "{app}";           Flags: onlyifdoesntexist uninsneveruninstall skipifsourcedoesntexist

[Icons]
Name: "{group}\Stamp Album";      Filename: "{app}\StampAlbum.exe"
Name: "{group}\StampDatabase";    Filename: "{app}\StampDatabase.exe"
Name: "{group}\StampCatalogue";   Filename: "{app}\StampCatalogue.exe"
Name: "{group}\StampPhoto";       Filename: "{app}\StampPhoto.exe"
Name: "{group}\AlbumConverter";   Filename: "{app}\AlbumConverter.exe"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Stamp Album"; Filename: "{app}\StampAlbum.exe"; Tasks: desktopicon

[Registry]
; .sta -> Stamp Album (HKA: current user, or all users for an administrator install)
Root: HKA; Subkey: "Software\Classes\.sta"; ValueType: string; ValueName: ""; ValueData: "StampOffice.Album"; Flags: uninsdeletevalue; Tasks: assocsta
Root: HKA; Subkey: "Software\Classes\StampOffice.Album"; ValueType: string; ValueName: ""; ValueData: "{cm:AlbumFile}"; Flags: uninsdeletekey; Tasks: assocsta
Root: HKA; Subkey: "Software\Classes\StampOffice.Album\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\StampAlbum.exe,0"; Tasks: assocsta
Root: HKA; Subkey: "Software\Classes\StampOffice.Album\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\StampAlbum.exe"" ""%1"""; Tasks: assocsta

[Run]
Filename: "{app}\StampAlbum.exe"; Description: "{cm:LaunchProgram,Stamp Album}"; Flags: nowait postinstall skipifsilent
