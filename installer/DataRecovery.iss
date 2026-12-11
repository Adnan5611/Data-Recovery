; Inno Setup script for the Data Recovery Toolkit (Windows installer)
; Build order on a Windows machine:
;   1) scripts\build_windows.bat          (produces dist\DataRecovery\)
;   2) "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer\DataRecovery.iss
;   -> installer\Output\DataRecovery-Setup.exe

#define MyAppName "Data Recovery Toolkit"
#define MyAppVersion "0.1.0"
#define MyAppPublisher "DataRecovery"
#define MyAppExeName "DataRecovery.exe"

[Setup]
AppId={{8F2A6C1D-4B7E-4E2A-9C3D-5E1F0A7B8C9D}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
UninstallDisplayIcon={app}\{#MyAppExeName}
OutputDir=Output
OutputBaseFilename=DataRecovery-Setup
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
PrivilegesRequired=admin

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; \
    GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\DataRecovery\*"; DestDir: "{app}"; \
    Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; \
    Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; \
    Description: "{cm:LaunchProgram,{#MyAppName}}"; \
    Flags: nowait postinstall skipifsilent
