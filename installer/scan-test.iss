; Runs only the installer's system scan, logs what it found, and exits without
; installing anything:
;
;   iscc installer\scan-test.iss
;   dist\ApoEditor-ScanTest.exe /VERYSILENT /LOG="%TEMP%\scan.log"

[Setup]
AppName=ApoEditor scan test
AppVersion=0
DefaultDirName={tmp}\scan-test
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=ApoEditor-ScanTest
Uninstallable=no
CreateAppDir=no

[Code]
#include "scan.iss"

function InitializeSetup(): Boolean;
var
  I: Integer;
begin
  ScanSystem();
  for I := 0 to Copies.Count - 1 do
    if InSourceCheckout(Copies[I]) then
      Log('RESULT kept (source checkout): ' + Copies[I])
    else
      Log('RESULT removable: ' + Copies[I]);
  for I := 0 to Registered.Count - 1 do
    Log('RESULT registered: ' + Registered[I]);
  for I := 0 to StockEditors.Count - 1 do
    Log('RESULT stock editor: ' + StockEditors[I]);
  Result := False;
end;
