; Inno Setup 6.3+ script. Normally compiled by scripts/build_windows_installer.py, which passes
; /D defines read from rf_engine.config (via scripts/product_info.py). The defaults below let it
; also compile standalone: iscc installer\windows\YtdlpForResolve.iss
; Saved as UTF-8 with BOM (the text contains a non-ASCII arrow).

#ifndef AppName
  #define AppName "YT-DLP Downloader"
#endif
#ifndef AppId
  #define AppId "YtdlpForResolve"
#endif
#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif
#ifndef AppPublisher
  #define AppPublisher "Rashad Balashov"
#endif
#ifndef AppURL
  #define AppURL "https://github.com/rashbalash/ytdlp-for-davinci-resolve"
#endif

; Fixed installer identity. NEVER change this GUID: Windows uses it to recognise upgrades and to
; find the uninstaller. (It is deliberately not tied to the product name, which may change.)
#define AppGuid "93F62F7C-9B77-436D-8319-EE39CF3CFE80"

; Source locations (relative to this file). The entry script's file name in the repo is
; "YT-DLP Downloader.py"; it is installed as "{#AppName}.py" so the Workspace > Scripts menu item
; follows the product name.
#define EntrySource "..\..\src\YT-DLP Downloader.py"

[Setup]
AppId={{{#AppGuid}}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}/issues
PrivilegesRequired=lowest
DefaultDirName={localappdata}\{#AppId}\app
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=no
LicenseFile=..\..\LICENSE
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\assets\icon.ico
UninstallDisplayName={#AppName}
OutputDir=..\..\dist
OutputBaseFilename={#AppId}-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
ArchitecturesAllowed=x64compatible

[Messages]
FinishedLabel=Setup has finished installing [name] on your computer.%n%nOpen DaVinci Resolve Studio and choose Workspace › Scripts › {#AppName}.
FinishedLabelNoIcons=Setup has finished installing [name] on your computer.%n%nOpen DaVinci Resolve Studio and choose Workspace › Scripts › {#AppName}.

[InstallDelete]
; An upgrade first removes the previous version's code, so modules a newer version no longer
; ships cannot linger. Keep one line per folder in src\rf (a test checks this); never delete
; {app} itself, which holds the uninstaller.
Type: filesandordirs; Name: "{app}\assets"
Type: filesandordirs; Name: "{app}\rf_engine"
Type: filesandordirs; Name: "{app}\rf_resolve"
Type: filesandordirs; Name: "{app}\rf_ui"

[Files]
Source: "{#EntrySource}"; DestDir: "{userappdata}\Blackmagic Design\DaVinci Resolve\Support\Fusion\Scripts\Utility"; DestName: "{#AppName}.py"; Flags: ignoreversion
Source: "..\..\src\rf\*"; DestDir: "{app}"; Excludes: "__pycache__,*.pyc"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "icon.ico"; DestDir: "{app}\assets"; Flags: ignoreversion
Source: "..\..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\NOTICE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion

[UninstallDelete]
; Python may have written __pycache__ folders the installer did not create.
Type: filesandordirs; Name: "{app}"

[Code]
// Settings › Uninstall in the window runs this uninstaller with /SILENT after removing the
// tools and settings itself when asked to, so the question is only asked when run from
// Windows' Apps list.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
  begin
    if not UninstallSilent then
      if MsgBox('Also remove downloaded tools and settings?', mbConfirmation,
                MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(ExpandConstant('{localappdata}\{#AppId}'), True, True, True);
    // Only removed when nothing is left in it.
    RemoveDir(ExpandConstant('{localappdata}\{#AppId}'));
  end;
end;
