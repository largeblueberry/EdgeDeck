# Jetson Ops 시작하기

Jetson 보드에 프로그램을 배포하고, 잘 도는지 보고, 문제가 생기면 되돌리는 Windows용 도구. 보드마다 한 번 준비하면 그다음부터는 아이콘만 누르면 된다.

## 준비 (처음 한 번)

1. 노트북에 [Git](https://git-scm.com/downloads/win)과 [Python](https://www.python.org/downloads/windows/)을 설치한다. Python은 설치 첫 화면에서 **Add python.exe to PATH**를 켠다
2. 저장소를 받는다. 이후 명령은 모두 이 폴더의 PowerShell에서 실행한다

   ```powershell
   git clone https://github.com/largeblueberry/JetsonNavPrep.git
   cd JetsonNavPrep
   ```

3. 노트북을 보드에 등록한다. `계정@주소`는 자기 보드의 것으로 바꾼다

   ```powershell
   if (-not (Test-Path "$env:USERPROFILE\.ssh\id_ed25519")) { ssh-keygen -t ed25519 }
   Get-Content "$env:USERPROFILE\.ssh\id_ed25519.pub" | ssh 계정@주소 "mkdir -p ~/.ssh && chmod 700 ~/.ssh && tr -d '\r' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
   ssh 계정@주소 hostname
   ```

   - 키를 만들 때 묻는 것에는 Enter만 누른다. 암호를 넣으면 이 도구가 접속하지 못한다
   - 처음 접속하면 묻는 말에 `yes`, 그다음 보드 비밀번호를 넣는다. 마지막 줄이 비밀번호 없이 보드 이름을 보여 주면 성공이다
4. 보드가 접속을 끊어도 프로그램을 계속 돌리게 하고 시스템 로그를 남기게 한다: [06의 9](../../docs/06_JETSON_SETUP.md)
5. 보드에서 쓸 추론 엔진을 만든다. 몇 분 걸리고 그동안 화면에 아무것도 나오지 않는다. 엔진은 만든 보드에서만 쓴다

   ```powershell
   ssh 계정@주소 "mkdir -p ~/bench/models ~/robot/shared/models && wget -O ~/bench/models/yolo26n.onnx https://github.com/ultralytics/assets/releases/download/v8.4.0/yolo26n.onnx"
   powershell -ExecutionPolicy Bypass -File tools\bench\bench.ps1 -Board 계정@주소 -Model yolo26n.onnx
   ssh 계정@주소 "cp ~/bench/models/yolo26n_fp16.engine ~/robot/shared/models/"
   ```

   건너뛰면 배포가 "추론 엔진: 없음"으로 막히지만, 보드 환경 화면은 볼 수 있다
6. 아이콘을 만들고 연다. 처음에 묻는 보드 주소는 `계정@주소`로 적는다

   ```powershell
   powershell -ExecutionPolicy Bypass -File tools\ops\install.ps1
   ```

## 해 볼 것

1. **상태**에서 배포를 누른다. 10초쯤 확인한 뒤 성공인지 알려 준다
2. 10분쯤 돌린 뒤 **실행 기록 → 무슨 일이 있었나 보기**를 누른다
3. **AI에게 물어보기 → 질문 복사**를 누르고, 쓰는 AI 대화창에 붙여 넣는다

## 막히면

| 화면에 나온 말 | 할 일 |
| --- | --- |
| 보드가 이 노트북을 모릅니다 | 준비 3번을 다시 한다 |
| 보드에 연결할 수 없습니다 | 보드 전원과 네트워크를 본다. 주소를 바꾸려면 `python tools\ops\ops.py status --board 계정@새주소` |
| 추론 엔진: 없음, 또는 다른 TensorRT로 만들었음 | 아래 "엔진 다시 만들기"를 한다 |

## 엔진 다시 만들기

"추론 엔진"이 없거나 지금 TensorRT와 다른 버전으로 만들어졌다고 나올 때 한다. 예전 엔진이 남아 있으면 새로 만들지 않으므로 먼저 지운다. 돌고 있는 프로그램은 상태 화면에서 멈춘다.

```powershell
ssh 계정@주소 "rm -f ~/bench/models/yolo26n_fp16.engine"
powershell -ExecutionPolicy Bypass -File tools\bench\bench.ps1 -Board 계정@주소 -Model yolo26n.onnx
ssh 계정@주소 "cp ~/bench/models/yolo26n_fp16.engine ~/robot/shared/models/"
```

## 팀 기준 바꾸기

L4T, TensorRT, 전원 모드의 팀 기준은 [`board_check.py`](../board_check/board_check.py) 맨 위 세 줄이다. 다르다고 알리기만 하고 배포를 막지는 않는다.

## 자기 프로그램을 배포한다면

배포 버튼은 GitHub의 `main`을 보낸다. 고친 것을 올리는 순서는 [CONTRIBUTING](../../CONTRIBUTING.md)에 있다.

[`robot/ABOUT.md`](../../robot/ABOUT.md)에 프로그램이 하는 일을 적고 코드와 함께 커밋한다. AI에게 물어볼 때 이 설명이 그대로 들어간다.

## 새 버전 받기

앱 위쪽에 알림이 뜨면 **업데이트**를 누른다. 2026-12-17 이전에 받았다면 알림 기능이 없으므로 한 번만 `git pull`을 하고 앱을 다시 연다.

## 알려 주면 도움이 되는 것

앱의 **도움말과 의견**에서 적고 복사해 보내면 된다.

- 준비에서 막힌 단계와 그때 화면에 나온 말
- 뜻을 알 수 없던 단어나 화면
- AI가 "이 정보가 없어서 알 수 없다"고 답한 것
- 있을 줄 알았는데 없던 것
