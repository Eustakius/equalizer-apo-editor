# Installs, switches version both ways and uninstalls, checking the result each
# time. For CI only: it installs for the current user and changes shortcuts.
#
# Stand-ins replace the full version and the Equalizer APO setup, which is never
# run. The Rust version is the real one, from dist\ApoEditorRust.
param([Parameter(Mandatory)][string]$Iscc)
$ErrorActionPreference = "Stop"
if (-not $env:CI) { throw "This changes the current user's installation. Run it on a CI machine." }

$root = Split-Path $PSScriptRoot
$app = "$env:LOCALAPPDATA\Programs\ApoEditor"
$desktop = [Environment]::GetFolderPath("Desktop")
$log = "$env:RUNNER_TEMP\setup.log"

New-Item -ItemType Directory -Force "$root\dist\ApoEditorPro\_internal", "$root\installer\vendor" | Out-Null
Copy-Item "$root\dist\ApoEditorRust\ApoEditorRust.exe" "$root\dist\ApoEditorPro\ApoEditorPro.exe"
Set-Content "$root\dist\ApoEditorPro\_internal\library.txt" "stand-in"
Set-Content "$root\installer\vendor\EqualizerAPO-x64-1.4.2.exe" "stand-in"
& $Iscc /Q /DFlavor=Pro "$root\installer\ApoEditor.iss"
if ($LASTEXITCODE) { throw "the installer does not compile" }
$setup = (Get-ChildItem "$root\dist\ApoEditorPro-Setup-*.exe").FullName

function Assert($condition, $what) {
    if (-not $condition) { Get-Content $log -Tail 60; throw "FAILED: $what" }
    Write-Host "ok   $what"
}
function Target($link) { (New-Object -ComObject WScript.Shell).CreateShortcut($link).TargetPath }
function Install($components) {
    # /TASKS without the Equalizer APO ones: its setup must not start here.
    $arguments = "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/TASKS=desktopicon", "/LOG=$log"
    if ($components) { $arguments += "/COMPONENTS=$components" }
    $run = Start-Process $setup $arguments -PassThru -Wait
    Assert ($run.ExitCode -eq 0) "setup $components exits normally"
}
function AssertInstalled($exe, $gone) {
    Assert (Test-Path "$app\$exe") "$exe is installed"
    Assert (-not (Test-Path "$app\$gone")) "$gone is not there"
    Assert ((Test-Path "$app\_internal") -eq ($exe -eq "ApoEditorPro.exe")) "_internal belongs to the full version"
    foreach ($link in "$desktop\ApoEditor.lnk", "$desktop\My own.lnk") {
        Assert ((Target $link) -eq "$app\$exe") "$(Split-Path -Leaf $link) opens $exe"
    }
}

# A shortcut the user made, which must follow the installed version too.
$own = (New-Object -ComObject WScript.Shell).CreateShortcut("$desktop\My own.lnk")
$own.TargetPath = "$app\ApoEditorPro.exe"
$own.Save()

Install
AssertInstalled "ApoEditorPro.exe" "ApoEditorRust.exe"
Install "rust"
AssertInstalled "ApoEditorRust.exe" "ApoEditorPro.exe"
Assert (Test-Path "$app\licenses\ApoEditorRust-libraries.txt") "library licences are installed"
Install
AssertInstalled "ApoEditorRust.exe" "ApoEditorPro.exe"
Install "full"
AssertInstalled "ApoEditorPro.exe" "ApoEditorRust.exe"
Install "rust"
$entry = Get-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{6B0C7E3A-6E7B-4E52-9A0C-5E2B8F1D7A41}_is1"
Assert ($entry.DisplayName -like "ApoEditor * (Rust version)") "Apps & Features says $($entry.DisplayName)"

Start-Process "$app\unins000.exe" "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART" -Wait
for ($i = 0; (Test-Path $app) -and $i -lt 20; $i++) { Start-Sleep -Milliseconds 500 }
Assert (-not (Test-Path $app)) "uninstalling removes everything"
