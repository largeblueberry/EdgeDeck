# EdgeDeck

**EdgeDeck**은 터미널 없이 Jetson과 라즈베리파이 같은 Linux 보드에 코드를 배포하고, 상태를 보고, 멈춘 이유를 찾는 Windows 앱입니다. 보드의 추론 속도를 재는 실험실과 실제로 잰 기록도 들어 있습니다.

- 보드: Jetson Orin Nano Super 개발 키트 (JetPack 6.2.1 / L4T 36.4.4)
- 함께 쓸 수 있는 것: 라즈베리파이 4 같은 Linux 보드, USB로 연결한 MCU ([어디까지 되는지](tools/ops/README.md#jetson이-아닌-보드))

## 지금 방향 (2026-12-17)

**명령어를 모르는 팀원도 배포하고, 실패하면 이유를 말하고, 되돌릴 수 있게 합니다.** 로봇과 센서가 무엇으로 정해지든 쓸 수 있는 것부터 만듭니다.

| 순서 | 만들 것 | 상태 |
| --- | --- | --- |
| 1 | 배포와 되돌리기 + 화면 첫 장 | 완료. 쓰는 법은 아래 |
| 2 | 지금 잘 도는지, 왜 멈췄는지 보여 주는 화면 | 완료. 재부팅한 뒤의 설명은 실제로 확인하기 전입니다 |
| 3 | 터미널 없이 설치하고 보드를 연결하기 | 완료. 설치 파일, 여러 보드, 보드 추가 버튼(처음 한 번만 보드 비밀번호 입력) |
| 4 | 블랙박스: 프로그램이 죽어도 남는 기록 | |
| 5 | ROS 2 노드 하나 연결 (공개 rosbag) + 보드 설정 자동화 | Jetson에 Humble 설치, 토픽 통신, 메모리 실측까지 완료 |

정한 이유는 [기록](docs/TROUBLESHOOTING.md)에 있습니다.

### 설치하고 쓰기 (Windows)

Git과 Python을 따로 깔지 않아도 됩니다. 아래 링크를 누르면 최신 설치 파일이 바로 내려받아집니다.

- **[EdgeDeck 설치 파일 다운로드 (Windows)](https://github.com/largeblueberry/EdgeDeck/releases/latest/download/EdgeDeck-Setup.exe)** ([변경 내역·버전별 파일 보기](https://github.com/largeblueberry/EdgeDeck/releases/latest))
  - 서명하지 않은 파일이라 실행할 때 **Windows의 PC 보호** 창이 뜹니다. **추가 정보 → 실행**을 눌러 진행하세요.
- 처음 설치하고 보드를 연결하는 순서: [준비부터 첫 배포까지](tools/ops/README.md)
- 설치가 끝나면 바탕 화면의 **EdgeDeck** 아이콘을 누르세요. 보드 현황에서 보드를 고르면 상태(배포와 되돌리기), 보드 환경(설치된 버전), 실행 기록(왜 멈췄나, 도는 동안 무슨 일이 있었나, 보고서 저장, AI에게 물어보기), 성능 측정 화면을 쓸 수 있습니다.
- 창을 닫으면 노트북 쪽 프로그램도 꺼집니다. 하던 배포는 마치고 꺼지고, 보드에 배포한 프로그램은 계속 돕니다.

배포 버튼은 GitHub의 `main`을 보드로 보냅니다. 저장소에서 바로 개발하거나 화면 없이 쓰려면 [저장소로 쓰기](tools/ops/README.md#저장소로-쓰기-개발하는-사람) 또는 `python tools/ops/ops.py deploy`, `rollback`, `status`, `start`, `stop`을 실행하세요.

## 문서

| 문서 | 내용 |
| --- | --- |
| [docs/03_JETSON_ORIN_NANO.md](docs/03_JETSON_ORIN_NANO.md) | Orin Nano 첫 확인 명령, 알아 둘 함정 |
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

## 만든 사람

largeblueberry · [onlym3480@naver.com](mailto:onlym3480@naver.com)
