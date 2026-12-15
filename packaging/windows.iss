; ASCLII, installation par utilisateur. Chaque session garde sa propre version.
#ifndef Source
  #error Le dossier Source est obligatoire
#endif
#ifndef Version
  #error La version est obligatoire
#endif

[Setup]
AppId=mertioz.asclii
AppName=ASCLII
AppVersion={#Version}
AppPublisher=mertioz
AppPublisherURL=https://github.com/mertioz/asclii
AppUpdatesURL=https://github.com/mertioz/asclii/releases
VersionInfoVersion={#Version}.0
DefaultDirName={localappdata}\Programs\ASCLII
UsePreviousAppDir=no
UsePreviousTasks=no
DisableDirPage=yes
DisableProgramGroupPage=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=no
RestartApplications=no
ChangesEnvironment=yes
SetupMutex=mertioz.asclii.install
SetupIconFile={#Source}\asclii.ico
UninstallDisplayIcon={app}\bin\asclii.exe
CreateUninstallRegKey=not IsIsolated
OutputBaseFilename=asclii-setup-x64
Compression=lzma2/fast
SolidCompression=yes
SetupLogging=no
ShowLanguageDialog=no

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Messages]
FinishedLabel=ASCLII est installé. Dans un nouveau PowerShell, tapez asclii depuis votre projet.%n%nUtilisez /connect openai ou /connect deepseek pour ajouter une clé dans le champ masqué.

[Files]
Source: "{#Source}\asclii\*"; DestDir: "{app}\versions\{#Version}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Source}\launcher.exe"; DestDir: "{app}\bin"; DestName: "asclii.exe"; Flags: onlyifdoesntexist
Source: "{#Source}\current.txt"; DestDir: "{app}"; Flags: ignoreversion; BeforeInstall: VerifyPackage

[Icons]
Name: "{userprograms}\ASCLII"; Filename: "{app}\bin\asclii.exe"; WorkingDir: "{userdocs}"; Check: not IsIsolated
Name: "{userprograms}\Guide ASCLII"; Filename: "{app}\versions\{#Version}\Guide.html"; Check: not IsIsolated

[UninstallDelete]
Type: files; Name: "{app}\path.added"
Type: files; Name: "{app}\isolated.txt"

[Code]
var
  RemovePath: Boolean;

function IsIsolated: Boolean;
begin
  Result := (ExpandConstant('{param:ASCLIIISOLATED|0}') = '1') or
            FileExists(ExpandConstant('{app}\isolated.txt'));
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Old: AnsiString;
  Wanted: String;
  Installed, Candidate: Int64;
begin
  Result := '';
  Wanted := ExpandConstant('{param:ASCLIIUPDATE|}');
  if (Wanted <> '') and (Wanted <> '{#Version}') then begin
    Result := 'Version demandee et installateur incompatibles.';
    Exit;
  end;
  if LoadStringFromFile(ExpandConstant('{app}\current.txt'), Old) then begin
    if not StrToVersion(Trim(String(Old)), Installed) or not StrToVersion('{#Version}', Candidate) then
      Result := 'Numero de version existant incorrect.'
    else if ComparePackedVersion(Installed, Candidate) > 0 then
      Result := 'Une version plus recente est deja installee.';
  end else if FileExists(ExpandConstant('{app}\bin\asclii.exe')) or (Wanted <> '') then
    Result := 'Installation existante non reconnue. Aucun remplacement.';
end;

procedure VerifyPackage;
var
  Code: Integer;
  Folder: String;
begin
  Folder := ExpandConstant('{app}\versions\{#Version}');
  if not Exec(Folder + '\asclii.exe', '--verify-install', Folder, SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
    RaiseException('Le test de demarrage ASCLII a echoue. La version precedente reste active.');
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Bin, Value: String;
begin
  if CurStep <> ssPostInstall then Exit;
  if IsIsolated then begin
    SaveStringToFile(ExpandConstant('{app}\isolated.txt'), '1', False);
    Exit;
  end;
  Bin := ExpandConstant('{app}\bin');
  if not RegQueryStringValue(HKCU, 'Environment', 'Path', Value) then begin
    if RegValueExists(HKCU, 'Environment', 'Path') then
      RaiseException('Impossible de lire le PATH utilisateur.');
    Value := '';
  end;
  if Pos(';' + Lowercase(Bin) + ';', ';' + Lowercase(Value) + ';') = 0 then begin
    if Value <> '' then Value := ';' + Value;
    if not RegWriteExpandStringValue(HKCU, 'Environment', 'Path', Bin + Value) then
      RaiseException('Impossible de modifier le PATH utilisateur.');
    SaveStringToFile(ExpandConstant('{app}\path.added'), '1', False);
  end;
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Value, Bin: String;
  Index: Integer;
begin
  if Step = usUninstall then
    RemovePath := FileExists(ExpandConstant('{app}\path.added'));
  if (Step = usPostUninstall) and RemovePath and RegQueryStringValue(HKCU, 'Environment', 'Path', Value) then begin
    Bin := ExpandConstant('{app}\bin');
    Value := ';' + Value + ';';
    Index := Pos(';' + Lowercase(Bin) + ';', Lowercase(Value));
    if Index > 0 then begin
      Delete(Value, Index, Length(Bin) + 1);
      Value := Copy(Value, 2, Length(Value) - 2);
      RegWriteExpandStringValue(HKCU, 'Environment', 'Path', Value);
    end;
  end;
end;
