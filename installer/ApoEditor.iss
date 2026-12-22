; Inno Setup script: per-user installer for ApoEditor.
;
;   iscc installer\ApoEditor.iss                 (lean build, dist\ApoEditor)
;   iscc /DFlavor=Pro installer\ApoEditor.iss    (Pro build, dist\ApoEditorPro)
;
; Setup asks which version to install: the full one, or the Rust one
; (rust\, taken from dist\ApoEditorRust). Both use the same folder and AppId,
; so installing one replaces the other and running setup again switches back.
; Silently: /COMPONENTS=full or /COMPONENTS=rust.
;
; Installs to %LOCALAPPDATA%\Programs\ApoEditor without admin rights, upgrades
; an earlier install in place (same AppId), and registers an uninstaller in
; Apps & Features. After installing it repoints shortcuts that still open an
; older copy (a build under ...\dist\ApoEditor) and, if chosen, Equalizer APO's
; own "Configuration Editor" Start-menu entry, whose original target is kept
; so uninstalling puts it back. Before that it searches the PC for earlier
; copies (installer\scan.iss), lists them on the summary and can remove them.
;
; Equalizer APO itself is bundled (installer\vendor, not in git) and offered
; only when it is needed: "Install" when it is missing, "Update" when the
; installed EqualizerAPO.dll is older than the bundled version, nothing at all
; when it is current. Its installer runs elevated and interactively, because
; it ends in Equalizer APO's own device selector.

#ifndef Flavor
  #define Flavor ""
#endif
#define ApoVersion "1.4.2"
#define ApoInstaller "EqualizerAPO-x64-" + ApoVersion + ".exe"
; Packed file version of the bundled EqualizerAPO.dll: 1.4.2.0
#define ApoVersionMS "$00010004"
#define ApoVersionLS "$00020000"
#define AppName "ApoEditor"
#define AppVersion "2.1.0"
#define BuildName "ApoEditor" + Flavor
#define ExeName BuildName + ".exe"
#define RustName "ApoEditorRust"
#define Root ".."

