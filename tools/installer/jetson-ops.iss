; Jetson Ops 설치 파일. build.ps1이 값을 넘겨 만든다. 직접 열어 만들지 않는다.
; 관리자 권한 없이 사용자 폴더에 깐다. 앱이 스스로 업데이트하려면 깐 폴더에 쓸 수 있어야 한다.

#ifndef AppVersion
  #error build.ps1로 만드세요
#endif

[Setup]
AppId={{8D4A29CC-956C-4CF9-A6BB-AC16C5B15B78}
AppName=Jetson Ops
AppVersion={#AppVersion}
AppVerName=Jetson Ops {#AppVersion} ({#AppCommit})
AppPublisher=JetsonNavPrep
AppPublisherURL=https://github.com/largeblueberry/JetsonNavPrep
DefaultDirName={localappdata}\Programs\Jetson Ops
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutDir}
OutputBaseFilename=JetsonOps-Setup-{#AppVersion}
SetupIconFile={#Stage}\app\tools\ops\jetson-ops.ico
UninstallDisplayIcon={app}\app\tools\ops\jetson-ops.ico
UninstallDisplayName=Jetson Ops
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
; 함께 넣은 Python과 Git은 통째로 바꾼다
Type: filesandordirs; Name: "{app}\runtime"
; Git 기록은 새것으로 통째로 바꾼다. 업데이트로 쌓인 기록 위에 덮어쓰면 섞여서 꼬일 수 있다.
; 앱 폴더의 나머지는 지우지 않고 덮어쓴다. 보드 주소(tools\bench_app\local.json)와 측정 결과가 그 안에 있다
Type: filesandordirs; Name: "{app}\app\.git"

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Jetson Ops"; Filename: "{app}\runtime\python\pythonw.exe"; Parameters: """{app}\app\tools\ops\launch.pyw"""; WorkingDir: "{app}\app\tools\ops"; IconFilename: "{app}\app\tools\ops\jetson-ops.ico"
Name: "{autodesktop}\Jetson Ops"; Filename: "{app}\runtime\python\pythonw.exe"; Parameters: """{app}\app\tools\ops\launch.pyw"""; WorkingDir: "{app}\app\tools\ops"; IconFilename: "{app}\app\tools\ops\jetson-ops.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\runtime\python\pythonw.exe"; Parameters: """{app}\app\tools\ops\launch.pyw"""; WorkingDir: "{app}\app\tools\ops"; Description: "Jetson Ops 열기"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
; 업데이트로 받은 파일, 보드 주소, AI에게 넘긴 기록까지 이 폴더 안에 있다. 모두 지운다
Type: filesandordirs; Name: "{app}"

[Messages]
korean.FinishedLabel=설치를 마쳤습니다. 지우면 이 폴더의 파일과 저장한 보드 주소가 모두 지워집니다. 보드에 등록한 SSH 키(사용자 폴더의 .ssh)는 남습니다.
