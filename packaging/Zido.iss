#define AppVersion "0.8.0"
[Setup]
AppId={{C46AFA27-8D14-4E76-8F34-D2B6C116A93E}
AppName=Zido
AppVersion={#AppVersion}
AppPublisher=Zido
DefaultDirName={localappdata}\Programs\Zido
DefaultGroupName=Zido
UsePreviousGroup=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=Zido-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\Zido.exe
CloseApplications=yes

[Files]
Source: "..\dist\Zido-{#AppVersion}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; Keep existing launch paths working on upgrades without leaving old binaries behind.
Source: "..\dist\Zido-{#AppVersion}\Zido.exe"; DestDir: "{app}"; DestName: "VideoDock.exe"; Flags: ignoreversion onlyifdestfileexists
Source: "..\dist\Zido-{#AppVersion}\zido-cli.exe"; DestDir: "{app}"; DestName: "videodock-cli.exe"; Flags: ignoreversion onlyifdestfileexists
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\CHANGELOG.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\docs\guide.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "..\docs\captions.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "..\docs\development.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "..\docs\downloads.png"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "..\docs\components.png"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "..\videodock\component_catalog.json"; DestDir: "{app}\videodock"; Flags: ignoreversion
Source: "..\videodock\model_catalog.json"; DestDir: "{app}\videodock"; Flags: ignoreversion
Source: "..\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\CREDITS.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\CITATION.cff"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\DISTRIBUTION.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\RELEASE_VALIDATION.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "dependencies.lock.json"; DestDir: "{app}"; Flags: ignoreversion
Source: "inference-runtime.lock.json"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\requirements-inference.lock.txt"; DestDir: "{app}"; Flags: ignoreversion

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: unchecked

[Icons]
Name: "{group}\Zido"; Filename: "{app}\Zido.exe"
Name: "{autodesktop}\Zido"; Filename: "{app}\Zido.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Zido.exe"; Description: "Open Zido"; Flags: nowait postinstall skipifsilent