[Setup]
AppId={{6B0C7E3A-6E7B-4E52-9A0C-5E2B8F1D7A41}
AppName=Configuration Editor for Equalizer APO
AppVersion={#AppVersion}
AppVerName=ApoEditor {#AppVersion}
AppPublisher=Eustakius
AppPublisherURL=https://github.com/Eustakius/equalizer-apo-editor
AppSupportURL=https://github.com/Eustakius/equalizer-apo-editor/issues
DefaultDirName={localappdata}\Programs\{#AppName}
DisableDirPage=auto
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir={#Root}\dist
OutputBaseFilename=ApoEditor{#Flavor}-Setup-{#AppVersion}
SetupIconFile={#Root}\docs\ApoEditor.ico
UninstallDisplayIcon={app}\{code:ChosenExe}
UninstallDisplayName=ApoEditor {#AppVersion}{code:ChosenEdition}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupLogging=yes
CloseApplications=yes
RestartApplications=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile={#Root}\LICENSE

; One custom type, so that setup shows just the two choices.
[Types]
Name: "custom"; Description: "Version"; Flags: iscustom

[Components]
Name: "full"; Description: "Full version: every page (AutoEQ, Library, Devices, Health and more)"; Types: custom; Flags: exclusive
Name: "rust"; Description: "Rust version: the Editor page only, but it starts faster and uses less memory"; Flags: exclusive

[Messages]
WizardSelectComponents=Choose a version
SelectComponentsDesc=Which version of ApoEditor do you want?
SelectComponentsLabel2=The one you pick replaces the one you have. Your configuration, presets and backups stay, and so does Equalizer APO. Run this setup again to switch back.

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "stockentry"; Description: "Make Equalizer APO's ""Configuration Editor"" Start-menu entry open ApoEditor"; GroupDescription: "Shortcuts:"
Name: "apoinstall"; Description: "Install Equalizer APO {#ApoVersion} (required: it does the actual audio processing)"; GroupDescription: "Equalizer APO:"; Check: ApoMissing
Name: "apoupdate"; Description: "Update Equalizer APO to {#ApoVersion}"; GroupDescription: "Equalizer APO:"; Check: ApoOutdated

[InstallDelete]
; A previous version's bundled libraries must not mix with this one's.
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{app}\ApoEditor.exe"
Type: files; Name: "{app}\ApoEditorPro.exe"
Type: files; Name: "{app}\{#RustName}.exe"

[Files]
Source: "{#Root}\dist\{#BuildName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Components: full
Source: "{#Root}\dist\{#RustName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Components: rust
Source: "vendor\{#ApoInstaller}"; DestDir: "{tmp}"; Flags: deleteafterinstall; Tasks: apoinstall apoupdate
Source: "vendor\EqualizerAPO-NOTICE.txt"; DestDir: "{app}\licenses"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\{#AppName}"; Filename: "{app}\{code:ChosenExe}"; WorkingDir: "{app}"; Comment: "Equalizer APO configuration editor"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\{code:ChosenExe}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{tmp}\{#ApoInstaller}"; Verb: "runas"; Flags: shellexec waituntilterminated; StatusMsg: "Running the Equalizer APO installer (it asks for administrator rights and which devices to use)..."; Tasks: apoinstall apoupdate
Filename: "{app}\{code:ChosenExe}"; Description: "Open ApoEditor"; Flags: nowait postinstall skipifsilent

[Code]
#include "scan.iss"

const
  StateKey = 'Software\ApoEditor\Installer';
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{6B0C7E3A-6E7B-4E52-9A0C-5E2B8F1D7A41}_is1';

{ -- The chosen version --------------------------------------------------------- }

function ChosenExe(Param: String): String;
begin
  if WizardIsComponentSelected('rust') then
    Result := '{#RustName}.exe'
  else
    Result := '{#ExeName}';
end;

function ChosenEdition(Param: String): String;
begin
  if WizardIsComponentSelected('rust') then
    Result := ' (Rust version)'
  else
    Result := '{#Flavor == "Pro" ? " Pro" : ""}';
end;

{ -- Equalizer APO detection ------------------------------------------------- }

{ Version of the installed EqualizerAPO.dll as 'a.b.c', or '' when absent. }
function ApoInstalledVersion(var Packed: Int64): String;
var
  Path: String;
  MS, LS: Cardinal;
begin
  Result := '';
  Packed := 0;
  if not RegQueryStringValue(HKLM64, 'SOFTWARE\EqualizerAPO', 'InstallPath', Path) then
    Exit;
  Path := AddBackslash(Path) + 'EqualizerAPO.dll';
  if not FileExists(Path) then
    Exit;
  if GetVersionNumbers(Path, MS, LS) then
  begin
    Packed := PackVersionNumbers(MS, LS);
    Result := Format('%d.%d.%d', [MS shr 16, MS and $FFFF, LS shr 16]);
  end
  else
    Result := 'unknown';
end;

function ApoMissing(): Boolean;
var
  Packed: Int64;
begin
  Result := ApoInstalledVersion(Packed) = '';
end;

function ApoOutdated(): Boolean;
var
  Packed: Int64;
  Version: String;
begin
  Version := ApoInstalledVersion(Packed);
  Result := (Version <> '') and (Version <> 'unknown')
    and (ComparePackedVersion(Packed, PackVersionNumbers({#ApoVersionMS}, {#ApoVersionLS})) < 0);
end;

{ -- Earlier ApoEditor copies ------------------------------------------------- }

(* WizardDirValue rather than the app constant: task Check functions may run
   before the directory is final, and expanding it that early raises an error. *)
function InstalledExe(): String;
begin
  Result := AddBackslash(WizardDirValue()) + ChosenExe('');
end;

{ Any ApoEditor build other than the one this setup installs. }
function IsOldCopy(const Target: String): Boolean;
begin
  Result := IsEditorExe(ExtractFileName(Target)) and (CompareText(Target, InstalledExe()) <> 0);
end;

{ Older copies that may be deleted: not this install, not inside a source checkout. }
function IsRemovable(const Exe: String): Boolean;
begin
  Result := IsOldCopy(Exe) and not InSourceCheckout(Exe)
    and (CompareText(ExtractFileDir(Exe), RemoveBackslash(WizardDirValue())) <> 0);
end;

{ -- Shortcuts ------------------------------------------------------------------- }

procedure PointShortcut(const Path, Target, WorkDir: String);
var
  Shell, Link: Variant;
begin
  try
    Shell := CreateOleObject('WScript.Shell');
    Link := Shell.CreateShortcut(Path);
    Link.TargetPath := Target;
    Link.WorkingDirectory := WorkDir;
    Link.IconLocation := Target + ',0';
    Link.Save;
    Log('Repointed ' + Path + ' -> ' + Target);
  except
    Log('Could not repoint ' + Path);
  end;
end;

{ Shortcuts (in Folder and up to Depth subfolders) that open an older copy.
  With Repoint set they are switched to the installed one; returns the count. }
function OldShortcuts(const Folder: String; Depth: Integer; Repoint: Boolean): Integer;
var
  Find: TFindRec;
  Path: String;
begin
  Result := 0;
  if not FindFirst(AddBackslash(Folder) + '*', Find) then
    Exit;
  try
    repeat
      if (Find.Name = '.') or (Find.Name = '..') then
        Continue;
      Path := AddBackslash(Folder) + Find.Name;
      if (Find.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then
      begin
        if Depth > 0 then
          Result := Result + OldShortcuts(Path, Depth - 1, Repoint);
      end
      else if (CompareText(ExtractFileExt(Find.Name), '.lnk') = 0) and IsOldCopy(ShortcutTarget(Path)) then
      begin
        Result := Result + 1;
        if Repoint then
          PointShortcut(Path, InstalledExe(), ExpandConstant('{app}'));
      end;
    until not FindNext(Find);
  finally
    FindClose(Find);
  end;
end;

function AllOldShortcuts(Repoint: Boolean): Integer;
begin
  Result := OldShortcuts(ExpandConstant('{userdesktop}'), 0, Repoint)
    + OldShortcuts(ExpandConstant('{userprograms}'), 2, Repoint)
    + OldShortcuts(ExpandConstant('{userappdata}\Microsoft\Internet Explorer\Quick Launch'), 2, Repoint)
    + OldShortcuts(ExpandConstant('{commondesktop}'), 0, Repoint)
    + OldShortcuts(ExpandConstant('{commonprograms}'), 2, Repoint);
end;

{ Equalizer APO's own Start-menu folder is named after its version. }
function StockEntryPath(): String;
var
  Find: TFindRec;
  Programs: String;
begin
  Result := '';
  Programs := ExpandConstant('{userprograms}');
  if FindFirst(Programs + '\Equalizer APO*', Find) then
  try
    repeat
      if FileExists(Programs + '\' + Find.Name + '\Equalizer APO Configuration Editor.lnk') then
      begin
        Result := Programs + '\' + Find.Name + '\Equalizer APO Configuration Editor.lnk';
        Exit;
      end;
    until not FindNext(Find);
  finally
    FindClose(Find);
  end;
end;

{ -- Wizard ---------------------------------------------------------------------- }

function PreviousVersion(): String;
begin
  if not RegQueryStringValue(HKCU, UninstallKey, 'DisplayVersion', Result) then
    Result := '';
end;

var
  FoundPage: TOutputMsgMemoWizardPage;
  ChoicePage: TInputOptionWizardPage;
  { The exe each "update this copy" option stands for, in option order. }
  ChoiceExes: TStringList;
  DefaultDir: String;

function DeleteOthers(): Boolean;
begin
  Result := (ChoiceExes <> nil) and (ChoicePage.SelectedValueIndex = ChoiceExes.Count + 1);
end;

function UpdatingCopy(): String;
begin
  Result := '';
  if (ChoiceExes <> nil) and (ChoicePage.SelectedValueIndex >= 0)
    and (ChoicePage.SelectedValueIndex < ChoiceExes.Count) then
    Result := ChoiceExes[ChoicePage.SelectedValueIndex];
end;

{ One option per copy found, then fresh-install-and-keep, then fresh-install-and-delete.
  Preselected: the copy most shortcuts open (the one actually in use), else the
  copy a previous setup installed, else a fresh install. }
procedure BuildChoices();
var
  I, Links, Best, BestLinks: Integer;
  Text, Location: String;
begin
  ChoiceExes := TStringList.Create;
  Best := -1;
  BestLinks := 0;
  for I := 0 to Copies.Count - 1 do
  begin
    Links := ShortcutCount(Copies[I]);
    Text := 'Update the copy in ' + ExtractFileDir(Copies[I]);
    if Links = 1 then
      Text := Text + '   (opened by 1 shortcut)'
    else if Links > 1 then
      Text := Text + Format('   (opened by %d shortcuts)', [Links]);
    if InSourceCheckout(Copies[I]) then
      Text := Text + '   [build output of a source checkout]';
    ChoicePage.Add(Text);
    ChoiceExes.Add(Copies[I]);
    if Links > BestLinks then
    begin
      Best := I;
      BestLinks := Links;
    end;
  end;
  ChoicePage.Add('Install a fresh copy in ' + DefaultDir + ' and keep the others');
  ChoicePage.Add('Install a fresh copy in ' + DefaultDir + ' and delete the others'
    + ' (copies inside a source checkout are never deleted)');

  if (Best < 0) and RegQueryStringValue(HKCU, UninstallKey, 'InstallLocation', Location) then
    for I := 0 to ChoiceExes.Count - 1 do
      if CompareText(ExtractFileDir(ChoiceExes[I]), RemoveBackslash(Location)) = 0 then
        Best := I;
  if Best >= 0 then
    ChoicePage.SelectedValueIndex := Best
  else
    ChoicePage.SelectedValueIndex := ChoiceExes.Count;
end;

function Detection(const Space, NewLine: String; Final: Boolean): String; forward;

procedure InitializeWizard();
var
  Previous: String;
begin
  Previous := PreviousVersion();
  if Previous <> '' then
    WizardForm.Caption := 'Update ApoEditor ' + Previous + ' to {#AppVersion}';
  ScanProgress := CreateOutputProgressPage('Checking this PC',
    'Looking for Equalizer APO and any earlier copies of ApoEditor.');
  FoundPage := CreateOutputMsgMemoPage(wpLicense, 'Found on this PC',
    'What is already installed, and what this setup will do about it.',
    'Nothing is changed until you press Install on the last page.', '');
  ChoicePage := CreateInputOptionPage(FoundPage.ID, 'Choose how to install',
    'ApoEditor is already on this PC.',
    'Update the copy you use (preselected: the one your shortcuts open), or install a fresh copy. '
    + 'Every ApoEditor shortcut will open the copy you end up with.', True, False);
  DefaultDir := ExpandConstant('{localappdata}\Programs\{#AppName}');
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := False;
  if PageID = ChoicePage.ID then
    Result := (ChoiceExes = nil) or (ChoiceExes.Count = 0)
  else if PageID = wpSelectDir then
    Result := UpdatingCopy() <> '';
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = wpLicense) and not Scanned then
  begin
    ScanProgress.Show;
    try
      ScanProgress.SetProgress(0, 0);
      ScanSystem();
    finally
      ScanProgress.Hide;
    end;
    if Copies.Count > 0 then
      BuildChoices();
  end;

  if (ChoiceExes <> nil) and (CurPageID = ChoicePage.ID) then
  begin
    if UpdatingCopy() <> '' then
    begin
      if InSourceCheckout(UpdatingCopy())
        and (MsgBox('That copy is the build output of a source checkout: the next build there will '
          + 'overwrite this update. Update it anyway?', mbConfirmation, MB_YESNO) <> IDYES) then
      begin
        Result := False;
        Exit;
      end;
      WizardForm.DirEdit.Text := ExtractFileDir(UpdatingCopy());
    end
    else
      WizardForm.DirEdit.Text := DefaultDir;
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = FoundPage.ID then
    FoundPage.RichEditViewer.Lines.Text := Detection('    ', #13#10, False);
end;

{ What the scan found and what setup will do about it. Before the options page
  (Final = False) it says what will be offered; on the Ready page it says what
  the chosen options will do. }
function Detection(const Space, NewLine: String; Final: Boolean): String;
var
  Previous, ApoVersion, ApoPath, Note, Edition: String;
  Packed: Int64;
  I, Links, Shown: Integer;
begin
  ScanSystem();
  Previous := PreviousVersion();
  Links := AllOldShortcuts(False);

  ApoVersion := ApoInstalledVersion(Packed);
  if not RegQueryStringValue(HKLM64, 'SOFTWARE\EqualizerAPO', 'InstallPath', ApoPath) then
    ApoPath := '';
  Result := 'Equalizer APO' + NewLine + Space;
  if ApoVersion = '' then
  begin
    if not Final then
      Result := Result + 'Not found. The next page offers to install {#ApoVersion}: ApoEditor needs it to change any audio.'
    else if WizardIsTaskSelected('apoinstall') then
      Result := Result + 'Not installed: will install {#ApoVersion}'
    else
      Result := Result + 'Not installed, and not being installed: ApoEditor needs it to change any audio';
  end
  else
  begin
    Result := Result + 'Found ' + ApoVersion + ' in ' + ApoPath + NewLine + Space;
    if not ApoOutdated() then
      Result := Result + 'Up to date: it is left exactly as it is.'
    else if not Final then
      Result := Result + 'Older than {#ApoVersion}: the next page offers the update.'
    else if WizardIsTaskSelected('apoupdate') then
      Result := Result + 'Will be updated to {#ApoVersion}.'
    else
      Result := Result + 'Left as it is.';
  end;
  for I := 0 to StockEditors.Count - 1 do
  begin
    Result := Result + NewLine + Space + 'Its own editor: ' + StockEditors[I];
    if not Final then
      Result := Result + '  (left in place; the next page can make its Start-menu entry open ApoEditor)'
    else if WizardIsTaskSelected('stockentry') then
      Result := Result + '  (left in place; its Start-menu entry will open ApoEditor)'
    else
      Result := Result + '  (left as it is)';
  end;

  { The page that asks for the version comes later. }
  Edition := '';
  if Final then
    Edition := ChosenEdition('');
  Result := Result + NewLine + NewLine + 'ApoEditor' + NewLine + Space;
  if Previous <> '' then
    Result := Result + 'Installed ' + Previous + ': will be updated to {#AppVersion}' + Edition
  else if Copies.Count = 1 then
    Result := Result + 'Found 1 earlier copy: this setup updates you to {#AppVersion}' + Edition
  else if Copies.Count > 1 then
    Result := Result + Format('Found %d earlier copies: this setup updates you to {#AppVersion}', [Copies.Count]) + Edition
  else
    Result := Result + 'No earlier copy found: new install of {#AppVersion}' + Edition;
  for I := 0 to Registered.Count - 1 do
    Result := Result + NewLine + Space + 'Installed in Apps & Features as: ' + Registered[I];
  Result := Result + NewLine + Space + 'Settings, presets and backups are kept.';
  if Links > 0 then
    Result := Result + NewLine + Space + Format('%d shortcut(s) that open an older copy will open the new version.', [Links]);

  Shown := 0;
  for I := 0 to Copies.Count - 1 do
  begin
    if Final and (CompareText(Copies[I], UpdatingCopy()) = 0) then
      Note := 'will be updated in place'
    else if Final and (CompareText(ExtractFileDir(Copies[I]), RemoveBackslash(WizardDirValue())) = 0) then
      Note := 'replaced by this install'
    else if InSourceCheckout(Copies[I]) then
      Note := 'kept: build output of a source checkout'
    else if not Final then
      Note := 'the next page asks what to do with it'
    else if DeleteOthers() then
      Note := 'will be deleted'
    else
      Note := 'kept';
    Result := Result + NewLine + Space + '- ' + Copies[I] + '  (' + Note + ')';
    Shown := Shown + 1;
    if Shown = 10 then
    begin
      Result := Result + NewLine + Space + '- ...';
      Break;
    end;
  end;
  if ScanPartial then
    Result := Result + NewLine + Space + '(The search stopped after 20 seconds; copies in rarely used folders may be missing.)';
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo,
  MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
begin
  Result := Detection(Space, NewLine, True) + NewLine + NewLine + MemoDirInfo;
  if MemoTasksInfo <> '' then
    Result := Result + NewLine + NewLine + MemoTasksInfo;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Stock, Original: String;
  I: Integer;
begin
  if CurStep <> ssPostInstall then
    Exit;
  ScanSystem();
  AllOldShortcuts(True);

  if DeleteOthers() then
    for I := 0 to Copies.Count - 1 do
      if IsRemovable(Copies[I]) then
      begin
        if DelTree(ExtractFileDir(Copies[I]), True, True, True) then
          Log('Removed older copy ' + ExtractFileDir(Copies[I]))
        else
          Log('Could not fully remove ' + ExtractFileDir(Copies[I]) + ' (is it running?)');
      end;

  if WizardIsTaskSelected('stockentry') then
  begin
    Stock := StockEntryPath();
    if Stock <> '' then
    begin
      Original := ShortcutTarget(Stock);
      { Remember the stock editor only once, so an upgrade never records ApoEditor as "original". }
      if (Original <> '') and not IsOldCopy(Original)
        and (CompareText(Original, InstalledExe()) <> 0)
        and not RegValueExists(HKCU, StateKey, 'StockEditorTarget') then
      begin
        RegWriteStringValue(HKCU, StateKey, 'StockEditorTarget', Original);
        RegWriteStringValue(HKCU, StateKey, 'StockEditorWorkDir', ExtractFileDir(Original));
      end;
      PointShortcut(Stock, InstalledExe(), ExpandConstant('{app}'));
    end;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Stock, Original, WorkDir: String;
begin
  if CurUninstallStep <> usPostUninstall then
    Exit;
  Stock := StockEntryPath();
  if (Stock <> '') and RegQueryStringValue(HKCU, StateKey, 'StockEditorTarget', Original) then
  begin
    if not RegQueryStringValue(HKCU, StateKey, 'StockEditorWorkDir', WorkDir) then
      WorkDir := ExtractFileDir(Original);
    PointShortcut(Stock, Original, WorkDir);
  end;
  RegDeleteKeyIncludingSubkeys(HKCU, StateKey);
end;
