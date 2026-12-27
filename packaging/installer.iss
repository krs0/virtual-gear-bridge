; Inno Setup script. build.ps1 passes in AppVersion.
#define AppName "Virtual Gear Bridge"

[Setup]
AppId={{6E0D0B5C-3A0F-4B57-9C53-2F1D7C9A41E8}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=krs0
AppPublisherURL=https://github.com/krs0/virtual-gear-bridge
LicenseFile=..\LICENSE
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\{#AppName}.exe
; For this user only, so no administrator rights are needed.
PrivilegesRequired=lowest
DefaultDirName={autopf}\{#AppName}
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; Closing the app by force would leave the KICKR with the wrong wheel size.
AppMutex=VirtualGearBridge
CloseApplications=no
WizardStyle=modern
SolidCompression=yes
OutputDir=..\dist
OutputBaseFilename=VirtualGearBridge-Setup-x64

[Tasks]
Name: desktopicon; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\{#AppName}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppName}.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppName}.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppName}.exe"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
