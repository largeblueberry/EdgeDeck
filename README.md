# jetsonNavPrep

자율주행 프로젝트(ROS 2, SLAM, Navigation, 온디바이스 AI)를 앞두고, Jetson Orin Nano 환경과 운영 도구를 미리 검증하는 작업 공간.

- 보드: Jetson Orin Nano Super 개발 키트 (JetPack 6.2.1 / L4T 36.4.4)
- 로봇·센서: 미확정

## 지금 방향 (2026-12-17)

**명령어를 모르는 팀원도 배포하고, 실패하면 이유를 말하고, 되돌릴 수 있게 한다.** 로봇과 센서가 무엇으로 정해지든 쓸 수 있는 것부터 만든다.

| 순서 | 만들 것 | 상태 |
| --- | --- | --- |
| 1 | 배포와 되돌리기 + 화면 첫 장 | 완료. 쓰는 법은 아래 |
| 2 | 지금 잘 도는지, 왜 멈췄는지 보여 주는 화면 | 완료. 재부팅한 뒤의 설명은 실제로 확인하기 전이다 |
| 3 | 실측과 해석을 같은 화면으로 옮기기 | |
| 4 | ROS 2 노드 하나 연결 (공개 rosbag) + 보드 설정 자동화 | **마감: 2027년 1월 첫 주.** 12/28에 빠듯하면 3보다 먼저 한다 |

이유는 [기록](docs/TROUBLESHOOTING.md)에 있다.

### 배포 화면 쓰는 법

처음 설치한다면 [준비부터 첫 배포까지](tools/ops/README.md)를 먼저 본다.

1. 처음 한 번만 실행한다: `powershell -ExecutionPolicy Bypass -File tools\ops\install.ps1`. 바탕 화면과 시작 메뉴에 **Jetson Ops** 아이콘이 생긴다
2. 아이콘을 누르면 앱 창이 열린다. 처음에는 보드 주소를 묻는다. 왼쪽 메뉴는 상태(배포와 되돌리기), 보드 환경(설치된 버전), 실행 기록(왜 멈췄나, 도는 동안 무슨 일이 있었나, 보고서 저장, AI에게 물어보기), 성능 측정이다
3. 창을 닫으면 노트북 쪽 프로그램도 꺼진다. 하던 배포는 마치고 꺼지고, 보드에 배포한 프로그램은 계속 돈다

배포 버튼은 GitHub의 `main`을 보드로 보낸다. 화면 없이 쓰려면 `python tools/ops/ops.py deploy`, `rollback`, `status`, `start`, `stop`.

## 2026-12-14 결정

아래 순서는 위의 "지금 방향"으로 바뀌었다. 뺄 것은 그대로다.


- **계획 축소**: [02](docs/02_PREP_PLAN.md)의 4주 계획 대신 **핵심 3개**를 먼저 끝낸다
  1. Jetson 측정표 1장 (TensorRT FP16/INT8 지연·FPS·발열·전력)
  2. 명령 하나로 배포 + 시각이 맞춰진 로그 한곳 수집
  3. 추론 결과를 발행하는 ROS 2 노드 1개 + 평가 스크립트 뼈대
  - 뺄 것: YOLO 파인튜닝, Gazebo 시뮬레이션, SLAM 깊이 파기. rosbag·Foxglove는 샘플 1개 재생까지만
  - 12/28에 남은 기간을 보고 다시 짠다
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
| [docs/FAQ.md](docs/FAQ.md) | 자주 묻는 것. 앱 화면에도 나온다 |
| [docs/WEEKLY_LOG.md](docs/WEEKLY_LOG.md) | 금요일 30분 점검 기록 |
| [docs/DECISIONS.md](docs/DECISIONS.md) | 결정 목록. 무엇을 정했고 이유가 어디에 있는지 |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | 막힌 것, 선택지, 고른 이유 |
| [docs/study/](docs/study/README.md) | 같이 만든 코드를 골라 직접 다시 짜 보는 학습 기록 |

## 시작 순서

1. Jetson 연결 → [03](docs/03_JETSON_ORIN_NANO.md)의 확인 명령 실행, 결과를 [05](docs/05_OPEN_QUESTIONS.md)에 채우기
2. [02](docs/02_PREP_PLAN.md)의 1주차 시작
