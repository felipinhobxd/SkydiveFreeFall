; Instalador do Skydive Freefall (Inno Setup 6.4 ou mais novo).
;
; Como gerar:
;   1. .\Compilar.ps1                      (gera bin\Release\net8.0-windows)
;   2. .\instalador\BaixarPrereqs.ps1      (baixa .NET 8 e WebView2 para redist\)
;   3. ISCC.exe .\instalador\SkydiveFreefall.iss
; O instalador sai em dist\SkydiveFreefall-Setup-<versao>.exe.

#define MyAppName "Skydive Freefall"
#define MyAppVersion "1.0.3"
#define MyAppPublisher "felipinhobxd"
#define MyAppURL "https://github.com/felipinhobxd/SkydiveFreeFall"
#define MyAppExeName "SkydiveFreefall.exe"
#define Raiz AddBackslash(SourcePath) + ".."

[Setup]
AppId={{7D2F3C1A-9B6E-4E0B-8E71-5A4C2D3F6B90}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/issues
AppUpdatesURL={#MyAppURL}/releases
VersionInfoVersion={#MyAppVersion}.0
VersionInfoDescription=Instalador do {#MyAppName}
VersionInfoProductName={#MyAppName}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.19041
OutputDir={#Raiz}\dist
OutputBaseFilename=Setup
SetupIconFile={#Raiz}\static\assets\app-open.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
DisableWelcomePage=no

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "voz"; Description: "Baixar Whisper Small e Base para voz local (346 MB)"
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
; Aplicativo completo: executavel, UI, bridge Python, Whisper, modelos e Vulkan.
Source: "{#Raiz}\bin\Release\net8.0-windows\*"; DestDir: "{app}"; Excludes: "*.pdb,*.xml,ggml-small-q8_0.bin,ggml-base-q8_0.bin"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small-q8_0.bin"; DestDir: "{app}\bridge\whisper"; DestName: "ggml-small-q8_0.bin"; ExternalSize: 264464607; Hash: "49c8fb02b65e6049d5fa6c04f81f53b867b5ec9540406812c643f177317f779f"; Tasks: voz; Flags: external download ignoreversion
Source: "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base-q8_0.bin"; DestDir: "{app}\bridge\whisper"; DestName: "ggml-base-q8_0.bin"; ExternalSize: 81768585; Hash: "c577b9a86e7e048a0b7eada054f4dd79a56bbfa911fbdacf900ac5b567cbb7d9"; Tasks: voz; Flags: external download ignoreversion
; Prerequisitos (extraidos somente se faltarem, veja PrepareToInstall).
Source: "redist\windowsdesktop-runtime-win-x64.exe"; Flags: dontcopy
Source: "redist\MicrosoftEdgeWebView2Setup.exe"; Flags: dontcopy

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[Code]
function DotNet8DesktopInstalado(): Boolean;
var
  Chaves: TArrayOfString;
  I: Integer;
begin
  Result := False;
  if not RegGetValueNames(HKLM32, 'SOFTWARE\dotnet\Setup\InstalledVersions\x64\sharedfx\Microsoft.WindowsDesktop.App', Chaves) then
    Exit;
  for I := 0 to GetArrayLength(Chaves) - 1 do
    if Pos('8.', Chaves[I]) = 1 then begin
      Result := True;
      Exit;
    end;
end;

function WebView2Instalado(): Boolean;
var
  Versao: String;
begin
  Versao := '';
  if not RegQueryStringValue(HKLM32, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', Versao) then
    if not RegQueryStringValue(HKCU, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', Versao) then
      if not RegQueryStringValue(HKCU32, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', Versao) then
        RegQueryStringValue(HKLM64, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', Versao);
  Result := (Versao <> '') and (Versao <> '0.0.0.0');
end;

function InitializeSetup(): Boolean;
var
  Caminho: String;
begin
  Result := True;
  Caminho := ExpandConstant('{commonpf}\Freefall\brain\python\python.exe');
  if not FileExists(Caminho) then
    if MsgBox('O Skydive Freefall usa o executor Freefall instalado no computador e não encontrei:' + #13#10 +
              Caminho + #13#10#13#10 +
              'Você pode continuar e instalar o Freefall depois, mas o aplicativo só funciona com ele instalado.' + #13#10#13#10 +
              'Deseja continuar com a instalação?', mbConfirmation, MB_YESNO) = IDNO then
      Result := False;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Codigo: Integer;
begin
  Result := '';
  if not DotNet8DesktopInstalado() then begin
    WizardForm.StatusLabel.Caption := 'Instalando o .NET Desktop Runtime 8 (x64)...';
    ExtractTemporaryFile('windowsdesktop-runtime-win-x64.exe');
    if (not Exec(ExpandConstant('{tmp}\windowsdesktop-runtime-win-x64.exe'), '/install /quiet /norestart', '',
                 SW_HIDE, ewWaitUntilTerminated, Codigo))
       or ((Codigo <> 0) and (Codigo <> 1638) and (Codigo <> 3010) and (Codigo <> 1641)) then begin
      Result := 'Não foi possível instalar o .NET Desktop Runtime 8 automaticamente (código ' + IntToStr(Codigo) + ').' + #13#10 +
                'Instale-o manualmente em https://dotnet.microsoft.com/download/dotnet/8.0 e execute este instalador novamente.';
      Exit;
    end;
  end;
  if not WebView2Instalado() then begin
    WizardForm.StatusLabel.Caption := 'Instalando o Microsoft Edge WebView2 Runtime...';
    ExtractTemporaryFile('MicrosoftEdgeWebView2Setup.exe');
    if (not Exec(ExpandConstant('{tmp}\MicrosoftEdgeWebView2Setup.exe'), '/silent /install', '',
                 SW_HIDE, ewWaitUntilTerminated, Codigo)) or (not WebView2Instalado()) then begin
      Result := 'Não foi possível instalar o Microsoft Edge WebView2 Runtime automaticamente.' + #13#10 +
                'Instale-o manualmente em https://developer.microsoft.com/microsoft-edge/webview2/ e execute este instalador novamente.';
      Exit;
    end;
  end;
end;
