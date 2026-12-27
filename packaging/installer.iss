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
; The app's own colours, with its gears behind the pages.
WizardStyle=modern dark windows11 hidebevels
WizardBackColor=#16191c
WizardBackImageFile=background.png
WizardImageFile=
WizardSmallImageFile=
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

[Code]
var
  AppsPage: TWizardPage;
  Rouvy, Zwift: TNewCheckBox;

{ The apps turned off in the settings of an earlier install, or an empty text. }
function HiddenApps: String;
var
  Settings: AnsiString;
begin
  Result := '';
  if LoadStringFromFile(ExpandConstant('{%USERPROFILE}\.virtual-gear-bridge.json'), Settings) then
  begin
    Result := String(Settings);
    if Pos('"hidden_apps"', Result) = 0 then
      Result := ''
    else
    begin
      Delete(Result, 1, Pos('"hidden_apps"', Result) - 1);
      Delete(Result, Pos(']', Result) + 1, Length(Result));
    end;
  end;
end;

{ Not CreateInputOptionPage: on a high-resolution screen it cuts off its tick boxes. }
function AddCheckBox(Name: String; Top: Integer): TNewCheckBox;
begin
  Result := TNewCheckBox.Create(AppsPage);
  Result.Parent := AppsPage.Surface;
  Result.Caption := Name;
  Result.Top := Top;
  Result.Width := AppsPage.SurfaceWidth;
  Result.Height := ScaleY(21);
end;

procedure InitializeWizard;
var
  Intro: TNewStaticText;
  Hidden: String;
begin
  { Without a margin these lists cut off their tick boxes on a high-resolution screen. }
  WizardForm.TasksList.Offset := ScaleX(4);
  WizardForm.RunList.Offset := ScaleX(4);

  AppsPage := CreateCustomPage(wpSelectDir, 'Training apps', 'Which apps do you ride in?');
  Intro := TNewStaticText.Create(AppsPage);
  Intro.Parent := AppsPage.Surface;
  Intro.WordWrap := True;
  Intro.Width := AppsPage.SurfaceWidth;
  Intro.Caption := 'Choose one or both. You can change this later in the app: click the cog wheel to open Settings.';
  Intro.AdjustHeight;
  Rouvy := AddCheckBox('Rouvy', Intro.Top + Intro.Height + ScaleY(12));
  Zwift := AddCheckBox('Zwift', Rouvy.Top + Rouvy.Height + ScaleY(4));
  Hidden := HiddenApps;
  if Hidden <> '' then  { an update: start from the choice made before }
  begin
    Rouvy.Checked := Pos('"rouvy"', Hidden) = 0;
    Zwift.Checked := Pos('"zwift"', Hidden) = 0;
  end;
end;

function AppChosen: Boolean;
begin
  Result := Rouvy.Checked or Zwift.Checked;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = AppsPage.ID) and not AppChosen and not WizardSilent then
  begin
    MsgBox('Choose at least one app.', mbInformation, MB_OK);
    Result := False;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Chosen: String;
  ExitCode: Integer;
begin
  if (CurStep = ssPostInstall) and AppChosen then
  begin
    Chosen := 'choose';
    if Rouvy.Checked then
      Chosen := Chosen + ' rouvy';
    if Zwift.Checked then
      Chosen := Chosen + ' zwift';
    { The app saves it, so everything else in its settings is kept. }
    if not Exec(ExpandConstant('{app}\{#AppName}.exe'), Chosen, '', SW_HIDE, ewWaitUntilTerminated, ExitCode)
      or (ExitCode <> 0) then
      SuppressibleMsgBox('Your choice of apps could not be saved. Choose them in the app, under Settings.',
        mbInformation, MB_OK, IDOK);
  end;
end;
