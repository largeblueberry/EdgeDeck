# 설치 파일 만들기

쓰는 사람이 Git과 Python 없이 EdgeDeck을 깔 수 있게 하는 설치 파일(`EdgeDeck-Setup-버전.exe`, `EdgeDeck-Setup.exe`)을 만듭니다. 관리하는 사람만 합니다.

## 안에 든 것

```
%LOCALAPPDATA%\Programs\Jetson Ops\
  runtime\python\   Python 3.14.11 (python.org의 전체 zip. tkinter가 있어 Jetson 실험실도 돈다)
  runtime\git\      MinGit 2.56.1 (업데이트와 배포에 쓴다)
  app\              GitHub main을 git clone한 것. 앱이 여기서 스스로 업데이트한다

%LOCALAPPDATA%\Jetson Ops\     사용자 데이터: 보드 주소, 측정 결과, 보고서. 설치·업데이트·지우기가 건드리지 않는다
```

- 다시 설치하면 설치 폴더를 통째로 바꿉니다. 0.1.x는 앱 폴더 안에 데이터를 두었습니다. 그 데이터는 지우기 전에 데이터 폴더로 복사하고, 복사하지 못하면 아무것도 지우지 않고 멈춥니다(`jetson-ops.iss`의 `PrepareToInstall`)
- 시험할 때는 `/DataDir=폴더`로 데이터 폴더를 바꿀 수 있습니다. 앱은 `JETSON_OPS_DATA` 환경 변수로 같은 폴더를 보게 합니다

- `runtime\python\python314._pth`가 PC에 설치된 Python을 보지 못하게 막습니다. 이 파일이 없으면 PC의 Python 파일을 몰래 빌려 쓰고, 그래도 시험은 통과해서 알아채기 어렵습니다
- `launch.pyw`가 `runtime\git\cmd`를 PATH 맨 앞에 둡니다. `ssh`는 Windows에 들어 있는 것을 씁니다
- 관리자 권한 없이 사용자 폴더에 깝니다. 앱이 업데이트하려면 깐 폴더에 쓸 수 있어야 합니다

## 만들기

1. Inno Setup 6을 설치하세요: `winget install JRSoftware.InnoSetup`
2. `main`에 나눠 줄 것이 합쳐져 있는지, `tools/ops/VERSION`을 올렸는지 확인하세요
3. 만드세요. Python과 Git은 처음 한 번 내려받고 해시를 확인합니다

   ```powershell
   powershell -ExecutionPolicy Bypass -File tools\installer\build.ps1
   ```

   `tools\installer\out\`에 파일 두 개가 생깁니다(각 약 56 MB).
   - `EdgeDeck-Setup-버전.exe`: 버전이 드러나는 배포 파일
   - `EdgeDeck-Setup.exe`: 고정 이름 사본 (`main` 정식 빌드에서만 생성, README 원클릭 다운로드 링크용)

4. GitHub의 **Releases**에 `v버전` 태그로 **두 파일을 모두** 올리고, **Set as the latest release**를 켜 두세요. `EdgeDeck-Setup.exe`를 빠뜨리면 README의 원클릭 다운로드 링크가 404가 됩니다.

커밋하기 전에 시험해 보려면 `-Branch dev -From . -WorkingTree`를 붙이세요. 이렇게 만든 것은 고친 파일이 있는 상태라 스스로 업데이트하지 않으며, 고정 이름 사본도 만들지 않습니다. 나눠 주지 마세요.

## Python이나 Git 버전을 바꿀 때

`build.ps1`의 주소와 해시를 함께 바꾸세요. 해시가 다르면 내려받은 파일을 지우고 멈춥니다. MinGit의 해시는 GitHub 릴리스 페이지에 있습니다. python.org는 이 zip의 해시를 따로 싣지 않아서, 처음 받은 파일의 해시를 적었습니다.
