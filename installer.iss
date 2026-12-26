; Instalador de Windows para GestorLocal (Inno Setup 6)
; Conserva la base de datos (.db), copias/, documentos/ y exportaciones/ al actualizar o desinstalar.

#ifndef MyAppVersion
  #define MyAppVersion "2.3.3"
#endif

#define MyAppName "GestorLocal"
#define MyAppPublisher "FTech-Company"
#define MyAppURL "https://github.com/FTech-Company/GestorLocal"
#define MyAppExeName "GestorLocal.exe"

[Setup]
AppId={{8D6E1B4F-53A2-4E7C-9D31-2B7F8A41C092}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/issues
AppUpdatesURL={#MyAppURL}/releases
; Instalación por usuario: permite que el actualizador automático reemplace el .exe sin pedir permisos de administrador
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=dist
OutputBaseFilename=GestorLocal_Setup
SetupIconFile=icono.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "Crear acceso directo en el escritorio"; GroupDescription: "Accesos directos:"

[Files]
Source: "dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Abrir {#MyAppName}"; Flags: nowait postinstall skipifsilent

; IMPORTANTE: No se define [UninstallDelete] sobre datos/, *.db, copias/, documentos/ ni exportaciones/
; para que el desinstalador y las actualizaciones NUNCA borren la información comercial del local.