#ifndef AppVersion
  #define AppVersion "1.0.3"
#endif
[Setup]
AppId={{885C15DE-EE42-4981-A511-8283DB4682E5}
AppName=MailAgent Hub
AppVersion={#AppVersion}
AppPublisher=MailAgent Hub
DefaultDirName={localappdata}\Programs\MailAgentHub
DefaultGroupName=MailAgent Hub
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\release
OutputBaseFilename=MailAgentHub-{#AppVersion}-Setup-x64
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=mailagent.ico
UninstallDisplayIcon={app}\MailAgentHub.exe
CloseApplications=yes
RestartApplications=no
DisableProgramGroupPage=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: checkedonce

[Files]
Source: "..\dist\MailAgentHub\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\build\tools\MicrosoftEdgeWebview2Setup.exe"; Flags: dontcopy

[Icons]
Name: "{group}\MailAgent Hub"; Filename: "{app}\MailAgentHub.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\MailAgent Hub"; Filename: "{app}\MailAgentHub.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\MailAgentHub.exe"; Description: "Launch MailAgent Hub"; Flags: nowait postinstall skipifsilent

[Code]
function HasWebView2: Boolean;
var
  Version: String;
  Key: String;
begin
  Key := 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  Result := (RegQueryStringValue(HKLM32, Key, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0')) or
    (RegQueryStringValue(HKCU, Key, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0'));
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ExitCode: Integer;
begin
  Result := '';
  if not HasWebView2 then begin
    ExtractTemporaryFile('MicrosoftEdgeWebview2Setup.exe');
    if not Exec(ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe'), '/silent /install', '', SW_HIDE, ewWaitUntilTerminated, ExitCode) then
      Result := 'Unable to start Microsoft WebView2 setup. Install the WebView2 Runtime and try again.'
    else if not HasWebView2 then
      Result := 'Microsoft WebView2 is required. Connect to the Internet, install the WebView2 Runtime, then try again.';
  end;
end;
