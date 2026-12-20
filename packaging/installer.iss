; Matt Joy Karaoke Builder — Inno Setup Installer Script
; Version is passed automatically by build_installer.bat via /DMyAppVersion=X.Y.Z

#ifndef MyAppVersion
  #define MyAppVersion "1.4.1"
#endif

#define MyAppName "Matt Joy Karaoke Builder"
#define MyAppPublisher "Matt Joy"
#define MyAppURL "https://github.com/MattJoyKaraoke"
#define MyAppExeName "MattJoyKaraokeBuilder.exe"

[Setup]
AppId={{8E4C7B2A-6F1D-4A9E-B3C5-7D2E9F4A1C80}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
VersionInfoVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
LicenseFile=..\LICENSE
OutputDir=..\release
OutputBaseFilename=MattJoyKaraokeBuilder_Setup_v{#MyAppVersion}
SetupIconFile=..\assets\app_icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ChangesAssociations=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "assoc_mjkp"; Description: "Associate .mjkp project files with {#MyAppName}"; GroupDescription: "File Associations:"
Name: "assoc_kbp"; Description: "Associate .kbp project files with {#MyAppName}"; GroupDescription: "File Associations:"; Flags: unchecked

[Files]
Source: "..\dist\MattJoyKaraokeBuilder\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\assets\mjkp_icon.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\assets\kbp_icon.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
; ProgIDs are registered unconditionally so Windows "Open with" and Default Apps
; always use each file type's dedicated icon even if the user skips association
; during install and sets Matt Joy Karaoke Builder as default later.
Root: HKA; Subkey: "Software\Classes\MattJoyKaraokeProject"; ValueType: string; ValueName: ""; ValueData: "Matt Joy Karaoke Project"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\MattJoyKaraokeProject\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\mjkp_icon.ico,0"
Root: HKA; Subkey: "Software\Classes\MattJoyKaraokeProject\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""

Root: HKA; Subkey: "Software\Classes\MattJoyKaraokeKBP"; ValueType: string; ValueName: ""; ValueData: "Karaoke Builder Project"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\MattJoyKaraokeKBP\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\kbp_icon.ico,0"
Root: HKA; Subkey: "Software\Classes\MattJoyKaraokeKBP\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""

; OpenWithProgids entries (safe to register unconditionally; does not hijack existing defaults)
Root: HKA; Subkey: "Software\Classes\.mjkp\OpenWithProgids"; ValueType: string; ValueName: "MattJoyKaraokeProject"; ValueData: ""; Flags: uninsdeletevalue uninsdeletekeyifempty
Root: HKA; Subkey: "Software\Classes\.kbp\OpenWithProgids"; ValueType: string; ValueName: "MattJoyKaraokeKBP"; ValueData: ""; Flags: uninsdeletevalue uninsdeletekeyifempty

; Windows Default Apps capabilities registration
Root: HKA; Subkey: "Software\{#MyAppPublisher}"; ValueType: none; Flags: uninsdeletekeyifempty
Root: HKA; Subkey: "Software\{#MyAppPublisher}\{#MyAppName}"; ValueType: none; Flags: uninsdeletekeyifempty
Root: HKA; Subkey: "Software\{#MyAppPublisher}\{#MyAppName}\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "{#MyAppName}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\{#MyAppPublisher}\{#MyAppName}\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "Create, sync, and export karaoke projects (.mjkp and .kbp)"
Root: HKA; Subkey: "Software\{#MyAppPublisher}\{#MyAppName}\Capabilities\FileAssociations"; ValueType: string; ValueName: ".mjkp"; ValueData: "MattJoyKaraokeProject"
Root: HKA; Subkey: "Software\{#MyAppPublisher}\{#MyAppName}\Capabilities\FileAssociations"; ValueType: string; ValueName: ".kbp"; ValueData: "MattJoyKaraokeKBP"
Root: HKA; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "{#MyAppName}"; ValueData: "Software\{#MyAppPublisher}\{#MyAppName}\Capabilities"; Flags: uninsdeletevalue

; Optional default file associations (controlled by installer checkboxes)
Root: HKA; Subkey: "Software\Classes\.mjkp"; ValueType: string; ValueName: ""; ValueData: "MattJoyKaraokeProject"; Flags: uninsdeletevalue; Tasks: assoc_mjkp
Root: HKA; Subkey: "Software\Classes\.kbp"; ValueType: string; ValueName: ""; ValueData: "MattJoyKaraokeKBP"; Flags: uninsdeletevalue; Tasks: assoc_kbp

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
