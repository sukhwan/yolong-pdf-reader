; Inno Setup script for Yolong PDF Reader  (https://jrsoftware.org/isinfo.php)
; Build:  build_installer.bat   (needs "dist\Yolong PDF Reader" from build_exe.bat)
;   or:   ISCC /DAppVersion=1.0.0 installer\YolongPDF.iss

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName    "Yolong PDF Reader"
#define AppExe     "Yolong PDF Reader.exe"
#define AppURL     "https://github.com/sukhwan/yolong-pdf-reader"
; a ProgID may not contain spaces, so it keeps the joined name
#define ProgId     "YolongPDF.Document"
#define CapKey     "Software\Yolong PDF Reader\Capabilities"
; previous name of this AppId ("Yolong PDF", re-released 1.0.0): an upgrade removes its exe, folder, shortcuts
; and "Open with" registration, and the program moves its settings over on first start
#define PrevName   "Yolong PDF"
#define PrevExe    "Yolong PDF.exe"
#define PrevCapKey "Software\Yolong PDF\Capabilities"
; AppId of version 1.0.0 (named "YolongPDF"): setup asks to uninstall that version first
#define OldAppId   "{11D75193-BB16-453C-B1D1-81BA9CAA5ECA}"

[Setup]
; AppId identifies the app for upgrades/uninstall - never change it
AppId={{0FCFC3C9-A755-4529-B268-E6A4B33970AE}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=sukhwan
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}/issues
AppUpdatesURL={#AppURL}/releases
DefaultDirName={autopf}\{#AppName}
; an upgrade from "Yolong PDF" goes to the new folder (the old default folder is removed in [InstallDelete])
UsePreviousAppDir=no
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; no admin needed: the user may install just for themselves or for all users
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=..\resources\yolong_pdf.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
OutputDir=..\dist
OutputBaseFilename=Yolong-PDF-Reader-{#AppVersion}-Setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ChangesAssociations=yes
CloseApplications=yes
; the language value below goes to the installing user's settings, also for all-users installs
UsedUserAreasWarning=no

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "japanese"; MessagesFile: "compiler:Languages\Japanese.isl"
Name: "german"; MessagesFile: "compiler:Languages\German.isl"
Name: "french"; MessagesFile: "compiler:Languages\French.isl"
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
; Chinese and Mongolian have no official Inno Setup translation: their users get the English setup, and the
; program then follows the Windows language (english.LangCode is empty)

[CustomMessages]
korean.AssocTask=PDF 파일의 '연결 프로그램' 목록에 {#AppName} 추가
korean.AssocGroup=파일 연결:
korean.DocType=PDF 문서
english.AssocTask=Add {#AppName} to the "Open with" list for PDF files
english.AssocGroup=File association:
english.DocType=PDF Document
japanese.AssocTask=PDF ファイルの「プログラムから開く」一覧に {#AppName} を追加
japanese.AssocGroup=ファイルの関連付け:
japanese.DocType=PDF 文書
german.AssocTask={#AppName} zur Liste „Öffnen mit" für PDF-Dateien hinzufügen
german.AssocGroup=Dateizuordnung:
german.DocType=PDF-Dokument
french.AssocTask=Ajouter {#AppName} à la liste « Ouvrir avec » des fichiers PDF
french.AssocGroup=Association de fichiers :
french.DocType=Document PDF
spanish.AssocTask=Añadir {#AppName} a la lista «Abrir con» de los archivos PDF
spanish.AssocGroup=Asociación de archivos:
spanish.DocType=Documento PDF
russian.AssocTask=Добавить {#AppName} в список «Открыть с помощью» для файлов PDF
russian.AssocGroup=Сопоставление файлов:
russian.DocType=Документ PDF
; UI language of the program = language chosen in setup (until changed in its menu); English: follow Windows
korean.LangCode=ko
english.LangCode=
japanese.LangCode=ja
german.LangCode=de
french.LangCode=fr
spanish.LangCode=es
russian.LangCode=ru
korean.OldVersion=이전 버전(YolongPDF 1.0.0)이 설치되어 있습니다. 먼저 Windows 설정 > 앱에서 제거한 뒤 다시 설치해 주세요.
english.OldVersion=An older version (YolongPDF 1.0.0) is installed. Please uninstall it in Windows Settings > Apps first, then run this setup again.
japanese.OldVersion=以前のバージョン (YolongPDF 1.0.0) がインストールされています。先に Windows の設定 > アプリからアンインストールしてから、もう一度セットアップを実行してください。
german.OldVersion=Eine ältere Version (YolongPDF 1.0.0) ist installiert. Bitte deinstallieren Sie sie zuerst unter Windows-Einstellungen > Apps und starten Sie dann dieses Setup erneut.
french.OldVersion=Une ancienne version (YolongPDF 1.0.0) est installée. Désinstallez-la d'abord dans Paramètres Windows > Applications, puis relancez cette installation.
spanish.OldVersion=Hay una versión anterior (YolongPDF 1.0.0) instalada. Desinstálela primero en Configuración de Windows > Aplicaciones y vuelva a ejecutar este instalador.
russian.OldVersion=Установлена старая версия (YolongPDF 1.0.0). Сначала удалите её в Параметры Windows > Приложения, затем снова запустите установку.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "assoc"; Description: "{cm:AssocTask}"; GroupDescription: "{cm:AssocGroup}"

[Files]
Source: "..\dist\Yolong PDF Reader\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; files of an older version that a newer build no longer has (PyInstaller folder layout changes)
Type: filesandordirs; Name: "{app}\_internal"
; the previous name: its exe (if installed in the same folder), its default folder and its shortcuts
Type: files; Name: "{app}\{#PrevExe}"
Type: filesandordirs; Name: "{autopf}\{#PrevName}"; Check: PrevDirIsOurs
Type: files; Name: "{autoprograms}\{#PrevName}.lnk"
Type: files; Name: "{autodesktop}\{#PrevName}.lnk"

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
; program settings (QSettings "Yolong PDF Reader"/"Yolong PDF Reader"): start in the setup language; never
; overwrite the user's choice, also not one still under an earlier name (the program moves it over)
Root: HKCU; Subkey: "Software\{#AppName}\{#AppName}"; ValueType: string; ValueName: "language"; ValueData: "{cm:LangCode}"; Flags: createvalueifdoesntexist; Check: NoPrevLanguage
; "Open with" registration of the previous name (its uninstall entries would otherwise stay behind)
Root: HKA; Subkey: "{#PrevCapKey}"; ValueType: none; Flags: deletekey
Root: HKA; Subkey: "Software\RegisteredApplications"; ValueType: none; ValueName: "{#PrevName}"; Flags: deletevalue
Root: HKA; Subkey: "Software\Classes\Applications\{#PrevExe}"; ValueType: none; Flags: deletekey
; ProgID used by "Open with" and Default apps
Root: HKA; Subkey: "Software\Classes\{#ProgId}"; ValueType: string; ValueName: ""; ValueData: "{cm:DocType} ({#AppName})"; Flags: uninsdeletekey; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\{#ProgId}\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#AppExe},0"; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\{#ProgId}\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "{#AppName}"; Flags: uninsdeletekey; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}\SupportedTypes"; ValueType: string; ValueName: ".pdf"; ValueData: ""; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\.pdf\OpenWithProgids"; ValueType: string; ValueName: "{#ProgId}"; ValueData: ""; Flags: uninsdeletevalue; Tasks: assoc
; Registered application -> listed in Settings > Apps > Default apps (the user picks the default there)
; only the Capabilities key is removed on uninstall: Software\Yolong PDF Reader\Yolong PDF Reader holds the user's settings
Root: HKA; Subkey: "{#CapKey}"; ValueType: string; ValueName: "ApplicationName"; ValueData: "{#AppName}"; Flags: uninsdeletekey; Tasks: assoc
Root: HKA; Subkey: "{#CapKey}"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "Lightweight, ad-free PDF viewer"; Tasks: assoc
Root: HKA; Subkey: "{#CapKey}"; ValueType: string; ValueName: "ApplicationIcon"; ValueData: "{app}\{#AppExe},0"; Tasks: assoc
Root: HKA; Subkey: "{#CapKey}\FileAssociations"; ValueType: string; ValueName: ".pdf"; ValueData: "{#ProgId}"; Tasks: assoc
Root: HKA; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "{#AppName}"; ValueData: "{#CapKey}"; Flags: uninsdeletevalue; Tasks: assoc

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Code]
// Version 1.0.0 used another AppId and folder: two copies would both register for "Open with"
function OldVersionInstalled(): Boolean;
var Key: String;
begin
  Key := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#OldAppId}_is1';
  Result := RegKeyExists(HKCU, Key) or RegKeyExists(HKLM, Key) or RegKeyExists(HKLM64, Key);
end;

// the default folder of the previous name is removed only if it really holds that program
function PrevDirIsOurs(): Boolean;
begin
  Result := FileExists(ExpandConstant('{autopf}\{#PrevName}\{#PrevExe}'));
end;

// a language chosen under an earlier name is moved over by the program and must win over the setup language
function NoPrevLanguage(): Boolean;
begin
  Result := not (RegValueExists(HKCU, 'Software\{#PrevName}\{#PrevName}', 'language')
    or RegValueExists(HKCU, 'Software\YolongPDF\YolongPDF', 'language'));
end;

function InitializeSetup(): Boolean;
begin
  Result := not OldVersionInstalled();
  if not Result then
    SuppressibleMsgBox(CustomMessage('OldVersion'), mbError, MB_OK, IDOK);
end;
