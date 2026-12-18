# Jetson Ops 시작하기

Jetson 보드에 프로그램을 배포하고, 잘 도는지 보고, 문제가 생기면 되돌리는 Windows용 도구입니다. 라즈베리파이 같은 Linux 보드에도 쓸 수 있습니다. 보드마다 한 번 준비하면 그다음부터는 아이콘만 누르면 됩니다.

## 보드 없이 먼저 보기

Git과 Python만 있으면 예시 데이터로 화면을 볼 수 있습니다. 저장소를 받은 폴더에서 실행하세요. 버튼도 눌러 볼 수 있고, 실제 보드에는 접속하지 않습니다.

```powershell
python tools\ops\demo.py            # 잘 돌고 있는 보드
python tools\ops\demo.py crash      # 메모리가 부족해 꺼진 보드
python tools\ops\demo.py offline    # 연결이 끊겼다 돌아오는 보드
```

창을 닫으면 끝납니다. 수치는 모두 지어낸 것입니다.

## 준비 (처음 한 번)

1. 노트북에 [Git](https://git-scm.com/downloads/win)과 [Python](https://www.python.org/downloads/windows/)을 설치하세요. Python은 설치 첫 화면에서 **Add python.exe to PATH**를 켜세요
2. 저장소를 받으세요. 이후 명령은 모두 이 폴더의 PowerShell에서 실행하세요

   ```powershell
   git clone https://github.com/largeblueberry/JetsonNavPrep.git
   cd JetsonNavPrep
   ```

3. 노트북을 보드에 등록하세요. `계정@주소`는 자기 보드의 것으로 바꾸세요

   ```powershell
   if (-not (Test-Path "$env:USERPROFILE\.ssh\id_ed25519")) { ssh-keygen -t ed25519 }
   Get-Content "$env:USERPROFILE\.ssh\id_ed25519.pub" | ssh 계정@주소 "mkdir -p ~/.ssh && chmod 700 ~/.ssh && tr -d '\r' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
   ssh 계정@주소 hostname
   ```

   - 키를 만들 때 묻는 것에는 Enter만 누르세요. 암호를 넣으면 이 도구가 접속하지 못합니다
   - 처음 접속하면 묻는 말에 `yes`, 그다음 보드 비밀번호를 넣으세요. 마지막 줄이 비밀번호 없이 보드 이름을 보여 주면 성공입니다
4. 보드가 접속을 끊어도 프로그램을 계속 돌리게 하고 시스템 로그를 남기게 하세요: [06의 9](../../docs/06_JETSON_SETUP.md)
5. 보드에서 쓸 추론 엔진을 만드세요. 몇 분 걸리고 그동안 화면에 아무것도 나오지 않습니다. 엔진은 만든 보드에서만 쓸 수 있습니다

   ```powershell
   ssh 계정@주소 "mkdir -p ~/bench/models ~/robot/shared/models && wget -O ~/bench/models/yolo26n.onnx https://github.com/ultralytics/assets/releases/download/v8.4.0/yolo26n.onnx"
   powershell -ExecutionPolicy Bypass -File tools\bench\bench.ps1 -Board 계정@주소 -Model yolo26n.onnx
   ssh 계정@주소 "cp ~/bench/models/yolo26n_fp16.engine ~/robot/shared/models/"
   ```

   건너뛰면 배포가 "추론 엔진: 없음"으로 막히지만, 보드 환경 화면은 볼 수 있습니다
6. 아이콘을 만들고 여세요. 처음에 묻는 보드 주소는 `계정@주소`로 적으세요

   ```powershell
   powershell -ExecutionPolicy Bypass -File tools\ops\install.ps1
   ```

## 해 볼 것

1. **상태**에서 배포를 누르세요. 10초쯤 확인한 뒤 성공인지 알려 줍니다
2. 10분쯤 돌린 뒤 **실행 기록 → 무슨 일이 있었나 보기**를 누르세요
3. **AI에게 물어보기 → 질문 복사**를 누르고, 쓰는 AI 대화창에 붙여 넣으세요

## 막히면

| 화면에 나온 말 | 할 일 |
| --- | --- |
| 보드가 이 노트북을 모릅니다 | 준비 3번을 다시 하세요 |
| 보드에 연결할 수 없습니다 | 보드 전원과 네트워크를 확인하세요. 주소를 바꾸려면 `python tools\ops\ops.py status --board 계정@새주소`를 실행하세요 |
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
| 라즈베리파이 4 등 Linux 보드 (SSH, systemd, Python 3.8 이상) | 배포, 되돌리기, 상태, 연결 끊김, 실행 기록 분석, 바뀐 버전, 온도와 메모리, 전압 부족(파이만) | 전원 모드, 성능 측정. 지금 `robot/`의 프로그램은 TensorRT를 써서 배포가 막힙니다 |
| MCU (Arduino, ESP32, STM32 등) | Jetson이나 파이에 USB로 꽂으면 보드 환경에 이름이 나옵니다. 배포한 뒤 빠지면 "바뀐 것"에 나옵니다 | 펌웨어 올리기. Arduino IDE, PlatformIO처럼 그 보드의 도구를 쓰세요. 핀(UART, CAN)에 직접 이은 것은 보이지 않습니다 |

Jetson이 아닌 Linux는 WSL에서 배포, 자동 되돌리기, 분석까지 확인했습니다. 실제 라즈베리파이와 MCU로는 아직 확인하지 않았습니다.

준비에서 4번(접속을 끊어도 돌게 하기)까지 같고, 엔진을 만드는 5번은 건너뛰세요.

## 자기 프로그램을 배포한다면

`robot/`을 자기 프로그램으로 바꾸세요. 지켜야 할 것은 세 가지입니다.

- `robot-infer.service`의 `ExecStart`에 실행할 파일을 적으세요
- 기록은 [`event_log.py`](../../robot/event_log.py)로 남기세요. `start` 하나와 1초마다 `alive`가 있어야 정상으로 켜졌다고 판단합니다
- `program.json`의 `needs`에 필요한 것을 적으세요. TensorRT를 쓰지 않으면 `{"needs": []}`로 두세요. 쓴다면 `["tensorrt"]`와 엔진 파일 이름을 적으세요

배포 버튼은 GitHub의 `main`을 보냅니다. 고친 것을 올리는 순서는 [CONTRIBUTING](../../CONTRIBUTING.md)에 있습니다.

[`robot/ABOUT.md`](../../robot/ABOUT.md)에 프로그램이 하는 일을 적고 코드와 함께 커밋하세요. AI에게 물어볼 때 이 설명이 그대로 들어갑니다.

## 새 버전 받기

앱 위쪽에 알림이 뜨면 **업데이트**를 누르세요. 2026-12-17 이전에 받았다면 알림 기능이 없으므로 한 번만 `git pull`을 하고 앱을 다시 여세요.

## 알려 주면 도움이 되는 것

앱의 **도움말과 의견**에서 적고 복사해 보내 주세요.

- 준비에서 막힌 단계와 그때 화면에 나온 말
- 뜻을 알 수 없던 단어나 화면
- AI가 "이 정보가 없어서 알 수 없다"고 답한 것
- 있을 줄 알았는데 없던 것
