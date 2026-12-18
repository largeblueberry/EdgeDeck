; EdgeDeck 설치 파일. build.ps1이 값을 넘겨 만든다. 직접 열어 만들지 않는다.
; 관리자 권한 없이 사용자 폴더에 깐다. 앱이 스스로 업데이트하려면 깐 폴더에 쓸 수 있어야 한다.

#ifndef AppVersion
  #error build.ps1로 만드세요
#endif

[Setup]
AppId={{8D4A29CC-956C-4CF9-A6BB-AC16C5B15B78}
AppName=EdgeDeck
AppVersion={#AppVersion}
AppVerName=EdgeDeck {#AppVersion} ({#AppCommit})
AppPublisher=EdgeDeck
AppPublisherURL=https://github.com/largeblueberry/EdgeDeck
DefaultDirName={localappdata}\Programs\Jetson Ops
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutDir}
OutputBaseFilename=EdgeDeck-Setup-{#AppVersion}
SetupIconFile={#Stage}\app\tools\ops\jetson-ops.ico
UninstallDisplayIcon={app}\app\tools\ops\jetson-ops.ico
UninstallDisplayName=EdgeDeck
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern windows11
; 그냥 modern은 화면 배율이 높으면 체크박스를 반만 그린다(2026-12-18 캡처로 비교)
CloseApplications=yes
; 앱은 창 없는 pythonw.exe라 위 설정만으로는 닫히지 않을 수 있다. launch.pyw가 켜져 있는 동안 이 이름을 걸어 두고, 설치와 제거가 닫아 달라고 묻는다
AppMutex=JetsonOpsRunning

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"

[Tasks]
Name: "desktopicon"; Description: "바탕 화면에 아이콘 만들기"

[InstallDelete]
; 설치 폴더는 통째로 바꾼다. 사용자 데이터는 이 폴더 밖(%LOCALAPPDATA%\Jetson Ops)에 있다(docs/ARCHITECTURE.md).
; 0.1.x는 앱 폴더 안에 데이터를 두었다. 지우기 전에 PrepareToInstall이 데이터 폴더로 복사한다. 복사하지 못하면 설치를 멈춘다
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\app"
; 0.3.x 이름(Jetson Ops)에서 업그레이드할 때 옛 바로가기가 중복으로 남지 않게 지운다
Type: files; Name: "{autodesktop}\Jetson Ops.lnk"
Type: files; Name: "{autoprograms}\Jetson Ops.lnk"

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\EdgeDeck"; Filename: "{app}\runtime\python\pythonw.exe"; Parameters: """{app}\app\tools\ops\launch.pyw"""; WorkingDir: "{app}\app\tools\ops"; IconFilename: "{app}\app\tools\ops\jetson-ops.ico"
Name: "{autodesktop}\EdgeDeck"; Filename: "{app}\runtime\python\pythonw.exe"; Parameters: """{app}\app\tools\ops\launch.pyw"""; WorkingDir: "{app}\app\tools\ops"; IconFilename: "{app}\app\tools\ops\jetson-ops.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\runtime\python\pythonw.exe"; Parameters: """{app}\app\tools\ops\launch.pyw"""; WorkingDir: "{app}\app\tools\ops"; Description: "EdgeDeck 열기"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
; 업데이트로 받은 파일까지 이 폴더 안에 있다. 모두 지운다. 사용자 데이터(보드 주소, 측정 결과, 보고서)는 남긴다
Type: filesandordirs; Name: "{app}"

[Messages]
korean.FinishedLabel=설치를 마쳤습니다. 보드 주소와 측정 결과는 %LOCALAPPDATA%\Jetson Ops에 있어 앱을 지우거나 다시 깔아도 남습니다.

[Code]
// 데이터 폴더. 시험할 때는 /DataDir=로 바꾼다. 앱(paths.py)도 %LOCALAPPDATA%\Jetson Ops를 쓴다
function DataDir(): String;
begin
  Result := ExpandConstant('{param:DataDir|{localappdata}\Jetson Ops}');
end;

// 이미 있으면 그대로 둔다(데이터 폴더의 것이 더 새것이다). 복사에 실패하면 False
function CopyIfMissing(Source, Target: String): Boolean;
begin
  Result := True;
  if FileExists(Source) and not FileExists(Target) then
    Result := ForceDirectories(ExtractFileDir(Target)) and FileCopy(Source, Target, True);
end;

function CopyFiles(Source, Target, Pattern: String): Boolean;
var
  Found: TFindRec;
begin
  Result := True;
  if FindFirst(Source + '\' + Pattern, Found) then
  try
    repeat
      if (Found.Attributes and FILE_ATTRIBUTE_DIRECTORY) = 0 then
        Result := CopyIfMissing(Source + '\' + Found.Name, Target + '\' + Found.Name) and Result;
    until not FindNext(Found);
  finally
    FindClose(Found);
  end;
end;

// 설치가 앱 폴더를 지우기 전에 불린다. 0.1.x가 앱 폴더 안에 둔 데이터를 데이터 폴더로 복사한다.
// 보드 주소는 legacy-local.json으로 두고, 앱이 처음 켤 때 settings.json으로 옮긴다(store.py)
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Tools, Data: String;
  Copied: Boolean;
begin
  Result := '';
  Tools := ExpandConstant('{app}\app\tools');
  Data := DataDir();
  Copied := CopyIfMissing(Tools + '\bench_app\local.json', Data + '\legacy-local.json');
  Copied := CopyFiles(Tools + '\bench\results', Data + '\results', '*.json') and Copied;
  Copied := CopyFiles(Tools + '\bench_app\shared', Data + '\reports', '*.html') and Copied;
  if not Copied then
    Result := '예전 버전의 보드 주소나 측정 결과를 ' + Data + '로 옮기지 못해 설치를 멈췄습니다. 아무것도 지우지 않았습니다.';
end;
