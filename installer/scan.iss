{ Finds existing ApoEditor copies on this PC. Included by ApoEditor.iss and
  by scan-test.iss (which runs only the scan and logs what it found).

  A copy is ApoEditor.exe or ApoEditorPro.exe next to an _internal folder,
  which is how a runnable PyInstaller build is laid out; a bare exe without it
  (PyInstaller's intermediate build folder, a stray download) is not counted.
  The Rust version is a bare exe, so only the installed one is counted: its
  folder may be deleted with it, which must never be somebody's Downloads.

  Order matters because the scan has a time budget: Equalizer APO's folder,
  the user's profile and the per-user Programs folder first, Program Files
  next, then every fixed drive a few levels deep. System folders, AppData,
  tool caches and junctions (which can loop) are skipped. On a cold disk cache
  a full pass over large drives can take minutes, so the scan stops at the
  budget and says so. }

const
  DRIVE_FIXED = 3;
  ScanBudgetMs = 20000;

var
  Copies: TStringList;
  { Apps & Features entries for this editor, and Equalizer APO's stock Editor.exe. }
  Registered: TStringList;
  StockEditors: TStringList;
  { Every ApoEditor exe a shortcut opens, once per shortcut: the copy the user
    actually uses is the one most shortcuts point at. }
  LinkTargets: TStringList;
  Scanned: Boolean;
  ScanPartial: Boolean;
  ScannedDirs: Integer;
  ScanStarted: Cardinal;
  ScanProgress: TOutputProgressWizardPage;

function GetDriveType(lpRootPathName: String): Cardinal;
  external 'GetDriveTypeW@kernel32.dll stdcall';
function GetTickCount(): Cardinal;
  external 'GetTickCount@kernel32.dll stdcall';

function SkipDir(const Name: String; AtDriveRoot: Boolean): Boolean;
var
  N: String;
begin
  N := Lowercase(Name);
  Result := (N = 'windows') or (N = '$recycle.bin') or (N = 'system volume information')
    or (N = 'programdata') or (N = 'appdata') or (N = 'recovery') or (N = '$winreagent')
    or (N = 'node_modules') or (N = '.git') or (N = '.venv') or (N = 'venv')
    or (N = '__pycache__') or (N = '_internal') or (N = 'site-packages')
    or (N = '.gradle') or (N = '.kotlin') or (N = '.cache') or (N = 'windowsapps')
    or (N = 'steamapps') or (N = 'msocache') or (N = 'config.msi');
  { These get their own targeted passes. }
  if AtDriveRoot and ((N = 'users') or (N = 'program files') or (N = 'program files (x86)')) then
    Result := True;
end;

function IsEditorExe(const Name: String): Boolean;
begin
  Result := (CompareText(Name, 'ApoEditor.exe') = 0) or (CompareText(Name, 'ApoEditorPro.exe') = 0)
    or (CompareText(Name, 'ApoEditorRust.exe') = 0);
end;

procedure AddCopy(const Exe: String);
begin
  if not DirExists(AddBackslash(ExtractFileDir(Exe)) + '_internal') then
    Exit;
  if Copies.IndexOf(Exe) < 0 then
  begin
    Copies.Add(Exe);
    Log('Found ApoEditor copy: ' + Exe);
  end;
end;

procedure ScanDir(const Dir: String; Depth: Integer; AtDriveRoot: Boolean);
var
  Find: TFindRec;
  Path, Name: String;
begin
  if ScanPartial then
    Exit;
  if GetTickCount() - ScanStarted > ScanBudgetMs then
  begin
    ScanPartial := True;
    Log('Scan budget reached at ' + Dir);
    Exit;
  end;
  ScannedDirs := ScannedDirs + 1;
  if (ScanProgress <> nil) and (ScannedDirs mod 150 = 0) then
    ScanProgress.SetText('Looking for earlier copies of ApoEditor on this PC...', Dir);
  if not FindFirst(AddBackslash(Dir) + '*', Find) then
    Exit;
  try
    repeat
      Name := Find.Name;
      if (Name = '.') or (Name = '..') then
        Continue;
      Path := AddBackslash(Dir) + Name;
      if (Find.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then
      begin
        if (Depth > 0) and ((Find.Attributes and FILE_ATTRIBUTE_REPARSE_POINT) = 0)
          and not SkipDir(Name, AtDriveRoot) then
          ScanDir(Path, Depth - 1, False);
      end
      else if (CompareText(Name, 'ApoEditor.exe') = 0) or (CompareText(Name, 'ApoEditorPro.exe') = 0) then
        AddCopy(Path);
    until not FindNext(Find);
  finally
    FindClose(Find);
  end;
end;

function ShortcutTarget(const Path: String): String;
var
  Shell, Link: Variant;
begin
  Result := '';
  try
    Shell := CreateOleObject('WScript.Shell');
    Link := Shell.CreateShortcut(Path);
    Result := Link.TargetPath;
  except
  end;
end;

{ Installed programs are what the Start menu, Desktop and taskbar open,
  wherever on disk that is. }
procedure ScanShortcuts(const Folder: String; Depth: Integer);
var
  Find: TFindRec;
  Path, Target, Name: String;
begin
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
          ScanShortcuts(Path, Depth - 1);
      end
      else if CompareText(ExtractFileExt(Find.Name), '.lnk') = 0 then
      begin
        Target := ShortcutTarget(Path);
        Name := ExtractFileName(Target);
        if IsEditorExe(Name) and FileExists(Target) then
        begin
          AddCopy(Target);
          LinkTargets.Add(Target);
        end;
        if (CompareText(Name, 'Editor.exe') = 0) and FileExists(AddBackslash(ExtractFileDir(Target)) + 'EqualizerAPO.dll')
          and (StockEditors.IndexOf(Target) < 0) then
          StockEditors.Add(Target);
      end;
    until not FindNext(Find);
  finally
    FindClose(Find);
  end;
end;

{ Programs registered in Apps & Features under any name this editor has had. }
procedure ScanUninstallEntries(RootKey: Integer; const Key: String);
var
  Names: TArrayOfString;
  I: Integer;
  Sub, DisplayName, Location, Icon, Exe: String;
begin
  if not RegGetSubkeyNames(RootKey, Key, Names) then
    Exit;
  for I := 0 to GetArrayLength(Names) - 1 do
  begin
    Sub := Key + '\' + Names[I];
    if not RegQueryStringValue(RootKey, Sub, 'DisplayName', DisplayName) then
      Continue;
    if (Pos('apoeditor', Lowercase(DisplayName)) = 0)
      and (Pos('configuration editor for equalizer apo', Lowercase(DisplayName)) = 0) then
      Continue;
    if Registered.IndexOf(DisplayName) < 0 then
      Registered.Add(DisplayName);
    Location := '';
    if not RegQueryStringValue(RootKey, Sub, 'InstallLocation', Location) or (Location = '') then
      if RegQueryStringValue(RootKey, Sub, 'DisplayIcon', Icon) then
        Location := ExtractFileDir(RemoveQuotes(Icon));
    if (Location <> '') and DirExists(Location) then
    begin
      ScanDir(RemoveBackslash(Location), 2, False);
      Exe := AddBackslash(Location) + 'ApoEditorRust.exe';
      if FileExists(Exe) and (Copies.IndexOf(Exe) < 0) then
      begin
        Copies.Add(Exe);
        Log('Found the installed Rust version: ' + Exe);
      end;
    end;
  end;
end;

procedure ScanSystem();
var
  Letter: Integer;
  ApoPath: String;
begin
  if Scanned then
    Exit;
  Scanned := True;
  Copies := TStringList.Create;
  Registered := TStringList.Create;
  StockEditors := TStringList.Create;
  LinkTargets := TStringList.Create;
  ScannedDirs := 0;
  ScanPartial := False;
  ScanStarted := GetTickCount();

  { Installed programs first: registry, then everything shortcuts open. }
  ScanUninstallEntries(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall');
  ScanUninstallEntries(HKLM64, 'Software\Microsoft\Windows\CurrentVersion\Uninstall');
  ScanUninstallEntries(HKLM32, 'Software\Microsoft\Windows\CurrentVersion\Uninstall');
  ScanShortcuts(ExpandConstant('{userdesktop}'), 0);
  ScanShortcuts(ExpandConstant('{commondesktop}'), 0);
  ScanShortcuts(ExpandConstant('{userprograms}'), 3);
  ScanShortcuts(ExpandConstant('{commonprograms}'), 3);
  ScanShortcuts(ExpandConstant('{userappdata}\Microsoft\Internet Explorer\Quick Launch'), 2);

  if RegQueryStringValue(HKLM64, 'SOFTWARE\EqualizerAPO', 'InstallPath', ApoPath) then
  begin
    ScanDir(ApoPath, 4, False);
    if FileExists(AddBackslash(ApoPath) + 'Editor.exe') and (StockEditors.IndexOf(AddBackslash(ApoPath) + 'Editor.exe') < 0) then
      StockEditors.Add(AddBackslash(ApoPath) + 'Editor.exe');
  end;
  ScanDir(ExpandConstant('{localappdata}\Programs'), 3, False);
  ScanDir(ExpandConstant('{%USERPROFILE}'), 5, False);
  ScanDir(ExpandConstant('{commonpf64}'), 2, False);
  ScanDir(ExpandConstant('{commonpf32}'), 2, False);
  for Letter := Ord('C') to Ord('Z') do
    if GetDriveType(Chr(Letter) + ':\') = DRIVE_FIXED then
      ScanDir(Chr(Letter) + ':', 4, True);

  Log(Format('Scanned %d folders in %d ms, found %d copies', [ScannedDirs, GetTickCount() - ScanStarted, Copies.Count]));
  if ScanPartial then
    Log('Scan was partial: time budget reached');
end;

function ShortcutCount(const Exe: String): Integer;
var
  I: Integer;
begin
  Result := 0;
  for I := 0 to LinkTargets.Count - 1 do
    if CompareText(LinkTargets[I], Exe) = 0 then
      Result := Result + 1;
end;

{ A copy inside a source checkout is a build output the user regenerates: never remove it. }
function InSourceCheckout(const Exe: String): Boolean;
var
  Dir: String;
  Level: Integer;
begin
  Result := False;
  Dir := ExtractFileDir(Exe);
  for Level := 1 to 6 do
  begin
    if DirExists(AddBackslash(Dir) + '.git') then
    begin
      Result := True;
      Exit;
    end;
    if Length(ExtractFileDir(Dir)) >= Length(Dir) then
      Exit;
    Dir := ExtractFileDir(Dir);
  end;
end;
