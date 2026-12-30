# EdgeDeck 시작하기

Jetson·라즈베리파이 같은 Linux 엣지 보드에 프로그램을 배포하고, 잘 도는지 보고, 문제가 생기면 되돌리는 Windows용 도구입니다. 보드마다 한 번 준비하면 그다음부터는 아이콘만 누르면 됩니다.

## 설치

Git과 Python을 따로 설치하지 않아도 됩니다. 설치 파일 하나에 함께 들어 있습니다.

1. **[EdgeDeck 설치 파일 다운로드 (Windows)](https://github.com/largeblueberry/EdgeDeck/releases/latest/download/EdgeDeck-Setup.exe)** 를 눌러 바로 받아 여세요 ([변경 내역·버전별 파일](https://github.com/largeblueberry/EdgeDeck/releases/latest))
2. **Windows의 PC 보호** 창이 뜨면 **추가 정보**를 누른 뒤 **실행**을 누르세요. 서명하지 않은 파일이라 뜹니다
3. 설치가 끝나면 EdgeDeck이 열립니다. 처음에는 둘 중 하나를 고르세요
   - **예시로 둘러보기**: 보드 없이 지어낸 값으로 화면을 봅니다. 다음에 켜면 다시 묻습니다
   - **내 보드 연결하기**: `계정@주소`를 적고 **연결**을 누릅니다

관리자 권한 없이 사용자 폴더(`%LOCALAPPDATA%\Programs\Jetson Ops`, 기존 설치본 업그레이드 호환 유지)에 깔립니다. 지우려면 Windows 설정의 **앱**에서 EdgeDeck을 제거하세요. 저장한 보드 주소와 측정 기록(`%LOCALAPPDATA%\Jetson Ops`), 보드에 등록한 SSH 키(사용자 폴더의 `.ssh`)는 남습니다.

새 버전은 앱이 알려 줍니다. **업데이트**를 누르면 됩니다. 지금 버전은 **설정**에 있습니다.

## 보드 준비 (보드마다 처음 한 번)

1. 보드를 켜고 노트북과 같은 네트워크에 연결하세요
2. EdgeDeck 첫 화면이나 **보드 현황 → 보드 추가**에 `계정@주소`를 적고 **연결**을 누르세요
3. 새 창이 열리면 묻는 말에 `yes`, 그다음 보드 비밀번호를 넣으세요. `[EdgeDeck]`으로 시작하는 줄이 나오면 한 번 더 넣으세요. 입력해도 화면에 보이지 않습니다

이미 준비된 보드는 창 없이 바로 추가됩니다. 비밀번호는 `ssh`가 직접 받고 앱은 저장하지 않습니다.

연결할 때 보드에서 바뀌는 것은 세 가지입니다. 그 뒤로 상태를 볼 때 배포한 프로그램이 들어갈 빈 폴더(`~/robot/releases`)도 생깁니다. 배포한 적이 없으면 지워도 됩니다.

| 바뀌는 것 | 되돌리기 (보드에서) |
| --- | --- |
| `~/.ssh/authorized_keys`에 이 노트북의 키 한 줄 추가 | 그 줄을 지웁니다 |
| 접속을 끊어도 내 프로그램이 계속 돌게 함 | `sudo loginctl disable-linger "$USER"` |
| 재부팅해도 시스템 로그를 최대 200 MB까지 남김 | `sudo rm /etc/systemd/journald.conf.d/90-edgedeck.conf` 뒤 재부팅 |

버튼으로 안 될 때만 PowerShell에서 직접 등록하세요. `계정@주소`는 자기 보드의 것으로 바꾸세요. 키를 만들 때 묻는 것에는 Enter만 누르세요. 암호를 넣으면 앱이 접속하지 못합니다. 등록한 뒤 앱에서 다시 **연결**을 누르면 나머지를 마칩니다.

```powershell
if (-not (Test-Path "$env:USERPROFILE\.ssh\id_ed25519")) { ssh-keygen -t ed25519 }
Get-Content "$env:USERPROFILE\.ssh\id_ed25519.pub" | ssh 계정@주소 "mkdir -p ~/.ssh && chmod 700 ~/.ssh && tr -d '\r' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
ssh 계정@주소 hostname
```

### 추론 엔진 만들기 (Jetson에서 TensorRT를 쓸 때만)

앱 폴더의 PowerShell에서 실행하세요. 설치 파일로 깔았다면 `cd "$env:LOCALAPPDATA\Programs\Jetson Ops\app"`로 먼저 갑니다.

- 보드에서 쓸 추론 엔진을 만드세요. 몇 분 걸리고 그동안 화면에 아무것도 나오지 않습니다. 엔진은 만든 보드에서만 쓸 수 있습니다

   ```powershell
   ssh 계정@주소 "mkdir -p ~/bench/models ~/robot/shared/models && wget -O ~/bench/models/yolo26n.onnx https://github.com/ultralytics/assets/releases/download/v8.4.0/yolo26n.onnx"
   powershell -ExecutionPolicy Bypass -File tools\bench\bench.ps1 -Board 계정@주소 -Model yolo26n.onnx
   ssh 계정@주소 "cp ~/bench/models/yolo26n_fp16.engine ~/robot/shared/models/"
   ```

   건너뛰면 배포가 "추론 엔진: 없음"으로 막히지만, 보드 환경 화면은 볼 수 있습니다

## 저장소로 쓰기 (개발하는 사람)

Git과 Python이 있으면 저장소에서 바로 켤 수 있습니다. 고친 코드를 보드에서 시험할 때 씁니다. 모듈의 경계와 데이터 위치는 [ARCHITECTURE](../../docs/ARCHITECTURE.md)에 있습니다. 설치본과 같은 데이터 폴더(`%LOCALAPPDATA%\Jetson Ops`)를 씁니다.

```powershell
git clone https://github.com/largeblueberry/EdgeDeck.git
cd EdgeDeck
python tools\ops\demo.py            # 보드 없이 예시 화면 (포트 8092). crash, offline도 있습니다
python tools\ops\ops.py web --port 8093  # 정식 앱(8091)과 별도로 현재 브랜치 바로 확인
powershell -ExecutionPolicy Bypass -File tools\ops\install_dev.ps1  # 바탕 화면에 'EdgeDeck (Dev)' 아이콘(포트 8093) 추가. 설정은 정식 앱과 따로 저장
powershell -ExecutionPolicy Bypass -File tools\ops\install.ps1      # 저장소 기준으로 정식 'EdgeDeck' 아이콘 덮어쓰기
```

Python은 설치 첫 화면에서 **Add python.exe to PATH**를 켜세요. 설치 파일을 만드는 법은 [tools/installer](../installer/README.md)에 있습니다.

## 해 볼 것

1. **상태**에서 배포를 누르세요. 10초쯤 확인한 뒤 성공인지 알려 줍니다
2. 10분쯤 돌린 뒤 **실행 기록 → 무슨 일이 있었나 보기**를 누르세요
3. **AI에게 물어보기 → 질문 복사**를 누르고, 쓰는 AI 대화창에 붙여 넣으세요

## 막히면

| 화면에 나온 말 | 할 일 |
| --- | --- |
| 보드가 이 노트북을 모릅니다 | **보드 추가**에서 같은 주소로 **연결**을 누르세요 |
| 보드에 연결할 수 없습니다 | 보드 전원과 네트워크를 확인하세요. 주소가 바뀌었으면 **보드 추가**에서 새 주소로 연결하고 예전 주소는 목록에서 삭제하세요 |
| 추론 엔진: 없음, 또는 다른 TensorRT로 만들었음 | 아래 "엔진 다시 만들기"를 따라 하세요 |

## 엔진 다시 만들기

"추론 엔진"이 없거나 지금 TensorRT와 다른 버전으로 만들어졌다고 나올 때 하세요. 예전 엔진이 남아 있으면 새로 만들지 않으므로 아래 첫 줄에서 먼저 지웁니다. 시작하기 전에 돌고 있는 프로그램을 상태 화면에서 멈추세요.

```powershell
ssh 계정@주소 "rm -f ~/bench/models/yolo26n_fp16.engine"
powershell -ExecutionPolicy Bypass -File tools\bench\bench.ps1 -Board 계정@주소 -Model yolo26n.onnx
ssh 계정@주소 "cp ~/bench/models/yolo26n_fp16.engine ~/robot/shared/models/"
```

## 팀 기준 바꾸기

L4T, TensorRT, 전원 모드의 팀 기준은 [`board_check.py`](../board_check/board_check.py) 맨 위 세 줄입니다. 다르다고 알리기만 하고 배포를 막지는 않습니다.

## Jetson이 아닌 보드

| 보드 | 되는 것 | 안 되는 것 |
| --- | --- | --- |
| 라즈베리파이 4 등 Linux 보드 (SSH, systemd, Python 3.8 이상) | 배포(대상 `pi` 선택), 되돌리기, 상태, 연결 끊김, 실행 기록 분석, 바뀐 버전, 온도와 메모리, 전압 부족(파이만), 성능 측정(CPU, ONNX Runtime) | 전원 모드. Jetson용 프로그램(`targets/jetson/`)은 TensorRT를 써서 파이에서 막힙니다 |
| MCU (Arduino, ESP32, STM32 등) | Jetson이나 파이에 USB로 꽂으면 보드 환경에 이름이 나옵니다. 배포한 뒤 빠지면 "바뀐 것"에 나옵니다 | 펌웨어 올리기. Arduino IDE, PlatformIO처럼 그 보드의 도구를 쓰세요. 핀(UART, CAN)에 직접 이은 것은 보이지 않습니다 |

Jetson이 아닌 Linux는 WSL에서 배포, 자동 되돌리기, 분석까지 확인했습니다. 실제 라즈베리파이 4에서는 연결, 보드 환경, 카메라가 없을 때의 점검, 성능 측정(실험실), `pi` 대상 배포·자동 되돌리기·상태·실행 기록까지 확인했습니다. MCU는 아직 확인하지 않았습니다.

연결하는 방법은 같습니다. 추론 엔진 만들기는 건너뛰세요.

## 자기 프로그램을 배포한다면

`targets/<대상>/`(예: `targets/jetson/`)을 자기 프로그램으로 바꾸세요. 공통 모듈은 `targets/common/`에 있고 배포할 때 같은 폴더로 합쳐집니다. 지켜야 할 것은 네 가지입니다.

- `robot-infer.service`의 `ExecStart`에 실행할 파일을 적으세요
- 기록은 [`event_log.py`](../../targets/common/event_log.py)로 남기세요. `start` 하나와 1초마다 `alive`가 있어야 정상으로 켜졌다고 판단합니다
- `start`에는 `release`를 넣으세요. 배포할 때 코드 옆에 생기는 `RELEASE` 파일의 값입니다. 없거나 다르면 "다른 버전이 실행됨"으로 배포가 실패합니다. 읽는 법은 [`infer_node.py`](../../targets/jetson/infer_node.py)의 `read_release()`에 있습니다
- `program.json`의 `needs`에 필요한 것을 적으세요. TensorRT를 쓰지 않으면 `{"needs": []}`로 두세요. 쓴다면 `["tensorrt"]`와 엔진 파일 이름을 적으세요 (`robot/program.json`은 `0.7.1` 이하 구버전 앱의 업데이트 안내용 파일입니다)

배포 버튼은 GitHub의 `main`을 보냅니다. 고친 것을 올리는 순서는 [CONTRIBUTING](../../CONTRIBUTING.md)에 있습니다.

카메라 추론처럼 정해진 속도로 도는 프로그램만 `start`에 `fps`를, 한 번 할 때마다 `frame`을 남기세요. `fps`가 없으면 속도는 판단하지 않고 신호가 오는지만 봅니다.

서비스는 `/usr/bin/python3`로 돕니다. 가상환경에만 설치한 패키지를 쓴다면 `ExecStart`를 그 가상환경의 Python으로 바꾸세요(예: `%h/venv/bin/python -u ...`). `%h`는 홈 폴더입니다.

[`targets/jetson/ABOUT.md`](../../targets/jetson/ABOUT.md)(또는 해당 대상의 `ABOUT.md`)에 프로그램이 하는 일을 적고 코드와 함께 커밋하세요. AI에게 물어볼 때 이 설명이 그대로 들어갑니다.

## 새 버전 받기

앱 위쪽에 알림이 뜨면 **업데이트**를 누르세요. 2026-12-17 이전에 받았다면 알림 기능이 없으므로 한 번만 `git pull`을 하고 앱을 다시 여세요.

## 알려 주면 도움이 되는 것

앱의 **도움말과 의견**에서 적고 복사해 보내 주세요.

- 준비에서 막힌 단계와 그때 화면에 나온 말
- 뜻을 알 수 없던 단어나 화면
- AI가 "이 정보가 없어서 알 수 없다"고 답한 것
- 있을 줄 알았는데 없던 것
