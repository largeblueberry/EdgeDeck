# jetsonNavPrep

다음 부트캠프 프로젝트(산업 현장 자율주행: ROS 2, SLAM, Navigation, 온디바이스 AI)를 앞두고, 한 달 동안 Jetson Orin Nano로 1주차를 미리 연습하는 작업 공간.

- 기간: 2026-12-11 ~ **2027-01-21** (2차 프로젝트 시작). **2027-01-22 4차 평가**
- 보드: Jetson Orin Nano Super 개발 키트 (JetPack 6.2.1 / L4T 36.4.4)
- 로봇·LiDAR 제공 여부: 미확인

## 2026-12-14 결정

- **계획 축소**: [02](docs/02_PREP_PLAN.md)의 4주 계획 대신 **핵심 3개**를 먼저 끝낸다
  1. Jetson 측정표 1장 (TensorRT FP16/INT8 지연·FPS·발열·전력)
  2. 명령 하나로 배포 + 시각이 맞춰진 로그 한곳 수집
  3. 추론 결과를 발행하는 ROS 2 노드 1개 + 평가 스크립트 뼈대
  - 뺄 것: YOLO 파인튜닝, Gazebo 시뮬레이션, SLAM 깊이 파기. rosbag·Foxglove는 샘플 1개 재생까지만
  - 12/28에 남은 기간을 보고 다시 짠다
- **2차에서 맡을 역할**: 시스템 아키텍처 + 엣지 런타임(TensorRT·ROS 2 통합) + 배포·관측 인프라. 특히 **AI 없이 멈추는 결정을 내리는 Safety Supervisor 노드**를 맡는다

## 문서

| 문서 | 내용 |
| --- | --- |
| [docs/02_PREP_PLAN.md](docs/02_PREP_PLAN.md) | 한 달 준비 계획, 줄이는 기준, 우선순위 규칙 |
| [docs/03_JETSON_ORIN_NANO.md](docs/03_JETSON_ORIN_NANO.md) | Orin Nano 첫 확인 명령, 알아 둘 함정 |
| [docs/04_ROS2_SLAM_NAV.md](docs/04_ROS2_SLAM_NAV.md) | ROS 2 / Nav2 / SLAM 학습 사다리, 센서별 갈림길 |
| [docs/05_OPEN_QUESTIONS.md](docs/05_OPEN_QUESTIONS.md) | 아직 모르는 것, 누구에게 물을지 |
| [docs/06_JETSON_SETUP.md](docs/06_JETSON_SETUP.md) | Jetson 초기 설정 명령과 뜻, 스크립트로 묶는 기준 |
| [experiment/](experiment/README.md) | 실험마다 왜 했고 무엇을 뜻하는지 |
| [docs/07_SOURCES.md](docs/07_SOURCES.md) | 외부 값의 출처, 페이지 안의 위치, 원문 |
| [docs/08_DEPLOY_AND_LOGS.md](docs/08_DEPLOY_AND_LOGS.md) | 배포와 로그 설계 (초안) |
| [docs/WEEKLY_LOG.md](docs/WEEKLY_LOG.md) | 금요일 30분 점검 기록 |
| [docs/DECISIONS.md](docs/DECISIONS.md) | 결정 목록. 무엇을 정했고 이유가 어디에 있는지 |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | 막힌 것, 선택지, 고른 이유 |
| [docs/study/](docs/study/README.md) | 같이 만든 코드를 골라 직접 다시 짜 보는 학습 기록 |

## 시작 순서

1. Jetson 연결 → [03](docs/03_JETSON_ORIN_NANO.md)의 확인 명령 실행, 결과를 [05](docs/05_OPEN_QUESTIONS.md)에 채우기
2. 운영진에게 로봇·센서 제공 여부 묻기
3. [02](docs/02_PREP_PLAN.md)의 1주차 시작
