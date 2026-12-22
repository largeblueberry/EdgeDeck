# EdgeDeck

자율주행·엣지 AI 보드(Jetson, 라즈베리파이 등 Linux 보드)의 원클릭 배포·관측 도구 **EdgeDeck**과, Jetson Orin Nano 환경 검증 작업 공간입니다.

- 보드: Jetson Orin Nano Super 개발 키트 (JetPack 6.2.1 / L4T 36.4.4)
- 함께 쓸 수 있는 것: 라즈베리파이 4 같은 Linux 보드, USB로 연결한 MCU ([어디까지 되는지](tools/ops/README.md#jetson이-아닌-보드))
- 로봇·센서: 미확정

## 지금 방향 (2026-12-17)

**명령어를 모르는 팀원도 배포하고, 실패하면 이유를 말하고, 되돌릴 수 있게 합니다.** 로봇과 센서가 무엇으로 정해지든 쓸 수 있는 것부터 만듭니다.

| 순서 | 만들 것 | 상태 |
| --- | --- | --- |
| 1 | 배포와 되돌리기 + 화면 첫 장 | 완료. 쓰는 법은 아래 |
| 2 | 지금 잘 도는지, 왜 멈췄는지 보여 주는 화면 | 완료. 재부팅한 뒤의 설명은 실제로 확인하기 전입니다 |
| 3 | 터미널 없이 설치하고 보드를 연결하기 | 설치 파일(`EdgeDeck v0.4.0`, 원클릭 다운로드·다중 보드) 완료. 보드 초기 연결 버튼화 예정 |
| 4 | 블랙박스: 프로그램이 죽어도 남는 기록 | |
| 5 | ROS 2 노드 하나 연결 (공개 rosbag) + 보드 설정 자동화 | **마감: 2027년 1월 첫 주.** 0단계(Jetson Humble 설치·토픽 통신·메모리 실측) 완료. 12/28에 빠듯하면 4보다 먼저 합니다 |

정한 이유는 [기록](docs/TROUBLESHOOTING.md)에 있습니다.

### 설치하고 쓰기 (Windows)

Git과 Python을 따로 깔지 않아도 됩니다. 아래 링크를 누르면 최신 설치 파일이 바로 내려받아집니다.

- **[EdgeDeck 설치 파일 다운로드 (Windows)](https://github.com/largeblueberry/EdgeDeck/releases/latest/download/EdgeDeck-Setup.exe)** ([변경 내역·버전별 파일 보기](https://github.com/largeblueberry/EdgeDeck/releases/latest))
  - 서명하지 않은 파일이라 실행할 때 **Windows의 PC 보호** 창이 뜹니다. **추가 정보 → 실행**을 눌러 진행하세요.
- 처음 설치하고 보드를 연결하는 순서: [준비부터 첫 배포까지](tools/ops/README.md)
- 설치가 끝나면 바탕 화면의 **EdgeDeck** 아이콘을 누르세요. 보드 현황에서 보드를 고르면 상태(배포와 되돌리기), 보드 환경(설치된 버전), 실행 기록(왜 멈췄나, 도는 동안 무슨 일이 있었나, 보고서 저장, AI에게 물어보기), 성능 측정 화면을 쓸 수 있습니다.
- 창을 닫으면 노트북 쪽 프로그램도 꺼집니다. 하던 배포는 마치고 꺼지고, 보드에 배포한 프로그램은 계속 돕니다.

배포 버튼은 GitHub의 `main`을 보드로 보냅니다. 저장소에서 바로 개발하거나 화면 없이 쓰려면 [저장소로 쓰기](tools/ops/README.md#저장소로-쓰기-개발하는-사람) 또는 `python tools/ops/ops.py deploy`, `rollback`, `status`, `start`, `stop`을 실행하세요.

## 2026-12-14 결정

아래 순서는 위의 "지금 방향"으로 바뀌었습니다. 뺄 것은 그대로입니다.


- **계획 축소**: [02](docs/02_PREP_PLAN.md)의 4주 계획 대신 **핵심 3개**를 먼저 끝냅니다
  1. Jetson 측정표 1장 (TensorRT FP16/INT8 지연·FPS·발열·전력)
  2. 명령 하나로 배포 + 시각이 맞춰진 로그 한곳 수집
  3. 추론 결과를 발행하는 ROS 2 노드 1개 + 평가 스크립트 뼈대
  - 뺄 것: YOLO 파인튜닝, Gazebo 시뮬레이션, SLAM 깊이 파기. rosbag·Foxglove는 샘플 1개 재생까지만
  - 12/28에 남은 기간을 보고 다시 짭니다
- **목표 역할**: 시스템 아키텍처 + 엣지 런타임(TensorRT·ROS 2 통합) + 배포·관측 인프라.

## 문서

| 문서 | 내용 |
| --- | --- |
| [docs/02_PREP_PLAN.md](docs/02_PREP_PLAN.md) | 한 달 준비 계획, 줄이는 기준, 우선순위 규칙 |
| [docs/03_JETSON_ORIN_NANO.md](docs/03_JETSON_ORIN_NANO.md) | Orin Nano 첫 확인 명령, 알아 둘 함정 |
| [docs/04_ROS2_SLAM_NAV.md](docs/04_ROS2_SLAM_NAV.md) | ROS 2 / Nav2 / SLAM 학습 사다리, 센서별 갈림길 |
| [docs/05_OPEN_QUESTIONS.md](docs/05_OPEN_QUESTIONS.md) | 아직 정해지지 않은 조건과 보드 정보 |
| [docs/06_JETSON_SETUP.md](docs/06_JETSON_SETUP.md) | Jetson 초기 설정 명령과 뜻, 스크립트로 묶는 기준 |
| [experiment/](experiment/README.md) | 실험마다 왜 했고 무엇을 뜻하는지 |
| [docs/07_SOURCES.md](docs/07_SOURCES.md) | 외부 값의 출처, 페이지 안의 위치, 원문 |
| [docs/08_DEPLOY_AND_LOGS.md](docs/08_DEPLOY_AND_LOGS.md) | 배포와 로그 설계 |
| [CONTRIBUTING.md](CONTRIBUTING.md) | 의견 보내기, 브랜치 규칙, 코드 고치는 법 |
| [docs/FAQ.md](docs/FAQ.md) | 자주 묻는 것. 앱 화면에도 나옵니다 |
| [docs/DECISIONS.md](docs/DECISIONS.md) | 결정 목록. 무엇을 정했고 이유가 어디에 있는지 |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | 막힌 것, 선택지, 고른 이유 |

## 라이선스

[Apache License 2.0](LICENSE). Copyright 2026 largeblueberry와 기여자들.

추론 시험에 쓰는 YOLO26 모델은 저장소에 들어 있지 않고, Ultralytics의 [AGPL-3.0](https://github.com/ultralytics/assets/blob/main/LICENSE) 또는 상용 라이선스를 따릅니다. 모델을 넣어 배포하거나 서비스로 만들 때는 그 조건을 따로 확인하세요.

## 시작 순서

1. Jetson 연결 → [03](docs/03_JETSON_ORIN_NANO.md)의 확인 명령 실행, 결과를 [05](docs/05_OPEN_QUESTIONS.md)에 채우기
2. [02](docs/02_PREP_PLAN.md)의 1주차 시작
