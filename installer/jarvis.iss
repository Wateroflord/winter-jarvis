; Установщик Джарвиса для Windows (Inno Setup 6). Ставится без прав администратора в профиль пользователя.
; Winter Hub находит программу по AppId и пути %LOCALAPPDATA%\Programs\Jarvis\Jarvis.exe.
#define BuildNo GetEnv("BUILD_NO")
#if BuildNo == ""
  #define BuildNo "0"
#endif

[Setup]
AppId={{64543DE1-1EFF-4DE0-9522-30D4F77D1C0B}
AppName=Джарвис
AppVersion=1.0.{#BuildNo}
AppPublisher=Winter Hub
DefaultDirName={localappdata}\Programs\Jarvis
DefaultGroupName=Джарвис
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=Jarvis-Setup
Compression=lzma2/max
SolidCompression=yes
SetupIconFile=..\assets\icon\icon.ico
UninstallDisplayIcon={app}\Jarvis.exe
UninstallDisplayName=Джарвис
CloseApplications=force
RestartApplications=no
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\Jarvis\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; старые файлы прошлой версии (чтобы не смешивались библиотеки)
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{group}\Джарвис"; Filename: "{app}\Jarvis.exe"
Name: "{group}\{cm:UninstallProgram,Джарвис}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Джарвис"; Filename: "{app}\Jarvis.exe"; Tasks: desktopicon

[Registry]
; автозапуск с Windows (выключается в настройках Джарвиса; при удалении убирается)
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Jarvis"; ValueData: """{app}\Jarvis.exe"" --autostart"; Flags: uninsdeletevalue

[Run]
Filename: "{app}\Jarvis.exe"; Description: "{cm:LaunchProgram,Джарвис}"; Flags: nowait postinstall skipifsilent
; После тихого обновления из Winter Hub — снова запустить.
Filename: "{app}\Jarvis.exe"; Parameters: "--autostart"; Flags: nowait; Check: WizardSilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM Jarvis.exe"; Flags: runhidden; RunOnceId: "KillJarvis"
