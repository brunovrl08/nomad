; Instalador do Nomad (Etapa E, versão 8.1) — Inno Setup 6.
;
; Montado no GitHub Actions (testes.yml e publicar.yml):
;   1. python_portatil.py      → dist\python
;   2. montar_instalador.py    → dist\instalador\app (código do pacote + Python + manifesto)
;   3. ISCC instalador\nomad.iss /DVersao=8.1 /DOrigem=..\dist\instalador\app → dist\NomadSetup.exe
;
; Regras (Prompt de criação v3):
; - instala em %LOCALAPPDATA%\Nomad, SEM administrador;
; - nada de .exe próprio: os atalhos abrem o pythonw.exe do Python portátil (assinado pela
;   Python Software Foundation) com o inicio.py, a raiz de confiança, que confere tudo antes;
; - o instalador cria o instalacao.json (é isso que faz o Nomad saber que está "instalado");
; - instalar por cima mantém os dados (pcs, quarentena, config, motor, modelo);
; - desinstalar remove o programa e PERGUNTA se apaga também os dados deste PC (padrão: não).

#ifndef Versao
  #define Versao "0.0"
#endif
#ifndef Origem
  #define Origem "..\dist\instalador\app"
#endif

[Setup]
AppId={{5B8C1E7A-4D2F-4F6B-9A31-8E0D7C2B1F45}
AppName=Nomad
AppVersion={#Versao}
AppVerName=Nomad {#Versao}
AppPublisher=brunovrl08
AppPublisherURL=https://github.com/brunovrl08/nomad
AppSupportURL=https://github.com/brunovrl08/nomad
AppUpdatesURL=https://github.com/brunovrl08/nomad/releases
VersionInfoVersion={#Versao}.0.0
VersionInfoDescription=Instalador do Nomad
DefaultDirName={localappdata}\Nomad
; O desinstalador fica FORA da pasta do Nomad: dentro dela, qualquer arquivo que não está no manifesto
; impede o Nomad de abrir (é o que protege contra arquivos plantados por um vírus).
UninstallFilesDir={localappdata}\NomadDesinstalar
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\dist
OutputBaseFilename=NomadSetup
SetupIconFile=..\NOMAD\nomad\recursos\nomad.ico
UninstallDisplayIcon={app}\nomad\recursos\nomad.ico
UninstallDisplayName=Nomad
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
ShowLanguageDialog=auto

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
pt.AtalhoAreaDeTrabalho=Criar um atalho na Área de Trabalho
en.AtalhoAreaDeTrabalho=Create a desktop shortcut
pt.AbrirNomad=Abrir o Nomad agora
en.AbrirNomad=Open Nomad now
pt.AtualizarNomad=Atualizar Nomad
en.AtualizarNomad=Update Nomad
pt.ApagarDados=Apagar também os dados do Nomad deste PC?%n%nRegistros, quarentena (os arquivos isolados vão junto), configurações e a IA baixada (motor e modelo).%n%nSe escolher Não, eles ficam em:%n%1
en.ApagarDados=Also delete Nomad's data on this PC?%n%nLogs, quarantine (the isolated files go too), settings and the downloaded AI (engine and model).%n%nIf you choose No, they stay in:%n%1

[Tasks]
Name: "desktopicon"; Description: "{cm:AtalhoAreaDeTrabalho}"

[InstallDelete]
; Instalar por cima: o código e o Python antigos saem antes (um arquivo que sobrasse de outra versão
; ficaria fora do manifesto e impediria o Nomad de abrir). Os dados do usuário NÃO são tocados.
Type: filesandordirs; Name: "{app}\nomad"
Type: filesandordirs; Name: "{app}\python"

[Files]
Source: "{#Origem}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\Nomad"; Filename: "{app}\python\pythonw.exe"; Parameters: "-I -B -X utf8 ""{app}\nomad\inicio.py"" --janela"; WorkingDir: "{app}"; IconFilename: "{app}\nomad\recursos\nomad.ico"; AppUserModelID: "brunovrl08.Nomad"; Comment: "Nomad"
Name: "{userprograms}\{cm:AtualizarNomad}"; Filename: "{app}\python\pythonw.exe"; Parameters: "-I -B -X utf8 ""{app}\nomad\atualizar.py"""; WorkingDir: "{app}"; IconFilename: "{app}\nomad\recursos\nomad.ico"; AppUserModelID: "brunovrl08.Nomad.Atualizar"
Name: "{userdesktop}\Nomad"; Filename: "{app}\python\pythonw.exe"; Parameters: "-I -B -X utf8 ""{app}\nomad\inicio.py"" --janela"; WorkingDir: "{app}"; IconFilename: "{app}\nomad\recursos\nomad.ico"; AppUserModelID: "brunovrl08.Nomad"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: "-I -B -X utf8 ""{app}\nomad\inicio.py"" --janela"; WorkingDir: "{app}"; Description: "{cm:AbrirNomad}"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
; O programa sai sempre (inclusive arquivos que o /atualizar trouxe depois da instalação).
Type: filesandordirs; Name: "{app}\nomad"
Type: filesandordirs; Name: "{app}\python"
Type: files; Name: "{app}\instalacao.json"

[Code]
function DataAgora(): String;
begin
  Result := GetDateTimeString('yyyy/mm/dd hh:nn:ss', '-', ':');
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Conteudo: String;
begin
  if CurStep = ssPostInstall then
  begin
    { Marca a pasta como "instalado" (local.py). Fica fora do manifesto. }
    Conteudo := '{"versao": "{#Versao}", "instalado_em": "' + DataAgora() + '", "instalador": "NomadSetup"}';
    SaveStringToFile(ExpandConstant('{app}\instalacao.json'), Conteudo, False);
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  ApagarTudo: Boolean;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    { Silencioso: só apaga os dados com /APAGARDADOS=1 (usado nos testes). Com tela: pergunta, padrão Não. }
    if UninstallSilent() then
      ApagarTudo := ExpandConstant('{param:APAGARDADOS|0}') = '1'
    else
      ApagarTudo := MsgBox(FmtMessage(CustomMessage('ApagarDados'), [ExpandConstant('{app}')]),
                           mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
    if ApagarTudo then
      DelTree(ExpandConstant('{app}'), True, True, True);
  end;
end;
